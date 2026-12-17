# -*- coding: utf-8 -*-
"""纯 mock 的范围/安全判据回归测试；不连设备、不跑资产任务。

2026-12-17 用户要求拆除 `SAFE_UPDATE_SCOPE_READY` 临时总闸（早期按防御性设想加的）。
本文件随之从「闸是关的」改成守护**拆闸后仍然必须成立**的四条：
① 闸确实开着；② 范围缺失/过期绝不能被当成「全量」；③ 旧式 `sync --apply` 拉包路径已整体移除；
④ 实时更新换入后的范围清单必须两份一起写，且空批次不得冲掉已有清单。
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import update_pipeline as up


class GuardTests(unittest.TestCase):
    def call_main(self, args, **patches):
        with patch.object(sys, 'argv', ['update_pipeline.py', *args]), \
             contextlib.redirect_stdout(io.StringIO()), patch.multiple(up, **patches):
            return up.main()

    def test_interlock_is_open_by_user_decision(self):
        self.assertTrue(up.SAFE_UPDATE_SCOPE_READY)
        self.assertTrue(up.update_request_allowed({'paintings'}))
        self.assertTrue(up.update_request_allowed(set(), full=True))

    def test_missing_scope_is_never_full(self):
        with tempfile.TemporaryDirectory() as td, patch.object(up, 'WORK', td):
            mode, payload = up.scope_state(False, fp='bundles=1 deps=none')
            self.assertEqual(mode, 'missing')
            self.assertNotIn('全量', str(payload))

    def test_stale_scope_detected_by_bundle_half(self):
        with tempfile.TemporaryDirectory() as td, patch.object(up, 'WORK', td):
            Path(td, 'affected.txt').write_text('AssetBundles/painting/x\n', encoding='utf-8')
            Path(td, 'affected.meta').write_text(
                json.dumps({'fingerprint': 'bundles=1 deps=a', 'at': 'x'}), encoding='utf-8')
            with patch.object(up, 'fingerprint', return_value='bundles=2 deps=a'):
                self.assertEqual(up.scope_state(False)[0], 'stale')
            with patch.object(up, 'fingerprint', return_value='bundles=1 deps=CHANGED'):
                self.assertEqual(up.scope_state(False)[0], 'ok')

    def test_old_sync_pull_path_is_gone(self):
        """旧式 `sync --apply` 拉包已按用户要求整体移除（2026-12-17）。

        不是"仍被拒"，是**路径不存在** —— 留着拒绝分支等于在界面上摆一个
        签字后必然判红的死按钮（用户当天实测）。拉包只走「实时更新」。"""
        self.assertFalse(hasattr(up, 'st_pull'))
        self.assertNotIn('pull', [s.key for s in up.STAGES])
        self.assertNotIn('mumu_sync', Path(up.__file__).read_text(encoding='utf-8')
                         .split('def st_pull')[0].split('STAGES = [')[0])

    def test_scope_from_live_batch_writes_both_files(self):
        with tempfile.TemporaryDirectory() as td, patch.object(up, 'WORK', td), \
             patch.object(up, 'fingerprint', return_value='bundles=7 deps=none'):
            n = up.scope_from_live_batch(['AssetBundles/painting/a', 'AssetBundles/live2d/b'],
                                         new=2, changed=0)
            self.assertEqual(n, 2)
            self.assertEqual(Path(td, 'affected.txt').read_text(encoding='utf-8').split(),
                             ['AssetBundles/live2d/b', 'AssetBundles/painting/a'])  # write_scope 会排序去重
            meta = json.loads(Path(td, 'affected.meta').read_text(encoding='utf-8'))
            self.assertEqual(meta['fingerprint'], 'bundles=7 deps=none')
            self.assertEqual(meta['paths'], 2)
            self.assertEqual(meta['new'], 2)

    def test_empty_batch_never_wipes_previous_scope(self):
        with tempfile.TemporaryDirectory() as td, patch.object(up, 'WORK', td), \
             patch.object(up, 'fingerprint', return_value='bundles=7 deps=none'):
            up.scope_from_live_batch(['AssetBundles/painting/a'], new=1, changed=0)
            kept = up.scope_from_live_batch([], new=0, changed=0)
            self.assertEqual(kept, 1)
            self.assertIn('AssetBundles/painting/a',
                          Path(td, 'affected.txt').read_text(encoding='utf-8'))

    def test_preflight_does_not_mutate_results_or_save_state(self):
        previous = {'historical': {'ok': True, 'detail': 'keep'}}
        up.RESULTS.clear(); up.RESULTS.update(previous)
        def passing_check():
            up.verdict('preflight', True, 'mock pass')
        with patch.object(up, 'st_preflight', side_effect=passing_check), \
             patch.object(up, 'save_state', side_effect=AssertionError('must not write state')):
            self.assertEqual(up.st_preflight_readonly(), 0)
        self.assertEqual(up.RESULTS, previous)

    def test_preflight_failure_preserves_results_and_does_not_save(self):
        previous = {'historical': {'ok': True}}
        up.RESULTS.clear(); up.RESULTS.update(previous)
        def failing_check():
            up.verdict('preflight', False, 'mock fail')
        with patch.object(up, 'st_preflight', side_effect=failing_check), \
             patch.object(up, 'save_state', side_effect=AssertionError('must not write state')):
            self.assertEqual(up.st_preflight_readonly(), 1)
        self.assertEqual(up.RESULTS, previous)


if __name__ == '__main__':
    unittest.main()
