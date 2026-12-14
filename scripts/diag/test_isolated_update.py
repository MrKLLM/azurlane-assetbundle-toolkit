"""Real panel request, private 3-file fixture, no emulator or production changes."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import isolated_update as update
import pipeline_panel as panel


def digest(data):
    return hashlib.md5(data).hexdigest()


class IsolatedUpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / '.diag/update-inbox'
        self.files = self.root / 'files'
        self.book = self.root / 'ledger/pruned.json'
        for base in (self.source, self.files):
            (base / 'AssetBundles').mkdir(parents=True)
        self.book.parent.mkdir()
        self.book.write_text('{"schema":1,"pruned":{}}')
        self.populate({'a': b'old', 'c': b'before'}, {'a': b'new', 'b': b'added', 'c': b'after'})
        self.enterContext(patch.dict(os.environ, AL_UPDATE_SOURCE=str(self.source)))
        self.enterContext(patch.object(panel, 'ROOT', str(self.root)))
        self.enterContext(patch('mumu_strict_adb._adb', side_effect=AssertionError('no ADB')))
        self.decode = self.enterContext(patch.object(update, '_extract', side_effect=self.extract))

    @staticmethod
    def extract(data):
        key = digest(b'payload' if data in (b'before', b'after') else data)
        return [(('TextAsset', '<sample>', key), 'txt', data)], []

    def populate(self, old, new):
        for base, rows in ((self.files, old), (self.source, new)):
            shards = set(update.delta.SHARDS)
            if base == self.files:
                shards.add('hashes-cipher.csv')
            for name, data in rows.items():
                p = base / 'AssetBundles' / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
            for filename in shards:
                (base / filename).write_text(''.join(f'{k},{len(v)},{digest(v)}\n' for k, v in rows.items()))

    def request(self, query='', header='isolated-v1'):
        h = object.__new__(panel.H)
        h.path = '/api/isolated-package' + query
        h.headers = {'X-Asset-Package': header}
        h.wfile = io.BytesIO()
        h.send_response = lambda status: setattr(h, 'code', status)
        h.send_header = lambda k, v: None
        h.end_headers = lambda: None
        h._send = lambda code, body: (code, body)
        error = h.do_POST()
        if error:
            self.assertEqual(h.wfile.getvalue(), b'')
            return error
        return h.code, h.wfile.getvalue()

    def snapshot(self):
        return {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def test_install_and_backup(self):
        before = self.snapshot()
        code, data = self.request()
        self.assertEqual(code, 200, data if code != 200 else None)
        with ZipFile(io.BytesIO(data)) as z:
            report = json.loads(z.read('report.json'))
            self.assertFalse(report['executable'])
            self.assertEqual(report['exported'], 2)
            self.assertIs(report['items'][0]['restore_verified'], True)
            self.assertEqual(z.read('packages/000000/previous.bundle'), b'old')
            self.assertEqual(z.read('packages/000000/new.bundle'), b'new')
            self.assertEqual(z.read('packages/000001/00000.txt'), b'added')
            self.assertNotIn('packages/000001/previous.bundle', z.namelist())
            self.assertNotIn(b'<sample>', z.read('index.html'))
        self.assertEqual(before, self.snapshot())

    def test_abort_after_first_install(self):
        before = self.snapshot()
        stream = io.BytesIO()
        with patch.object(update.store, '_before_commit', side_effect=[None, None, OSError('stop')]) as hook:
            with self.assertRaisesRegex(ValueError, 'io_error'):
                update.build(self.root, stream)
            self.assertEqual(hook.call_count, 3)
        self.assertEqual(stream.getvalue(), b'')
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.request()[0], 200)

    def test_failed_restore_suppresses_archive(self):
        before = self.snapshot()
        with patch.object(update.store, '_before_commit', side_effect=[None, OSError('stop')]):
            code, data = self.request()
            self.assertEqual(code, 422)
            self.assertIn('恢复演练失败', data['error'])
        self.assertEqual(self.snapshot(), before)

    def test_only_new(self):
        output = io.BytesIO()
        report = update.build(self.root, output, only_new=True)
        self.assertEqual(report['input_count'], 3)
        self.assertEqual(report['exported'], 1)
        self.assertEqual([i['path'] for i in report['items']], ['b'])
        self.decode.assert_called_once_with(b'added')

    def test_source_mismatch_and_ledger_change(self):
        p = self.source / 'AssetBundles/b'
        p.write_bytes(b'xxxxx')
        self.assertEqual(self.request()[0], 422)
        p.write_bytes(b'added')
        def changed(data):
            self.book.write_text('{"schema":1,"pruned":{} }')
            return self.extract(data)
        self.decode.side_effect = changed
        self.assertEqual(self.request()[0], 422)

    def test_preserve_archived_lost_and_modified(self):
        self.book.write_text('{"schema":1,"pruned":{"AssetBundles/b":[9999,"",""]}}')
        (self.files / 'AssetBundles/a').write_bytes(b'mod')
        (self.files / 'AssetBundles/c').rename(self.files / 'other')
        code, body = self.request()
        self.assertEqual(code, 200)
        with ZipFile(io.BytesIO(body)) as z:
            self.assertEqual(set(z.namelist()), {'index.html', 'report.json'})
            report = json.loads(z.read('report.json'))
            self.assertEqual(report['exported'], 0)
            self.assertEqual(len({item['status'] for item in report['items']}), 3)
        self.decode.assert_not_called()

    def test_request_and_source_boundary(self):
        self.assertEqual(self.request('?root=C:')[0], 400)
        self.assertEqual(self.request(header='')[0], 400)
        with panel._preview_lock:
            self.assertEqual(self.request()[0], 409)
        with patch.dict(os.environ, AL_UPDATE_SOURCE=str(self.files)):
            self.assertEqual(self.request()[0], 422)

    def test_verified_source_matches_both_device_checks(self):
        raw = ''.join(hashlib.sha256((self.source / s).read_bytes()).hexdigest()
                      + '  ' + s + '\n' for s in update.delta.SHARDS).encode()
        serial = '127.0.0.1:16384'
        output = io.BytesIO()
        with patch('paths.MUMU_ADB', 'fake-adb'), patch(
                'mumu_strict_adb._adb', side_effect=[raw, raw, raw, raw[:-10]]) as read:
            result = update.build(self.root, output, serial=serial)
            self.assertEqual(result['checked_serial'], serial)
            self.assertEqual(result['exported'], 2)
            output = io.BytesIO()
            with self.assertRaises(ValueError):
                update.build(self.root, output, serial=serial)
            self.assertEqual(output.getvalue(), b'')
            self.assertEqual(read.call_count, 4)

    def test_changed_manifest_after_staging(self):
        def changed(data):
            (self.source / 'hashes.csv').write_text('')
            return self.extract(data)
        self.decode.side_effect = changed
        self.assertEqual(self.request()[0], 422)


if __name__ == '__main__':
    unittest.main()
