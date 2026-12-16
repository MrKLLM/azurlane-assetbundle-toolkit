# -*- coding: utf-8 -*-
"""Opaque config source replacement through LiveUpdate (offline fixture)."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_live as live
import mumu_publish


def evidence(b):
    return len(b), hashlib.md5(b).hexdigest()


class FakeDevice:
    serial = '127.0.0.1:16384'

    def __init__(self, files):
        self.files = dict(files)
        self.version = '1'

    def snapshot(self):
        return {n: evidence(b) for n, b in self.files.items()}, {'stamp': self.version}

    def check(self, hashes):
        if hashes['stamp'] != self.version:
            raise ValueError('version changed')

    def read(self, rel, size):
        return self.files[rel.removeprefix('AssetBundles/')]

    def verify(self, rows):
        for name, sha in rows.items():
            if live._sha(self.read(name, 0)) != sha:
                raise ValueError('changed bytes')


class ConfigSourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ab = self.root / 'files/AssetBundles'
        (self.ab / 'sharecfgdata').mkdir(parents=True)
        (self.ab / 'props').mkdir(parents=True)
        self.history = []
        local = {
            'sharecfgdata/changed': b'old-config',
            'sharecfgdata/protected': b'local-edit-longer',
            'scripts32': b'local-script-different-size',
            'props/opaque': b'old-opaque',
            'props/protected': b'local-private-edit',
        }
        for name, data in local.items():
            (self.ab / name).write_bytes(data)
            # protected / scripts32 deliberately do not match old history
            if name not in ('sharecfgdata/protected', 'scripts32', 'props/protected'):
                self.history.append((name, len(data), evidence(data)[1]))
        self.history.append(('sharecfgdata/protected', len(b'hist'), evidence(b'hist')[1]))
        self.history.append(('scripts32', len(b'hist32'), evidence(b'hist32')[1]))
        for shard in live.delta.SHARDS | {'hashes-cipher.csv'}:
            rows = self.history if shard == 'hashes.csv' else [
                ('__pad__/' + shard, 0, '0' * 32)]
            (self.ab.parent / shard).write_text(
                ''.join(f'{n},{s},{m}\n' for n, s, m in rows), encoding='utf-8')
        self.book = self.root / 'ledger/pruned.json'
        self.book.parent.mkdir()
        self.book.write_text('{"schema":1,"pruned":{}}', encoding='utf-8')
        self.device = FakeDevice({
            'sharecfgdata/changed': b'new-config-data',
            'sharecfgdata/protected': b'device-protected-data',
            'scripts32': b'device-script',
            'props/opaque': b'new-opaque',
            'props/protected': b'new-device-private',
        })

    def manager(self, **kwargs):
        m = live.LiveUpdate(self.root, lambda _: self.device, **kwargs)
        self.addCleanup(m.clear)
        return m

    def test_raw_config_replaces_with_backup_and_rollback(self):
        m = self.manager()
        scan = m.check(prefix='sharecfgdata/', changed=True, scope='different')
        self.assertEqual([r['path'] for r in scan['rows']], ['sharecfgdata/changed'])
        review = m.stage(scan['scan_id'], [0], skip_pixels=False)
        self.assertEqual(review['outcomes'], {'sharecfgdata/changed': 'raw-content-changed'})
        self.assertEqual(review['paths'], ['AssetBundles/sharecfgdata/changed'])
        pid = review['plan_id']
        m.apply(pid, review['token'], pid[:8])
        self.assertEqual((self.ab / 'sharecfgdata/changed').read_bytes(), b'new-config-data')
        self.assertEqual(mumu_publish.batches(self.root)[0]['replaced'], 1)
        m.rollback(pid)
        self.assertEqual((self.ab / 'sharecfgdata/changed').read_bytes(), b'old-config')

    def test_baseline_override_only_for_listed_config_sources(self):
        default = self.manager()
        scan = default.check(prefix='sharecfgdata/', changed=True, scope='different')
        self.assertEqual([r['path'] for r in scan['rows']], ['sharecfgdata/changed'])
        allowed = self.manager(allow_config_baseline=True)
        scan = allowed.check(prefix='sharecfgdata/', changed=True, scope='different')
        self.assertEqual([r['path'] for r in scan['rows']],
                         ['sharecfgdata/changed', 'sharecfgdata/protected'])
        review = allowed.stage(scan['scan_id'], [1], skip_pixels=False)
        self.assertEqual(review['paths'], ['AssetBundles/sharecfgdata/protected'])
        pid = review['plan_id']
        allowed.apply(pid, review['token'], pid[:8])
        self.assertEqual((self.ab / 'sharecfgdata/protected').read_bytes(),
                         b'device-protected-data')
        scripts = allowed.check(prefix='scripts', changed=True, scope='different')
        self.assertEqual([r['path'] for r in scripts['rows']], ['scripts32'])
        props = allowed.check(prefix='props/', changed=True, scope='different')['rows']
        self.assertEqual([r['path'] for r in props], ['props/opaque'])

    def test_non_config_opaque_still_unsupported(self):
        m = self.manager()
        scan = m.check(prefix='props/', changed=True, scope='different')
        self.assertEqual([r['path'] for r in scan['rows']], ['props/opaque'])
        review = m.stage(scan['scan_id'], [0], skip_pixels=False)
        self.assertEqual(review['paths'], [])
        self.assertEqual(review['outcomes'].get('props/opaque'), 'unsupported')


if __name__ == '__main__':
    unittest.main()
