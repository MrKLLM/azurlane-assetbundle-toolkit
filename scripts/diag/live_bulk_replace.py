# -*- coding: utf-8 -*-
"""Bulk category review/replace through the existing LiveUpdate pipeline.

Usage (typically detached for long runs):
  py -3 -B scripts/diag/live_bulk_replace.py --prefix sharecfgdata/ --prefix scripts \
      --state .diag/live-bulk/config.json

Resume is safe: processed paths (applied or deliberately skipped) are recorded in the
state file; already-applied paths disappear from the next check because the local copy
matches the device manifest. Every applied batch uses the normal LiveUpdate
stage/apply transaction (backups, gallery, batch history).
"""
import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
import mumu_live


def _save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf-8')
    for i in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.05)


def _batch(pending):
    batch, total = [], 0
    for index, row in pending:
        if len(batch) >= mumu_live.MAX_FILES:
            break
        if batch and total + row['size'] > mumu_live.MAX_BYTES:
            break
        batch.append((index, row))
        total += row['size']
    return batch


def _retry(label, fn, attempts=4):
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt >= attempts:
                raise
            print(f'[{label}] transient error attempt {attempt}/{attempts}: '
                  f'{type(exc).__name__}: {exc}; waiting and retrying', flush=True)
            time.sleep(3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--prefix', action='append', required=True,
                    help='category/prefix passed to LiveUpdate.check(prefix=...); repeatable')
    ap.add_argument('--state', required=True, help='state json path (under .diag recommended)')
    ap.add_argument('--serial', default='')
    ap.add_argument('--scope', default='different',
                    choices=list(mumu_live.CHANGED_SCOPES))
    ap.add_argument('--keep-pixels', action='store_true',
                    help='do not skip texture-pixels-only packages')
    ap.add_argument('--allow-config-baseline', action='store_true',
                    help='allow listed config sources to replace local copies that differ from old history')
    ap.add_argument('--skip-prefix', action='append', default=[],
                    help='path prefixes to exclude even if returned by check')
    args = ap.parse_args()

    state_path = Path(args.state)
    if not state_path.is_absolute():
        state_path = ROOT / state_path
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding='utf-8'))
    else:
        state = {'version': 1, 'prefixes': {}}
    skip_prefix = tuple(p for p in args.skip_prefix if p)
    device_factory = mumu_live.Device
    if args.serial:
        def device_factory(serial=''):
            return mumu_live.Device(serial or args.serial, allow_unlisted=True)
    live = mumu_live.LiveUpdate(ROOT, device_factory=device_factory,
                                allow_config_baseline=args.allow_config_baseline)
    try:
        for prefix in args.prefix:
            rec = state['prefixes'].setdefault(
                prefix, {'done': False, 'processed': [], 'batches': []})
            if rec.get('done'):
                print(f'[{prefix}] already done in state', flush=True)
                continue
            done = set(rec.get('processed', []))
            while True:
                scan = None
                for attempt in range(1, 5):
                    try:
                        scan = live.check(serial=args.serial, prefix=prefix, changed=True,
                                          scope=args.scope)
                        rows = scan['rows']
                        pending = [(i, r) for i, r in enumerate(rows)
                                   if r['path'] not in done
                                   and not (skip_prefix and r['path'].startswith(skip_prefix))]
                        if not pending:
                            plan = None
                            break
                        batch = _batch(pending)
                        selected = [index for index, _ in batch]
                        plan = live.stage(scan['scan_id'], selected,
                                          skip_pixels=not args.keep_pixels)
                        break
                    except Exception as exc:
                        if attempt >= 4:
                            raise
                        print(f'[{prefix}] transient check/stage error attempt {attempt}/4: '
                              f'{type(exc).__name__}: {exc}; retrying after re-check', flush=True)
                        live.clear()
                        time.sleep(3)
                print(f'[{prefix}] check rows={len(rows)} pending={len(pending)} '
                      f'counts={json.dumps(scan.get("counts", {}), ensure_ascii=False)}',
                      flush=True)
                if not pending:
                    rec['done'] = True
                    _save(state_path, state)
                    break
                paths = plan.get('paths') or []
                outcomes = plan.get('outcomes') or {}
                applied = None
                if paths:
                    applied = live.apply(plan['plan_id'], plan['token'],
                                         plan['plan_id'][:8])
                batch_paths = [row['path'] for _, row in batch]
                done.update(batch_paths)
                rec['processed'] = sorted(done)
                rec['batches'].append({
                    'at': time.strftime('%Y-%m-%d %H:%M:%S'),
                    'plan_id': plan.get('plan_id'),
                    'selected': len(batch),
                    'applied': applied['count'] if applied else 0,
                    'gallery_count': applied['gallery_count'] if applied else 0,
                    'paths': paths,
                    'outcomes': outcomes,
                    'skipped': plan.get('skipped') or [],
                })
                _save(state_path, state)
                print(f'[{prefix}] batch selected={len(batch)} '
                      f'applied={applied["count"] if applied else 0} '
                      f'gallery={applied["gallery_count"] if applied else 0} '
                      f'outcomes={dict(Counter(outcomes.values()))}', flush=True)
                # All pending rows of this prefix were in this batch: no need to
                # re-check the whole device manifest just to discover pending=0.
                if len(batch) == len(pending):
                    rec['done'] = True
                    _save(state_path, state)
                    break
    finally:
        live.clear()

    summary = {}
    for p in args.prefix:
        batches = state['prefixes'][p].get('batches', [])
        counts = Counter()
        for b in batches:
            counts.update((b.get('outcomes') or {}).values())
        summary[p] = {
            'done': state['prefixes'][p].get('done', False),
            'batches': len(batches),
            'applied': sum(b['applied'] for b in batches),
            'gallery': sum(b['gallery_count'] for b in batches),
            'outcomes': dict(counts),
        }
    print('BULK_SUMMARY ' + json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
