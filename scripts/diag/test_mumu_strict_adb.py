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
        with patch.object(adb.subprocess, 'Popen') as popen:
            proc=popen.return_value
            proc.communicate.return_value=(b'ok', b'')
            proc.returncode=0
            self.assertEqual(adb._read_adb_stream('adb', '127.0.0.1:16384', ['exec-out'], timeout=1, max_output=10)[0], b'ok')
        self.assertEqual(popen.call_args.args[0][:3], ['adb','-s','127.0.0.1:16384'])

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

    def test_raw_stream_collection_enforces_exit_stderr_and_size_cap(self):
        for code, stdout, stderr in ((1, b'partial', b'bad'), (0, b'ok', b'warning')):
            with patch.object(adb.subprocess, 'Popen') as popen, self.assertRaises(adb.AdbInventoryError):
                proc=popen.return_value; proc.communicate.return_value=(stdout,stderr); proc.returncode=code
                adb._read_adb_stream('adb','serial',['exec-out'],timeout=1,max_output=10)
        with patch.object(adb.subprocess, 'Popen') as popen, self.assertRaises(adb.AdbInventoryError):
            proc=popen.return_value; proc.communicate.return_value=(b'01234567890',b''); proc.returncode=0
            adb._read_adb_stream('adb','serial',['exec-out'],timeout=1,max_output=10)

    def test_device_tree_summary_uses_last_cumulative_count_and_sum_chunks(self):
        with patch.object(adb, '_adb', side_effect=[b'256 100\n512 200\n513 50\n__DSH_INVENTORY_COMPLETE__\n',
                                                    b'513\n']):
            result=adb.remote_tree_summary('adb','serial','/device/files',batch_size=256)
        self.assertEqual(result['file_count'],513)
        self.assertEqual(result['chunks'][-1][0],513)
        self.assertEqual(result['size_total'],350)
        with patch.object(adb, '_adb', side_effect=[b'256 100\n__DSH_INVENTORY_COMPLETE__\n',
                                                    b'513\n']):
            with self.assertRaises(adb.AdbInventoryError):
                adb.remote_tree_summary('adb','serial','/device/files',batch_size=256)

    def test_tree_summary_rejects_untested_batch_size(self):
        with self.assertRaises(adb.AdbInventoryError):
            adb.remote_tree_summary('adb','serial','/device/files',batch_size=32)

    def test_batched_remote_sizes_accept_exact_result_and_reject_missing(self):
        root='/device/files'; paths=['AssetBundles/a','AssetBundles/b']
        output=b'1|/device/files/AssetBundles/a\n2|/device/files/AssetBundles/b\n'
        with patch.object(adb, '_adb', return_value=output):
            self.assertEqual(adb.metadata_remote_sizes('adb','serial',root,paths,batch_size=2),
                             {paths[0]:1,paths[1]:2})
        with patch.object(adb, '_adb', return_value=b'1|/device/files/AssetBundles/a\n'):
            with self.assertRaises(adb.AdbInventoryError):
                adb.metadata_remote_sizes('adb','serial',root,paths,batch_size=2)

    def test_independent_count_disagrees_rejects_remote_paths(self):
        root='/sdcard/Android/data/pkg/files'
        data=(root+'/AssetBundles/a/x').encode()+b'\0'+adb._SENTINEL+b'\0'
        with patch.object(adb, '_read_adb_stream', return_value=(data,b'')), \
             patch.object(adb, '_adb', return_value=b'2\n'):
            with self.assertRaises(adb.AdbInventoryError):
                adb.enumerate_remote('adb','serial',root)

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
