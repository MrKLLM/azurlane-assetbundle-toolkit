# -*- coding: utf-8 -*-
"""Build Output/cab_aliases.json for mixed old/new source packages.

After semantic review, unchanged packages may keep old raw bytes while changed/new
packages were replaced with the device version. Unity PPtr externals reference the
device CAB hash of a dependency; the old local dependency file still has its old CAB.
Fetch only the referenced dependency packages from the live device manifest, read their
device CAB names, and write a read-only alias map CAB -> bundle name. No source files are
modified.
"""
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
import compose_paintings_v2 as C


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--serial', default='')
    ap.add_argument('--out', default='Output/cab_aliases.json')
    ap.add_argument('--cache-dir', default='Output/device_deps')
    ap.add_argument('--categories', default='painting,spinepainting')
    args = ap.parse_args()
    device = mumu_live.Device(args.serial)
    dev, digests = device.snapshot()
    ab = ROOT / 'files/AssetBundles'
    manifest = json.loads((ROOT / 'Output/dependency_manifest.json').read_text(encoding='utf-8'))
    cats = [x.strip().strip('/') for x in args.categories.split(',') if x.strip()]
    currents = []
    for cat in cats:
        d = ab / cat
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if not p.is_file():
                continue
            rel = p.relative_to(ab).as_posix()
            if rel in dev and p.stat().st_size == dev[rel][0] \
                    and hashlib.md5(p.read_bytes()).hexdigest() == dev[rel][1]:
                currents.append(rel)
    need = set()
    for rel in currents:
        for dep in manifest.get(rel, {}).get('deps', []):
            if dep == 'custom_builtin' or dep not in dev:
                continue
            dp = ab / dep
            if dp.is_file() and dp.stat().st_size == dev[dep][0] \
                    and hashlib.md5(dp.read_bytes()).hexdigest() == dev[dep][1]:
                continue
            need.add(dep)
    print(f'current packages={len(currents)} device deps to inspect={len(need)} '

          f'bytes={sum(dev[d][0] for d in need)}', flush=True)
    aliases = {}
    cache_dir = ROOT / args.cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)
    if (ROOT / args.out).is_file():
        old = json.loads((ROOT / args.out).read_text(encoding='utf-8'))
        aliases.update(old.get('aliases') or {})
    for i, dep in enumerate(sorted(need), 1):
        data = device.read('AssetBundles/' + dep, dev[dep][0])
        if len(data) != dev[dep][0] or hashlib.md5(data).hexdigest() != dev[dep][1]:
            raise RuntimeError('device package mismatch: ' + dep)
        try:
            env = C.UnityPy.load(data)
            cabs = C.cab_names(env)
            cache_path = cache_dir / dep
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            if not cache_path.is_file() or hashlib.md5(cache_path.read_bytes()).hexdigest() != dev[dep][1]:
                cache_path.write_bytes(data)
        except Exception as exc:
            print(f'  ! {dep}: cannot read CAB ({type(exc).__name__}: {exc})', flush=True)
            continue
        for cab in cabs:
            aliases[cab] = dep
        print(f'  [{i}/{len(need)}] {dep} -> {cabs}', flush=True)
    doc = {'schema': 1, 'generated_at': time.strftime('%Y-%m-%d %H:%M:%S'),
           'note': 'Device CAB name -> local bundle name alias map for mixed old/new raw packages; no source writes.',
           'manifest_digests': digests, 'device_current': sorted(currents),
           'cache_dir': str(cache_dir.relative_to(ROOT)).replace(os.sep, '/'),
           'aliases': dict(sorted(aliases.items()))}
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'CAB_ALIAS_OK aliases={len(aliases)} out={out}', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
