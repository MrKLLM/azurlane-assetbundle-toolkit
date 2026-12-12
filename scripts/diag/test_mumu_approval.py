# -*- coding: utf-8 -*-
"""Synthetic regression for the one-time approval credential; no device or assets."""
import json
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_approval as approval  # noqa: E402

SECRET = 'correct horse battery staple'
NOW = 1_800_000_000
SERIAL = '127.0.0.1:16384'
REMOTE = '/sdcard/Android/data/com.bilibili.azurlane/files'
LOCAL = 'D:\\Azur Lane Assets\\files'
INV = 'a' * 64
LEDGER = 'b' * 64
PATHS = ['AssetBundles/painting/x', 'AssetBundles/painting/y']


def build(**over):
    kwargs = dict(serial=SERIAL, remote_root=REMOTE, local_root=LOCAL, inventory_id=INV,
                  pruned_ledger_sha256=LEDGER, paths=PATHS,
                  operation='replace_local_from_device', secret=SECRET, now=NOW, ttl=3600)
    kwargs.update(over)
    return approval.build_credential(**kwargs)


def verify(credential, **over):
    kwargs = dict(secret=SECRET, serial=SERIAL, remote_root=REMOTE, local_root=LOCAL,
                  inventory_id=INV, pruned_ledger_sha256=LEDGER, paths=PATHS,
                  operation='replace_local_from_device', now=NOW, spent_nonces=())
    kwargs.update(over)
    return approval.verify_credential(credential, **kwargs)


class ApprovalCredentialTests(unittest.TestCase):
    def test_matching_secret_and_intent_verifies(self):
        credential = build()
        self.assertEqual(verify(credential), credential)

    def test_verified_credential_carries_no_execution_grant(self):
        verified = verify(build())
        self.assertNotIn('executable', verified)
        self.assertNotIn('authorized', json.dumps(verified))

    def test_secret_is_never_stored(self):
        credential = build()
        self.assertNotIn(SECRET, json.dumps(credential, ensure_ascii=False))
        self.assertNotIn('secret', credential)
        self.assertEqual(set(credential['intent']), {
            'serial', 'remote_root', 'local_root', 'inventory_id',
            'pruned_ledger_sha256', 'paths', 'operation'})

    def test_wrong_secret_is_rejected(self):
        with self.assertRaises(approval.ApprovalError):
            verify(build(), secret='wrong horse battery staple')

    def test_expired_credential_is_rejected(self):
        credential = build()
        with self.assertRaises(approval.ApprovalError):
            verify(credential, now=NOW + 3601)

    def test_last_valid_second_still_verifies(self):
        credential = build()
        self.assertEqual(verify(credential, now=NOW + 3600), credential)

    def test_ttl_above_maximum_is_rejected_at_build(self):
        with self.assertRaises(approval.ApprovalError):
            build(ttl=approval._MAX_TTL + 1)
        with self.assertRaises(approval.ApprovalError):
            build(ttl=0)

    def test_spent_nonce_is_rejected(self):
        credential = build()
        with self.assertRaises(approval.ApprovalError):
            verify(credential, spent_nonces={credential['nonce']})

    def test_path_subset_and_superset_are_rejected(self):
        credential = build()
        with self.assertRaises(approval.ApprovalError):
            verify(credential, paths=PATHS[:1])
        with self.assertRaises(approval.ApprovalError):
            verify(credential, paths=PATHS + ['AssetBundles/painting/z'])

    def test_path_order_does_not_matter(self):
        credential = build()
        self.assertEqual(verify(credential, paths=list(reversed(PATHS))), credential)

    def test_operation_mismatch_is_rejected(self):
        with self.assertRaises(approval.ApprovalError):
            verify(build(), operation='download_to_staging')

    def test_unknown_operation_is_rejected_at_build(self):
        with self.assertRaises(approval.ApprovalError):
            build(operation='delete_everything')

    def test_device_inventory_and_ledger_mismatch_are_rejected(self):
        credential = build()
        for over in ({'serial': 'emulator-5554'}, {'remote_root': '/sdcard/other'},
                     {'local_root': 'D:\\other\\files'}, {'inventory_id': 'c' * 64},
                     {'pruned_ledger_sha256': 'd' * 64}):
            with self.subTest(over=over), self.assertRaises(approval.ApprovalError):
                verify(credential, **over)

    def test_tampered_credential_is_rejected(self):
        credential = build()
        credential['intent']['paths'] = ['AssetBundles/painting/evil']
        with self.assertRaises(approval.ApprovalError):
            verify(credential)

    def test_credential_for_another_intent_cannot_be_reused(self):
        other = build(serial='emulator-5554')
        with self.assertRaises(approval.ApprovalError):
            verify(other)

    def test_short_or_padded_secret_is_rejected(self):
        for bad in ('short', ' ' + SECRET, SECRET + ' ', 'x' * 300):
            with self.subTest(secret=bad), self.assertRaises(approval.ApprovalError):
                build(secret=bad)

    def test_kdf_parameters_out_of_range_are_rejected(self):
        credential = build()
        for iterations in (1, approval._MIN_ITERATIONS - 1, approval._MAX_ITERATIONS + 1):
            tampered = json.loads(json.dumps(credential))
            tampered['kdf']['iterations'] = iterations
            with self.subTest(iterations=iterations), self.assertRaises(approval.ApprovalError):
                verify(tampered)

    def test_missing_or_extra_fields_are_rejected(self):
        credential = build()
        for mutate in (lambda c: c.pop('salt'), lambda c: c.update(extra=1),
                       lambda c: c.update(kind='something_else')):
            tampered = json.loads(json.dumps(credential))
            mutate(tampered)
            with self.assertRaises(approval.ApprovalError):
                verify(tampered)

    def test_spent_ledger_parsing_fails_closed(self):
        good = json.dumps({'nonce': 'e' * 64, 'spent_at': NOW}) + '\n'
        self.assertEqual(approval.spent_nonces_from_jsonl(good), {'e' * 64})
        for bad in ('not json\n', json.dumps({'nonce': 'zz'}) + '\n',
                    json.dumps({'nonce': 'e' * 64, 'spent_at': 'soon'}) + '\n',
                    json.dumps({'nonce': 'e' * 64}) + '\n'):
            with self.subTest(raw=bad), self.assertRaises(approval.ApprovalError):
                approval.spent_nonces_from_jsonl(bad)

    def test_unsafe_path_is_rejected_at_build(self):
        for bad in ('../escape', '/absolute', 'AssetBundles/painting/CON',
                    'outside/scope'):
            with self.subTest(path=bad), self.assertRaises(approval.ApprovalError):
                build(paths=[bad])


if __name__ == '__main__':
    unittest.main()
