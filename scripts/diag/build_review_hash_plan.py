# -*- coding: utf-8 -*-
"""Build a non-executable, human-review-only plan from hash scan evidence."""
import argparse
import hashlib
import hmac
import json
import sys
from pathlib import Path

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import paths as P  # noqa:E402


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkpoint',required=True)
    p.add_argument('--inventory-stamp',required=True)
    p.add_argument('--selection-stamp',required=True)
    p.add_argument('--expected-paths',nargs='+',required=True)
    p.add_argument('--device',required=True)
    p.add_argument('--remote-root',required=True)
    p.add_argument('--local-root',required=True)
    p.add_argument('--ledger',default=str(Path(P.ROOT)/'ledger'/'pruned.json'))
    p.add_argument('--out',required=True)
    p.add_argument('--expected-report-sha256',required=True)
    a=p.parse_args(argv)
    checkpoint=Path(a.checkpoint)
    raw=checkpoint.read_bytes()
    if raw and not raw.endswith(b'\n'):
        raise SystemExit('checkpoint truncated; refusing plan')
    rows=[]
    seen=set()
    for line in raw.splitlines():
        row=json.loads(line.decode('ascii'))
        if set(row)!={'inventory_stamp','selection_stamp','path','device','local','record_sha256'}:
            raise SystemExit('checkpoint record shape invalid')
        body={k:v for k,v in row.items() if k!='record_sha256'}
        expected=hashlib.sha256(json.dumps(body,ensure_ascii=True,sort_keys=True,separators=(',',':')).encode('ascii')).hexdigest()
        if not hmac.compare_digest(str(row['record_sha256']),expected):
            raise SystemExit('checkpoint record digest mismatch')
        if row['inventory_stamp']!=a.inventory_stamp or row['selection_stamp']!=a.selection_stamp:
            raise SystemExit('checkpoint scope stamp mismatch')
        if row['path'] in seen: raise SystemExit('duplicate checkpoint path')
        seen.add(row['path']); rows.append(row)
    if len(rows)!=len(set(seen)):
        raise SystemExit('duplicate checkpoint path')
    if len(a.expected_paths)>3 or len(a.expected_paths)!=len(set(a.expected_paths)):
        raise SystemExit('review plan must name the exact 1–3 explicitly approved sample paths')
    expected_paths=sorted(a.expected_paths)
    if sorted(seen)!=expected_paths:
        raise SystemExit('checkpoint path set differs from explicit expected sample list')
    report_body={'scope':'sample','complete':False,'candidate_count':len(rows),
                 'same_size_candidate_count':None,'full_same_path_count':None,
                 'items':[], 'executable':False}
    # Require per-row hash evidence only for the explicit set; the scanner report
    # digest is independently recomputed from the canonical displayed body.
    ledger_raw=Path(a.ledger).read_bytes()
    def unique_object(pairs):
        result={}
        for key,value in pairs:
            if key in result: raise ValueError('duplicate ledger JSON key')
            result[key]=value
        return result
    ledger=json.loads(ledger_raw.decode('utf-8','strict'),object_pairs_hook=unique_object)
    if (not isinstance(ledger,dict) or set(ledger)-{'schema','updated','pruned'}
            or type(ledger.get('schema')) is not int or ledger['schema']!=1
            or not isinstance(ledger.get('pruned'),dict)):
        raise SystemExit('pruned ledger invalid')
    evidence=[]
    for row in rows:
        path=row['path'];d=row['device'];l=row['local']
        for side,record in (('device',d),('local',l)):
            if (not isinstance(record,dict) or set(record)!={'size','sha256','signature'}
                    or type(record['size']) is not int or record['size']<0
                    or not isinstance(record['sha256'],str) or len(record['sha256'])!=64
                    or any(c not in '0123456789abcdef' for c in record['sha256'])):
                raise SystemExit(f'{side} evidence malformed for {path}')
        kind=('same' if d['sha256']==l['sha256'] else
              'same_size_hash_changed' if d['size']==l['size'] else
              'size_changed_hash_changed')
        evidence.append({'path':path,'classification':kind,'device_size':d['size'],
                         'local_size':l['size'],'device_sha256':d['sha256'],
                         'local_sha256':l['sha256']})
    evidence.sort(key=lambda x:x['path'])
    evidence_sha256=hashlib.sha256(json.dumps(evidence,ensure_ascii=True,sort_keys=True,
                                              separators=(',',':')).encode('ascii')).hexdigest()
    if not hmac.compare_digest(evidence_sha256,a.expected_report_sha256):
        raise SystemExit('hash report digest differs from independently reviewed sample output')
    actions=[]
    for row in sorted(rows,key=lambda x:x['path']):
        path=row['path']
        if (not isinstance(row['device'],dict) or not isinstance(row['local'],dict)
                or not isinstance(row['device'].get('size'),int) or not isinstance(row['local'].get('size'),int)
                or not isinstance(row['device'].get('sha256'),str) or not isinstance(row['local'].get('sha256'),str)
                or len(row['device']['sha256'])!=64 or len(row['local']['sha256'])!=64):
            raise SystemExit('checkpoint evidence malformed')
        reasons=[]
        if path in ledger['pruned']:
            reasons.append('pruned_ledger_exact_path')
        parts=path.split('/')
        if len(parts)>1 and parts[0]=='AssetBundles' and parts[1].casefold()=='dorm3d':
            reasons.append('always_excluded_dorm3d')
        if len(parts)>1 and parts[0]=='AssetBundles' and parts[1].casefold() in ('char','island','ui'):
            reasons.append('category_requires_manual_policy_review')
        if reasons:
            action='excluded_for_review'
        elif row['device']['sha256']==row['local']['sha256']:
            action='no_change'
        else:
            action='candidate_replace_requires_human_review'
        actions.append({'path':path,'action':action,'reasons':reasons,
                        'device_size':row['device']['size'],'local_size':row['local']['size'],
                        'device_sha256':row['device']['sha256'],'local_sha256':row['local']['sha256'],
                        'backup_required':action=='candidate_replace_requires_human_review',
                        'download_authorized':False,'overwrite_authorized':False})
    plan={'report_type':'review_only_hash_plan','created_by':'local offline assembler',
          'scope':'sample','complete':False,'source_hash_evidence_sha256':evidence_sha256,
          'device_serial':a.device,'device_identity_verified_unique':False,
          'remote_root':a.remote_root,'local_root':a.local_root,
          'pruned_ledger_sha256':hashlib.sha256(ledger_raw).hexdigest(),
          'candidate_count':sum(x['action']=='candidate_replace_requires_human_review' for x in actions),
          'excluded_count':sum(x['action']=='excluded_for_review' for x in actions),
          'items':actions,'user_approval_status':'not_authorized',
          'executable':False,
          'notice':'Review data only. No remote file transfer, no backup creation and no local overwrite occurred or is authorized.'}
    encoded=(json.dumps(plan,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode('utf-8')
    target=Path(a.out)
    if target.exists(): raise SystemExit('output already exists; refusing overwrite')
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('xb') as stream:
        stream.write(encoded);stream.flush()
    print(json.dumps({'out':str(target),'candidate_count':plan['candidate_count'],
                      'excluded_count':plan['excluded_count'],'executable':False,
                      'user_approval_status':'not_authorized'},ensure_ascii=False))
    return 0

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    sys.exit(main())
