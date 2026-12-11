# -*- coding: utf-8 -*-
"""Read-only report for 1–3 explicit ADB/local samples; never writes assets."""
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths as P  # noqa: E402
import mumu_strict_adb as adb_adapter  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True, help='exact already-connected serial; never auto-select')
    parser.add_argument('--adb', default=P.MUMU_ADB)
    parser.add_argument('--local-root', default=P.FILES)
    parser.add_argument('paths', nargs='+')
    args = parser.parse_args(argv)
    if not args.adb:
        parser.error('ADB executable unavailable')
    if not 1 <= len(args.paths) <= 3 or len(set(args.paths)) != len(args.paths):
        parser.error('provide 1–3 distinct file paths only')
    remote_root = '/sdcard/Android/data/com.bilibili.azurlane/files'
    try:
        ledger = (Path(P.ROOT) / 'ledger' / 'pruned.json').read_bytes()
        plan = adb_adapter.build_sample_inventory(adb=args.adb, serial=args.device,
                    remote_root=remote_root, local_root=args.local_root,
                    pruned_json=ledger, samples=args.paths)
        report = {'report_type': 'strict_adb_sample_only', 'device': plan['serial'],
                  'scope': plan['scope'], 'scan_complete': False,
                  'executable': False, 'user_approval_status': 'not_authorized',
                  'items': plan['items'],
                  'notice': 'Only the explicit 1–3 named files were hashed; no download, plan approval or write.'}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({'report_type': 'strict_adb_sample_only', 'scope': 'sample',
                          'executable': False, 'error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
