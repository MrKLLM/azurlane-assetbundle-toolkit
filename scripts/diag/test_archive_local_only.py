# -*- coding: utf-8 -*-
"""archive_local_only 的临时目录夹具测试（不触真实项目）。"""
import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from diag import archive_local_only as A
from diag import manifest_delta as delta
from test_audit_local_only import add_manifest


class ArchiveLocalOnlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        ab = self.root / 'files' / 'AssetBundles'
        for rel in ('shared/keep', 'old/a', 'old/b', 'old/ledger', 'old/mismatch', 'old/unknown'):
            p = ab / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes((rel + '!').encode())
        md5 = lambda b: hashlib.md5(b).hexdigest()
        rows = [(n, (ab / n).stat().st_size, md5((ab / n).read_bytes())) for n in ('shared/keep', 'old/a', 'old/b', 'old/ledger')]
        rows.append(('old/mismatch', (ab / 'old/mismatch').stat().st_size, md5(b'different')))
        add_manifest(self.root / '.diag' / 'manifest-device', {
            'hashes.csv': [('shared/keep', (ab / 'shared/keep').stat().st_size, md5(b'shared/keep!'))],
        })
        add_manifest(self.root / 'files', {'hashes.csv': rows})
        (self.root / 'files' / 'hashes-cipher.csv').write_text('__pad__/hashes-cipher.csv,0,' + '0' * 32 + '\n', encoding='utf-8')
        (self.root / 'ledger').mkdir()
        ledger = {'schema': 1, 'updated': '2026-12-14', 'pruned': {
            'AssetBundles/old/ledger': [1, '用户裁定不留', '2026-10-06 11:00:00']}}
        (self.root / 'ledger' / 'pruned.json').write_text(json.dumps(ledger), encoding='utf-8')

    def test_collect_excludes_ledger_mismatch_unknown(self):
        candidates, excluded = A.collect(self.root)
        self.assertEqual([x['path'] for x in candidates], ['old/a', 'old/b'])
        self.assertEqual(excluded, {'ledger_conflict': 1, 'unknown': 1, 'old_mismatch': 1})

    def test_build_verify_remove_and_restore(self):
        candidates, excluded = A.collect(self.root)
        plan = A.write_plan(self.root, candidates, excluded)
        self.assertTrue(plan.is_file())
        result = A.build(self.root, candidates, excluded, stamp='20261215')
        arc = Path(result['archive'])
        self.assertTrue(arc.is_file())
        self.assertTrue(Path(result['manifest']).is_file())
        with zipfile.ZipFile(arc) as z:
            self.assertIn('_ARCHIVE_MANIFEST.json', z.namelist())
            self.assertEqual(z.read('files/AssetBundles/old/a'), b'old/a!')
        # 归档包含 ledger 矛盾/异内容/未知项之外的文件，不能误删它们。
        self.assertEqual(A.remove(self.root, candidates, arc), 2)
        self.assertFalse((self.root / 'files/AssetBundles/old/a').exists())
        self.assertTrue((self.root / 'files/AssetBundles/old/ledger').is_file())
        self.assertTrue((self.root / 'files/AssetBundles/old/mismatch').is_file())
        self.assertTrue((self.root / 'files/AssetBundles/old/unknown').is_file())
        # 按归档恢复原字节。
        with zipfile.ZipFile(arc) as z:
            for n in ('old/a', 'old/b'):
                target = self.root / 'files/AssetBundles' / n
                target.write_bytes(z.read('files/AssetBundles/' + n))
        self.assertEqual((self.root / 'files/AssetBundles/old/a').read_bytes(), b'old/a!')

    def test_build_refuses_existing_archive(self):
        candidates, excluded = A.collect(self.root)
        A.build(self.root, candidates, excluded, stamp='20261215')
        with self.assertRaises(ValueError):
            A.build(self.root, candidates, excluded, stamp='20261215')


if __name__ == '__main__':
    unittest.main()