# -*- coding: utf-8 -*-
"""Unit tests for the read-only path/size cross-check report."""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_mumu_inventory_sizes as verify
import mumu_strict_adb as adapter


class VerifyInventoryTests(unittest.TestCase):
    def invoke(self):
        with patch.object(sys, 'argv', ['verify.py', '--device', 'serial', '--local-root', 'local']), \
             patch.object(verify.adapter, 'enumerate_remote', side_effect=[['AssetBundles/a/x'], ['AssetBundles/a/x'], ['AssetBundles/a/x']]), \
             patch.object(verify.adapter, 'remote_tree_summary', return_value={'file_count': 1, 'size_total': 3}), \
             patch.object(verify.adapter, 'enumerate_local', side_effect=[(['AssetBundles/a/x'], {}, {}), (['AssetBundles/a/x'], {}, {})]), \
             patch.object(verify.adapter, 'enumerate_local_sizes', side_effect=[{'AssetBundles/a/x': 3},{'AssetBundles/a/x': 3}]), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            rc=verify.main()
        return rc, out.getvalue()

    def test_consistent_summary_is_informational_only(self):
        rc, out=self.invoke()
        self.assertEqual(rc, 0)
        self.assertIn('"remote_entries": 1', out)
        self.assertIn('Read-only path/size consistency evidence only', out)
        self.assertIn('not a content hash inventory', out)

    def test_count_mismatch_fails_closed_without_report(self):
        with patch.object(sys, 'argv', ['verify.py', '--device', 'serial', '--local-root', 'local']), \
             patch.object(verify.adapter, 'enumerate_remote', side_effect=[['AssetBundles/a/x'], ['AssetBundles/a/x']]), \
             patch.object(verify.adapter, 'remote_tree_summary', return_value={'file_count': 0, 'size_total': 0}), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            rc=verify.main()
        self.assertEqual(rc, 1)
        self.assertIn('complete', out.getvalue())
        self.assertFalse(json_load(out.getvalue()).get('complete', True))

    def test_local_size_drift_fails_closed(self):
        with patch.object(sys, 'argv', ['verify.py', '--device', 'serial', '--local-root', 'local']), \
             patch.object(verify.adapter, 'enumerate_remote', return_value=['AssetBundles/a/x']), \
             patch.object(verify.adapter, 'remote_tree_summary', return_value={'file_count':1,'size_total':3}), \
             patch.object(verify.adapter, 'enumerate_local', return_value=(['AssetBundles/a/x'], {}, {})), \
             patch.object(verify.adapter, 'enumerate_local_sizes', side_effect=[{'AssetBundles/a/x':3},{'AssetBundles/a/x':4}]), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            rc=verify.main()
        self.assertEqual(rc,1)
        self.assertIn('local path/size inventory drifted',out.getvalue())

    def test_batch_parameter_is_fixed_supported_choice(self):
        with patch.object(sys, 'argv', ['verify.py', '--device', 'serial', '--batch-size', '32']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                verify.main()
        self.assertEqual(caught.exception.code, 2)


def json_load(text):
    import json
    return json.loads(text)


if __name__ == '__main__':
    unittest.main()
