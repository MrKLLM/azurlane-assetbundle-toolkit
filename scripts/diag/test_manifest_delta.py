"""离线三文件夹具：经面板真实路由验证分流和失败保护。"""
import hashlib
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

    def request(self, query='', header=True):
        h = object.__new__(panel.H)
        h.path = '/api/asset-preview' + query
        h.headers = {'X-Asset-Preview': '1'} if header else {}
        h._send = lambda code, body: (code, body)
        with patch.object(panel, 'ROOT', str(self.root)), patch.object(
                panel, 'refresh_states', side_effect=AssertionError('stage refresh')):
            return h.do_GET()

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
