# -*- coding: utf-8 -*-
"""Refresh specific source files to exact live device bytes (with verification + backup)."""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import mumu_live


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('paths', nargs='+')
    ap.add_argument('--serial', default='')
    args = ap.parse_args()
    device = mumu_live.Device(args.serial, allow_unlisted=bool(args.serial))
    dev, digests = device.snapshot()
    ab = ROOT / 'files/AssetBundles'
    stamp = time.strftime('%Y%m%d_%H%M%S')
    backup_root = ROOT / '.diag' / 'raw-refresh-backup' / stamp
    records = []
    for rel in args.paths:
        rel = rel.strip().removeprefix('AssetBundles/')
        if rel not in dev:
            raise RuntimeError('not in live device manifest: ' + rel)
        dst = ab / rel
        if dst.is_file():
            old = dst.read_bytes()
            if len(old) == dev[rel][0] and hashlib.md5(old).hexdigest() == dev[rel][1]:
                print('already current', rel, flush=True)
                continue
            bk = backup_root / rel
            bk.parent.mkdir(parents=True, exist_ok=True)
            bk.write_bytes(old)
            if hashlib.md5(bk.read_bytes()).hexdigest() != hashlib.md5(old).hexdigest():
                raise RuntimeError('backup verify failed: ' + rel)
        else:
            old = None
            bk = None
        data = device.read('AssetBundles/' + rel, dev[rel][0])
        if len(data) != dev[rel][0] or hashlib.md5(data).hexdigest() != dev[rel][1]:
            raise RuntimeError('device read mismatch: ' + rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + '.rawtmp')
        tmp.write_bytes(data)
        os.replace(tmp, dst)
        records.append({'path': rel, 'backup': str(bk) if bk else None,
                        'old_md5': hashlib.md5(old).hexdigest() if old else None,
                        'new_md5': hashlib.md5(data).hexdigest(), 'size': len(data)})
        print('refreshed', rel, len(data), 'backup', bk, flush=True)
    if records:
        backup_root.mkdir(parents=True, exist_ok=True)
        (backup_root / 'log.json').write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding='utf-8')
    print('RAW_REFRESH_OK count=' + str(len(records)) + ' digests=' + hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()[:12], flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
