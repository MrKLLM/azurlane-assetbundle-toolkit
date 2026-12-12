# -*- coding: utf-8 -*-
"""Tests for offline non-executable review plan assembly."""
import hashlib,json,subprocess,sys,tempfile,unittest
from pathlib import Path
SCRIPT=Path(__file__).resolve().with_name('build_review_hash_plan.py')

def digest(obj):
 return hashlib.sha256(json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(',',':')).encode('ascii')).hexdigest()

def fixture(tmp):
 t=Path(tmp); checkpoint=t/'cache.jsonl'; ledger=t/'ledger.json'; out=t/'out.json'
 ledger.write_text(json.dumps({'schema':1,'pruned':{}},separators=(',',':')),encoding='utf-8')
 evidence=[]; rows=[]
 for path,ds,ls,dh,lh in [('AssetBundles/aierwen',1,1,'a','b'),('AssetBundles/bote',2,3,'c','d')]:
  row={'inventory_stamp':'a'*64,'selection_stamp':'b'*64,'path':path,
       'device':{'size':ds,'sha256':dh*64,'signature':['d']},
       'local':{'size':ls,'sha256':lh*64,'signature':['l']}}
  row['record_sha256']=digest(row);rows.append(row)
  classification='same_size_hash_changed' if ds==ls else 'size_changed_hash_changed'
  evidence.append({'path':path,'classification':classification,'device_size':ds,'local_size':ls,
                   'device_sha256':dh*64,'local_sha256':lh*64})
 checkpoint.write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='ascii')
 return checkpoint,ledger,out,rows,digest(evidence)

def cmd(checkpoint,ledger,out,report):
 return [sys.executable,'-B',str(SCRIPT),'--checkpoint',str(checkpoint),'--inventory-stamp','a'*64,
         '--selection-stamp','b'*64,'--expected-paths','AssetBundles/aierwen','AssetBundles/bote',
         '--expected-report-sha256',report,'--device','serial','--remote-root','/remote',
         '--local-root','C:\\local','--ledger',str(ledger),'--out',str(out)]

class ReviewPlanTests(unittest.TestCase):
 def test_plan_is_exact_and_non_executable(self):
  with tempfile.TemporaryDirectory() as td:
   c,l,o,rows,report=fixture(td);p=subprocess.run(cmd(c,l,o,report),capture_output=True,text=True)
   self.assertEqual(p.returncode,0,p.stderr);plan=json.loads(o.read_text(encoding='utf-8'))
   self.assertFalse(plan['executable']);self.assertFalse(plan['complete']);self.assertEqual(plan['scope'],'sample')
   self.assertEqual([x['path'] for x in plan['items']],['AssetBundles/aierwen','AssetBundles/bote'])
   self.assertEqual(plan['candidate_count'],2);self.assertTrue(all(not x['overwrite_authorized'] for x in plan['items']))
   self.assertEqual(plan['items'][1]['action'],'candidate_replace_requires_human_review')

 def test_wrong_scope_report_digest_duplicates_ledger_and_existing_output_fail(self):
  with tempfile.TemporaryDirectory() as td:
   c,l,o,rows,report=fixture(td)
   for badcmd in (cmd(c,l,o,'0'*64),cmd(c,l,o,report)[:-4]+['AssetBundles/extra']+cmd(c,l,o,report)[-3:]):
    o.unlink(missing_ok=True);p=subprocess.run(badcmd,capture_output=True,text=True);self.assertNotEqual(p.returncode,0)
   l.write_text('{"schema":1,"pruned":{},"pruned":{}}',encoding='utf-8')
   o.unlink(missing_ok=True);p=subprocess.run(cmd(c,l,o,report),capture_output=True,text=True);self.assertNotEqual(p.returncode,0)

if __name__=='__main__':unittest.main()
