"""Run the real panel, publisher and rollback on private assets with fake MuMu."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline_panel as panel
import mumu_live as live
import mumu_publish


def evidence(b):
    return len(b), hashlib.md5(b).hexdigest()


class FakeDevice:
    serial = '127.0.0.1:16384'

    def __init__(self):
        self.files = {'props/new': b'new', 'props/same': b'pack2', 'props/edit': b'edit2',
                      'props/gone': b'gone', 'props/mod': b'device', 'dorm3d/new': b'new',
                      'ui/missing': b'x', 'props/pruned': b'changed'}
        self.version = '1'

    def snapshot(self):
        return {n: evidence(b) for n, b in self.files.items()}, {'stamp': self.version}

    def check(self, hashes):
        if hashes['stamp'] != self.version:
            raise ValueError('version changed')

    def read(self, rel, size):
        return self.files[rel.removeprefix('AssetBundles/')]

    def verify(self, rows):
        for name, sha in rows.items():
            if live._sha(self.read(name, 0)) != sha:
                raise ValueError('changed bytes')


def extract(data):
    signature = 'same' if data.startswith(b'pack') else live._sha(data)
    return [(('TextAsset', 'demo', signature), 'txt', data)], []


class LiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ab = self.root / 'files/AssetBundles'
        (self.ab / 'props').mkdir(parents=True)
        old = {'props/edit': b'edit1', 'props/same': b'pack1', 'props/mod': b'oldold'}
        for name, data in old.items():
            (self.ab / name).write_bytes(data)
        (self.ab / 'props/mod').write_bytes(b'modded')
        old['props/gone'] = b'gone'
        for shard in live.delta.SHARDS | {'hashes-cipher.csv'}:
            (self.ab.parent / shard).write_text(''.join(
                f'{n},{len(b)},{evidence(b)[1]}\n' for n,b in old.items()))
        self.book = self.root / 'ledger/pruned.json'
        self.book.parent.mkdir()
        self.book.write_text('{"schema":1,"pruned":{"AssetBundles/props/pruned":[500,"",""]}}')
        self.device = FakeDevice()
        self.stage_root = self.root / 'stagebase'
        self.stage_root.mkdir()
        self.manager = live.LiveUpdate(self.root, lambda _: self.device, stage_base=self.stage_root)
        self.addCleanup(self.manager.clear)
        self.enterContext(patch.object(panel, 'ROOT', str(self.root)))
        self.enterContext(patch.object(panel, '_live_update', self.manager))
        self.enterContext(patch.object(live.isolated, '_extract', side_effect=extract))

    def post(self, action, origin='http://127.0.0.1:8788', expected=200, **body):
        handler = object.__new__(panel.H)
        handler.server = SimpleNamespace(server_port=8788)
        handler.path = '/api/live-update'
        raw = json.dumps(dict(action=action, **body)).encode()
        handler.rfile = io.BytesIO(raw)
        handler.headers = {'Host': '127.0.0.1:8788', 'Origin': origin, 'X-Live-Update': 'v1',
                           'Content-Length': str(len(raw))}
        handler._send = lambda code, data: (code, data)
        code, result = handler.do_POST()
        self.assertEqual(code, expected, result)
        return result

    def stage(self, changed=False):
        scan = self.post('check', serial='', prefix='props/' if changed else '', changed=changed)
        return self.post('stage', scan_id=scan['scan_id'], selected=list(range(len(scan['rows']))))

    def install(self, review, expected=200):
        pid = review['plan_id']
        return self.post('apply', plan_id=pid, confirm=pid[:8], token=review['token'], expected=expected)

    def test_snapshots_and_real_bytes(self):
        snapshots = []
        measure = self.manager._measure

        def capture(*args, **kwargs):
            measure(*args, **kwargs)
            snapshots.append(self.manager.meter)  # retain references like a concurrent UI reader

        with patch.object(self.manager, '_measure', side_effect=capture):
            review = self.stage(True)
        self.assertEqual(len(snapshots), len(set(map(id, snapshots))))
        for m in snapshots:
            self.assertEqual(set(m), {'phase', 'done', 'total', 'unit', 'path', 'bytes', 'total_bytes'})
            self.assertTrue(0 <= m['done'] <= m['total'])
            self.assertTrue(0 <= m['bytes'] <= m['total_bytes'])
        self.assertEqual(snapshots[0]['total'], 0)
        self.assertTrue(any(m['phase'] == '扫描候选' and m['done'] == len(self.device.files)
                            for m in snapshots))
        downloads = [m for m in snapshots if m['phase'] == '下载解包']
        self.assertEqual(downloads[0], dict(phase='下载解包', done=0, total=3, unit='包',
                                            path='props/edit', bytes=0, total_bytes=16))
        # Local modification was protected before read; identical decoded output
        # was skipped after read. Neither the planned nor exported size is bytes read.
        self.assertEqual([m['bytes'] for m in downloads], [0, 5, 5, 5, 10, 10])
        self.assertEqual(downloads[-1]['done'], 3)
        self.assertEqual([(m['done'], m['total']) for m in snapshots
                          if m['phase'] == '核验设备包'], [(0, 2), (2, 2)])
        self.assertEqual(review['details'], [dict(path='props/edit', textures=0, texts=1,
                                                 audio=0, other=[])])
        self.assertNotEqual(review['bytes'], 10)  # unchanged legacy field: total stage bytes

    def test_verification_stops_at_last_verified_batch(self):
        expected = {f'AssetBundles/item/{i:02d}': 'hash' for i in range(25)}
        with patch.object(self.device, 'verify', side_effect=[None, ValueError('drift')]):
            with self.assertRaisesRegex(ValueError, 'drift'):
                self.manager._verify(self.device, expected)
        self.assertEqual(self.manager.meter['done'], 24)
        self.assertEqual(self.manager.meter['total'], 25)
        self.assertEqual(self.manager.meter['path'], 'item/24')

    def test_review_details_preserve_multiplicity_and_raw_only(self):
        self.device.files['props/raw'] = b'raw'
        assets = [(('Texture2D', 'a', 'h'), 'png', b'png')] * 2 + extract(b'txt')[0]
        with patch.object(live.isolated, '_extract', side_effect=[(assets, ['Sprite']),
                                                                ([], ['GameObject'])]):
            review = self.stage()
        self.assertEqual(review['details'], [
            dict(path='props/new', textures=2, texts=1, audio=0, other=['Sprite']),
            dict(path='props/raw', textures=0, texts=0, audio=0, other=['GameObject'])])
        self.assertEqual(review['paths'], ['AssetBundles/' + x['path'] for x in review['details']])
        with patch.object(live.isolated, '_extract', side_effect=ValueError('bad')):
            self.assertEqual(self.stage()['details'], [])

    def test_meter_publish_and_rollback(self):
        review = self.stage()
        pid = review['plan_id']
        self.manager.apply(pid, review['token'], pid[:8])
        done = self.manager.meter
        self.assertEqual((done['phase'], done['done'], done['total'], done['unit']),
                         ('发布后核验', 4, 4, '文件'))
        result = self.manager.rollback(pid)
        self.assertEqual(result['count'], 4)
        self.assertEqual(self.manager.meter, dict(phase='回滚', done=4, total=4, unit='文件',
                                                 path='', bytes=0, total_bytes=0))
        self.assertEqual(done['phase'], '发布后核验')
        self.assertFalse((self.ab / 'props/new').exists())

    def test_new_and_next_revision(self):
        review = self.stage()
        self.assertEqual(review['paths'], ['AssetBundles/props/new'])
        self.assertFalse((self.ab/'props/new').exists())
        self.install(review)
        self.install(review, 422)
        self.device.files['props/new'] = b'newer'
        scan = self.post('check', serial='', prefix='props/new', changed=True)
        second = self.post('stage', scan_id=scan['scan_id'], selected=[0])
        self.install(second)
        self.assertEqual((self.ab/'props/new').read_bytes(), b'newer')
        for report in (second, review):
            pid = report['plan_id']
            self.assertEqual(self.post('status')['committed'], pid)
            self.post('rollback', plan_id=pid, confirm=pid[:8])
        self.assertFalse((self.ab/'props/new').exists())
        self.assertIsNone(mumu_publish.latest(self.root))

    def test_update_protect_and_restore(self):
        review = self.stage(True)
        self.assertEqual(review['paths'], ['AssetBundles/props/edit'])
        self.assertEqual({k for k,_ in review['skipped']}, {'props/mod','props/same'})
        self.install(review)
        pid = review['plan_id']
        self.assertEqual((self.ab/'props/edit').read_bytes(), b'edit2')
        self.assertEqual((self.ab/'props/mod').read_bytes(), b'modded')
        self.assertTrue((self.root/'Output/gallery_v2/asset_updates'/pid/'index.html').is_file())
        self.post('rollback', plan_id=pid, confirm=pid[:8])
        self.assertEqual((self.ab/'props/edit').read_bytes(), b'edit1')

    def test_audio_tracks_and_rollback(self):
        self.device.files['cue/song.b'] = b'acb'
        tracks = [(('Audio', str(i), 'hash'), 'wav', b'RIFF'+bytes([i])) for i in range(2)]
        with patch.object(live, '_audio', return_value=(tracks, [])):
            scan = self.post('check', prefix='cue/', serial='', changed=False)
            review = self.post('stage', scan_id=scan['scan_id'], selected=[0])
        self.install(review)
        pid = review['plan_id']
        gallery = self.root / 'Output/gallery_v2/asset_updates' / pid
        self.assertEqual(review['details'], [dict(path='cue/song.b', textures=0, texts=0,
                                                 audio=2, other=[])])
        self.assertEqual(len(list(gallery.glob('assets/*.wav'))), 2)
        self.assertEqual((gallery/'index.html').read_text(encoding='utf8').count('<audio'), 2)
        self.post('rollback', plan_id=pid, confirm=pid[:8])
        self.assertFalse((self.ab/'cue/song.b').exists())
        with self.assertRaises(ValueError):
            live._audio(b'corrupt')

    def test_selection_survives_multidevice_ambiguity_only_with_serial(self):
        with patch.object(live, 'instances', return_value=['127.0.0.1:16384','127.0.0.1:16416']), \
                patch.object(live, '_run', side_effect=AssertionError('must not connect')):
            for serial in ('', '127.0.0.1:10000', 'external'):
                with self.assertRaises(ValueError):
                    live.Device(serial)

    def test_expired_stage(self):
        review = self.stage()
        self.manager.review['expires'] = 0
        self.install(review, 422)
        self.assertFalse((self.ab/'props/new').exists())

    def test_request_guards(self):
        self.post('status', origin='https://example.org', expected=403)
        self.post('check', prefix='', serial='', changed=True, expected=422)
        self.post('apply', root='other', expected=400)
        scan = self.post('check', prefix='', serial='', changed=False)
        for bad in ([], [True], [-1], [0,0], ['props/edit']):
            self.post('stage', scan_id=scan['scan_id'], selected=bad, expected=422)
        review = self.stage()
        self.install(dict(review, token='x'*64), 422)
        self.post('apply', plan_id=review['plan_id'], token=review['token'], confirm='wrong', expected=422)
        self.post('cancel')
        self.install(review, 422)
        self.assertFalse((self.ab/'props/new').exists())

    def test_changes_after_review(self):
        review = self.stage()
        self.device.version='2'
        self.install(review,422)
        review = self.stage()
        self.device.files['props/new']=b'now'
        self.install(review,422)
        review = self.stage()
        self.book.write_bytes(self.book.read_bytes()+b' ')
        self.install(review,422)
        review = self.stage()
        Path(self.manager.review['items'][0]['stage']).write_bytes(b'bad')
        self.install(review,422)
        review = self.stage()
        self.manager.review['gallery'][0]['new']='0'*64
        self.install(review,422)
        self.assertFalse((self.ab/'props/new').exists())

    def test_local_change_during_review(self):
        review = self.stage(True)
        (self.ab/'props/edit').write_bytes(b'third party')
        self.install(review,422)
        self.assertEqual((self.ab/'props/edit').read_bytes(), b'third party')

    def test_device_file_set(self):
        dev = object.__new__(live.Device)
        dev.serial = '127.0.0.1:16384'
        dev.read = lambda *args: b'props/test,1,' + b'1'*32 + b'\n'
        dev.check = lambda *_: None
        for raw in (b'AssetBundles/props/test\0', b'AssetBundles/props/other\0__END__',
                    b'AssetBundles/props/test\0AssetBundles/props/test\0__END__'):
            dev.command = lambda *args: raw
            with self.assertRaises(ValueError):
                dev.snapshot()

    def forget_process(self):
        """Simulate the panel process dying: release the OS lock, keep staged files."""
        if self.manager.temp:
            self.manager.temp.release()
            self.manager.temp = None
        self.manager.review = self.manager.scan = None

    def make_restarted(self, factory=None):
        mgr = live.LiveUpdate(self.root, factory or (lambda _: self.device), stage_base=self.stage_root)
        self.addCleanup(mgr.clear)
        self.enterContext(patch.object(panel, '_live_update', mgr))
        return mgr

    def test_stage_resumes_after_restart_and_becomes_installable(self):
        review = self.stage()
        self.forget_process()
        restarted = self.make_restarted()
        recs = live.recoverable_stages(base=self.stage_root, root=self.root)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]['plan_id'], review['plan_id'])
        status = self.post('status')
        self.assertEqual(status['recoverable'][0]['plan_id'], review['plan_id'])
        resumed = self.post('resume', plan_id=review['plan_id'])
        self.assertEqual(resumed['plan_id'], review['plan_id'])
        self.assertEqual(resumed['paths'], review['paths'])
        self.assertEqual(len(resumed['view_rows']), len(review['paths']) + len(review['skipped']))
        self.assertTrue(resumed['resumed'])
        self.assertEqual(resumed['token'] != review['token'], True)
        self.assertEqual(restarted.review['id'], review['plan_id'])
        self.install(resumed)
        self.assertEqual((self.ab / 'props/new').read_bytes(), b'new')
        self.assertEqual(live.recoverable_stages(base=self.stage_root, root=self.root), [])

    def test_resume_rejects_changed_device_and_cleans(self):
        review = self.stage()
        self.forget_process()
        self.device.version = '2'
        self.make_restarted()
        result = self.post('resume', plan_id=review['plan_id'], expected=422)
        self.assertIn('自动清理', result['error'])
        self.assertEqual(live.recoverable_stages(base=self.stage_root, root=self.root), [])

    def test_resume_keeps_stage_when_device_offline(self):
        review = self.stage()
        self.forget_process()
        def offline(_):
            raise ValueError('emulator offline')
        self.make_restarted(offline)
        result = self.post('resume', plan_id=review['plan_id'], expected=422)
        self.assertIn('已保留', result['error'])
        self.assertEqual(len(live.recoverable_stages(base=self.stage_root, root=self.root)), 1)

    def test_resume_corrupt_stage_auto_cleans(self):
        review = self.stage()
        Path(self.manager.review['items'][0]['stage']).write_bytes(b'bad')
        self.forget_process()
        self.make_restarted()
        result = self.post('resume', plan_id=review['plan_id'], expected=422)
        self.assertIn('已损坏并自动清理', result['error'])
        self.assertEqual(live.recoverable_stages(base=self.stage_root, root=self.root), [])

    def test_discard_recoverable_stage(self):
        review = self.stage()
        self.forget_process()
        self.make_restarted()
        self.assertEqual(len(live.recoverable_stages(base=self.stage_root, root=self.root)), 1)
        result = self.post('discard', plan_id=review['plan_id'])
        self.assertEqual(len(result['removed']), 1)
        self.assertGreater(result['bytes'], 0)
        self.assertEqual(live.recoverable_stages(base=self.stage_root, root=self.root), [])

    def test_sweep_removes_incomplete_and_expired(self):
        review = self.stage()
        self.forget_process()
        junk = self.stage_root / 'mumu-stage-junk'
        junk.mkdir()
        (junk / '0').write_bytes(b'partial')
        (junk / live.STAGE_META).write_text(json.dumps(
            {'version': 1, 'state': 'downloading', 'root': str(self.root)}), encoding='utf-8')
        res = live.sweep_stage_dirs(base=self.stage_root, root=self.root)
        self.assertEqual(res['removed'], 1)
        self.assertEqual(res['kept'], 1)
        self.assertEqual(len(live.recoverable_stages(base=self.stage_root, root=self.root)), 1)
        meta_path = next(self.stage_root.glob('mumu-stage-*/' + live.STAGE_META))
        meta = json.loads(meta_path.read_text(encoding='utf-8'))
        meta['saved_at'] = 0
        meta_path.write_text(json.dumps(meta), encoding='utf-8')
        res = live.sweep_stage_dirs(base=self.stage_root, root=self.root)
        self.assertEqual(res['removed'], 1)
        self.assertEqual(res['kept'], 0)
        self.assertEqual(live.recoverable_stages(base=self.stage_root, root=self.root), [])

    def test_scope_only_for_committed_latest(self):
        review = self.stage()
        with patch.object(panel, '_scope_from_batch', return_value={'ok': True, 'paths': 1, 'stems': 1}) as scoped:
            self.install(review)
            result = self.post('scope', plan_id=review['plan_id'])
            self.assertTrue(result['ok'])
            self.assertEqual(scoped.call_count, 2)
        self.post('scope', plan_id='f' * 64, expected=422)

    def test_include_dorm_optional_scan_and_guard(self):
        scan_off = self.post('check', serial='', prefix='', changed=False, include_dorm=False)
        self.assertNotIn('dorm3d/new', [r['path'] for r in scan_off['rows']])
        self.assertEqual(scan_off['counts'].get('dorm'), 1)
        self.post('check', serial='', prefix='', changed=False, include_dorm='yes', expected=400)

        scan_on = self.post('check', serial='', prefix='', changed=False, include_dorm=True)
        paths = [r['path'] for r in scan_on['rows']]
        self.assertIn('dorm3d/new', paths)
        self.assertEqual(scan_on['counts'].get('dorm_included'), 1)
        idx = paths.index('dorm3d/new')
        review = self.post('stage', scan_id=scan_on['scan_id'], selected=[idx])
        self.assertEqual(review['paths'], ['AssetBundles/dorm3d/new'])
        self.install(review)
        self.assertEqual((self.ab / 'dorm3d/new').read_bytes(), b'new')
        pid = review['plan_id']
        self.post('rollback', plan_id=pid, confirm=pid[:8])
        self.assertFalse((self.ab / 'dorm3d/new').exists())

    def test_include_core_updates_mixed_batch_and_rollback(self):
        (self.ab / 'sharecfgdata').mkdir(parents=True, exist_ok=True)
        old_deps = b'old-deps'
        old_cfg = b'old-cfg'
        (self.ab / 'dependencies').write_bytes(old_deps)
        (self.ab / 'sharecfgdata/ship_skin_template').write_bytes(old_cfg)
        for shard in live.delta.SHARDS | {'hashes-cipher.csv'}:
            p = self.ab.parent / shard
            extra = (f'dependencies,{len(old_deps)},{evidence(old_deps)[1]}\n'
                     f'sharecfgdata/ship_skin_template,{len(old_cfg)},{evidence(old_cfg)[1]}\n')
            p.write_text(p.read_text(encoding='utf-8') + extra, encoding='utf-8')
        self.device.files['dependencies'] = b'new-deps-v2'
        self.device.files['sharecfgdata/ship_skin_template'] = b'new-cfg-v2'

        scan_off = self.post('check', serial='', prefix='', changed=False, include_core_updates=False)
        self.assertNotIn('dependencies', [r['path'] for r in scan_off['rows']])
        self.post('check', serial='', prefix='', changed=False, include_core_updates='yes', expected=400)

        scan_on = self.post('check', serial='', prefix='', changed=False, include_core_updates=True)
        by_path = {r['path']: r for r in scan_on['rows']}
        self.assertIn('props/new', by_path)
        self.assertIn('dependencies', by_path)
        self.assertIn('sharecfgdata/ship_skin_template', by_path)
        self.assertTrue(by_path['dependencies']['replace'])
        self.assertTrue(by_path['sharecfgdata/ship_skin_template']['replace'])
        self.assertNotIn('replace', by_path['props/new'])
        self.assertEqual(scan_on['counts'].get('core_updates'), 2)

        review = self.post('stage', scan_id=scan_on['scan_id'], selected=list(range(len(scan_on['rows']))))
        self.assertEqual(set(review['paths']), {
            'AssetBundles/dependencies',
            'AssetBundles/props/new',
            'AssetBundles/sharecfgdata/ship_skin_template',
        })
        self.assertEqual(review['outcomes'].get('dependencies'), 'raw-content-changed')
        self.install(review)
        self.assertEqual((self.ab / 'props/new').read_bytes(), b'new')
        self.assertEqual((self.ab / 'dependencies').read_bytes(), b'new-deps-v2')
        self.assertEqual((self.ab / 'sharecfgdata/ship_skin_template').read_bytes(), b'new-cfg-v2')
        pid = review['plan_id']
        self.post('rollback', plan_id=pid, confirm=pid[:8])
        self.assertFalse((self.ab / 'props/new').exists())
        self.assertEqual((self.ab / 'dependencies').read_bytes(), old_deps)
        self.assertEqual((self.ab / 'sharecfgdata/ship_skin_template').read_bytes(), old_cfg)


if __name__ == '__main__':
    unittest.main()
