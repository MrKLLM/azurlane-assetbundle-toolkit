# -*- coding: utf-8 -*-
"""面板/同步侧的安全判据回归；不连接设备、不读取真实资产。

2026-12-17 用户要求拆除 `SAFE_UPDATE_SCOPE_READY` 临时总闸，本文件随之从
「闸是关的」改为守护**拆闸后仍然必须成立**的边界：
① 闸确实开着、阶段可跑；② 范围缺失绝不被当成全量；
③ 旧式 `sync --apply` 拉包路径已从流水线整体移除（`mumu_sync` 自身保留）；④ 面板清理白名单与未知目标拒绝不变；
⑤ 策略不可用时仍然 fail closed。
"""
import contextlib
import hashlib
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import mock_open, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_publish
import mumu_sync as sync
import update_pipeline as pipeline
import pipeline_panel as panel


class LegacySafetyGuardTests(unittest.TestCase):
    def test_interlock_open_and_missing_scope_is_not_full(self):
        self.assertTrue(pipeline.SAFE_UPDATE_SCOPE_READY)
        with tempfile.TemporaryDirectory() as tmp, patch.object(pipeline, 'WORK', tmp):
            self.assertEqual(pipeline.scope_state(False, fp='bundles=1 deps=x')[0], 'missing')
            self.assertEqual(pipeline.scope_state(True, fp='bundles=1 deps=x')[0], 'full')

    def test_every_stage_allowed_after_gate_removal(self):
        for want in ({'preflight'}, {'paintings'}, {'preflight', 'meta'}, set()):
            with self.subTest(want=want):
                self.assertTrue(pipeline.update_request_allowed(want))
        self.assertTrue(pipeline.update_request_allowed({'paintings'}, full=True))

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

    def test_panel_write_apis_open_but_cleanup_whitelist_still_enforced(self):
        self.assertTrue(panel._writes_allowed())
        self.assertEqual({x['key'] for x in panel._CLEAN_TARGETS},
                         {'chrome_profiles', 'panel_paper', 'ui_shots', 'pipeline_logs',
                          'mumu_stage', 'live_updates_old', 'old_bak'})
        protected = {x['key'] for x in panel._CLEAN_PROTECTED}
        self.assertIn('live_updates', protected)
        self.assertIn('old_archive', protected)
        # 承重目录 .diag/live-updates 本身不可清；旧批次备份由专用安全目标按保留策略回收
        self.assertNotIn('live_updates', {x['key'] for x in panel._CLEAN_TARGETS})
        self.assertEqual(panel._clean_paths('live_updates'), None)
        self.assertEqual(panel._clean_paths('live_updates_old'), None)
        self.assertEqual(panel.cleanup_run('nope', 'DELETE')[1], '未知的清理目标（白名单拒绝）')
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / 'Output' / '_OLD_bak'
            base.mkdir(parents=True)
            (base / 'old_local_only_20261215.zip').write_bytes(b'zip')
            (base / 'old_local_only_20261215.manifest.json').write_text('{}', encoding='utf-8')
            (base / 'snapshot').mkdir()
            (base / 'snapshot' / 'a').write_bytes(b'a')
            with patch.object(panel, 'ROOT', tmp):
                paths = panel._clean_paths('old_bak')
                self.assertEqual([Path(p).name for p in paths], ['snapshot'])
                self.assertIsNone(panel._clean_paths('old_bak:old_local_only_20261215.zip'))
                self.assertIsNone(panel._clean_paths('old_bak:old_local_only_20261215.manifest.json'))
                self.assertIsNone(panel._clean_paths('old_bak:../escape'))
                self.assertIsNotNone(panel._clean_paths('old_bak:snapshot'))
                code, err = panel.cleanup_run('old_bak:old_local_only_20261215.zip', 'DELETE')
                self.assertIsNone(code)
                self.assertIn('白名单', err)
                n, b, items = panel._old_bak_report(tmp)
                self.assertEqual((n, b), (1, 1))
                self.assertTrue(any(it['protected'] and it['name'].endswith('.zip') for it in items))
                self.assertTrue(any(it['name'] == 'snapshot' and not it['protected'] for it in items))

    def test_old_bak_auto_prune_respects_protection_keep_and_days(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / 'Output' / '_OLD_bak'
            base.mkdir(parents=True)
            old_time = time.time() - 30 * 86400
            for name in ('old_local_only_20261215.zip', 'old_local_only_20261215.manifest.json'):
                p = base / name
                p.write_bytes(b'keep')
                os.utime(p, (old_time, old_time))
            stale = base / 'stale_snapshot'
            stale.mkdir()
            (stale / 'a').write_bytes(b'old')
            os.utime(stale / 'a', (old_time, old_time))
            os.utime(stale, (old_time, old_time))
            pinned = base / 'pinned_snapshot'
            pinned.mkdir()
            (pinned / '.keep').write_text('keep', encoding='utf-8')
            (pinned / 'a').write_bytes(b'pinned')
            os.utime(pinned, (old_time, old_time))
            fresh = base / 'fresh_snapshot'
            fresh.mkdir()
            (fresh / 'a').write_bytes(b'fresh')
            with patch.object(panel, 'ROOT', tmp):
                dry = panel._old_bak_auto_prune(days=14, dry_run=True)
                self.assertEqual([e['name'] for e in dry['entries']], ['stale_snapshot'])
                self.assertTrue(stale.exists())
                done = panel._old_bak_auto_prune(days=14, dry_run=False)
                self.assertEqual(done['files'], 1)
                self.assertFalse(stale.exists())
                self.assertTrue((base / 'old_local_only_20261215.zip').exists())
                self.assertTrue((base / 'old_local_only_20261215.manifest.json').exists())
                self.assertTrue(pinned.exists())
                self.assertTrue(fresh.exists())
                self.assertTrue((Path(tmp) / '.diag' / 'old-bak-pruned.json').exists())

    def test_cleanup_run_live_backups_keeps_latest_and_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ab = root / 'files' / 'AssetBundles'
            ab.mkdir(parents=True)
            (ab / 'old').write_bytes(b'old')
            hashes = lambda b: hashlib.sha256(b).hexdigest()
            pid1, pid2 = 'a' * 64, 'b' * 64
            s1 = root / 's1.bin'
            s1.write_bytes(b'new1')
            mumu_publish.publish(root, pid1, [dict(path='AssetBundles/old', stage=str(s1),
                                                   old=hashes(b'old'), new=hashes(b'new1'))])
            s2 = root / 's2.bin'
            s2.write_bytes(b'new2')
            mumu_publish.publish(root, pid2, [dict(path='AssetBundles/old', stage=str(s2),
                                                   old=hashes(b'new1'), new=hashes(b'new2'))])
            saved_clean = dict(panel._CLEAN)
            try:
                with patch.object(panel, 'ROOT', tmp):
                    started, err = panel.cleanup_run('live_updates_old', 'DELETE')
                    self.assertEqual(err, None)
                    self.assertEqual(started, {'started': 'live_updates_old'})
                    for _ in range(100):
                        if panel._CLEAN.get('running') is None:
                            break
                        time.sleep(0.05)
                    self.assertIsNone(panel._CLEAN.get('running'))
                    last = panel._CLEAN.get('last') or {}
                    self.assertEqual(last.get('key'), 'live_updates_old')
                    self.assertEqual(last.get('errors'), [])
                    self.assertGreater(last.get('bytes', 0), 0)
                base = root / '.diag/live-updates'
                self.assertFalse((base / pid1 / 'backups').exists())
                self.assertTrue((base / pid1 / 'plan.json').exists())
                self.assertTrue((base / pid1 / 'state.json').exists())
                self.assertTrue((base / pid2 / 'backups').exists())
                self.assertEqual(mumu_publish.committed(root), pid2)
            finally:
                panel._CLEAN.clear()
                panel._CLEAN.update(saved_clean)

    def test_panel_starts_job_when_policy_allows(self):
        with patch.object(panel, 'running_job', return_value=None), \
             patch.object(panel, 'ensure_gallery', side_effect=AssertionError('paintings 不需要画廊')), \
             patch.object(panel.os, 'makedirs'), \
             patch('builtins.open', mock_open()), \
             patch.object(panel.subprocess, 'Popen', return_value=SimpleNamespace(pid=123)), \
             patch.object(panel, 'load_runs', return_value=[]), \
             patch.object(panel, 'save_runs'):
            rid, error = panel.start_job('test', ['--only', 'paintings'])
        self.assertIsNotNone(rid)
        self.assertIsNone(error)

    def test_cleanup_public_api_routes_and_keeps_whitelist(self):
        handler = object.__new__(panel.H)
        handler.path = '/api/cleanup/run'
        handler.headers = {'Content-Length': '32'}
        class Reader:
            def read(self, n):
                return b'{"target":"nope","confirm":"DELETE"}'
        handler.rfile = Reader()
        handler._send = lambda code, body, *args: (code, body)
        code, result = handler.do_POST()
        self.assertEqual(code, 400)
        self.assertIn('白名单', result['error'])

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

    def test_legacy_pull_path_is_removed_from_pipeline(self):
        """旧式 `sync --apply` 拉包已按用户要求整体移除（2026-12-17）。

        留着"签字后判红"的拒绝分支，等于在界面上摆一个必然失败的死按钮
        （用户当天实测：主屏「拉进本地」点了只会拿到"暂不允许签字写入"）。
        现在是**路径不存在**：五步第 1 步只剩只读 preflight，拉包只走「实时更新」。
        `mumu_sync` 自身仍保留（其它诊断在用），只是流水线不再调它。"""
        self.assertFalse(hasattr(pipeline, 'st_pull'))
        self.assertNotIn('pull', [s.key for s in pipeline.STAGES])
        step1 = [s.key for s in pipeline.STAGES if s.step == 1]
        self.assertEqual(step1, ['preflight'])
        self.assertEqual(pipeline.STEPS[1][0], '确认输入在位')


if __name__ == '__main__':
    unittest.main()
