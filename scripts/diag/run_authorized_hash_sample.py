# -*- coding: utf-8 -*-
"""Run only the three user-authorized read-only file hashes, then audit cache."""
import json,hashlib,sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import paths as P
import mumu_strict_adb as adb
import mumu_strict_hashscan as hs
import sys as _ps
_ps.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths as _P
ASSET_ROOT=Path(_P.ROOT)
if Path(P.ROOT).resolve() != ASSET_ROOT.resolve():
    raise RuntimeError(f'asset root mismatch: expected {ASSET_ROOT}, got {P.ROOT}')
REMOTE='/sdcard/Android/data/com.bilibili.azurlane/files'
SERIAL='127.0.0.1:16384'
SAMPLES=['AssetBundles/paintingface/aierwen_2','AssetBundles/paintingface/bote','AssetBundles/paintingface/yingrui_4']
remote_paths=adb.enumerate_remote(P.MUMU_ADB,SERIAL,REMOTE)
local_paths,_,_=adb.enumerate_local(P.FILES)
summary=adb.remote_tree_summary(P.MUMU_ADB,SERIAL,REMOTE,batch_size=256)
if summary['file_count']!=len(remote_paths):raise RuntimeError('remote inventory count mismatch')
r_sizes=adb.metadata_remote_sizes(P.MUMU_ADB,SERIAL,REMOTE,remote_paths,batch_size=32)
l_sizes=adb.enumerate_local_sizes(P.FILES)
if not all(p in remote_paths and p in local_paths for p in SAMPLES):raise RuntimeError('explicit sample absent on one side')
ledger=(Path(P.ROOT)/'ledger'/'pruned.json').read_bytes()
checkpoint=str(Path(P.ROOT)/'.diag'/'mumu-hash-authorized-v8.jsonl')
inventory_stamp=hs._digest_report({'remote_paths':sorted(remote_paths),'local_paths':sorted(local_paths),
                                    'remote_sizes':r_sizes,'local_sizes':l_sizes})
selection_stamp=hs._digest_report({'scan_kind':'sample','selected_paths':sorted(SAMPLES)})
report=hs.scan_intersection(adb=P.MUMU_ADB,serial=SERIAL,remote_root=REMOTE,local_root=P.FILES,
 remote_paths=remote_paths,local_paths=local_paths,remote_sizes=r_sizes,local_sizes=l_sizes,
 checkpoint_path=checkpoint,max_files=3,explicit_paths=SAMPLES,
 progress=lambda i,n,p:print(f'progress {i}/{n} {p}',flush=True))
# Independently re-read and authenticate cache structure; require exact explicit set.
verify=[sys.executable,'-B',str(Path(__file__).with_name('verify_hash_report_against_checkpoint.py')),
        '--checkpoint',checkpoint,'--inventory-stamp',inventory_stamp,'--selection-stamp',selection_stamp,*SAMPLES]
import subprocess
p=subprocess.run(verify,capture_output=True,text=True,encoding='utf-8',errors='strict',timeout=60)
if p.returncode:raise RuntimeError('independent report verification failed: '+p.stderr+' '+p.stdout)
independent=json.loads(p.stdout)
if [r['path'] for r in independent['items']]!=sorted(SAMPLES):raise RuntimeError('explicit sample list mismatch')
if [r['path'] for r in report['items']]!=sorted(SAMPLES):raise RuntimeError('scanner result omitted an explicitly selected path')
report['independent_checkpoint_verification']=independent
report['device_identity']=adb.device_identity(P.MUMU_ADB,SERIAL,REMOTE)
report['pruned_ledger_sha256']=hashlib.sha256(ledger).hexdigest()
report['pruned_entries']={path:path in json.loads(ledger)['pruned'] for path in SAMPLES}
print(json.dumps(report,ensure_ascii=False,indent=2))
