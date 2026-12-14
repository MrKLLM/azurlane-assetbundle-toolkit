"""离线三文件夹具：经面板真实路由验证分流和失败保护。"""
import base64
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline_panel as panel
from diag import manifest_delta as delta


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / '.diag/manifest-device'
        self.files = self.root / 'files'
        self.ab = self.files / 'AssetBundles'
        self.book = self.root / 'ledger/pruned.json'
        for p in (self.cache, self.ab, self.book.parent):
            p.mkdir(parents=True)
        self.book.write_text(json.dumps({'schema': 1, 'pruned': {
            'AssetBundles/a': [9000, '', ''], 'AssetBundles/b': [1, '', '']}}))
        self.digest = hashlib.md5(b'x').hexdigest()
        for folder, shards, names in ((self.cache, delta.SHARDS,
                                       'a b new dorm3d/new lost protect changed same'),
                                      (self.files, delta.SHARDS | {'hashes-cipher.csv'},
                                       'a b lost protect same')):
            for shard in shards:
                (folder / shard).write_text(''.join(f'{n},1,{self.digest}\n' for n in names.split()))
        for name, body in [('protect', b'y'), ('changed', b'xx'), ('same', b'x')]:
            (self.ab / name).write_bytes(body)

    def request(self, query='', header=True, post=None):
        h = object.__new__(panel.H)
        h.path = '/api/asset-preview' + query
        h.headers = {'X-Asset-Preview': '1'} if header else {}
        h._send = lambda code, body: (code, body)
        with patch.object(panel, 'ROOT', str(self.root)), patch.object(
                panel, 'refresh_states', side_effect=AssertionError('stage refresh')):
            if post is None:
                return h.do_GET()
            raw = post if isinstance(post, bytes) else json.dumps(post).encode()
            h.headers['Content-Length'] = str(len(raw))
            h.rfile = io.BytesIO(raw)
            return h.do_POST()

    def upload(self):
        return {p.name: base64.b64encode(p.read_bytes()).decode() for p in self.cache.iterdir()}

    def fingerprints(self):
        return ''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n'
                       for p in self.cache.iterdir()).encode()

    def test_selected_device_manifest_is_ephemeral(self):
        upload = self.upload()
        upload['hashes.csv'] = base64.b64encode(f'only-new,1,{self.digest}\n'.encode()).decode()
        with patch('mumu_strict_adb._adb', side_effect=AssertionError('offline')):
            code, data = self.request(post={'upload': upload})
            self.assertEqual(code, 200)
            self.assertEqual(data['source'], 'selected')
            self.assertIsNone(data['checked_serial'])
            self.assertEqual(data['groups']['new']['examples'], ['new', 'only-new'])
            self.assertEqual(self.request()[1]['groups']['new']['count'], 1)

    def test_no_fallback(self):
        with patch('mumu_strict_adb._adb', side_effect=AssertionError('invalid input')):
            for body in ({}, {'samples': ['x']}, {'serial': None}, b'{"serial":"","serial":""}'):
                self.assertEqual(self.request(post=body)[0], 400)
            for body in ({'upload': {}}, {'upload': dict.fromkeys(delta.SHARDS, '#')},
                         {'serial': 'remote:5555'}, {'serial': '127.0.0.1:65536'}):
                self.assertEqual(self.request(post=body)[0], 422)

    @patch('paths.MUMU_ADB', 'fake-adb')
    def test_only_fixed_hash_command_twice(self):
        serial = '127.0.0.1:16384'
        with patch('mumu_strict_adb._adb', return_value=self.fingerprints()) as adb:
            code, data = self.request(post={'serial': serial, 'upload': self.upload()})
            self.assertEqual(code, 200)
            self.assertEqual(data['checked_serial'], serial)
            self.assertIs(data['executable'], False)
            self.assertEqual(adb.call_count, 2)
            for call in adb.call_args_list:
                self.assertEqual(call.args, ('fake-adb', serial, ['shell',
                    'cd /sdcard/Android/data/com.bilibili.azurlane/files && sha256sum hashes*.csv']))

    @patch('paths.MUMU_ADB', 'fake-adb')
    def test_incomplete_or_changed_device(self):
        from mumu_strict_adb import AdbInventoryError
        raw = self.fingerprints()
        args = {'serial': '127.0.0.1:16384'}
        for bad in (raw + raw, raw[:-10], b'0' * 64 + raw[64:], AdbInventoryError('offline')):
            with patch('mumu_strict_adb._adb', side_effect=[bad]), patch.object(
                    delta, 'local_index', side_effect=AssertionError('should stop before scan')):
                self.assertEqual(self.request(post=args)[0], 422)
        with patch('mumu_strict_adb._adb', side_effect=[raw, b'0' * 64 + raw[64:]]):
            code, data = self.request(post=args)
            self.assertEqual(code, 422)
            self.assertNotIn('groups', data)

    def test_partition(self):
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        code, result = self.request()
        self.assertEqual(code, 200)
        self.assertIs(result['executable'], False)
        self.assertIs(result['sample'], False)
        self.assertEqual({k: v['examples'] for k, v in result['groups'].items()}, {
            'new': ['new'], 'dorm': ['dorm3d/new'], 'lost': ['lost'], 'arch_diff': ['a'],
            'arch_same': ['b'], 'protect': ['protect'], 'changed': ['changed'],
            'same': ['same'], 'local': []})
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_restored_archive_and_local_only(self):
        (self.ab / 'same').rename(self.ab / 'a')
        (self.ab / 'changed').rename(self.ab / 'extra')
        groups = self.request()[1]['groups']
        self.assertEqual(groups['same']['examples'], ['a'])
        self.assertEqual(groups['local']['examples'], ['extra'])
        self.assertEqual(groups['local']['bytes'], 2)

    def test_missing_or_conflicting_shard(self):
        p = self.cache / 'hashes.csv'
        p.write_text(f'a,2,{self.digest}\n')
        self.assertEqual(self.request()[0], 422)
        p.rename(self.cache / 'absent')
        self.assertEqual(self.request()[0], 422)

    def test_bad_ledger(self):
        for text in ('{}', '{"schema":1,"pruned":{},"pruned":{}}',
                     '{"schema":1,"pruned":{"AssetBundles/a":[true,"",""]}}'):
            self.book.write_text(text)
            self.assertEqual(self.request()[0], 422)

    def test_request_boundary(self):
        self.assertEqual(self.request('?root=other')[0], 400)
        self.assertEqual(self.request(header=False)[0], 400)
        with panel._preview_lock:
            self.assertEqual(self.request()[0], 409)
        with patch.object(delta, 'local_index', side_effect=PermissionError()):
            self.assertEqual(self.request()[0], 422)
        self.assertEqual(self.request()[0], 200)


if __name__ == '__main__':
    unittest.main()
