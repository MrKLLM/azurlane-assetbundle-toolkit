# -*- coding: utf-8 -*-
"""Synthetic validation for strict inventory evidence; no device or asset writes."""
import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_strict_inventory as inv

P1 = 'AssetBundles/painting/a'
P2 = 'AssetBundles/ui/b'
A = hashlib.sha256(b'a').hexdigest()
B = hashlib.sha256(b'b').hexdigest()
LEDGER = json.dumps({'schema': 1, 'pruned': {}}, separators=(',', ':'))
META = {P1: {'size': 1, 'sha256': A}, P2: {'size': 1, 'sha256': B}}


def build(**kw):
    args = dict(serial='127.0.0.1:16384',
                remote_root='/sdcard/Android/data/pkg/files', local_root=r'D:\assets\files',
                remote_enum_a=[P1, P2], remote_enum_b=[P1, P2],
                local_enum_a=[P1, P2], local_enum_b=[P1, P2],
                remote_meta_a=copy.deepcopy(META), remote_meta_b=copy.deepcopy(META),
                local_meta_a=copy.deepcopy(META), local_meta_b=copy.deepcopy(META),
                pruned_json=LEDGER,
                remote_identity={'adb_serial': '127.0.0.1:16384', 'android_id_hash': 'a' * 64},
                independent_remote_sizes={P1:1,P2:1}, independent_local_sizes={P1:1,P2:1})
    args.update(kw)
    return inv.build_inventory(**args)


class InventoryTests(unittest.TestCase):
    def test_stable_inventory_is_read_only_non_executable(self):
        result = build()
        self.assertTrue(result['complete'])
        self.assertFalse(result['executable'])
        self.assertEqual([x['classification'] for x in result['items']], ['same', 'same'])

    def test_claimed_inventory_without_independent_size_maps_is_rejected(self):
        with self.assertRaises(inv.InventoryError):
            build(independent_remote_sizes=None, independent_local_sizes=None)

    def test_plan_digest_is_deterministic(self):
        self.assertEqual(build()['inventory_id'], build()['inventory_id'])

    def test_path_change_between_enumerations_rejected(self):
        with self.assertRaises(inv.InventoryError):
            build(remote_enum_b=[P1])

    def test_duplicates_rejected(self):
        with self.assertRaises(inv.InventoryError):
            build(local_enum_a=[P1, P1, P2])

    def test_path_aliases_and_parent_collision_rejected(self):
        for paths in ([P1, 'AssetBundles/PAINTING/a'],
                      ['AssetBundles/a', 'AssetBundles/a/child'],
                      ['AssetBundles/../x', P2],
                      ['AssetBundles/x\\y', P2]):
            with self.subTest(paths=paths), self.assertRaises(inv.InventoryError):
                build(remote_enum_a=paths, remote_enum_b=paths)

    def test_metadata_missing_extra_invalid_and_drift_rejected(self):
        for bad in ({P1: META[P1]}, {**META, 'AssetBundles/extra/x': META[P1]},
                    {P1: {'size': True, 'sha256': A}, P2: META[P2]},
                    {P1: META[P1], P2: {'size': 2, 'sha256': B}}):
            with self.subTest(bad=bad), self.assertRaises(inv.InventoryError):
                build(remote_meta_a=bad)

    def test_independent_size_maps_must_match_exact_file_sets_and_values(self):
        for mapping in ({P1: 1}, {P1: 1, P2: 9}, {P1: True, P2: 1}):
            with self.subTest(mapping=mapping), self.assertRaises(inv.InventoryError):
                build(independent_remote_sizes=mapping)
        self.assertFalse(build(independent_remote_sizes={P1: 1, P2: 1},
                               independent_local_sizes={P1: 1, P2: 1})['executable'])

    def test_missing_identity_or_invalid_ledger_rejected(self):
        with self.assertRaises(inv.InventoryError):
            build(remote_identity={})
        for bad in ('{}', '{"schema":1,"pruned":{},"pruned":{}}',
                    json.dumps({'schema': True, 'pruned': {}}),
                    json.dumps({'schema': 1, 'pruned': {'AssetBundles/a': [True, 'x', 'y']}})):
            with self.subTest(ledger=bad), self.assertRaises(inv.InventoryError):
                build(pruned_json=bad)

    def test_independent_byte_reader_can_disprove_metadata(self):
        def bad_reader(path):
            return {'size': 2, 'sha256': B}
        with self.assertRaises(inv.InventoryError):
            build(remote_reader=bad_reader)

    def test_remote_and_local_only_entries_are_explicit_not_deletions(self):
        result = build(remote_enum_a=[P1, P2], remote_enum_b=[P1, P2],
                       local_enum_a=[P1], local_enum_b=[P1],
                       local_meta_a={P1: META[P1]}, local_meta_b={P1: META[P1]},
                       independent_remote_sizes={P1:1,P2:1}, independent_local_sizes={P1:1})
        self.assertEqual(result['items'][1]['classification'], 'device_only')
        self.assertNotIn('delete', [row['classification'] for row in result['items']])
        self.assertFalse(result['executable'])

    def test_pruned_entries_are_never_actionable(self):
        ledger = json.dumps({'schema': 1, 'pruned': {P2: [1, 'removed', 'today']}})
        result = build(pruned_json=ledger)
        self.assertEqual(result['items'][1]['classification'], 'excluded_pruned')
        self.assertFalse(result['executable'])


if __name__ == '__main__':
    unittest.main()
