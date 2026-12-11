# -*- coding: utf-8 -*-
"""只读样本探针的单元测试；设备与哈希结果均为模拟，不访问真实资源。"""
import contextlib
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mumu_hash_sample as probe


class SampleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        folder = self.root / 'AssetBundles' / 'paintingface'
        folder.mkdir(parents=True)
        self.file = folder / 'sample'
        self.file.write_bytes(b'aaaa')
        self.rel = 'AssetBundles/paintingface/sample'

    def tearDown(self):
        self.temp.cleanup()

    def compare(self):
        return probe.compare_one(self.rel, self.root, '/remote', 'adb', 'serial')

    def test_identical(self):
        digest = hashlib.sha256(b'aaaa').hexdigest()
        with patch.object(probe, 'remote_snapshot', return_value=(4, 10)), \
             patch.object(probe, 'remote_sha256', return_value=digest):
            self.assertEqual(self.compare()['classification'], 'same_bytes')

    def test_same_size_different_bytes(self):
        digest = hashlib.sha256(b'bbbb').hexdigest()
        with patch.object(probe, 'remote_snapshot', return_value=(4, 10)), \
             patch.object(probe, 'remote_sha256', return_value=digest):
            self.assertEqual(self.compare()['classification'], 'same_size_different_bytes')

    def test_different_size(self):
        digest = hashlib.sha256(b'bbbbb').hexdigest()
        with patch.object(probe, 'remote_snapshot', return_value=(5, 10)), \
             patch.object(probe, 'remote_sha256', return_value=digest):
            self.assertEqual(self.compare()['classification'], 'different_size')

    def test_device_disappeared_is_not_equal(self):
        with patch.object(probe, 'remote_snapshot', return_value=None):
            self.assertEqual(self.compare()['classification'], 'device_not_found_or_inaccessible')

    def test_remote_error_is_unknown_not_equal(self):
        with patch.object(probe, 'remote_snapshot', side_effect=probe.ProbeError('offline')):
            self.assertEqual(self.compare()['classification'], 'unknown')

    def test_remote_mutation_is_unknown(self):
        digest = hashlib.sha256(b'aaaa').hexdigest()
        with patch.object(probe, 'remote_snapshot', side_effect=[(4, 10), (4, 11)]), \
             patch.object(probe, 'remote_sha256', return_value=digest):
            self.assertEqual(self.compare()['classification'], 'unknown')

    def test_changed_hash_without_metadata_change_is_unknown(self):
        with patch.object(probe, 'remote_snapshot', return_value=(4, 10)), \
             patch.object(probe, 'remote_sha256', side_effect=['a' * 64, 'b' * 64]):
            self.assertEqual(self.compare()['classification'], 'unknown')

    def test_path_resolution_failure_is_unknown(self):
        with patch.object(probe.Path, 'resolve', side_effect=OSError('cannot resolve')):
            self.assertEqual(self.compare()['classification'], 'unknown')

    def test_remote_symlink_is_unknown(self):
        with patch.object(probe, 'adb_shell', return_value='__SYMLINK__'):
            with self.assertRaises(probe.ProbeError):
                probe.remote_snapshot('adb', 'serial', '/remote/sample')

    def test_uncertain_missing_exits_nonzero(self):
        result = {'path': self.rel, 'device': 'serial',
                  'classification': 'device_not_found_or_inaccessible'}
        with patch.object(probe, 'compare_one', return_value=result), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(probe.main(['--device', 'serial', '--adb', 'adb', self.rel]), 1)

    def test_reject_bad_paths(self):
        for path in ('../secret', '/AssetBundles/a', 'AssetBundles/../a',
                     'AssetBundles//a', 'AssetBundles/a\nnext', 'AssetBundles\\a'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                probe.relative_path(path)

    def test_reject_wrong_remote_hash_path(self):
        digest = 'a' * 64
        with patch.object(probe, 'adb_shell', return_value=digest + '  /wrong'):
            with self.assertRaises(probe.ProbeError):
                probe.remote_sha256('adb', 'serial', '/expected')

    def test_reject_more_than_three(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
            probe.main(['--device', 'x', '--adb', 'adb'] + [f'AssetBundles/x{i}' for i in range(4)])
        self.assertEqual(e.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
