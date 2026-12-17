# -*- coding: utf-8 -*-
"""Isolated synthetic tests: no device, actual bundles, or project data."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_safe_store as store


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


class SafeStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.target_root = root / 'target'
        self.backup_root = root / 'backup'
        self.stage_root = root / 'staging'
        self.journal_root = root / 'journal'
        for path in (self.target_root, self.backup_root, self.stage_root, self.journal_root):
            path.mkdir()
        (self.target_root / 'assets').mkdir()
        self.target = self.target_root / 'assets' / 'bundle'
        self.stage = self.stage_root / 'downloaded'
        self.stage.write_bytes(b'new content')
        self.new = sha(b'new content')
        self.old = sha(b'old content')

    def tearDown(self):
        self.tmp.cleanup()

    def install(self, old):
        return store.store_one(target_root=self.target_root, backup_dir=self.backup_root,
                               journal_dir=self.journal_root,
                               relative_path='assets/bundle', staging_file=self.stage,
                               expected_new_sha256=self.new, expected_old_sha256=old)

    def backups(self):
        return list(self.backup_root.iterdir())

    def test_update_saves_verified_backup(self):
        self.target.write_bytes(b'old content')
        result = self.install(self.old)
        self.assertTrue(result['ok'], result)
        self.assertTrue(result['installed'])
        self.assertTrue(result['backup_verified'])
        self.assertEqual(self.target.read_bytes(), b'new content')
        self.assertEqual(self.stage.read_bytes(), b'new content')
        self.assertEqual(Path(result['backup_path']).read_bytes(), b'old content')
        self.assertEqual(result['backup_sha256'], self.old)
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(store.pending_transactions(self.journal_root), [])

    def test_new_target_succeeds_without_backup(self):
        result = self.install(None)
        self.assertTrue(result['ok'], result)
        self.assertEqual(self.target.read_bytes(), b'new content')
        self.assertEqual(self.target.stat().st_nlink, 1)
        self.assertIsNone(result['backup_path'])
        self.assertFalse(self.backups())

    def test_wrong_expected_old_is_rejected_before_backup(self):
        self.target.write_bytes(b'other content')
        result = self.install(self.old)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'target_changed')
        self.assertEqual(self.target.read_bytes(), b'other content')
        self.assertFalse(self.backups())

    def test_wrong_staging_hash_rejected_before_backup(self):
        self.target.write_bytes(b'old content')
        self.stage.write_bytes(b'wrong content')
        result = self.install(self.old)
        self.assertEqual(result['code'], 'staging_hash_mismatch')
        self.assertEqual(self.target.read_bytes(), b'old content')
        self.assertFalse(self.backups())

    def test_old_file_changes_before_commit_backup_survives(self):
        self.target.write_bytes(b'old content')
        with mock.patch.object(store, '_before_commit', side_effect=lambda: self.target.write_bytes(b'intervening')):
            result = self.install(self.old)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'target_changed')
        self.assertEqual(self.target.read_bytes(), b'intervening')
        self.assertTrue(result['backup_verified'])
        self.assertEqual(Path(result['backup_path']).read_bytes(), b'old content')
        self.assertFalse(result['installed'])

    def test_target_replaced_with_same_bytes_before_commit_is_rejected(self):
        self.target.write_bytes(b'old content')
        def replace_same_bytes():
            other = self.target_root / 'replacement'
            other.write_bytes(b'old content')
            os.replace(other, self.target)
        with mock.patch.object(store, '_before_commit', side_effect=replace_same_bytes):
            result = self.install(self.old)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'target_changed')
        self.assertEqual(self.target.read_bytes(), b'old content')
        self.assertTrue(result['backup_verified'])
        self.assertEqual(Path(result['backup_path']).read_bytes(), b'old content')

    def _new_file_install_patch(self, side_effect):
        """Patch whichever atomic new-file install primitive this platform uses."""
        primitive = 'rename' if os.name == 'nt' else 'link'
        return mock.patch.object(store.os, primitive, side_effect=side_effect)

    def test_new_target_appears_at_atomic_install_not_overwritten(self):
        real = os.rename if os.name == 'nt' else os.link
        def raced(source, target, **kwargs):
            self.target.write_bytes(b'other writer')
            return real(source, target, **kwargs)
        with self._new_file_install_patch(raced):
            result = self.install(None)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'target_appeared')
        self.assertFalse(result['installed'])
        self.assertEqual(self.target.read_bytes(), b'other writer')
        self.assertFalse(self.backups())

    def test_staging_mutation_refuses_install(self):
        self.target.write_bytes(b'old content')
        with mock.patch.object(store, '_before_commit', side_effect=lambda: self.stage.write_bytes(b'changed')):
            result = self.install(self.old)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'staging_changed')
        self.assertEqual(self.target.read_bytes(), b'old content')
        self.assertTrue(result['backup_verified'])
        self.assertEqual(Path(result['backup_path']).read_bytes(), b'old content')

    def test_backup_mutation_refuses_install(self):
        self.target.write_bytes(b'old content')
        def mutate():
            self.backups()[0].write_bytes(b'corrupt')
        with mock.patch.object(store, '_before_commit', side_effect=mutate):
            result = self.install(self.old)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'backup_changed')
        self.assertFalse(result['backup_verified'])
        self.assertEqual(self.target.read_bytes(), b'old content')
        self.assertTrue(Path(result['backup_path']).exists())

    def test_replace_failure_preserves_old_and_verified_backup(self):
        self.target.write_bytes(b'old content')
        with mock.patch.object(store.os, 'replace', side_effect=PermissionError('simulated')):
            result = self.install(self.old)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'io_error')
        self.assertFalse(result['installed'])
        self.assertEqual(self.target.read_bytes(), b'old content')
        self.assertTrue(result['backup_verified'])
        self.assertEqual(Path(result['backup_path']).read_bytes(), b'old content')
        self.assertIsNone(result['temp_path'])

    def test_path_escape_and_windows_aliases_rejected(self):
        for rel in ('../outside', '/absolute', 'assets/../escape', 'C:/outside',
                    'assets\\bundle', 'assets/NUL', 'assets/name.', 'assets//bundle'):
            with self.subTest(rel=rel):
                result = store.store_one(target_root=self.target_root, backup_dir=self.backup_root,
                                         journal_dir=self.journal_root, relative_path=rel, staging_file=self.stage,
                                         expected_new_sha256=self.new, expected_old_sha256=None)
                self.assertFalse(result['ok'])
                self.assertEqual(result['code'], 'invalid_path')
        self.assertFalse(self.backups())

    def test_existing_target_hardlink_is_rejected(self):
        self.target.write_bytes(b'old content')
        alias = self.target_root / 'alias'
        os.link(self.target, alias)
        result = self.install(self.old)
        self.assertEqual(result['code'], 'unsafe_hardlink')
        self.assertEqual(alias.read_bytes(), b'old content')
        self.assertFalse(self.backups())

    def test_staging_hardlink_is_rejected(self):
        alias = self.stage_root / 'alias'
        os.link(self.stage, alias)
        result = self.install(None)
        self.assertEqual(result['code'], 'unsafe_hardlink')
        self.assertFalse(self.target.exists())
        self.assertEqual(alias.read_bytes(), b'new content')

    def test_symlink_target_is_rejected(self):
        outside = self.stage_root / 'outside'
        outside.write_bytes(b'old content')
        try:
            os.symlink(outside, self.target)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f'symlink creation unavailable: {exc}')
        result = self.install(self.old)
        self.assertIn(result['code'], ('unsafe_file', 'unsafe_hardlink'))
        self.assertEqual(outside.read_bytes(), b'old content')
        self.assertFalse(self.backups())

    def test_symlink_directory_escape_is_rejected(self):
        outside = self.stage_root / 'outside'
        outside.mkdir()
        link = self.target_root / 'escape'
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f'directory symlink creation unavailable: {exc}')
        result = store.store_one(target_root=self.target_root, backup_dir=self.backup_root,
                                 journal_dir=self.journal_root, relative_path='escape/file', staging_file=self.stage,
                                 expected_new_sha256=self.new, expected_old_sha256=None)
        self.assertEqual(result['code'], 'unsafe_directory')
        self.assertFalse((outside / 'file').exists())

    def test_symlink_staging_is_rejected(self):
        alias = self.stage_root / 'stage-link'
        try:
            os.symlink(self.stage, alias)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f'symlink creation unavailable: {exc}')
        result = store.store_one(target_root=self.target_root, backup_dir=self.backup_root,
                                 journal_dir=self.journal_root, relative_path='assets/bundle', staging_file=alias,
                                 expected_new_sha256=self.new, expected_old_sha256=None)
        self.assertEqual(result['code'], 'unsafe_file')
        self.assertFalse(self.target.exists())
        self.assertEqual(self.stage.read_bytes(), b'new content')

    def test_symlink_backup_directory_is_rejected(self):
        alias = self.stage_root / 'backup-link'
        try:
            os.symlink(self.backup_root, alias, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f'directory symlink creation unavailable: {exc}')
        result = store.store_one(target_root=self.target_root, backup_dir=alias,
                                 journal_dir=self.journal_root, relative_path='assets/bundle', staging_file=self.stage,
                                 expected_new_sha256=self.new, expected_old_sha256=None)
        self.assertEqual(result['code'], 'unsafe_directory')
        self.assertFalse(self.target.exists())
        self.assertFalse(self.backups())

    def test_existing_backup_collision_never_overwrites(self):
        self.target.write_bytes(b'old content')
        key = 'a' * 32
        existing = self.backup_root / ('backup-' + key + '.bin')
        existing.write_bytes(b'previous backup')
        fake = mock.Mock(hex=key)
        with mock.patch.object(store.uuid, 'uuid4', return_value=fake):
            result = self.install(self.old)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'io_error')
        self.assertEqual(existing.read_bytes(), b'previous backup')
        self.assertEqual(self.target.read_bytes(), b'old content')

    def test_new_file_install_primitive_unsupported_fails_closed(self):
        with self._new_file_install_patch(OSError('unsupported')):
            result = self.install(None)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], 'io_error')
        self.assertFalse(self.target.exists())
        self.assertFalse(self.backups())
        self.assertIsNone(result['temp_path'])

    def test_distinct_roots_sharing_only_common_parent_are_allowed(self):
        self.target.write_bytes(b'old content')
        result = store.store_one(target_root=self.target_root, backup_dir=self.backup_root,
                                 journal_dir=self.journal_root, relative_path='assets/bundle',
                                 staging_file=self.stage, expected_new_sha256=self.new,
                                 expected_old_sha256=self.old)
        self.assertTrue(result['ok'], result)
        self.assertEqual(self.target.read_bytes(), b'new content')

    def test_backup_and_journal_alias_rejected(self):
        result = store.store_one(target_root=self.target_root, backup_dir=self.backup_root,
                                 journal_dir=self.backup_root, relative_path='assets/bundle',
                                 staging_file=self.stage, expected_new_sha256=self.new,
                                 expected_old_sha256=None)
        self.assertEqual(result['code'], 'overlapping_roots')
        self.assertFalse(self.target.exists())
        self.assertFalse(self.backups())

    def test_backup_inside_target_root_rejected(self):
        result = store.store_one(target_root=self.target_root, backup_dir=self.target_root / 'assets',
                                 journal_dir=self.journal_root, relative_path='assets/bundle', staging_file=self.stage,
                                 expected_new_sha256=self.new, expected_old_sha256=None)
        self.assertEqual(result['code'], 'overlapping_roots')
        self.assertFalse(self.target.exists())
        self.assertFalse(store.pending_transactions(self.journal_root))

    def test_staging_cannot_be_target(self):
        self.target.write_bytes(b'old content')
        result = store.store_one(target_root=self.target_root, backup_dir=self.backup_root,
                                 journal_dir=self.journal_root, relative_path='assets/bundle', staging_file=self.target,
                                 expected_new_sha256=self.old, expected_old_sha256=self.old)
        self.assertEqual(result['code'], 'same_source_target')
        self.assertEqual(self.target.read_bytes(), b'old content')
        self.assertFalse(self.backups())
        self.assertEqual(store.pending_transactions(self.journal_root), [])

    def test_durable_journal_and_verified_recovery(self):
        self.target.write_bytes(b'old content')
        result = self.install(self.old)
        self.assertTrue(result['ok'], result)
        self.assertEqual(self.target.read_bytes(), b'new content')
        self.assertEqual(store.pending_transactions(self.journal_root), [])
        self.assertEqual(self.stage.read_bytes(), b'new content')
        self.assertEqual(self.backups()[0].read_bytes(), b'old content')

        events = store.read_journal(self.journal_root)
        self.assertGreaterEqual(len(events), 4)
        self.assertEqual(events[0]['state'], 'prepared')
        self.assertEqual(events[1]['state'], 'backup_allocated')
        self.assertEqual(events[2]['state'], 'backup_verified')
        self.assertEqual(events[-1]['event'], 'installed')
        self.assertEqual(events[-1]['expected_old_sha256'], self.old)
        prepared_tx = events[0]['txid']
        self.assertTrue(all(e['txid'] == prepared_tx for e in events))

        # Model a crash after atomic replacement but before the terminal journal event.
        journal = self.journal_root / store._JOURNAL
        journal.write_bytes(b''.join((json.dumps(e, sort_keys=True, separators=(',', ':')).encode('ascii') + b'\n')
                                     for e in events[:-1]))
        pending = store.pending_transactions(self.journal_root)
        self.assertEqual(len(pending), 1)
        recovered = store.recover_one(target_root=self.target_root, backup_dir=self.backup_root,
                                      journal_dir=self.journal_root, txid=result['txid'])
        self.assertTrue(recovered['ok'], recovered)
        self.assertEqual(self.target.read_bytes(), b'old content')
        recovered_events = store.read_journal(self.journal_root)
        journal.write_bytes(b''.join((json.dumps(e, sort_keys=True, separators=(',', ':')).encode('ascii') + b'\n')
                                     for e in recovered_events[:-1]))
        recovered_again = store.recover_one(target_root=self.target_root, backup_dir=self.backup_root,
                                            journal_dir=self.journal_root, txid=result['txid'])
        self.assertTrue(recovered_again['ok'], recovered_again)
        self.assertEqual(self.target.read_bytes(), b'old content')
        self.assertEqual(store.pending_transactions(self.journal_root), [])

    def test_recovery_refuses_third_party_target_bytes(self):
        self.target.write_bytes(b'old content')
        result = self.install(self.old)
        self.assertTrue(result['ok'], result)
        events = store.read_journal(self.journal_root)
        journal = self.journal_root / store._JOURNAL
        journal.write_bytes(b''.join((json.dumps(e, sort_keys=True, separators=(',', ':')).encode('ascii') + b'\n')
                                     for e in events[:-1]))
        self.target.write_bytes(b'third party')
        recovered = store.recover_one(target_root=self.target_root, backup_dir=self.backup_root,
                                      journal_dir=self.journal_root, txid=result['txid'])
        self.assertFalse(recovered['ok'])
        self.assertEqual(recovered['code'], 'recovery_conflict')
        self.assertEqual(self.target.read_bytes(), b'third party')
        self.assertEqual(len(store.pending_transactions(self.journal_root)), 1)

    def test_recovery_refuses_prebackup_crash_without_touching_target(self):
        self.target.write_bytes(b'old content')
        prepared = {'event': 'prepared', 'txid': 'f' * 32,
                    'relative_path': 'assets/bundle', 'target_path': str(self.target),
                    'backup_path': None, 'expected_old_sha256': self.old,
                    'expected_new_sha256': self.new, 'backup_sha256': None, 'state': 'prepared'}
        (self.journal_root / store._JOURNAL).write_bytes(
            json.dumps(prepared, sort_keys=True, separators=(',', ':')).encode('ascii') + b'\n')
        recovered = store.recover_one(target_root=self.target_root, backup_dir=self.backup_root,
                                      journal_dir=self.journal_root, txid=prepared['txid'])
        self.assertFalse(recovered['ok'])
        self.assertEqual(recovered['code'], 'recovery_backup_missing')
        self.assertEqual(self.target.read_bytes(), b'old content')

    def test_truncated_journal_fails_closed(self):
        (self.journal_root / store._JOURNAL).write_bytes(b'{"event":"prepared"}')
        with self.assertRaises(store.StoreError) as caught:
            store.pending_transactions(self.journal_root)
        self.assertEqual(caught.exception.code, 'journal_truncated')

    def test_old_expectation_is_mandatory(self):
        with self.assertRaises(TypeError):
            store.store_one(target_root=self.target_root, backup_dir=self.backup_root,
                            journal_dir=self.journal_root,
                            relative_path='assets/bundle', staging_file=self.stage,
                            expected_new_sha256=self.new)


if __name__ == '__main__':
    unittest.main()
