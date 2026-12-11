# -*- coding: utf-8 -*-
"""Synthetic sample-plan integration tests; no real device or user files."""
import json
import unittest
from unittest.mock import patch

import mumu_safe_plan_sample as integration


LEDGER = json.dumps({'schema': 1, 'pruned': {}})
P1 = 'AssetBundles/paintingface/aierwen_2'
P2 = 'AssetBundles/spinepainting/bote'
CTX = dict(device='serial', pruned_json=LEDGER, local_root=r'D:\assets\files',
           remote_root='/sdcard/example/files', adb='adb')


def present(path, kind):
    return {'path': path, 'classification': kind, 'local_bytes': 1,
            'local_sha256': 'a' * 64, 'device_bytes': 1 if kind != 'different_size' else 2,
            'device_sha256': 'b' * 64}


class SamplePlanTests(unittest.TestCase):
    def test_two_verified_samples_are_never_executable(self):
        with patch.object(integration.sample, 'compare_one', side_effect=[
            present(P1, 'same_size_different_bytes'), present(P2, 'different_size')]):
            p = integration.sample_plan(paths=[P1, P2], **CTX)
        self.assertFalse(p['executable'])
        self.assertEqual(p['summary']['same_size_hash_changed'], 1)
        self.assertEqual(p['summary']['size_changed'], 1)
        with self.assertRaises(integration.safe.PlanError):
            integration.safe.verify_plan(p, expected_plan_id=p['plan_id'], serial=CTX['device'],
                remote_root=CTX['remote_root'], local_root=CTX['local_root'], pruned_json=LEDGER)

    def test_inaccessible_does_not_become_new_or_deletion(self):
        with patch.object(integration.sample, 'compare_one', return_value={
            'classification': 'device_not_found_or_inaccessible'}):
            p = integration.sample_plan(paths=[P1], **CTX)
        self.assertEqual(p['summary']['unknown'], 1)
        self.assertFalse(p['executable'])

    def test_invalid_ledger_or_path_never_calls_device(self):
        with patch.object(integration.sample, 'compare_one', side_effect=AssertionError('device touched')):
            for kwargs in [dict(CTX, pruned_json='{}'), CTX]:
                with self.assertRaises((integration.safe.PlanError, ValueError)):
                    integration.sample_plan(paths=['AssetBundles/../bad'], **kwargs)

    def test_reject_more_than_three_and_duplicates(self):
        with patch.object(integration.sample, 'compare_one', side_effect=AssertionError('device touched')):
            for paths in ([P1, P1], [P1, P2, P1, P2]):
                with self.assertRaises(integration.safe.PlanError):
                    integration.sample_plan(paths=paths, **CTX)


if __name__ == '__main__':
    unittest.main()
