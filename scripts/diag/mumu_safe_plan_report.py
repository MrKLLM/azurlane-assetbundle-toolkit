# -*- coding: utf-8 -*-
"""Print a clearly non-executable report for up to three read-only samples.

No bulk enumeration, download, plan-file write, backup, or asset modification.
The report is informational only: its SHA-256 plan_id is not a signature and
cannot authorize execution.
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


def _sample_plan(*, device, paths, pruned_json, local_root, remote_root, adb):
    if not 1 <= len(paths) <= 3 or len(paths) != len(set(paths)):
        raise safe.PlanError('samples must be one to three distinct paths')
    # Validate device/roots and the raw pruning ledger before any ADB read.
    safe.build_plan(scope='sample', serial=device, remote_root=remote_root,
                    local_root=local_root, pruned_json=pruned_json,
                    observations=[], scan_complete=False)
    observations = []
    for path in paths:
        safe.validate_path(path)
        sample.relative_path(path)
        record = sample.compare_one(path, local_root, remote_root, adb, device)
        if record['classification'] in ('same_bytes', 'different_size', 'same_size_different_bytes'):
            local_state = {'state':'present', 'size':record['local_bytes'], 'sha256':record['local_sha256']}
            device_state = {'state':'present', 'size':record['device_bytes'], 'sha256':record['device_sha256']}
        else:
            raise safe.PlanError(f'sample evidence incomplete; no report emitted: {path}: '
                                 f'{record.get("error", record["classification"])}')
        observations.append({'path':path, 'device':device_state, 'local':local_state})
    return safe.build_plan(scope='sample', serial=device, remote_root=remote_root,
                           local_root=local_root, pruned_json=pruned_json,
                           observations=observations, scan_complete=False)


def make_report(*, device, paths, adb, ledger_bytes, local_root, remote_root):
    plan = _sample_plan(device=device, paths=paths, pruned_json=ledger_bytes,
                        local_root=local_root, remote_root=remote_root, adb=adb)
    # Self-consistency only: rebuild from the report's own items and context.
    # Passing the report's own id as an "approved" id would be self-authorization,
    # so this must never be reported as verification against a user decision.
    safe.rebuild_and_compare(plan, serial=device, remote_root=remote_root,
                             local_root=local_root, pruned_json=ledger_bytes)
    categories = {}
    exclusion_reasons = {}
    for item in plan['items']:
        if item['classification'] in ('unknown', 'excluded'):
            categories[item['classification']] = categories.get(item['classification'], 0) + 1
        for reason in item['exclusion_reasons']:
            exclusion_reasons[reason] = exclusion_reasons.get(reason, 0) + 1
    excluded_categories = {'dorm3d': 'always', 'char': 'when local file is absent',
                           'island': 'when local file is absent', 'ui': 'when local file is absent'}
    return {'report_type': 'sample_only', 'plan_id': plan['plan_id'],
            'scope': plan['scope'], 'device': plan['serial'],
            'summary': plan['summary'], 'eligible_action_count': plan['eligible_action_count'],
            'excluded_or_unknown': categories,
            'exclusion_reasons': exclusion_reasons,
            'pruned_ledger_verified': True,
            'verification': 'self_consistency_only',
            'approval_verified': False,
            'pruned_ledger_sha256': plan['pruned_sha256'],
            'default_excluded_categories': excluded_categories,
            'items': [{'path': item['path'], 'classification': item['classification'],
                       'exclusion_reasons': item['exclusion_reasons'],
                       'local_bytes': item['local'].get('size'),
                       'device_bytes': item['device'].get('size')}
                      for item in plan['items']],
            'executable': False,
            'user_approval_status': 'not_authorized',
            'notice': 'This is a 1–3 file read-only sample, not a complete scan, not an approval, and not a sync command.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True, help='already connected exact ADB serial')
    parser.add_argument('--adb', default=P.MUMU_ADB)
    parser.add_argument('--local-root', default=P.FILES,
                        help='read-only local bundle root (default: current worktree files/)')
    parser.add_argument('paths', nargs='+')
    args = parser.parse_args(argv)
    if not args.adb:
        parser.error('ADB executable unavailable')
    if not 1 <= len(args.paths) <= 3 or len(args.paths) != len(set(args.paths)):
        parser.error('specify 1–3 distinct files only')
    try:
        raw_ledger = (Path(P.ROOT) / 'ledger' / 'pruned.json').read_bytes()
        report = make_report(device=args.device, paths=args.paths, adb=args.adb,
                             ledger_bytes=raw_ledger, local_root=args.local_root,
                             remote_root='/sdcard/Android/data/com.bilibili.azurlane/files')
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({'report_type': 'sample_only', 'executable': False,
                          'error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['summary']['unknown'] == 0 else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
