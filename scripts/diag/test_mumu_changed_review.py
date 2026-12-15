"""已有包复核：候选范围、语义判定、像素微差跳过与回滚（离线夹具）。"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_live as live
import mumu_compare
import mumu_publish


def evidence(b):
    return len(b), hashlib.md5(b).hexdigest()


class FakeDevice:
    serial = '127.0.0.1:16384'

    def __init__(self, files):
        self.files = dict(files)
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


CASES = {
    'props/big': (b'a' * 100, b'b' * 300),
    'props/small': (b'c' * 100, b'd' * 130),
    'props/huge': (b'e' * 100, b'f' * 2100),
    'props/samehash': (b'g' * 100, b'h' * 100),
    'props/identical': (b'i' * 100, b'i' * 100),
    'props/real': (b'UnityFS\0old-real', b'UnityFS\0new-real-data'),
    'props/drift': (b'UnityFS\0old-drift', b'UnityFS\0new-drift-data'),
    'props/same': (b'UnityFS\0old-same', b'UnityFS\0new-same-data'),
    'props/complex': (b'UnityFS\0old-complex', b'UnityFS\0new-complex-data'),
}


def fake_extract(data):
    if not data.startswith(b'UnityFS\0'):
        return [], ['non-UnityFS']
    if b'new-real-data' in data:
        return [(('Texture2D', 'real', 'h'), 'png', b'png')], []
    if b'new-drift-data' in data:
        return [(('Texture2D', 'drift', 'h'), 'png', b'png')], []
    if b'old-real' in data or b'old-drift' in data:
        return [], ['Sprite']
    if b'new-complex-data' in data or b'old-complex' in data:
        raise ValueError('unsupported complex')
    raise AssertionError(data)


def fake_compare(old, new, name):
    if name == 'props/real':
        return dict(outcome='structure-changed', verdict='different-structure', diffs=['types'], detail={}, comparable=True, error=None)
    if name == 'props/drift':
        return dict(outcome='texture-pixels-only', verdict='different', diffs=['content:Texture2D'], detail={'texture_diff': [{'diff_pixel_fraction': 0.02, 'max_channel_diff': 3}]}, comparable=True, error=None)
    if name == 'props/same':
        return dict(outcome='content-identical', verdict='content-identical', diffs=[], detail={}, comparable=True, error=None)
    if name == 'props/complex':
        return dict(outcome='other-content-changed', verdict='different', diffs=['content:MonoBehaviour'], detail={}, comparable=True, error=None)
    raise AssertionError(name)


class ChangedReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ab = self.root / 'files/AssetBundles'
        (self.ab / 'props').mkdir(parents=True)
        device = {}
        history = []
        for name, (old, new) in CASES.items():
            (self.ab / name).write_bytes(old)
            device[name] = new
            history.append((name, len(old), evidence(old)[1]))
        device['props/newonly'] = b'new'
        for shard in live.delta.SHARDS | {'hashes-cipher.csv'}:
            rows = history if shard == 'hashes.csv' else [('__pad__/' + shard, 0, '0' * 32)]
            (self.ab.parent / shard).write_text(''.join(f'{n},{s},{m}\n' for n, s, m in rows), encoding='utf-8')
        self.book = self.root / 'ledger/pruned.json'
        self.book.parent.mkdir()
        self.book.write_text('{"schema":1,"pruned":{}}', encoding='utf-8')
        self.device = FakeDevice(device)
        self.manager = live.LiveUpdate(self.root, lambda _: self.device)
        self.addCleanup(self.manager.clear)

    def scan(self, scope):
        return self.manager.check(prefix='props/', changed=True, scope=scope)

    def test_scope_and_metadata(self):
        diff = self.scan('different')
        got = {r['path'] for r in diff['rows']}
        self.assertEqual(got, {'props/big', 'props/small', 'props/huge', 'props/samehash',
                               'props/real', 'props/drift', 'props/same', 'props/complex'})
        self.assertNotIn('props/identical', got)  # 与设备同哈希的历史基线由既有保护挡下
        by = {r['path']: r for r in diff['rows']}
        self.assertEqual((by['props/big']['local_size'], by['props/big']['delta']), (100, 200))
        self.assertEqual(by['props/samehash']['delta'], 0)
        self.assertEqual(diff['scope'], 'different')
        d64 = {r['path'] for r in self.scan('delta64')['rows']}
        self.assertEqual(d64, {'props/big', 'props/huge'})
        d1k = {r['path'] for r in self.scan('delta1k')['rows']}
        self.assertEqual(d1k, {'props/huge'})
        self.assertEqual({r['path'] for r in self.scan('all')['rows']}, got)
        with self.assertRaises(ValueError):
            self.manager.check(prefix='props/', changed=True, scope='bogus')
        with self.assertRaises(ValueError):
            self.manager.check(prefix='', changed=True)

    def test_rich_outcomes_skip_pixels_and_rollback(self):
        scan = self.scan('different')
        rows = scan['rows']
        selected = list(range(len(rows)))
        with patch.object(live.mumu_compare, 'compare_bytes', side_effect=fake_compare), \
             patch.object(live.isolated, '_extract', side_effect=fake_extract):
            # 勾选跳过像素微差：只安装明确结构/内容变化，并支持复杂包源包替换。
            first = self.manager.stage(scan['scan_id'], selected, skip_pixels=True)
            self.assertEqual({p.removeprefix('AssetBundles/') for p in first['paths']},
                             {'props/real', 'props/complex'})
            self.assertEqual(first['outcomes']['props/real'], 'structure-changed')
            self.assertEqual(first['outcomes']['props/complex'], 'other-content-changed')
            self.assertEqual(first['outcomes']['props/drift'], 'texture-pixels-only')
            self.assertEqual(first['outcomes']['props/same'], 'content-identical')
            skip = dict(first['skipped'])
            self.assertIn('像素微差', skip['props/drift'])
            self.assertIn('内容一致', skip['props/same'])
            self.assertEqual(first['gallery_count'], 1)  # 仅 real 的 png；complex 为源包替换
            self.assertEqual([d['path'] for d in first['details']], ['props/complex', 'props/real'])
            self.assertEqual(first['details'][0]['textures'], 0)
            self.assertEqual(first['details'][0]['other'], ['解包失败：ValueError'])
            self.assertEqual(first['details'][1]['textures'], 1)
            # 不跳过像素微差时，漂移包也进入计划；相同内容仍被跳过。
            scan2 = self.scan('different')
            second = self.manager.stage(scan2['scan_id'], list(range(len(scan2['rows']))), skip_pixels=False)
            self.assertEqual({p.removeprefix('AssetBundles/') for p in second['paths']},
                             {'props/real', 'props/complex', 'props/drift'})
            self.assertNotIn('props/drift', dict(second['skipped']))
            self.assertIn('props/same', dict(second['skipped']))
            self.assertEqual(second['outcomes']['props/drift'], 'texture-pixels-only')
            # 真实换入与回滚：复杂包按新字节写入，回滚恢复旧字节。
            pid, token = second['plan_id'], second['token']
            self.manager.apply(pid, token, pid[:8])
            bs = mumu_publish.batches(self.root)
            self.assertEqual([(b['id'], b['count'], b['new'], b['replaced'], b['gallery']) for b in bs],
                             [(pid, 3, 0, 3, 2)])
            self.assertEqual((self.ab / 'props/real').read_bytes(), b'UnityFS\0new-real-data')
            self.assertEqual((self.ab / 'props/complex').read_bytes(), b'UnityFS\0new-complex-data')
            self.assertEqual((self.ab / 'props/drift').read_bytes(), b'UnityFS\0new-drift-data')
            self.assertEqual((self.ab / 'props/same').read_bytes(), b'UnityFS\0old-same')
            self.manager.rollback(pid)
            self.assertEqual(mumu_publish.batches(self.root), [])
            for name, (old, _new) in CASES.items():
                self.assertEqual((self.ab / name).read_bytes(), old, name)

    def test_compare_wrapper_non_bundle(self):
        got = mumu_compare.compare_bytes(b'abc', b'def', 'x')
        self.assertEqual(got['outcome'], 'error')
        self.assertFalse(got['comparable'])
        self.assertEqual(mumu_compare.outcome_label('texture-pixels-only'), '仅纹理像素微差')
        self.assertIn('2.0%', mumu_compare.summary('texture-pixels-only', {'texture_diff': [{'diff_pixel_fraction': 0.02, 'max_channel_diff': 3}]}))


if __name__ == '__main__':
    unittest.main()