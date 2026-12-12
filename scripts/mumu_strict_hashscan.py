# -*- coding: utf-8 -*-
"""Read-only, resumable full SHA-256 comparison for exact path intersections.

This tool reads bytes only. It never downloads, writes, approves or creates an
executable update plan. Its JSONL checkpoint is an evidence cache, not a signed
inventory or authorization. A complete report still requires independent
inventory/count checks and human review.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shlex
from pathlib import Path
from typing import Any, Callable

import mumu_strict_adb as adb_adapter
import mumu_strict_inventory as strict


class HashScanError(RuntimeError):
    pass


_SHA = re.compile(r'^[0-9a-f]{64}$')


def _jsonl_load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    if path.is_symlink() or not path.is_file():
        raise HashScanError('checkpoint must be a regular non-symlink file')
    raw = path.read_bytes()
    if raw and not raw.endswith(b'\n'):
        raise HashScanError('checkpoint has a truncated final record')
    rows = []
    for number, line in enumerate(raw.splitlines(), 1):
        try:
            row = json.loads(line.decode('ascii'))
        except (UnicodeError, ValueError) as exc:
            raise HashScanError(f'checkpoint record {number} is invalid JSON') from exc
        if not isinstance(row, dict):
            raise HashScanError(f'checkpoint record {number} is not an object')
        rows.append(row)
    return rows


def _checkpoint_record(row: dict) -> dict:
    body = {k:v for k,v in row.items() if k != 'record_sha256'}
    digest = hashlib.sha256(json.dumps(body,ensure_ascii=True,sort_keys=True,separators=(',',':')).encode('ascii')).hexdigest()
    return {**body,'record_sha256':digest}


def _append_fsync(path: Path, row: dict) -> None:
    row = _checkpoint_record(row)
    payload = json.dumps(row, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('ascii') + b'\n'
    with path.open('ab') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def _local_hash(local_root: str, rel: str, expected_size: int) -> dict:
    root = Path(local_root) / 'AssetBundles'
    parts = strict._path(rel).split('/')[1:]
    path = root.joinpath(*parts)
    if path.is_symlink() or not path.is_file():
        raise HashScanError(f'local target is not a regular file: {rel}')
    before = path.stat()
    if before.st_size != expected_size:
        raise HashScanError(f'local size drift before hashing: {rel}')
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    after = path.stat()
    sig_before = (before.st_size, before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns)
    sig_after = (after.st_size, after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns)
    if sig_before != sig_after:
        raise HashScanError(f'local file changed during hashing: {rel}')
    return {'size': after.st_size, 'sha256': h.hexdigest(),
            'signature': list(sig_after)}


def _remote_hash(adb: str, serial: str, remote_root: str, rel: str, expected_size: int) -> dict:
    absolute = remote_root.rstrip('/') + '/' + strict._path(rel)
    q = shlex.quote(absolute)
    def stat_file():
        command = (f"if [ -L {q} ]; then echo __LINK__; exit 31; fi; "
                   f"stat -c '%F|%s|%i|%y|%z|%n' -- {q}")
        raw = adb_adapter._adb(adb, serial, ['shell', command], timeout=60)
        try:
            text = raw.decode('utf-8', 'strict').strip()
        except UnicodeError as exc:
            raise HashScanError('remote stat response not UTF-8') from exc
        fields = text.split('|', 5)
        if (len(fields) != 6 or fields[0] not in ('regular file', 'regular empty file')
                or not fields[1].isdigit() or not fields[2].isdigit() or fields[5] != absolute):
            raise HashScanError(f'invalid remote stat for {rel}')
        return (int(fields[1]), fields[2], fields[3], fields[4])
    before = stat_file()
    if before[0] != expected_size:
        raise HashScanError(f'remote size drift before hashing: {rel}')
    raw = adb_adapter._adb(adb, serial, ['shell', f'sha256sum -- {q}'], timeout=300)
    match = adb_adapter._SHA_LINE.fullmatch(raw.rstrip(b'\r\n'))
    if not match:
        raise HashScanError(f'invalid remote sha256sum for {rel}')
    try:
        path_echo = match.group(2).decode('utf-8', 'strict')
    except UnicodeError as exc:
        raise HashScanError('remote hash path not UTF-8') from exc
    if path_echo != absolute:
        raise HashScanError(f'remote hash path mismatch for {rel}')
    after = stat_file()
    if before != after:
        raise HashScanError(f'remote file changed during hashing: {rel}')
    return {'size': after[0], 'sha256': match.group(1).decode('ascii').lower(),
            'signature': list(after)}


def scan_intersection(*, adb: str, serial: str, remote_root: str, local_root: str,
                      remote_paths: list[str], local_paths: list[str],
                      remote_sizes: dict[str, int], local_sizes: dict[str, int],
                      checkpoint_path: str, max_files: int = 0,
                      sample_paths: list[str] | None = None,
                      explicit_paths: list[str] | None = None,
                      progress: Callable[[int, int, str], None] | None = None,
                      remote_reader: Callable[..., dict] | None = None,
                      local_reader: Callable[..., dict] | None = None) -> dict:
    """Hash every same-path same-size pair or a strictly bounded first N.

    Caller must provide fresh independently collected paths/sizes. A positive
    ``max_files`` enforces sample mode and marks complete=false. Checkpoint rows
    are revalidated against size metadata and signatures before reuse. This
    function has no plan/apply/write access.
    """
    rpaths = sorted(strict._path(x) for x in remote_paths)
    lpaths = sorted(strict._path(x) for x in local_paths)
    if len(rpaths) != len(set(rpaths)) or len(lpaths) != len(set(lpaths)):
        raise HashScanError('duplicate path in scan inventory')
    if set(remote_sizes) != set(rpaths) or set(local_sizes) != set(lpaths):
        raise HashScanError('independent size maps do not exactly match path inventories')
    if type(max_files) is not int or max_files < 0:
        raise HashScanError('max_files must be a nonnegative integer')
    same_size_candidates = sorted(p for p in set(rpaths) & set(lpaths)
                                  if type(remote_sizes[p]) is int and type(local_sizes[p]) is int
                                  and remote_sizes[p] == local_sizes[p])
    candidates = same_size_candidates
    full_candidate_count = len(same_size_candidates)
    full_intersection_count = len(set(rpaths) & set(lpaths))
    scan_kind = 'full'
    if sample_paths is not None and explicit_paths is not None:
        raise HashScanError('provide either same-size sample_paths or explicit_paths, not both')
    if sample_paths is not None:
        if not isinstance(sample_paths, list) or not 1 <= len(sample_paths) <= 3:
            raise HashScanError('sample_paths must explicitly name 1–3 distinct paths')
        selected = [strict._path(p) for p in sample_paths]
        if len(selected) != len(set(selected)) or not set(selected) <= set(candidates):
            raise HashScanError('sample path is duplicate or is not a same-path same-size candidate')
        if max_files not in (0, len(selected)):
            raise HashScanError('max_files conflicts with explicit sample paths')
        candidates = sorted(selected)
        max_files = len(selected)
        scan_kind = 'sample'
    elif explicit_paths is not None:
        if not isinstance(explicit_paths, list) or not 1 <= len(explicit_paths) <= 3:
            raise HashScanError('explicit_paths must name 1–3 paths')
        selected = [strict._path(p) for p in explicit_paths]
        if len(selected) != len(set(selected)):
            raise HashScanError('explicit sample paths cannot be duplicated')
        eligible = set(rpaths) & set(lpaths)
        if not set(selected) <= eligible:
            raise HashScanError('explicit sample path must exist on both sides')
        if any(type(remote_sizes[p]) is not int or type(local_sizes[p]) is not int for p in selected):
            raise HashScanError('explicit sample paths need verified integer size evidence')
        candidates = sorted(selected)
        max_files = len(selected)
        scan_kind = 'sample'
    elif max_files:
        raise HashScanError('bounded scans require explicit paths; refusing implicit prefix samples')
    else:
        max_files = 0
    checkpoint = Path(checkpoint_path)
    if checkpoint.exists():
        if checkpoint.is_symlink() or not checkpoint.is_file():
            raise HashScanError('checkpoint must be a regular non-symlink file')
    else:
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
    previous = _jsonl_load(checkpoint)
    inventory_stamp = _digest_report({'remote_paths': rpaths, 'local_paths': lpaths,
                                      'remote_sizes': remote_sizes, 'local_sizes': local_sizes})
    selection_stamp = _digest_report({'scan_kind': scan_kind, 'selected_paths': candidates})
    cache = {}
    for row in previous:
        if set(row) != {'inventory_stamp', 'selection_stamp', 'path', 'device', 'local', 'record_sha256'}:
            raise HashScanError('invalid checkpoint record shape')
        expected_record = _checkpoint_record({k:v for k,v in row.items() if k != 'record_sha256'})
        if not hmac.compare_digest(str(row['record_sha256']), expected_record['record_sha256']):
            raise HashScanError('checkpoint record digest mismatch')
        if row['inventory_stamp'] != inventory_stamp or row.get('selection_stamp') != selection_stamp:
            raise HashScanError('checkpoint belongs to a different inventory or selected-path scope')
        path = strict._path(row['path'])
        if path in cache or path not in candidates:
            raise HashScanError('checkpoint path duplicate or not in current candidate set')
        device, local = row['device'], row['local']
        if (not isinstance(device, dict) or set(device) != {'size', 'sha256', 'signature'}
                or device['size'] != remote_sizes[path] or not isinstance(device['sha256'], str)
                or not _SHA.fullmatch(device['sha256']) or not isinstance(device['signature'],list)):
            raise HashScanError('checkpoint remote evidence mismatch')
        if (not isinstance(local, dict) or set(local) != {'size', 'sha256', 'signature'}
                or local['size'] != local_sizes[path] or not isinstance(local['sha256'], str)
                or not _SHA.fullmatch(local['sha256']) or not isinstance(local['signature'],list)):
            raise HashScanError('checkpoint local evidence mismatch')
        cache[path] = row
    total = len(candidates)
    for index, path in enumerate(candidates, 1):
        if path not in cache:
            device = (remote_reader(adb, serial, remote_root, path, remote_sizes[path]) if remote_reader
                      else _remote_hash(adb, serial, remote_root, path, remote_sizes[path]))
            local = (local_reader(local_root, path, local_sizes[path]) if local_reader
                     else _local_hash(local_root, path, local_sizes[path]))
            if (not isinstance(device, dict) or not isinstance(local, dict)
                    or device.get('size') != remote_sizes[path] or local.get('size') != local_sizes[path]
                    or not isinstance(device.get('sha256'), str) or not isinstance(local.get('sha256'), str)
                    or not _SHA.fullmatch(device['sha256']) or not _SHA.fullmatch(local['sha256'])
                    or not isinstance(device.get('signature'), list)
                    or not isinstance(local.get('signature'), list)):
                raise HashScanError(f'hash evidence invalid for {path}')
            row = {'inventory_stamp': inventory_stamp, 'selection_stamp': selection_stamp,
                   'path': path, 'device': device, 'local': local}
            _append_fsync(checkpoint, row)
            cache[path] = row
        if progress and (index % 100 == 0 or index == total):
            progress(index, total, path)
    items = []
    for path in candidates:
        row = cache[path]
        same_size = remote_sizes[path] == local_sizes[path]
        if row['device']['size'] != remote_sizes[path] or row['local']['size'] != local_sizes[path]:
            raise HashScanError(f'hash evidence size no longer matches inventory: {path}')
        same_digest = hmac.compare_digest(row['device']['sha256'], row['local']['sha256'])
        if same_digest and not same_size:
            raise HashScanError(f'same SHA-256 but different byte sizes: {path}')
        if same_digest:
            classification = 'same'
        elif same_size:
            classification = 'same_size_hash_changed'
        else:
            classification = 'size_changed_hash_changed'
        items.append({'path': path, 'classification': classification,
                      'device_size': row['device']['size'], 'local_size': row['local']['size'],
                      'device_sha256': row['device']['sha256'],
                      'local_sha256': row['local']['sha256']})
    # Keep same-size eligible pair count separate from actual compared paths;
    # explicit sample mode can include different-size paths.
    compared_count = len(items)
    if [row['path'] for row in items] != candidates or len(items) != len(candidates):
        raise HashScanError('hash report does not exactly cover selected path scope')
    if scan_kind == 'sample' and explicit_paths is not None:
        expected_paths = sorted(strict._path(p) for p in explicit_paths)
        if [row['path'] for row in items] != expected_paths:
            raise HashScanError('hash report paths differ from exact explicit sample list')
    body = {'scope': 'sample' if scan_kind == 'sample' else 'hash_audit',
            'complete': bool(scan_kind == 'full' and len(candidates) == full_candidate_count
                             and full_candidate_count == full_intersection_count),
            'candidate_count': compared_count, 'same_size_candidate_count': full_candidate_count,
            'full_same_path_count': full_intersection_count,
            'items': items, 'executable': False,
            'notice': 'Read-only SHA-256 comparison evidence; no approval, download or write authority.'}
    body['report_sha256'] = _digest_report(body)
    return body


def _digest_report(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, ensure_ascii=True, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode('ascii')).hexdigest()
