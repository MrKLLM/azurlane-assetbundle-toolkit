# -*- coding: utf-8 -*-
"""Pure mocked safety-gate regression tests; no device or asset jobs."""
import contextlib
import io
import sys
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

    def test_closed_interlock_only_allows_nonfull_preflight(self):
        self.assertFalse(up.SAFE_UPDATE_SCOPE_READY)
        self.assertTrue(up.update_request_allowed({'preflight'}))
        self.assertFalse(up.update_request_allowed({'preflight'}, full=True))
        for args in (['--full'], ['--only', 'preflight', '--full'],
                     ['--only', 'meta'], ['--only', 'paintings', '--force'],
                     ['--only', 'review'], []):
            with self.subTest(args=args):
                self.assertEqual(self.call_main(args,
                    fingerprint=AssertionError('must reject before fingerprint'),
                    cmd_plan=AssertionError('full must reject before plan')), 2)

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

    def test_old_ranges_are_never_current(self):
        with patch.object(up, 'fingerprint', side_effect=AssertionError('must not scan')):
            self.assertEqual(up.scope_state(False)[0], 'stale')
            self.assertEqual(up.scope_state(True)[0], 'stale')
            self.assertEqual(up.scope_stamp(), 'unverified-scope-blocked')


if __name__ == '__main__':
    unittest.main()
