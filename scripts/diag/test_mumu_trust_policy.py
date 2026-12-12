# -*- coding: utf-8 -*-
"""Synthetic regression for the trusted-manifest requirements; no device or assets."""
import json
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_strict_inventory as inventory_mod  # noqa: E402
import mumu_trust_policy as policy  # noqa: E402

SERIAL = '127.0.0.1:16384'
REMOTE = '/sdcard/Android/data/com.bilibili.azurlane/files'
LOCAL = 'D:\\Azur Lane Assets\\files'
LEDGER = json.dumps({'schema': 1, 'updated': '2026-10-06', 'pruned': {}})
REMOTE_PATHS = ['AssetBundles/painting/a', 'AssetBundles/painting/b']
LOCAL_PATHS = ['AssetBundles/painting/a', 'AssetBundles/painting/c']


def meta(paths, size, digest):
    return {path: {'size': size, 'sha256': digest} for path in paths}


def build_inventory():
    return inventory_mod.build_inventory(
        serial=SERIAL, remote_root=REMOTE, local_root=LOCAL,
        remote_enum_a=REMOTE_PATHS, remote_enum_b=list(REMOTE_PATHS),
        local_enum_a=LOCAL_PATHS, local_enum_b=list(LOCAL_PATHS),
        remote_meta_a=meta(REMOTE_PATHS, 10, 'a' * 64),
        remote_meta_b=meta(REMOTE_PATHS, 10, 'a' * 64),
        local_meta_a=meta(LOCAL_PATHS, 20, 'b' * 64),
        local_meta_b=meta(LOCAL_PATHS, 20, 'b' * 64),
        independent_remote_sizes={path: 10 for path in REMOTE_PATHS},
        independent_local_sizes={path: 20 for path in LOCAL_PATHS},
        pruned_json=LEDGER,
        remote_identity={'serial': SERIAL, 'identity_is_unique': False})


def evidence(**over):
    base = {'remote_channels': ['find_printf_nul', 'ls_stat_batch'],
            'local_channels': ['os_walk', 'glob_stat'],
            'channel_independence_reviewed': False,
            'remote_terminator': True, 'local_terminator': True,
            'unreadable_entries': [], 'atomic_snapshot': False,
            'provenance_recorded': True, 'full_content_hash_coverage': False}
    base.update(over)
    return base


class TrustPolicyTests(unittest.TestCase):
    def setUp(self):
        self.inventory = build_inventory()

    def assess(self, **over):
        return policy.assess_trust(inventory=self.inventory, evidence=evidence(**over),
                                   expected_inventory_id=self.inventory['inventory_id'])

    def test_current_evidence_is_not_trusted(self):
        verdict = self.assess()
        self.assertFalse(verdict['trusted'])
        unmet = {item['requirement'] for item in verdict['unmet']}
        self.assertEqual(unmet, {'enumeration_channel_independence', 'atomic_snapshot',
                                 'full_content_hash_coverage'})

    def test_non_unique_device_identity_does_not_block_trust(self):
        # The emulator exposes no bindable hardware identity and changes on reflash or a
        # new PC, so identity uniqueness must never be a requirement. The inventory used
        # here is built from identity evidence that says identity_is_unique is false.
        self.assertFalse(build_inventory()['device_identity_sha256'] == '')
        verdict = self.assess(channel_independence_reviewed=True, atomic_snapshot=True,
                              full_content_hash_coverage=True)
        self.assertTrue(verdict['trusted'])
        self.assertNotIn('device_identity_unique',
                         ' '.join(verdict['requirements_checked']))

    def test_complete_label_alone_never_grants_trust(self):
        self.assertTrue(self.inventory['complete'])
        self.assertFalse(self.assess()['trusted'])

    def test_every_requirement_met_reports_trusted(self):
        verdict = self.assess(channel_independence_reviewed=True, atomic_snapshot=True,
                              full_content_hash_coverage=True)
        self.assertTrue(verdict['trusted'])
        self.assertEqual(verdict['unmet'], [])

    def test_each_requirement_can_fail_on_its_own(self):
        full = {'channel_independence_reviewed': True, 'atomic_snapshot': True,
                'full_content_hash_coverage': True}
        for name, over in (('enumeration_channel_independence',
                            {'channel_independence_reviewed': False}),
                           ('terminator_observed', {'remote_terminator': False}),
                           ('terminator_observed', {'local_terminator': False}),
                           ('unreadable_entries_empty',
                            {'unreadable_entries': ['AssetBundles/painting/secret']}),
                           ('atomic_snapshot', {'atomic_snapshot': False}),
                           ('provenance_recorded', {'provenance_recorded': False}),
                           ('full_content_hash_coverage', {'full_content_hash_coverage': False})):
            with self.subTest(requirement=name):
                verdict = self.assess(**{**full, **over})
                self.assertFalse(verdict['trusted'])
                self.assertIn(name, {item['requirement'] for item in verdict['unmet']})

    def test_unmet_entries_explain_how_to_satisfy(self):
        for item in self.assess()['unmet']:
            self.assertTrue(item['reason'])
            self.assertTrue(item['how_to_satisfy'])

    def test_trusted_verdict_still_states_no_authority(self):
        verdict = self.assess(channel_independence_reviewed=True, atomic_snapshot=True,
                              full_content_hash_coverage=True)
        self.assertIn('not approval', ' '.join(verdict['notes']))
        self.assertIn('no approval', verdict['notice'])

    def test_provenance_is_judged_on_payload_not_on_the_flag_alone(self):
        # A caller claiming provenance was recorded is not enough: the inventory must
        # actually carry the source labels and the identity evidence digest.
        stripped = json.loads(json.dumps(self.inventory))
        stripped['serial'] = ''
        body = {key: value for key, value in stripped.items() if key != 'inventory_id'}
        stripped['inventory_id'] = policy._digest(body)
        verdict = policy.assess_trust(inventory=stripped, evidence=evidence(),
                                      expected_inventory_id=stripped['inventory_id'])
        self.assertFalse(verdict['trusted'])
        self.assertIn('provenance_recorded',
                      {item['requirement'] for item in verdict['unmet']})

    def test_inventory_id_must_be_supplied_independently(self):
        with self.assertRaises(policy.TrustError):
            policy.assess_trust(inventory=self.inventory, evidence=evidence(),
                                expected_inventory_id='f' * 64)

    def test_tampered_inventory_is_rejected(self):
        tampered = json.loads(json.dumps(self.inventory))
        tampered['items'] = []
        with self.assertRaises(policy.TrustError):
            policy.assess_trust(inventory=tampered, evidence=evidence(),
                                expected_inventory_id=tampered['inventory_id'])

    def test_malformed_evidence_fails_closed(self):
        for bad in ({'remote_channels': ['only_one']},
                    {'remote_channels': ['same', 'same']},
                    {'remote_terminator': 'yes'},
                    {'unreadable_entries': 'none'},
                    {'extra': 1}):
            with self.subTest(bad=bad), self.assertRaises(policy.TrustError):
                self.assess(**bad)

    def test_wrong_inventory_shape_is_rejected(self):
        for bad in ({'scope': 'sample'}, {'scope': 'inventory', 'executable': True}):
            with self.subTest(bad=bad), self.assertRaises(policy.TrustError):
                policy.assess_trust(inventory=bad, evidence=evidence(),
                                    expected_inventory_id='a' * 64)


if __name__ == '__main__':
    unittest.main()
