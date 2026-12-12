# -*- coding: utf-8 -*-
"""旧扫描和无备份覆盖的临时安全闸；不连接设备、不读取真实资产。"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import mock_open, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_sync as sync
import update_pipeline as pipeline
import pipeline_panel as panel


class LegacySafetyGuardTests(unittest.TestCase):
    def test_old_scope_and_full_scope_are_stale_without_reading_files(self):
        self.assertFalse(pipeline.SAFE_UPDATE_SCOPE_READY)
        with patch.object(pipeline, 'fingerprint', side_effect=AssertionError('must not scan')):
            self.assertEqual(pipeline.scope_state(False)[0], 'stale')
            self.assertEqual(pipeline.scope_state(True)[0], 'stale')
            self.assertEqual(pipeline.scope_stamp(), 'unverified-scope-blocked')

    def test_preflight_is_the_only_allowed_stage(self):
        self.assertTrue(pipeline.update_request_allowed({'preflight'}))
        self.assertFalse(pipeline.update_request_allowed({'preflight'}, full=True))
        self.assertFalse(pipeline.update_request_allowed(set()))
        self.assertFalse(pipeline.update_request_allowed({'preflight', 'meta'}))

    def test_readonly_preflight_preserves_legacy_results(self):
        sentinel = {'old': {'ok': True, 'detail': 'keep'}}
        pipeline.RESULTS.clear(); pipeline.RESULTS.update(sentinel)
        with patch.object(pipeline, 'st_preflight') as check, \
             patch.object(pipeline, 'save_state', side_effect=AssertionError('must not write')):
            self.assertEqual(pipeline.st_preflight_readonly(), 1)
        check.assert_called_once_with()
        self.assertEqual(pipeline.RESULTS, sentinel)

    def test_readonly_preflight_reports_success_without_state_write(self):
        def pass_check():
            pipeline.verdict('preflight', True, 'all good')
        with patch.object(pipeline, 'st_preflight', side_effect=pass_check), \
             patch.object(pipeline, 'save_state', side_effect=AssertionError('must not write')):
            self.assertEqual(pipeline.st_preflight_readonly(), 0)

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

    def test_fresh_panel_filters_legacy_green_status(self):
        fp = 'bundles=1 deps=x cfg=y'
        old = {'fingerprint': fp, 'done': {'meta': {'ok': True, 'scope': '0123456789',
                                                     'fingerprint': fp}},
               'verdict': {'pull': {'ok': True, 'scope': '0123456789', 'fingerprint': fp}}}
        stages = [{'key': 'meta', 'step': 3, 'produces_cfg': False},
                  {'key': 'pull', 'step': 1, 'produces_cfg': False}]
        handler = object.__new__(panel.H)
        handler.path = '/api/state'
        handler._send = lambda code, body, *args: (code, body)
        cache = dict(panel._CACHE)
        cache['scope'] = [None, 0]
        cache['scopetag'] = [None, 0]
        replacements = {'refresh_states': lambda: None, 'stage_keys': lambda: (stages, {}),
                        'load_state_retry': lambda: old, 'fingerprint_safe': lambda: fp,
                        'fp_pair_safe': lambda: {'full': fp, 'nocfg': fp},
                        'glob_sheets': lambda: [], 'running_job': lambda: None,
                        'load_runs': lambda: [], 'skin_table_gap': lambda: None,
                        '_last_run': lambda: None, 'newsafe': lambda: None,
                        'pending_overrides': lambda: [], 'gauge_safe': lambda *args: None,
                        '_CACHE': cache}
        with patch.multiple(panel, **replacements):
            code, result = handler.do_GET()
        self.assertEqual(code, 200)
        self.assertEqual(result['state'], {})
        self.assertIsNone(result['scope'])

    def test_panel_blocks_independent_write_apis_and_helpers(self):
        self.assertFalse(panel._writes_allowed())
        for key in ('chrome_profiles', 'panel_paper', 'ui_shots', 'pipeline_logs', 'old_bak'):
            with self.subTest(target=key):
                self.assertEqual(panel.cleanup_run(key, 'DELETE')[1], panel._writes_blocked()['error'])
        self.assertEqual({x['key'] for x in panel._CLEAN_TARGETS},
                         {'chrome_profiles', 'panel_paper', 'ui_shots', 'pipeline_logs', 'old_bak'})
        self.assertTrue(panel._clean_paths('old_bak')[0].endswith('Output\\_OLD_bak'))
        self.assertEqual(panel.new_round(), panel._writes_blocked())
        self.assertEqual(panel.bg_chars_save({'labels': {}}), panel._writes_blocked())
        self.assertEqual(panel.bg_roots_save({'names': {'x': '名字'}}), panel._writes_blocked())
        self.assertEqual(panel.overrides_save({'items': []}), {'ok': False, **panel._writes_blocked()})
        self.assertEqual(panel.bg_review(fresh=True), {'error': '安全更新总闸期间不生成复核清单。'})
        self.assertEqual(panel._run_py(['scripts/build_bg_meta.py']), (2, panel._writes_blocked()['error']))
        with patch.object(panel, 'gallery_ok', return_value=False), \
             patch.object(panel, 'port_listening', return_value=False), \
             patch.object(panel.subprocess, 'Popen', side_effect=AssertionError('must not start gallery')):
            ok, message = panel.ensure_gallery()
        self.assertFalse(ok)
        self.assertIn('安全更新总闸', message)

    def test_panel_rejects_before_gallery_logs_or_process(self):
        for args in (['--only', 'cg', '--approve', 'cg'], ['--only=meta'], []):
            with self.subTest(args=args), \
                 patch.object(panel, 'ensure_gallery', side_effect=AssertionError('must not start gallery')), \
                 patch.object(panel, 'running_job', side_effect=AssertionError('must not inspect jobs')), \
                 patch.object(panel.os, 'makedirs', side_effect=AssertionError('must not write')), \
                 patch.object(panel.subprocess, 'Popen', side_effect=AssertionError('must not start process')):
                rid, error = panel.start_job('test', args)
            self.assertIsNone(rid)
            self.assertIn('安全更新范围', error)

    def test_cleanup_public_api_is_routed_and_doubly_gated(self):
        handler = object.__new__(panel.H)
        handler.path = '/api/cleanup/run'
        handler.headers = {'Content-Length': '32'}
        class Reader:
            def read(self, n):
                return b'{"target":"old_bak","confirm":"DELETE"}'
        handler.rfile = Reader()
        handler._send = lambda code, body, *args: (code, body)
        with patch.object(panel, 'cleanup_run', side_effect=AssertionError('must not reach deletion')):
            code, result = handler.do_POST()
        self.assertEqual(code, 409)
        self.assertIn('安全更新范围', result['error'])

    def test_panel_preflight_with_full_is_rejected_before_side_effects(self):
        with patch.object(pipeline, 'update_request_allowed', side_effect=lambda want, full=False: not full), \
             patch.object(panel, 'running_job', side_effect=AssertionError('must not inspect jobs')), \
             patch.object(panel.os, 'makedirs', side_effect=AssertionError('must not write')), \
             patch.object(panel.subprocess, 'Popen', side_effect=AssertionError('must not start process')):
            rid, error = panel.start_job('test', ['--only', 'preflight', '--full'])
        self.assertIsNone(rid)
        self.assertIn('安全更新范围', error)

    def test_panel_fails_closed_if_policy_unavailable(self):
        with patch.object(pipeline, 'update_request_allowed', side_effect=RuntimeError('unavailable')), \
             patch.object(panel.subprocess, 'Popen', side_effect=AssertionError('must not start process')):
            rid, error = panel.start_job('test', ['--only', 'preflight'])
        self.assertIsNone(rid)
        self.assertIn('安全更新范围', error)

    def test_panel_plan_does_not_start_gallery(self):
        with patch.object(panel, 'running_job', return_value=None), \
             patch.object(panel, 'ensure_gallery', side_effect=AssertionError('must not start gallery')), \
             patch.object(panel.os, 'makedirs'), \
             patch('builtins.open', mock_open()), \
             patch.object(panel.subprocess, 'Popen', return_value=SimpleNamespace(pid=123)), \
             patch.object(panel, 'load_runs', return_value=[]), \
             patch.object(panel, 'save_runs'):
            rid, error = panel.start_job('test', ['--plan', '--approve', 'cg'])
        self.assertIsNotNone(rid)
        self.assertIsNone(error)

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

    def test_legacy_zero_difference_never_claims_content_verified(self):
        files = {'AssetBundles/painting/x': 10}
        with patch.object(sync, 'connect', return_value=True), \
             patch.object(sync, 'remote_files', return_value=files), \
             patch.object(sync, 'local_files', return_value=files), \
             patch.object(sync, 'load_pruned', return_value={}), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(sync.cmd_diff(SimpleNamespace(list_out='')), 0)
        self.assertIn('不能证明设备与本地内容相同', out.getvalue())

    def test_legacy_sync_dry_run_never_claims_latest(self):
        files = {'AssetBundles/painting/x': 10}
        with patch.object(sync, 'connect', return_value=True), \
             patch.object(sync, 'remote_files', return_value=files), \
             patch.object(sync, 'local_files', return_value=files), \
             patch.object(sync, 'load_pruned', return_value={}), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(sync.cmd_sync(SimpleNamespace(apply=False, limit=0)), 0)
        self.assertIn('不代表本地已是最新', out.getvalue())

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
