# -*- coding: utf-8 -*-
"""Journal parser/state-machine negative tests; synthetic data only."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_safe_store as store


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / store._JOURNAL).touch()
        self.tx = '1' * 32
        self.old = 'a' * 64
        self.new = 'b' * 64

    def tearDown(self):
        self.temp.cleanup()

    def write_events(self, events):
        raw = b''.join(json.dumps(item, sort_keys=True, separators=(',', ':')).encode('ascii') + b'\n'
                       for item in events)
        (self.root / store._JOURNAL).write_bytes(raw)

    def prepared(self):
        return {'event': 'prepared', 'txid': self.tx,
                'relative_path': 'AssetBundles/a', 'target_path': r'D:\\target\\AssetBundles\\a',
                'backup_path': None, 'expected_old_sha256': self.old,
                'expected_new_sha256': self.new, 'backup_sha256': None, 'state': 'prepared'}

    def test_new_file_transaction_cannot_claim_backup(self):
        row = self.prepared()
        row['expected_old_sha256'] = None
        allocated = dict(row, event='progress', backup_path=f'backup-{self.tx}.bin', state='backup_allocated')
        self.write_events([row, allocated])
        with self.assertRaises(store.StoreError):
            store.pending_transactions(self.root)

    def test_unpaired_terminal_event_is_rejected(self):
        self.write_events([{'event': 'installed', 'txid': self.tx,
                            'installed_sha256': self.new}])
        with self.assertRaises(store.StoreError):
            store.pending_transactions(self.root)

    def test_progress_before_prepare_is_rejected(self):
        row = self.prepared()
        progress = dict(row, event='progress', backup_path='x', state='backup_allocated')
        self.write_events([progress])
        with self.assertRaises(store.StoreError):
            store.pending_transactions(self.root)

    def test_duplicate_prepare_is_rejected(self):
        row = self.prepared()
        self.write_events([row, row])
        with self.assertRaises(store.StoreError):
            store.pending_transactions(self.root)

    def test_out_of_order_progress_is_rejected(self):
        row = self.prepared()
        progress = dict(row, event='progress', backup_path=f'backup-{self.tx}.bin', state='backup_verified',
                        backup_sha256=self.old)
        self.write_events([row, progress])
        with self.assertRaises(store.StoreError):
            store.pending_transactions(self.root)

    def test_progress_cannot_change_target_or_digest(self):
        row = self.prepared()
        progress = dict(row, event='progress', backup_path=f'backup-{self.tx}.bin', state='backup_allocated',
                        target_path=r'D:\\other')
        self.write_events([row, progress])
        with self.assertRaises(store.StoreError):
            store.pending_transactions(self.root)

    def test_terminal_event_must_match_expected_new_digest(self):
        row = self.prepared()
        allocated = dict(row, event='progress', backup_path=f'backup-{self.tx}.bin', state='backup_allocated')
        verified = dict(allocated, event='progress', state='backup_verified', backup_sha256=self.old)
        installed = {'event': 'installed', 'txid': self.tx,
                     'installed_sha256': self.old, 'backup_sha256': self.old,
                     'expected_old_sha256': self.old, 'expected_new_sha256': self.new}
        self.write_events([row, allocated, verified, installed])
        with self.assertRaises(store.StoreError):
            store.pending_transactions(self.root)

    def test_terminal_event_cannot_be_replaced_by_recovery_for_forged_transaction(self):
        row = self.prepared()
        allocated = dict(row, event='progress', backup_path=f'backup-{self.tx}.bin', state='backup_allocated')
        verified = dict(allocated, event='progress', state='backup_verified', backup_sha256=self.old)
        installed = {'event': 'installed', 'txid': self.tx,
                     'installed_sha256': self.new, 'backup_sha256': self.old,
                     'expected_old_sha256': self.old, 'expected_new_sha256': self.new,
                     'state': 'complete'}
        recovered = {'event': 'recovered', 'txid': self.tx,
                     'restored_sha256': self.old, 'recovery_id': self.tx,
                     'expected_old_sha256': self.old, 'expected_new_sha256': self.new}
        self.write_events([row, allocated, verified, installed, recovered])
        with self.assertRaises(store.StoreError):
            store.pending_transactions(self.root)

    def test_terminal_event_cannot_change_expected_old_digest(self):
        row = self.prepared()
        allocated = dict(row, event='progress', backup_path=f'backup-{self.tx}.bin', state='backup_allocated')
        verified = dict(allocated, event='progress', state='backup_verified', backup_sha256=self.old)
        installed = {'event': 'installed', 'txid': self.tx,
                     'installed_sha256': self.new, 'backup_sha256': self.old,
                     'expected_old_sha256': 'c' * 64, 'expected_new_sha256': self.new}
        self.write_events([row, allocated, verified, installed])
        with self.assertRaises(store.StoreError):
            store.pending_transactions(self.root)

    def test_many_transactions_are_kept_separate(self):
        row1 = self.prepared()
        row2 = dict(row1, txid='2' * 32, relative_path='AssetBundles/b',
                    target_path=r'D:\\target\\AssetBundles\\b')
        self.write_events([row1, row2])
        pending = store.pending_transactions(self.root)
        self.assertEqual([x['txid'] for x in pending], ['1' * 32, '2' * 32])


if __name__ == '__main__':
    unittest.main()
