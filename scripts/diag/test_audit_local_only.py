# -*- coding: utf-8 -*-
"""audit_local_only 的离线夹具测试（仅临时目录，不读真实项目）。"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diag import audit_local_only as A
from diag import manifest_delta as delta

SHARDS = delta.SHARDS


def add_manifest(folder, rows_by_shard):
    folder.mkdir(parents=True, exist_ok=True)
    for shard in SHARDS:
        lines = rows_by_shard.get(shard, [])
        if not lines:
            lines = [[f'__pad__/{shard}', '0', '0' * 32]]
        (folder / shard).write_text('\n'.join(','.join(str(x) for x in row) for row in lines) + '\n',
                                    encoding='utf-8')


class LocalOnlyAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        ab = self.root / 'files' / 'AssetBundles'
        (ab / 'old').mkdir(parents=True)
        (ab / 'shared').mkdir(parents=True)
        (ab / 'shared' / 'keep').write_bytes(b'x')
        (ab / 'old' / 'match').write_bytes(b'abc')
        (ab / 'old' / 'mismatch').write_bytes(b'abc')
        (ab / 'old' / 'unknown').write_bytes(b'q')
        (ab / 'old' / 'pruned').write_bytes(b'zz')
        md5 = lambda b: hashlib.md5(b).hexdigest()
        add_manifest(self.root / '.diag' / 'manifest-device', {
            'hashes.csv': [('shared/keep', 1, md5(b'x'))],
        })
        add_manifest(self.root / 'files', {
            'hashes.csv': [
                ('shared/keep', 1, md5(b'x')),
                ('old/match', 3, md5(b'abc')),
                ('old/mismatch', 3, md5(b'zzz')),
                ('old/pruned', 2, md5(b'zz')),
            ],
        })
        (self.root / 'files' / 'hashes-cipher.csv').write_text('__pad__/hashes-cipher.csv,0,' + '0' * 32 + '\n', encoding='utf-8')
        ledger = {'schema': 1, 'updated': '2026-10-06', 'pruned': {
            'AssetBundles/old/pruned': [2, '用户裁定不留', '2026-10-06 11:00:00']}}
        (self.root / 'ledger').mkdir()
        (self.root / 'ledger' / 'pruned.json').write_text(json.dumps(ledger), encoding='utf-8')

    def test_classifies_local_only(self):
        result = A.audit(self.root)
        s = result['summary']
        self.assertEqual(s['local_actual_files'], 5)
        # 7 个空分片各 1 条填充 + hashes.csv 真正的 1 条 = 8；夹具只为满足分片集合非空约束
        self.assertEqual(s['device_manifest_files'], 8)
        self.assertEqual(s['local_only_files'], 4)
        self.assertEqual(s['in_old_manifest'], 3)
        self.assertEqual(s['exact_old_manifest_match'], 2)
        self.assertEqual(s['mismatch_same_size_or_other'], 1)
        self.assertEqual(s['unknown_not_in_old_manifest'], 1)
        self.assertEqual(s['in_pruned_ledger'], 1)
        self.assertEqual(result['mismatch'][0]['path'], 'old/mismatch')
        self.assertEqual([u['path'] for u in result['unknown']], ['old/unknown'])
        self.assertEqual(result['in_pruned_ledger'], ['old/pruned'])
        self.assertEqual(result['recommendation']['archive_and_remove_candidates'], 2)
        self.assertEqual(result['recommendation']['review_before_delete'], 2)

    def test_skip_md5_still_counts_mismatch(self):
        result = A.audit(self.root, skip_md5=True)
        # 跳 MD5 时同大小也会算 exact；夹具中 old/mismatch 同大小 -> 不再报 mismatch
        self.assertEqual(result['summary']['exact_old_manifest_match'], 3)
        self.assertEqual(result['summary']['mismatch_same_size_or_other'], 0)
        self.assertEqual(result['summary']['unknown_not_in_old_manifest'], 1)


if __name__ == '__main__':
    unittest.main()
