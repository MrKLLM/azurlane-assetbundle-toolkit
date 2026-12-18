"""发布与回滚测试：只用临时自建目录，不访问设备、真实源包或画廊。"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import mumu_publish as pub


def sha(data):
    return hashlib.sha256(data).hexdigest()


class PublishTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pid = 'a' * 64
        self.base = self.root / '.diag/live-updates' / self.pid
        self.ab = self.root / 'files/AssetBundles'
        self.ab.mkdir(parents=True)
        self.gallery = self.root / 'Output/gallery_v2/asset_updates' / self.pid
        self.old = self.ab / 'old'
        self.old.write_bytes(b'old')
        self.items = [self.make('AssetBundles/old', b'new', b'old'),
                      self.make('AssetBundles/sub/added', b'added'),
                      self.make(f'gallery/{self.pid}/index.html', b'index')]

    def make(self, name, data, old=None):
        path = self.root / sha(data)
        path.write_bytes(data)
        return dict(path=name, stage=str(path), old=None if old is None else sha(old), new=sha(data))

    def run_publish(self):
        return pub.publish(self.root, self.pid, self.items)

    def assert_clean(self):
        self.assertEqual(self.old.read_bytes(), b'old')
        self.assertFalse((self.ab / 'sub/added').exists())
        self.assertFalse((self.gallery / 'index.html').exists())

    def test_round_trip_new_and_replace(self):
        self.assertIsNone(pub.latest(self.root))
        self.assertTrue(self.run_publish()['ok'])
        self.assertEqual(self.old.read_bytes(), b'new')
        self.assertEqual((self.gallery / 'index.html').read_bytes(), b'index')
        self.assertEqual(pub.latest(self.root), self.pid)
        self.assertTrue(list((self.base / 'backups').glob('backup-*.bin')))
        with self.assertRaises(ValueError):
            self.run_publish()
        subprocess.run([sys.executable, '-B', '-c',
                        'import sys;sys.path.insert(0,sys.argv[1]);import mumu_publish as p;'
                        'from pathlib import Path;r=Path(sys.argv[2]);assert p.rollback(r,p.latest(r))["ok"]',
                        str(SCRIPTS), str(self.root)], check=True)
        self.assert_clean()
        self.assertIsNone(pub.latest(self.root))
        with self.assertRaises(ValueError):
            pub.rollback(self.root, self.pid)
        with self.assertRaises(ValueError):
            self.run_publish()

    def test_invalid_paths(self):
        for path in ('AssetBundles/../escape', 'assetbundles/xyz', 'AssetBundles//oops',
                     'AssetBundles/a:b', 'AssetBundles/foo.', 'AssetBundles/CON.txt',
                     f'gallery/{self.pid}/assets/a.exe', 'gallery/wrong/index.html',
                     f'gallery/{self.pid}/assets/../a.png', 'hashes.csv'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                pub.publish(self.root, self.pid, [dict(self.items[1], path=path)])
        self.assert_clean()

    def test_conflicts(self):
        for path in ('AssetBundles/OLD', 'AssetBundles/old', 'AssetBundles/old/x',
                     'AssetBundles/Sub/test'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                pub.publish(self.root, self.pid, self.items + [dict(self.items[1], path=path)])
        with self.assertRaises(ValueError):
            pub.publish(self.root, self.pid, [dict(self.items[0], path=self.items[-1]['path'])])
        for field, value in [('stage', 'local'), ('old', '0' * 64), ('new', '1' * 64), ('new', 'F' * 64)]:
            with self.assertRaises(ValueError):
                pub.publish(self.root, self.pid, [dict(self.items[0], **{field: value})])
        self.assert_clean()

    def test_hardlink_and_case(self):
        with self.assertRaises(ValueError):
            pub.publish(self.root, self.pid, [dict(self.items[0], path='AssetBundles/Old')])
        os.link(self.old, self.root / 'another')
        with self.assertRaises(ValueError):
            self.run_publish()
        self.assert_clean()

    def test_file_progress_and_callback_isolation(self):
        events = []

        def broken(snapshot):
            events.append(snapshot)
            raise RuntimeError('UI disconnected')

        self.assertTrue(pub.publish(self.root, self.pid, self.items, progress=broken)['ok'])
        self.assertTrue(pub.rollback(self.root, self.pid, progress=broken)['ok'])
        self.assert_clean()
        self.assertEqual(len(events), len(set(map(id, events))))
        for phase in ('发布前核验', '发布', '发布后核验', '回滚前核验', '回滚'):
            rows = [e for e in events if e['phase'] == phase]
            self.assertEqual([r['done'] for r in rows], [0, 1, 2, 3])
            self.assertTrue(all(r['unit'] == '文件' and r['total'] == 3 for r in rows))
            names = [i['path'] for i in self.items]
            self.assertEqual([r['path'] for r in rows[:-1]],
                             names[::-1] if phase == '回滚' else names)

    def test_abort(self):
        events = []
        with patch.object(pub.store, '_before_commit', side_effect=[None, None, OSError('stop'), None]):
            with self.assertRaisesRegex(ValueError, '已自动回滚'):
                pub.publish(self.root, self.pid, self.items, progress=events.append)
        self.assertEqual([e['done'] for e in events if e['phase'] == '发布'], [0, 1, 2])
        self.assertEqual(events[-1]['phase'], '自动回滚')
        self.assertEqual(events[-1]['done'], events[-1]['total'])
        self.assert_clean()
        self.assertIsNone(pub.latest(self.root))

    def test_terminal_log_failure(self):
        write = pub.store._append_journal
        def fail_on_install(directory, event):
            if directory.name == 'forward' and event['event'] == 'installed':
                raise OSError('journal failed after replacement')
            return write(directory, event)
        with patch.object(pub.store, '_append_journal', side_effect=fail_on_install):
            with self.assertRaisesRegex(ValueError, '已自动回滚'):
                self.run_publish()
        self.assert_clean()
        self.assertIsNone(pub.latest(self.root))

    def test_gallery_extensions_and_replay(self):
        self.items = [self.make(f'gallery/{self.pid}/' + name, name.encode())
                      for name in ('assets/sub/a.png', 'assets/data.txt', 'report.json')]
        self.run_publish()
        self.assertEqual((self.gallery / 'assets/sub/a.png').read_bytes(), b'assets/sub/a.png')
        pub.rollback(self.root, self.pid)
        self.assertFalse((self.gallery / 'assets/data.txt').exists())

    def test_failed_undo_can_retry(self):
        self.run_publish()
        with patch.object(pub.store, '_before_commit', side_effect=OSError('failure')):
            with self.assertRaisesRegex(ValueError, '回滚未完成'):
                pub.rollback(self.root, self.pid)
        self.assertEqual(pub.latest(self.root), self.pid)
        pub.rollback(self.root, self.pid)
        self.assert_clean()

    def test_third_party(self):
        self.run_publish()
        self.old.write_bytes(b'foreign')
        with self.assertRaisesRegex(ValueError, '回滚'):
            pub.rollback(self.root, self.pid)
        self.assertEqual(self.old.read_bytes(), b'foreign')
        self.assertTrue((self.gallery / 'index.html').exists())

    def test_corrupt_backup(self):
        self.run_publish()
        next((self.base / 'backups').glob('*.bin')).write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError, '备份'):
            pub.rollback(self.root, self.pid)
        self.assertEqual(self.old.read_bytes(), b'new')

    def test_crash_between_files(self):
        with patch.object(pub.store, '_before_commit', side_effect=[None, KeyboardInterrupt()]):
            with self.assertRaises(KeyboardInterrupt):
                self.run_publish()
        self.assertEqual(pub.latest(self.root), self.pid)
        self.assertIsNone(pub.committed(self.root))
        with self.assertRaises(ValueError):
            pub.publish(self.root, 'b' * 64, [self.items[1]])
        pub.rollback(self.root, self.pid)
        self.assert_clean()

    def test_committed_read_without_exclusive_lock(self):
        self.assertIsNone(pub.committed(self.root))
        self.assertFalse((self.root / '.diag').exists())
        self.run_publish()
        with pub._locked(self.root):
            with patch.object(pub, '_locked', side_effect=AssertionError('writer lock')):
                self.assertEqual(pub.committed(self.root), self.pid)
        pub.rollback(self.root, self.pid)
        self.assertIsNone(pub.committed(self.root))

    def test_published_hashes(self):
        self.assertEqual(pub.published_hashes(self.root), {})
        self.run_publish()
        expected = {'AssetBundles/old': sha(b'new'), 'AssetBundles/sub/added': sha(b'added')}
        self.assertEqual(pub.published_hashes(self.root), expected)
        other = 'b' * 64
        pub.publish(self.root, other, [self.make('AssetBundles/old', b'next', b'new')])
        self.assertEqual(pub.published_hashes(self.root), {**expected, 'AssetBundles/old': sha(b'next')})
        pub.rollback(self.root, other)
        self.assertEqual(pub.published_hashes(self.root), expected)
        (self.base / 'plan.json').write_bytes(b'[]')
        with self.assertRaisesRegex(ValueError, '摘要不符'):
            pub.published_hashes(self.root)

    def test_latest_stack(self):
        self.run_publish()
        other = 'b' * 64
        pub.publish(self.root, other, [self.make('AssetBundles/old', b'newer', b'new')])
        with self.assertRaises(ValueError):
            pub.rollback(self.root, self.pid)
        pub.rollback(self.root, other)
        self.assertEqual(pub.latest(self.root), self.pid)
        pub.rollback(self.root, self.pid)
        self.assert_clean()

    def test_prune_old_backups_keeps_latest_and_history(self):
        self.run_publish()
        other = 'b' * 64
        pub.publish(self.root, other, [self.make('AssetBundles/old', b'newer', b'new'),
                                       self.make(f'gallery/{other}/index.html', b'idx2')])
        old_time = time.time() - 5 * 86400
        os.utime(self.base / 'state.json', (old_time, old_time))
        os.utime(self.root / '.diag/live-updates' / other / 'state.json', (old_time, old_time))
        recent = pub.prune_old_backups(self.root, keep_latest=1, grace_seconds=10**9, dry_run=True)
        self.assertEqual(recent['entries'], [])
        dry = pub.prune_old_backups(self.root, keep_latest=1, grace_seconds=72 * 3600, dry_run=True)
        self.assertEqual([e['id'] for e in dry['entries']], [self.pid])
        self.assertTrue((self.base / 'backups').is_dir())
        self.assertFalse((self.base / 'backups-pruned.json').exists())
        real = pub.prune_old_backups(self.root, keep_latest=1, grace_seconds=72 * 3600, dry_run=False)
        self.assertEqual([e['id'] for e in real['entries']], [self.pid])
        self.assertGreater(real['bytes'], 0)
        self.assertFalse((self.base / 'backups').exists())
        for name in ('plan.json', 'state.json', 'forward', 'reverse', 'backups-pruned.json'):
            self.assertTrue((self.base / name).exists(), name)
        self.assertTrue((self.root / '.diag/live-updates-pruned.json').exists())
        history = {b['id']: b for b in pub.batches(self.root)}
        self.assertTrue(history[self.pid]['pruned'])
        self.assertFalse(history[other]['pruned'])
        self.assertEqual(pub.published_hashes(self.root)['AssetBundles/old'], sha(b'newer'))
        # Latest batch stays rollbackable; older pruned batch refuses with a clear reason.
        pub.rollback(self.root, other)
        self.assertEqual(self.old.read_bytes(), b'new')
        self.assertEqual(pub.latest(self.root), self.pid)
        with self.assertRaisesRegex(ValueError, '旧备份'):
            pub.rollback(self.root, self.pid)
        # Every transaction plan/state remains; only backups/ was reclaimed.
        self.assertEqual((self.base / 'plan.json').read_bytes()[:1], b'[')

    def test_prune_blocked_when_transaction_interrupted(self):
        with patch.object(pub.store, '_before_commit', side_effect=[None, KeyboardInterrupt()]):
            with self.assertRaises(KeyboardInterrupt):
                self.run_publish()
        result = pub.prune_old_backups(self.root, dry_run=True)
        self.assertIn('中断', result['blocked'])
        pub.rollback(self.root, self.pid)
        self.assert_clean()


if __name__ == '__main__':
    unittest.main()
