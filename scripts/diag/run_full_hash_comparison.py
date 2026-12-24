# -*- coding: utf-8 -*-
"""Read-only full SHA-256 comparison driver; no download, write, plan or approval.

``--probe`` times hashing of explicitly named paths without enumerating anything.
``--full`` enumerates both sides, then hashes every same-path same-size pair into
a resumable checkpoint. Neither mode downloads, overwrites or produces an
executable plan; the result is comparison evidence only.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths as P  # noqa: E402
import mumu_strict_adb as adb  # noqa: E402
import mumu_strict_hashscan as hs  # noqa: E402

import sys as _ps
_ps.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths as _P
ASSET_ROOT = Path(_P.ROOT)
REMOTE = '/sdcard/Android/data/com.bilibili.azurlane/files'


def _guard_root():
    if Path(P.ROOT).resolve() != ASSET_ROOT.resolve():
        raise RuntimeError(f'asset root mismatch: expected {ASSET_ROOT}, got {P.ROOT}')
    if not P.MUMU_ADB:
        raise RuntimeError('ADB executable unavailable')


def _remote_size(adb_path, serial, rel):
    absolute = REMOTE + '/' + rel
    raw = adb._adb(adb_path, serial, ['shell', f"stat -c %s -- '{absolute}'"], timeout=60)
    text = raw.decode('utf-8', 'strict').strip()
    if not text.isdigit():
        raise RuntimeError(f'cannot read remote size for {rel}: {text!r}')
    return int(text)


def probe(adb_path, serial, paths):
    """Time both-side hashing of explicit paths; no enumeration, no checkpoint."""
    out = []
    for rel in paths:
        # Mirror hashscan's own layout: local root + AssetBundles + the rest.
        target = Path(P.FILES).joinpath('AssetBundles', *rel.split('/')[1:])
        local_size = target.stat().st_size
        remote_size = _remote_size(adb_path, serial, rel)
        started = time.time()
        local = hs._local_hash(P.FILES, rel, local_size)
        local_seconds = time.time() - started
        started = time.time()
        device = hs._remote_hash(adb_path, serial, REMOTE, rel, remote_size)
        device_seconds = time.time() - started
        out.append({'path': rel, 'local_size': local_size, 'device_size': remote_size,
                    'local_seconds': round(local_seconds, 3),
                    'device_seconds': round(device_seconds, 3),
                    'same_digest': local['sha256'] == device['sha256']})
    return out


def full(adb_path, serial, checkpoint, report_path):
    started = time.time()
    remote_paths = adb.enumerate_remote(adb_path, serial, REMOTE)
    local_paths, _, _ = adb.enumerate_local(P.FILES)
    print(f'enumerated remote={len(remote_paths)} local={len(local_paths)} '
          f'in {time.time() - started:.1f}s', flush=True)
    summary = adb.remote_tree_summary(adb_path, serial, REMOTE, batch_size=256)
    if summary['file_count'] != len(remote_paths):
        raise RuntimeError('remote inventory count mismatch')
    print(f'tree summary agrees: {summary["file_count"]} files', flush=True)
    remote_sizes = adb.metadata_remote_sizes(adb_path, serial, REMOTE, remote_paths, batch_size=32)
    local_sizes = adb.enumerate_local_sizes(P.FILES)
    print(f'sizes collected in {time.time() - started:.1f}s total', flush=True)

    def progress(index, total, path):
        elapsed = time.time() - started
        rate = elapsed / index
        print(f'progress {index}/{total} elapsed={elapsed:.0f}s '
              f'eta={rate * (total - index):.0f}s {path}', flush=True)

    report = hs.scan_intersection(
        adb=adb_path, serial=serial, remote_root=REMOTE, local_root=P.FILES,
        remote_paths=remote_paths, local_paths=local_paths,
        remote_sizes=remote_sizes, local_sizes=local_sizes,
        checkpoint_path=checkpoint, max_files=0, progress=progress)
    report['elapsed_seconds'] = round(time.time() - started, 1)
    report['device_serial_scanned'] = serial
    Path(report_path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n',
                                 encoding='utf-8')
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True, help='exact ADB serial; never auto-selected')
    parser.add_argument('--adb', default=P.MUMU_ADB)
    parser.add_argument('--probe', nargs='+', metavar='PATH',
                        help='time hashing of these paths only; no enumeration')
    parser.add_argument('--full', action='store_true',
                        help='hash every same-path same-size pair')
    parser.add_argument('--checkpoint', default=str(Path(P.ROOT) / '.diag' / 'mumu-hash-full.jsonl'))
    parser.add_argument('--report', default=str(Path(P.ROOT) / '.diag' / 'mumu-hash-full-report.json'))
    args = parser.parse_args(argv)
    _guard_root()
    if bool(args.probe) == bool(args.full):
        parser.error('choose exactly one of --probe or --full')
    try:
        if args.probe:
            print(json.dumps(probe(args.adb, args.device, args.probe),
                             ensure_ascii=False, indent=2))
            return 0
        report = full(args.adb, args.device, args.checkpoint, args.report)
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({'error': f'{type(exc).__name__}: {exc}', 'executable': False},
                         ensure_ascii=False), flush=True)
        print('SUMMARY full-hash-comparison FAIL', flush=True)
        return 1
    counts = {}
    for item in report['items']:
        counts[item['classification']] = counts.get(item['classification'], 0) + 1
    print(json.dumps({'complete': report['complete'], 'scope': report['scope'],
                      'candidate_count': report['candidate_count'],
                      'classifications': counts,
                      'elapsed_seconds': report['elapsed_seconds'],
                      'report_sha256': report['report_sha256'],
                      'executable': False}, ensure_ascii=False, indent=2), flush=True)
    print('SUMMARY full-hash-comparison PASS', flush=True)
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
