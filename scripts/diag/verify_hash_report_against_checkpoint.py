# -*- coding: utf-8 -*-
"""Verify an explicit hash sample report against its signed-shape JSONL cache.

The record hash protects against accidental mismatch only; it is not a
cryptographic signature or an approval. No ADB, download or write operations.
"""
import argparse
import hashlib
import hmac
import json
import sys
from pathlib import Path


def digest(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode('ascii')).hexdigest()


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkpoint',required=True)
    p.add_argument('--inventory-stamp',required=True)
    p.add_argument('--selection-stamp',required=True)
    p.add_argument('paths',nargs='+')
    a=p.parse_args(argv)
    if not 1 <= len(a.paths) <= 3 or len(a.paths)!=len(set(a.paths)):
        p.error('need 1–3 distinct explicitly named paths')
    path=Path(a.checkpoint)
    raw=path.read_bytes()
    if raw and not raw.endswith(b'\n'):
        print(json.dumps({'ok':False,'error':'truncated checkpoint'}));return 1
    rows=[]
    for line in raw.splitlines():
        row=json.loads(line.decode('ascii'))
        if not isinstance(row,dict):raise ValueError('record is not object')
        record_digest=row.get('record_sha256')
        body={k:v for k,v in row.items() if k!='record_sha256'}
        if not isinstance(record_digest,str) or not hmac.compare_digest(record_digest,digest(body)):
            raise ValueError('record digest mismatch')
        if row.get('inventory_stamp')!=a.inventory_stamp or row.get('selection_stamp')!=a.selection_stamp:
            raise ValueError('record scope mismatch')
        rows.append(row)
    by_path={r['path']:r for r in rows}
    if len(by_path)!=len(rows) or set(by_path)!=set(a.paths):
        raise ValueError('checkpoint path set does not exactly match explicit list')
    out=[]
    for rel in a.paths:
        r=by_path[rel];d=r['device'];l=r['local']
        if (d['size']==l['size'] and d['sha256']!=l['sha256']):kind='same_size_hash_changed'
        elif d['sha256']==l['sha256']:kind='same'
        else:kind='size_changed_hash_changed'
        out.append({'path':rel,'device_size':d['size'],'local_size':l['size'],
                    'device_sha256':d['sha256'],'local_sha256':l['sha256'],'classification':kind})
    print(json.dumps({'scope':'sample','complete':False,'executable':False,
                      'user_approval_status':'not_authorized','items':out},ensure_ascii=False,indent=2))
    return 0


if __name__=='__main__':
    sys.exit(main())
