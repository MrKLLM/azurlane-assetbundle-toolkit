# -*- coding: utf-8 -*-
"""Construct a non-executable, in-memory plan from 1–3 read-only ADB samples.

This does not enumerate, download, write plans, modify assets, or authorize sync.
The plan digest is not a signature. Missing/inaccessible evidence remains unknown.
"""
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths as P  # noqa: E402
import mumu_safe_plan as safe  # noqa: E402
import mumu_hash_sample as sample  # noqa: E402


def sample_plan(*, device, paths, pruned_json, local_root, remote_root, adb):
    """Return a sample-only plan; caller supplies explicit roots and raw ledger."""
    if not 1 <= len(paths) <= 3 or len(paths) != len(set(paths)):
        raise safe.PlanError('samples must contain 1–3 distinct paths')
    # Validate paths, identity, and ledger before touching the device.
    safe.build_plan(scope='sample', serial=device, remote_root=remote_root,
                    local_root=local_root, pruned_json=pruned_json,
                    observations=[], scan_complete=False)
    for path in paths:
        safe.validate_path(path)
        sample.relative_path(path)  # probe supports AssetBundles only
    observations = []
    for path in paths:
        r = sample.compare_one(path, local_root, remote_root, adb, device)
        if r['classification'] in ('same_bytes', 'different_size', 'same_size_different_bytes'):
            local = {'state': 'present', 'size': r['local_bytes'], 'sha256': r['local_sha256']}
            remote = {'state': 'present', 'size': r['device_bytes'], 'sha256': r['device_sha256']}
        else:
            # Even if a stat suggests absence, the probe lacks complete content
            # evidence; never manufacture a new-file or deletion classification.
            why = r.get('error', r['classification'])
            local = {'state': 'unknown', 'reason': why}
            remote = {'state': 'unknown', 'reason': why}
        observations.append({'path': path, 'device': remote, 'local': local})
    return safe.build_plan(scope='sample', serial=device, remote_root=remote_root,
                           local_root=local_root, pruned_json=pruned_json,
                           observations=observations, scan_complete=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True, help='explicit already-connected ADB serial')
    parser.add_argument('--adb', default=P.MUMU_ADB, help='adb executable')
    parser.add_argument('paths', nargs='+', help='1–3 explicit AssetBundles/ paths')
    args = parser.parse_args(argv)
    if not args.adb:
        parser.error('ADB not found; specify --adb')
    try:
        ledger = (Path(P.ROOT) / 'ledger' / 'pruned.json').read_bytes()
        result = sample_plan(device=args.device, paths=args.paths, pruned_json=ledger,
                             local_root=P.FILES,
                             remote_root='/sdcard/Android/data/com.bilibili.azurlane/files', adb=args.adb)
    except (OSError, safe.PlanError, ValueError) as e:
        print(json.dumps({'error': str(e), 'scope': 'sample', 'executable': False}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result['summary']['unknown'] else 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
