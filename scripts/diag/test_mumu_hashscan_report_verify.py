# -*- coding: utf-8 -*-
"""Tests for independent exact-sample checkpoint/report verifier."""
import hashlib,json,subprocess,sys,tempfile,unittest
from pathlib import Path
sys.dont_write_bytecode=True
SCRIPT=Path(__file__).with_name('verify_hash_report_against_checkpoint.py')

def sha(obj):return hashlib.sha256(json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode('ascii')).hexdigest()

class VerifyTests(unittest.TestCase):
 def test_exact_paths_and_hashes_report_as_sample_non_executable(self):
  with tempfile.TemporaryDirectory() as td:
   rows=[]
   for p,ds,ls in [('AssetBundles/a',1,1),('AssetBundles/b',2,3)]:
    body={'inventory_stamp':'a'*64,'selection_stamp':'b'*64,'path':p,
          'device':{'size':ds,'sha256':'c'*64,'signature':['x']},
          'local':{'size':ls,'sha256':'d'*64,'signature':['y']}}
    rows.append({**body,'record_sha256':sha(body)})
   cp=Path(td)/'x.jsonl';cp.write_text(''.join(json.dumps(x)+'\n' for x in rows),encoding='ascii')
   p=subprocess.run([sys.executable,'-B',str(SCRIPT),'--checkpoint',str(cp),'--inventory-stamp','a'*64,'--selection-stamp','b'*64,'AssetBundles/a','AssetBundles/b'],capture_output=True,text=True)
   self.assertEqual(p.returncode,0,p.stderr);out=json.loads(p.stdout)
   self.assertFalse(out['executable']);self.assertFalse(out['complete'])
   self.assertEqual([r['classification'] for r in out['items']],['same_size_hash_changed','size_changed_hash_changed'])

 def test_missing_extra_tampered_and_truncated_records_rejected(self):
  with tempfile.TemporaryDirectory() as td:
   cp=Path(td)/'x.jsonl';body={'inventory_stamp':'a'*64,'selection_stamp':'b'*64,'path':'AssetBundles/a',
    'device':{'size':1,'sha256':'c'*64,'signature':['x']},'local':{'size':1,'sha256':'d'*64,'signature':['y']}}
   row={**body,'record_sha256':sha(body)}
   for raw in (json.dumps(row)+'\n',json.dumps(row)+'\n'+json.dumps(row)+'\n',json.dumps({**row,'local':{'size':2}})+'\n',json.dumps(row)):
    cp.write_text(raw,encoding='ascii')
    p=subprocess.run([sys.executable,'-B',str(SCRIPT),'--checkpoint',str(cp),'--inventory-stamp','a'*64,'--selection-stamp','b'*64,'AssetBundles/a','AssetBundles/b'],capture_output=True,text=True)
    self.assertNotEqual(p.returncode,0)

if __name__=='__main__':unittest.main()
