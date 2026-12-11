# -*- coding: utf-8 -*-
"""旧扫描和无备份覆盖安全闸的模拟回归；不连接设备或读取真实资产。"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_sync as sync
import update_pipeline as pipeline


class LegacySafetyGuardTests(unittest.TestCase):
    def test_old_scope_and_full_scope_are_stale_without_reading_files(self):
        self.assertFalse(pipeline.SAFE_UPDATE_SCOPE_READY)
        with patch.object(pipeline, 'fingerprint', side_effect=AssertionError('must not scan')):
            self.assertEqual(pipeline.scope_state(False)[0], 'stale')
            self.assertEqual(pipeline.scope_state(True)[0], 'stale')
            self.assertEqual(pipeline.scope_stamp(), 'unverified-scope-blocked')

    def test_main_cannot_bypass_via_only_force_or_full(self):
        for args in (['--only', 'meta', '--approve', 'meta'],
                     ['--only', 'paintings', '--force'], ['--only', 'cfg.publish'],
                     ['--only', 'review'], ['--full'], []):
            with self.subTest(args=args), \
                 patch.object(sys, 'argv', ['update_pipeline.py', *args]), \
                 patch.object(pipeline, 'fingerprint', side_effect=AssertionError('must not scan')), \
                 patch.object(pipeline.os, 'makedirs', side_effect=AssertionError('must not write')), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(pipeline.main(), 2)

    def test_plan_remains_read_only_available(self):
        with patch.object(sys, 'argv', ['update_pipeline.py', '--plan']), \
             patch.object(pipeline, 'cmd_plan', return_value=0) as fn:
            self.assertEqual(pipeline.main(), 0)
            fn.assert_called_once_with(False)

    def test_apply_stops_before_connect_and_before_writes(self):
        with patch.object(sync, 'connect', side_effect=AssertionError('must not connect')), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            result = sync.cmd_sync(SimpleNamespace(apply=True))
        self.assertEqual(result, 2)
        self.assertIn('E_UNSAFE_SYNC', out.getvalue())

    def test_scope_generation_stops_before_connect_and_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'affected.txt'
            target.write_text('original', encoding='utf-8')
            with patch.object(sync, 'connect', side_effect=AssertionError('must not connect')), \
                 contextlib.redirect_stdout(io.StringIO()) as out:
                result = sync.cmd_diff(SimpleNamespace(list_out=str(target)))
            self.assertEqual(result, 2)
            self.assertIn('E_UNSAFE_DETECT', out.getvalue())
            self.assertEqual(target.read_text(encoding='utf-8'), 'original')

    def test_legacy_diff_refuses_scope_output_even_after_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'scope.txt'
            target.write_text('keep me', encoding='utf-8')
            args = SimpleNamespace(list_out=str(target), only='', func=sync.cmd_diff)
            with patch.object(sync, 'connect', return_value=True), \
                 patch.object(sync, 'remote_files', return_value={'AssetBundles/a': 1}), \
                 patch.object(sync, 'local_files', return_value={}), \
                 contextlib.redirect_stdout(io.StringIO()) as out:
                result = sync.cmd_diff(args)
            self.assertEqual(result, 2)
            self.assertIn('E_UNSAFE_DETECT', out.getvalue())
            self.assertEqual(target.read_text(encoding='utf-8'), 'keep me')

    def test_pipeline_rejects_signed_pull_before_any_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(pipeline, 'WORK', tmp), \
                 patch.object(pipeline, 'run', side_effect=AssertionError('must not run')), \
                 patch.object(pipeline, 'scope_state', side_effect=AssertionError('must not use old scope')), \
                 contextlib.redirect_stdout(io.StringIO()):
                result = pipeline.st_pull({'pull'})
            self.assertFalse(result)
            self.assertFalse(pipeline.RESULTS['pull']['ok'])
            self.assertFalse((Path(tmp) / 'affected.txt').exists())

    def test_pipeline_does_not_treat_unsafe_detect_as_offline_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(pipeline, 'WORK', tmp), \
                 patch.object(pipeline, 'run', return_value=(2, 'E_UNSAFE_DETECT', '')) as run, \
                 patch.object(pipeline, 'scope_state', side_effect=AssertionError('must not use old scope')), \
                 contextlib.redirect_stdout(io.StringIO()):
                result = pipeline.st_pull(set())
            self.assertFalse(result)
            self.assertFalse(pipeline.RESULTS['pull']['ok'])
            self.assertEqual(run.call_count, 1)
            self.assertNotIn('--apply', run.call_args.args[0])
            self.assertFalse((Path(tmp) / 'affected.txt').exists())

    def test_any_detect_failure_is_not_offline_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(pipeline, 'WORK', tmp), \
                 patch.object(pipeline, 'run', return_value=(1, '', 'device offline')), \
                 patch.object(pipeline, 'scope_state', side_effect=AssertionError('must not use old scope')), \
                 contextlib.redirect_stdout(io.StringIO()):
                result = pipeline.st_pull(set())
            self.assertFalse(result)
            self.assertIn('设备未核实', pipeline.RESULTS['pull']['detail'])
            self.assertFalse((Path(tmp) / 'affected.txt').exists())


if __name__ == '__main__':
    unittest.main()
