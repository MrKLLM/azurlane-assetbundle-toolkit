# -*- coding: utf-8 -*-
"""Read-only cross-check: NUL path list vs bounded independent file-size batches.

No hashes for all files, no plan output, no asset writes. A result is a
consistency check, not proof that Android's filesystem walk omitted nothing.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths as P  # noqa: E402
import mumu_strict_adb as adapter  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True, help='exact already-connected serial')
    parser.add_argument('--adb', default=P.MUMU_ADB)
    parser.add_argument('--local-root', default=P.FILES)
    parser.add_argument('--batch-size', type=int, choices=[256], default=256)
    args = parser.parse_args(argv)
    remote_root = '/sdcard/Android/data/com.bilibili.azurlane/files'
    try:
        names_a = adapter.enumerate_remote(args.adb, args.device, remote_root)
        names_b = adapter.enumerate_remote(args.adb, args.device, remote_root)
        if names_a != names_b:
            raise adapter.AdbInventoryError('remote path inventory drifted between passes')
        # Device-side NUL/xargs stat summary is an independent bounded second
        # channel. It must match the path-list count before any success report.
        summary = adapter.remote_tree_summary(args.adb, args.device, remote_root,
                                              batch_size=args.batch_size)
        if summary['file_count'] != len(names_a):
            raise adapter.AdbInventoryError('device summary count differs from enumerated path count')
        # Re-list after metadata checks so mutations during the independent pass
        # are detected. This still does not provide an atomic filesystem snapshot.
        names_c = adapter.enumerate_remote(args.adb, args.device, remote_root)
        if names_c != names_a:
            raise adapter.AdbInventoryError('remote path inventory drifted during size check')
        local_a, _, _ = adapter.enumerate_local(args.local_root)
        local_sizes_a = adapter.enumerate_local_sizes(args.local_root)
        local_b, _, _ = adapter.enumerate_local(args.local_root)
        local_sizes_b = adapter.enumerate_local_sizes(args.local_root)
        if (local_a != local_b or set(local_sizes_a) != set(local_a)
                or local_sizes_a != local_sizes_b):
            raise adapter.AdbInventoryError('local path/size inventory drifted between passes')
        result = {'device': args.device, 'remote_entries': len(names_a),
                  'remote_path_sha256': hashlib.sha256('\n'.join(names_a).encode('utf-8')).hexdigest(),
                  'remote_size_entries': summary['file_count'], 'remote_total_bytes': summary['size_total'],
                  'local_entries': len(local_a),
                  'local_size_entries': len(local_sizes_a),
                  'local_only': len(set(local_a) - set(names_a)),
                  'device_only': len(set(names_a) - set(local_a)),
                  'notice': 'Read-only path/size consistency evidence only; not a content hash inventory, unique device proof, approval or executable update plan.'}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({'complete': False, 'executable': False,
                          'error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
