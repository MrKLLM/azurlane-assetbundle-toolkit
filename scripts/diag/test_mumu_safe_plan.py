# -*- coding: utf-8 -*-
"""Synthetic, device-free and filesystem-write-free tests for mumu_safe_plan."""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_safe_plan as safe  # noqa: E402

A = 'a' * 64
B = 'b' * 64
EMPTY = json.dumps({'schema': 1, 'updated': '2026-12-11', 'pruned': {}})
SERIAL = '127.0.0.1:16384'
REMOTE = '/sdcard/Android/data/com.bilibili.azurlane/files'
LOCAL = r'D:\Azur Lane Assets\files'


def present(size, digest):
    return {'state': 'present', 'size': size, 'sha256': digest}


def absent():
    return {'state': 'absent'}


def unknown(reason='not checked'):
    return {'state': 'unknown', 'reason': reason}


def observation(path, device, local):
    return {'path': path, 'device': device, 'local': local}


def plan(rows, *, scope='sample', complete=False, ledger=EMPTY):
    return safe.build_plan(scope=scope, serial=SERIAL, remote_root=REMOTE,
                           local_root=LOCAL, pruned_json=ledger,
                           observations=rows, scan_complete=complete)


def verify(p, *, ledger=EMPTY, serial=SERIAL, remote=REMOTE, local=LOCAL,
           expected_digest=None, require_executable=False):
    # A self-digest checks only this fixture's content; it is not user approval.
    return safe.verify_plan(p, expected_plan_id=expected_digest or p['plan_id'],
                            serial=serial, remote_root=remote, local_root=local,
                            pruned_json=ledger, require_executable=require_executable)


class PlanTests(unittest.TestCase):
    def test_three_classifications_and_canonical_sort(self):
        rows = [observation('AssetBundles/painting/b', present(4, B), present(4, A)),
                observation('AssetBundles/painting/c', present(5, B), present(4, A)),
                observation('AssetBundles/painting/a', present(4, A), absent())]
        p = plan(rows)
        self.assertFalse(p['executable'])
        self.assertFalse(p['structurally_actionable'])
        self.assertEqual(p['eligible_action_count'], 3)
        self.assertEqual([i['classification'] for i in p['items']],
                         ['new', 'same_size_hash_changed', 'size_changed'])
        self.assertEqual(p['summary']['new'], 1)
        self.assertEqual(plan(list(reversed(rows)))['plan_id'], p['plan_id'])
        self.assertEqual(verify(p), p)

    def test_same_content_and_root_metadata(self):
        p = plan([observation('hashes.csv', present(4, A), present(4, A)),
                  observation('version.txt', present(1, B), absent())])
        self.assertEqual([i['classification'] for i in p['items']], ['same', 'new'])
        self.assertEqual(p['eligible_action_count'], 1)
        self.assertFalse(p['structurally_actionable'])
        self.assertFalse(p['executable'])

    def test_pruned_excluded_even_when_size_changed(self):
        ledger = json.dumps({'schema': 1, 'pruned': {
            'AssetBundles/painting/old': [4, 'previously pruned', '2026-01-01']}})
        p = plan([observation('AssetBundles/painting/old', present(9, B), absent())], ledger=ledger)
        self.assertEqual(p['items'][0]['classification'], 'excluded')
        self.assertEqual(p['items'][0]['exclusion_reasons'], ['pruned_path'])
        self.assertFalse(p['executable'])
        self.assertFalse(p['structurally_actionable'])
        self.assertEqual(p['eligible_action_count'], 0)
        self.assertEqual(verify(p, ledger=ledger), p)

    def test_category_policy_when_local_absent_or_present(self):
        # At most 3 simulated inputs per invocation.
        for category in ('dorm3d', 'island', 'char', 'ui'):
            with self.subTest(category=category):
                path = 'AssetBundles/' + category + '/x'
                missing = plan([observation(path, present(9, B), absent())])
                self.assertEqual(missing['items'][0]['classification'], 'excluded')
                root = plan([observation('AssetBundles/' + category, present(9, B), absent())])
                self.assertEqual(root['items'][0]['classification'], 'excluded')
                exists = plan([observation(path, present(9, B), present(4, A))])
                expected = 'excluded' if category == 'dorm3d' else 'size_changed'
                self.assertEqual(exists['items'][0]['classification'], expected)
                self.assertEqual(exists['policy'], {
                    'always_excluded_asset_categories': ['dorm3d'],
                    'excluded_when_local_absent_categories': ['char', 'island', 'ui'],
                    'exclude_pruned': True,
                })

    def test_existing_commonui_atlas_and_missing_ui(self):
        p = plan([observation('AssetBundles/ui/commonui_atlas', present(9, B), present(4, A)),
                  observation('AssetBundles/ui/new', present(9, B), absent())])
        self.assertEqual([x['classification'] for x in p['items']], ['size_changed', 'excluded'])
        self.assertEqual(p['items'][1]['exclusion_reasons'], ['excluded_when_local_absent'])
        self.assertEqual(verify(p), p)

    def test_pruned_path_excluded_even_when_local_present(self):
        path = 'AssetBundles/ui/commonui_atlas'
        ledger = json.dumps({'schema': 1, 'pruned': {path: [4, 'previously pruned', '2026-01-01']}})
        p = plan([observation(path, present(9, B), present(4, A))], ledger=ledger)
        self.assertEqual(p['items'][0]['classification'], 'excluded')
        self.assertEqual(p['items'][0]['exclusion_reasons'], ['pruned_path'])
        self.assertEqual(verify(p, ledger=ledger), p)

    def test_unknown_device_absence_and_incomplete_scan_block_execution(self):
        for device, local in [(unknown(), absent()), (absent(), present(4, A)),
                              (present(4, A), unknown())]:
            with self.subTest(device=device, local=local):
                p = plan([observation('AssetBundles/painting/x', device, local)])
                self.assertFalse(p['executable'])
                self.assertEqual(p['items'][0]['classification'], 'unknown')
                self.assertNotIn('delete', p['summary'])
                with self.assertRaises(safe.PlanError):
                    verify(p, require_executable=True)
                self.assertEqual(verify(p, require_executable=False), p)
        p = plan([observation('AssetBundles/painting/x', present(4, A), absent())], complete=False)
        self.assertFalse(p['executable'])
        with self.assertRaises(safe.PlanError):
            verify(p, require_executable=True)

    def test_unknown_even_under_exclusion_blocks_full(self):
        p = plan([observation('AssetBundles/ui/a', unknown(), absent())])
        self.assertEqual(p['items'][0]['classification'], 'unknown')
        self.assertEqual(p['items'][0]['exclusion_reasons'], ['excluded_when_local_absent'])
        self.assertFalse(p['executable'])
        self.assertFalse(p['structurally_actionable'])

    def test_full_scope_and_caller_asserted_scan_complete_are_rejected(self):
        row = observation('AssetBundles/painting/x', present(4, A), absent())
        with self.assertRaises(safe.PlanError):
            plan([row], scope='full', complete=True)
        with self.assertRaises(safe.PlanError):
            plan([row], scope='full', complete=False)
        sample_plan = plan([row], scope='sample', complete=False)
        forged = dict(sample_plan, scope='full', scan_complete=True)
        forged['plan_id'] = safe._digest({k:v for k,v in forged.items() if k!='plan_id'})
        with self.assertRaises(safe.PlanError):
            verify(forged, expected_digest=forged['plan_id'], require_executable=False)

    def test_sample_can_never_execute(self):
        p = plan([observation('AssetBundles/painting/x', present(4, A), absent())],
                 scope='sample', complete=False)
        self.assertFalse(p['executable'])
        self.assertEqual(p['eligible_action_count'], 1)
        self.assertFalse(p['structurally_actionable'])
        with self.assertRaises(safe.PlanError):
            verify(p, require_executable=True)
        self.assertEqual(verify(p, require_executable=False), p)
        with self.assertRaises(safe.PlanError):
            plan([observation('AssetBundles/painting/x', present(4, A), absent())],
                 scope='sample', complete=True)

    def test_empty_full_cannot_execute(self):
        p = plan([])
        self.assertEqual(p['eligible_action_count'], 0)
        self.assertFalse(p['structurally_actionable'])
        self.assertFalse(p['executable'])
        with self.assertRaises(safe.PlanError):
            verify(p, require_executable=True)

    def test_same_and_excluded_only_has_no_eligible_actions(self):
        rows = [observation('AssetBundles/painting/x', present(4, A), present(4, A)),
                observation('AssetBundles/ui/new', present(9, B), absent())]
        for inputs in ([rows[0]], [rows[1]], rows):
            with self.subTest(inputs=inputs):
                p = plan(inputs)
                self.assertEqual(p['eligible_action_count'], 0)
                self.assertFalse(p['structurally_actionable'])
                self.assertFalse(p['executable'])
                self.assertEqual(verify(p), p)
                with self.assertRaises(safe.PlanError):
                    verify(p, require_executable=True)

    def test_full_plan_requests_are_rejected(self):
        row = observation('AssetBundles/painting/x', present(4, A), absent())
        for complete in (True, False):
            with self.subTest(complete=complete), self.assertRaises(safe.PlanError):
                plan([row], scope='full', complete=complete)
        sample_report = plan([row])
        self.assertEqual(sample_report['scope'], 'sample')
        self.assertEqual(sample_report['eligible_action_count'], 1)
        self.assertFalse(sample_report['structurally_actionable'])
        self.assertFalse(sample_report['executable'])
        with self.assertRaises(safe.PlanError):
            verify(sample_report, require_executable=True)
        with self.assertRaises(safe.PlanError):
            safe.verify_plan(sample_report, expected_plan_id=sample_report['plan_id'], serial=SERIAL,
                             remote_root=REMOTE, local_root=LOCAL, pruned_json=EMPTY)
        self.assertEqual(verify(sample_report), sample_report)

    def test_invalid_and_inconsistent_evidence_rejected(self):
        bad = [
            {'state': 'present', 'size': 1, 'sha256': 'g' * 64},
            {'state': 'present', 'size': True, 'sha256': A},
            {'state': 'present', 'size': -1, 'sha256': A},
            {'state': 'present', 'size': 1},
            {'state': 'absent', 'size': 1},
            {'state': 'unknown'},
        ]
        for evidence in bad:
            with self.subTest(evidence=evidence), self.assertRaises(safe.PlanError):
                plan([observation('AssetBundles/painting/x', evidence, absent())])
        with self.assertRaises(safe.PlanError):
            plan([observation('AssetBundles/painting/x', present(5, A), present(4, A))])
        with self.assertRaises(safe.PlanError):
            plan([observation('AssetBundles/ui/x', {'state': 'present', 'size': 1}, absent())])

    def test_reject_unsafe_paths_and_windows_aliases(self):
        bad = ['/AssetBundles/a', 'C:/AssetBundles/a', 'AssetBundles/../a',
               'AssetBundles//a', 'AssetBundles\\a', 'AssetBundles/a:stream',
               'AssetBundles/a.', 'AssetBundles/a ', 'AssetBundles/a\n',
               'AssetBundles/CON.txt', 'AssetBundles/AUX', 'AssetBundles/COM¹.txt',
               'AssetBundles/foobar~1', 'AssetBundles/a?b', 'AssetBundles/a\u202eb',
               'hashes/a', 'other/file', 'AssetBundles', 'Hashes.csv']
        for path in bad:
            with self.subTest(path=path), self.assertRaises(safe.PlanError):
                plan([observation(path, present(4, A), absent())])

    def test_duplicate_and_case_collisions_rejected_in_paths_and_ledger(self):
        for paths in [('AssetBundles/a/x', 'AssetBundles/a/x'),
                      ('AssetBundles/a/x', 'AssetBundles/a/X'),
                      ('AssetBundles/A/x', 'AssetBundles/a/y')]:
            with self.subTest(paths=paths), self.assertRaises(safe.PlanError):
                plan([observation(x, present(4, A), absent()) for x in paths])
        with self.assertRaises(safe.PlanError):
            plan([observation('AssetBundles/a/x', present(4, A), absent()),
                  observation('AssetBundles/a/x/child', present(4, A), absent())])
        ledger = json.dumps({'schema': 1, 'pruned': {
            'AssetBundles/painting/X': [4, 'reason', 'date']}})
        with self.assertRaises(safe.PlanError):
            plan([observation('AssetBundles/painting/x', present(4, A), absent())], ledger=ledger)
        ledger = json.dumps({'schema': 1, 'pruned': {
            'AssetBundles/a/x': [4, 'reason', 'date'], 'AssetBundles/A/y': [4, 'reason', 'date']}})
        with self.assertRaises(safe.PlanError):
            plan([observation('hashes.csv', present(4, A), absent())], ledger=ledger)

    def test_invalid_pruned_never_silently_empty(self):
        bad = [None, {}, '', '{', '{"schema":1,"pruned":{},"pruned":{}}',
               '{"schema":true,"pruned":{}}', '{"schema":1}',
               '{"schema":1,"pruned":{"AssetBundles/a":[1]}}',
               '{"schema":1,"pruned":{"AssetBundles/a":[true,"why","when"]}}',
               '{"schema":1,"pruned":{"hashes.csv":[1,"why","when"]}}']
        for ledger in bad:
            with self.subTest(ledger=ledger), self.assertRaises(safe.PlanError):
                plan([observation('AssetBundles/painting/x', present(4, A), absent())], ledger=ledger)

    def test_tamper_hash_identity_and_ledger_fail_closed(self):
        p = plan([observation('AssetBundles/painting/x', present(4, A), absent())])
        approved = p['plan_id']
        changed = copy.deepcopy(p)
        changed['items'][0]['device']['size'] = 8
        with self.assertRaises(safe.PlanError):
            verify(changed, expected_digest=approved)
        changed['plan_id'] = safe._digest({k: v for k, v in changed.items() if k != 'plan_id'})
        with self.assertRaises(safe.PlanError):
            verify(changed, expected_digest=approved)
        with self.assertRaises(safe.PlanError):
            verify(p, serial='127.0.0.1:7555')
        with self.assertRaises(safe.PlanError):
            verify(p, remote='/different/files')
        with self.assertRaises(safe.PlanError):
            verify(p, local=r'D:\Other\files')
        other = json.dumps({'schema': 1, 'updated': 'changed', 'pruned': {}})
        with self.assertRaises(safe.PlanError):
            verify(p, ledger=other)

    def test_policy_and_action_count_cannot_be_forged_by_rehashing(self):
        p = plan([observation('AssetBundles/ui/new', present(4, A), absent())])
        for field in ('policy', 'eligible_action_count', 'structurally_actionable'):
            forged = copy.deepcopy(p)
            if field == 'policy':
                forged['policy']['excluded_when_local_absent_categories'] = []
            elif field == 'eligible_action_count':
                forged[field] = 1
            else:
                forged[field] = True
            forged['plan_id'] = safe._digest({k: v for k, v in forged.items() if k != 'plan_id'})
            with self.subTest(field=field), self.assertRaises(safe.PlanError):
                verify(forged, expected_digest=forged['plan_id'])

    def test_forged_sample_and_policy_rejected_even_if_rehashed(self):
        p = plan([observation('AssetBundles/ui/x', present(4, A), absent())], scope='sample', complete=False)
        forged = copy.deepcopy(p)
        forged['scope'] = 'full'
        forged['executable'] = True
        forged['items'][0]['classification'] = 'new'
        forged['items'][0]['exclusion_reasons'] = []
        forged['plan_id'] = safe._digest({k: v for k, v in forged.items() if k != 'plan_id'})
        with self.assertRaises(safe.PlanError):
            verify(forged, expected_digest=forged['plan_id'])


if __name__ == '__main__':
    unittest.main()
