# -*- coding: utf-8 -*-
"""Synthetic read-only hash scan tests; no device or game assets."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_strict_hashscan as scan

P1='AssetBundles/a/x'; P2='AssetBundles/a/y'
A=hashlib.sha256(b'a').hexdigest(); B=hashlib.sha256(b'b').hexdigest()


def fake_reader(side, calls):
    def read(*args):
        path=args[-2]
        expected_size=args[-1]
        calls.append((side,path))
        if side=='remote':
            digest=A if path==P1 else B
            return {'size':expected_size,'sha256':digest,'signature':['r',path]}
        digest=A if path==P2 and expected_size==3 else B
        return {'size':expected_size,'sha256':digest,'signature':['l',path]}
    return read


class HashScanTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.checkpoint=str(Path(self.temp.name)/'cache'/'scan.jsonl')
        self.kw=dict(adb='adb',serial='serial',remote_root='/device/files',local_root='local',
                     remote_paths=[P1,P2],local_paths=[P1,P2],
                     remote_sizes={P1:1,P2:2},local_sizes={P1:1,P2:3},
                     checkpoint_path=self.checkpoint)

    def tearDown(self): self.temp.cleanup()

    def test_scan_is_hash_only_report_and_never_executable(self):
        calls=[]
        kw=dict(self.kw,remote_sizes={P1:1,P2:1},local_sizes={P1:1,P2:1})
        result=scan.scan_intersection(**kw,remote_reader=fake_reader('remote',calls),
                                      local_reader=fake_reader('local',calls))
        self.assertTrue(result['complete'])
        self.assertFalse(result['executable'])
        self.assertEqual(result['scope'],'hash_audit')
        self.assertEqual([x['classification'] for x in result['items']],
                         ['same_size_hash_changed','same'])
        self.assertEqual([x['path'] for x in result['items']], [P1,P2])
        self.assertEqual([x['device_size'] for x in result['items']], [1,1])
        self.assertEqual(len(calls),4)

    def test_prefix_bounded_scan_is_forbidden(self):
        with self.assertRaises(scan.HashScanError):
            scan.scan_intersection(**self.kw,max_files=1,
                remote_reader=fake_reader('remote',[]),local_reader=fake_reader('local',[]))

    def test_explicit_max_files_is_sample_even_if_equals_count(self):
        calls=[]
        kw=dict(self.kw,remote_sizes={P1:1,P2:2},local_sizes={P1:1,P2:3})
        result=scan.scan_intersection(**kw,max_files=1,sample_paths=[P1],
             remote_reader=fake_reader('remote',calls),local_reader=fake_reader('local',calls))
        self.assertFalse(result['complete'])
        self.assertEqual(result['scope'],'sample')
        self.assertFalse(result['executable'])
        self.assertEqual(result['candidate_count'],1)
        self.assertFalse(result['complete'])

    def test_resume_reuses_fsynced_records(self):
        calls=[]; rr=fake_reader('remote',calls); lr=fake_reader('local',calls)
        kw=dict(self.kw,remote_sizes={P1:1,P2:2},local_sizes={P1:1,P2:3})
        scan.scan_intersection(**kw,max_files=1,sample_paths=[P1],remote_reader=rr,local_reader=lr)
        before=len(calls)
        result=scan.scan_intersection(**kw,max_files=1,sample_paths=[P1],remote_reader=rr,local_reader=lr)
        self.assertEqual(len(calls),before)
        self.assertEqual(result['candidate_count'],1)

    def test_truncated_and_tampered_checkpoint_fail(self):
        Path(self.checkpoint).parent.mkdir(parents=True)
        Path(self.checkpoint).write_bytes(b'{"path":')
        with self.assertRaises(scan.HashScanError):
            scan.scan_intersection(**self.kw,remote_reader=fake_reader('remote',[]),
                                   local_reader=fake_reader('local',[]))
        Path(self.checkpoint).write_text(json.dumps({'path':P1,'device':{},'local':{}})+'\n',encoding='ascii')
        with self.assertRaises(scan.HashScanError):
            scan.scan_intersection(**self.kw,remote_reader=fake_reader('remote',[]),
                                   local_reader=fake_reader('local',[]))

    def test_inventory_change_invalidates_checkpoint(self):
        calls=[]; scan.scan_intersection(**self.kw,max_files=1,sample_paths=[P1],
             remote_reader=fake_reader('remote',calls),local_reader=fake_reader('local',calls))
        changed=dict(self.kw,remote_paths=[P1],remote_sizes={P1:1})
        with self.assertRaises(scan.HashScanError):
            scan.scan_intersection(**changed,max_files=1,sample_paths=[P1],
                 remote_reader=fake_reader('remote',[]),local_reader=fake_reader('local',[]))

    def test_explicit_size_mismatch_sample_reports_actual_sizes_honestly(self):
        calls=[]
        kw=dict(self.kw,remote_sizes={P1:1,P2:2},local_sizes={P1:1,P2:3})
        result=scan.scan_intersection(**kw,max_files=2,
            explicit_paths=[P1,P2],remote_reader=fake_reader('remote',calls),
            local_reader=fake_reader('local',calls))
        self.assertEqual(result['scope'],'sample')
        self.assertFalse(result['complete'])
        self.assertEqual([row['classification'] for row in result['items']],
                         ['same_size_hash_changed','size_changed_hash_changed'])
        self.assertEqual([row['path'] for row in result['items']], [P1,P2])
        self.assertEqual([row['device_size'] for row in result['items']],[1,2])
        self.assertEqual([row['local_size'] for row in result['items']],[1,3])

    def test_different_size_but_same_sha256_fails_closed(self):
        calls=[]
        def same_bytes_wrong_size(*args):
            side,path,expected_size=args[-3],args[-2],args[-1]
            calls.append((side,path))
            return {'size':expected_size,'sha256':A,'signature':[side,path]}
        kw=dict(self.kw,remote_sizes={P1:2,P2:2},local_sizes={P1:1,P2:3})
        with self.assertRaisesRegex(scan.HashScanError,'same SHA-256 but different byte sizes'):
            scan.scan_intersection(**kw,explicit_paths=[P1],remote_reader=same_bytes_wrong_size,
                                   local_reader=same_bytes_wrong_size)
        self.assertEqual(len(calls),2)

    def test_unknown_or_size_different_paths_are_not_hashed(self):
        calls=[]
        kw=dict(self.kw,remote_paths=[P1],local_paths=[P1,P2],remote_sizes={P1:1},
                local_sizes={P1:1,P2:2})
        result=scan.scan_intersection(**kw,remote_reader=fake_reader('remote',calls),
                                      local_reader=fake_reader('local',calls))
        self.assertEqual(len(calls),2)
        self.assertEqual(result['candidate_count'],1)

    def test_failure_after_remote_hash_does_not_record_partial_row(self):
        calls=[]
        def local_fail(*args):
            raise OSError('simulated read interruption')
        with self.assertRaises(OSError):
            scan.scan_intersection(**self.kw,remote_reader=fake_reader('remote',calls),
                                   local_reader=local_fail)
        self.assertFalse(Path(self.checkpoint).exists())


if __name__=='__main__':
    unittest.main()
