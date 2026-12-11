# -*- coding: utf-8 -*-
"""No-device tests for strict ADB framing and explicit serial selection."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_strict_adb as adb


class AdbAdapterTests(unittest.TestCase):
    def test_nul_listing_requires_final_marker(self):
        root = '/remote/AssetBundles'
        data = (root + '/painting/a').encode() + b'\0' + adb._SENTINEL + b'\0'
        self.assertEqual(adb._decode_find(data, root), ['AssetBundles/painting/a'])
        for broken in (data[:-1], data.replace(adb._SENTINEL, b'WRONG'), data + data):
            with self.subTest(broken=broken), self.assertRaises(adb.AdbInventoryError):
                adb._decode_find(broken, root)

    def test_outside_duplicate_invalid_utf8_and_unsafe_names_rejected(self):
        root = '/remote/AssetBundles'
        rows = [b'/outside/x\0' + adb._SENTINEL + b'\0',
                (root + '/painting/a\0' + root + '/painting/a\0').encode() + adb._SENTINEL + b'\0',
                root.encode() + b'/painting/\xff\0' + adb._SENTINEL + b'\0',
                (root + '/painting/newline\nname\0').encode() + adb._SENTINEL + b'\0']
        for raw in rows:
            with self.subTest(raw=raw), self.assertRaises(adb.AdbInventoryError):
                adb._decode_find(raw, root)

    def test_serial_is_always_explicit_and_never_auto_selected(self):
        with self.assertRaises(adb.AdbInventoryError):
            adb._adb('adb', '', ['devices'])
        with patch.object(adb.subprocess, 'run', return_value=type('P', (), {'returncode':0,'stdout':b'ok','stderr':b''})()) as run:
            self.assertEqual(adb._adb('adb', '127.0.0.1:16384', ['shell','id']), b'ok')
        self.assertEqual(run.call_args.args[0][:3], ['adb','-s','127.0.0.1:16384'])

    def test_device_identity_is_explicitly_marked_non_unique(self):
        out=b'fingerprint=fp\nandroid_id=id\nversion=9.8.160\n'
        with patch.object(adb, '_adb', return_value=out) as run:
            ident=adb.device_identity('adb','127.0.0.1:16384','/device/files')
        self.assertEqual(ident['serial'],'127.0.0.1:16384')
        self.assertFalse(ident['identity_is_unique'])
        run.assert_called_once()

    def test_nonzero_exit_stderr_and_timeout_fail(self):
        for proc in (type('P', (), {'returncode':1,'stdout':b'partial','stderr':b'permission denied'})(),
                     type('P', (), {'returncode':0,'stdout':b'partial','stderr':b'warning'})()):
            with patch.object(adb.subprocess, 'run', return_value=proc), self.assertRaises(adb.AdbInventoryError):
                adb._adb('adb', 'serial', ['shell','find'])

    def test_stat_reader_rejects_links_bad_formats_and_hash_path_mismatch(self):
        adb_path = '/adb'; serial = '127.0.0.1:16384'; root='/device/files'; rel='AssetBundles/a'
        for stat_result in (b'__LINK__\n', b'regular file|1|/device/files/AssetBundles/a\nextra\n'):
            with patch.object(adb, '_adb', return_value=stat_result), self.assertRaises(adb.AdbInventoryError):
                adb._stat_one(adb_path, serial, root, rel)
        absolute=root+'/'+rel
        with patch.object(adb, '_adb', side_effect=[b'regular file|1|'+absolute.encode()+b'\n',
                                                    b'a'*64+b'  /device/files/AssetBundles/other\n']), \
             self.assertRaises(adb.AdbInventoryError):
            adb._stat_one(adb_path, serial, root, rel)

    def test_invalid_directory_listing_never_reaches_sample_plan(self):
        with patch.object(adb, 'device_identity', return_value={'serial':'x'}), \
             patch.object(adb, 'enumerate_local', return_value=([],{},{})), \
             patch.object(adb, 'enumerate_remote', side_effect=adb.AdbInventoryError('truncated')):
            with self.assertRaises(adb.AdbInventoryError):
                adb.build_sample_inventory(adb='adb', serial='serial', remote_root='/root',
                    local_root='.', pruned_json='{}', samples=['AssetBundles/a/x'])

    def test_sample_builder_rejects_local_only_target_and_changed_tree(self):
        rows = iter([['AssetBundles/a/x'], ['AssetBundles/a/y']])
        with patch.object(adb, 'device_identity', return_value={'serial':'serial'}), \
             patch.object(adb, 'enumerate_local', side_effect=[(['AssetBundles/a/x'], {'AssetBundles/a/x':{'size':1,'sha256':'a'*64}}, {'AssetBundles/a/x':(1,1,1,1,1)}),
                                                                  (['AssetBundles/a/y'], {'AssetBundles/a/y':{'size':1,'sha256':'a'*64}}, {'AssetBundles/a/y':(1,1,1,1,1)})]), \
             patch.object(adb, 'enumerate_remote', side_effect=[['AssetBundles/a/x'], ['AssetBundles/a/x']]), \
             patch.object(adb, 'metadata_remote', return_value={'AssetBundles/a/x':{'size':1,'sha256':'a'*64}}):
            with self.assertRaises(adb.AdbInventoryError):
                adb.build_sample_inventory(adb='adb', serial='serial', remote_root='/root',
                    local_root='.', pruned_json='{}', samples=['AssetBundles/a/x'])


if __name__ == '__main__':
    unittest.main()
