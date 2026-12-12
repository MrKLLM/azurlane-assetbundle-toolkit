# -*- coding: utf-8 -*-
"""Synthetic tests for a sample report; no device or filesystem assets."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_safe_plan_report as report


class ReportTests(unittest.TestCase):
    def plan(self):
        return {'version': 1, 'scope': 'sample', 'serial': 'serial',
                'remote_root': '/device/files', 'local_root': r'D:\assets',
                'pruned_sha256': 'a' * 64,
                'policy': {'always_excluded_asset_categories': ['dorm3d'],
                           'excluded_when_local_absent_categories': ['char','island','ui'],
                           'exclude_pruned': True},
                'scan_complete': False,
                'items': [{'path':'AssetBundles/painting/x',
                           'classification':'same_size_hash_changed','exclusion_reasons':[],
                           'local':{'state':'present','size':1,'sha256':'b'*64},
                           'device':{'state':'present','size':1,'sha256':'c'*64}}],
                'summary': {'new':0,'size_changed':0,'same_size_hash_changed':1,
                            'same':0,'excluded':0,'unknown':0},
                'eligible_action_count':1,'structurally_actionable':False,'executable':False,
                'plan_id':'d'*64}

    def test_report_disclaims_authority_and_writing(self):
        p = self.plan()
        with patch.object(report, '_sample_plan', return_value=p), \
             patch.object(report.safe, 'rebuild_and_compare', return_value=p) as rebuild:
            result = report.make_report(device='serial', paths=[p['items'][0]['path']], adb='adb',
                ledger_bytes=json.dumps({'schema':1,'pruned':{}}).encode(), local_root=p['local_root'], remote_root=p['remote_root'])
        self.assertFalse(result['executable'])
        self.assertEqual(result['user_approval_status'], 'not_authorized')
        self.assertEqual(result['report_type'], 'sample_only')
        self.assertEqual(result['summary']['same_size_hash_changed'],1)
        self.assertTrue(result['pruned_ledger_verified'])
        self.assertEqual(result['default_excluded_categories']['ui'], 'when local file is absent')
        rebuild.assert_called_once()
        self.assertFalse(result['approval_verified'])
        self.assertEqual(result['verification'], 'self_consistency_only')

    def test_report_source_never_passes_its_own_id_as_an_approved_id(self):
        source = Path(report.__file__).read_text(encoding='utf-8')
        self.assertNotIn('expected_plan_id', source)

    def test_pruned_ledger_summary_is_bound_and_never_actionable(self):
        pruned = {'AssetBundles/ui/old': [1, 'removed by user', '2026-10-06']}
        ledger = json.dumps({'schema':1, 'pruned':pruned}, separators=(',', ':')).encode()
        p = self.plan()
        p['pruned_sha256'] = 'e' * 64
        p['plan_id'] = 'f' * 64
        with patch.object(report, '_sample_plan', return_value=p) as build, \
             patch.object(report.safe, 'rebuild_and_compare', return_value=p), \
             contextlib.redirect_stdout(io.StringIO()):
            result = report.make_report(device='serial', paths=[p['items'][0]['path']], adb='adb',
                ledger_bytes=ledger, local_root=p['local_root'], remote_root=p['remote_root'])
        self.assertTrue(result['pruned_ledger_verified'])
        self.assertEqual(result['pruned_ledger_sha256'], p['pruned_sha256'])
        self.assertFalse(result['executable'])
        self.assertEqual(result['user_approval_status'], 'not_authorized')
        self.assertEqual(build.call_args.kwargs['pruned_json'], ledger)

    def test_local_root_is_explicitly_overridable_for_read_only_sample(self):
        with patch.object(report, '_sample_plan', return_value=self.plan()) as build, \
             patch.object(report.safe, 'rebuild_and_compare', return_value=self.plan()), \
             contextlib.redirect_stdout(io.StringIO()):
            result = report.make_report(device='serial', paths=['AssetBundles/painting/x'], adb='adb',
                ledger_bytes=json.dumps({'schema':1,'pruned':{}}).encode(),
                local_root=r'D:\Azur Lane Assets\files', remote_root='/device/files')
        self.assertFalse(result['executable'])
        self.assertEqual(build.call_args.kwargs['local_root'], r'D:\Azur Lane Assets\files')

    def test_cli_enforces_sample_cap_before_reading_ledger(self):
        for paths in ([], ['a','b','c','d']):
            with patch.object(sys, 'argv', ['report.py','--device','serial','--adb','adb',*paths]), \
                 patch.object(Path, 'read_bytes', side_effect=AssertionError('must not read')):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                    report.main()
            self.assertEqual(caught.exception.code, 2)

    def test_unknown_fails_report_exit(self):
        p = self.plan()
        p['summary']['unknown'] = 1
        p['items'][0]['classification'] = 'unknown'
        p['items'][0]['local'] = {'state':'unknown','reason':'local workspace unavailable'}
        with patch.object(report, '_sample_plan', return_value=p), \
             patch.object(report.safe, 'rebuild_and_compare', return_value=p), \
             patch.object(sys, 'argv', ['report.py','--device','serial','--adb','adb','AssetBundles/painting/x']), \
             patch.object(Path, 'read_bytes', return_value=json.dumps({'schema':1,'pruned':{}}).encode()), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(report.main(), 1)

    def test_incomplete_sample_fails_without_plan(self):
        with patch.object(report, '_sample_plan', side_effect=report.safe.PlanError('local_missing')), \
             patch.object(Path, 'read_bytes', return_value=json.dumps({'schema':1,'pruned':{}}).encode()), \
             patch.object(sys, 'argv', ['report.py','--device','serial','--adb','adb','AssetBundles/painting/x']), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(report.main(), 1)
        self.assertIn('sample_only', output.getvalue())
        self.assertNotIn('plan_id', output.getvalue())

    def test_cli_never_calls_sync_or_store(self):
        p = self.plan()
        with patch.object(report, '_sample_plan', return_value=p), \
             patch.object(report.safe, 'rebuild_and_compare', return_value=p), \
             patch.object(sys, 'argv', ['report.py','--device','serial','--adb','adb','AssetBundles/painting/x']), \
             patch.object(Path, 'read_bytes', return_value=json.dumps({'schema':1,'pruned':{}}).encode()), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(report.main(), 0)
        self.assertEqual(p['executable'], False)


if __name__ == '__main__':
    unittest.main()
