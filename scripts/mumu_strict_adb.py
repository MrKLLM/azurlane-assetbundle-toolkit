# -*- coding: utf-8 -*-
"""Read-only MuMu ADB adapter for strict inventory evidence.

Requires an explicit, already-connected serial. Never connects, pulls, writes,
creates plans or executes updates. Its recursive enumerator uses NUL-delimited
find output and an explicit terminator, rejecting any inability to prove a full
listing. Hashing is optional and reads each file through device-side sha256sum.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Iterable

import mumu_strict_inventory as strict


class AdbInventoryError(RuntimeError):
    pass


_ALLOWED_SERIAL = re.compile(r'^[A-Za-z0-9._:-]{1,256}$')
_SHA_LINE = re.compile(rb'^([0-9a-fA-F]{64})[ \t]+\*?(.*)$')
_SENTINEL = b'__DSH_INVENTORY_COMPLETE__'


def _adb(adb: str, serial: str, args: list[str], *, timeout: int = 180) -> bytes:
    if not isinstance(serial, str) or not _ALLOWED_SERIAL.fullmatch(serial):
        raise AdbInventoryError('an exact, safe device serial is mandatory')
    try:
        proc = subprocess.run([adb, '-s', serial, *args], capture_output=True,
                              timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AdbInventoryError(f'ADB command failed: {exc}') from exc
    if proc.returncode != 0:
        raise AdbInventoryError(f'ADB command rc={proc.returncode}: {proc.stderr[:300]!r}')
    if proc.stderr.strip():
        raise AdbInventoryError(f'ADB command emitted stderr: {proc.stderr[:300]!r}')
    return proc.stdout


def device_identity(adb: str, serial: str, remote_root: str) -> dict:
    """Read identity fields, but do not claim they prove a unique physical device."""
    if not _ALLOWED_SERIAL.fullmatch(serial):
        raise AdbInventoryError('an exact serial is mandatory')
    shell = ("set -e; printf 'fingerprint='; getprop ro.build.fingerprint; "
             "printf 'android_id='; settings get secure android_id; "
             "printf 'version='; cat " + shlex.quote(remote_root.rstrip('/') + '/version.txt'))
    raw = _adb(adb, serial, ['shell', shell], timeout=30)
    try:
        text = raw.decode('utf-8', 'strict')
    except UnicodeError as exc:
        raise AdbInventoryError('device identity response is not UTF-8') from exc
    values = {}
    for line in text.splitlines():
        if '=' not in line:
            raise AdbInventoryError('malformed device identity response')
        key, value = line.split('=', 1)
        if key in values or not value:
            raise AdbInventoryError('duplicate or empty device identity field')
        values[key] = value
    if set(values) != {'fingerprint', 'android_id', 'version'}:
        raise AdbInventoryError('device identity fields incomplete')
    return {'serial': serial, 'fingerprint': values['fingerprint'],
            'android_id_sha256': hashlib.sha256(values['android_id'].encode('utf-8')).hexdigest(),
            'game_version': values['version'],
            'identity_is_unique': False}


def _decode_find(raw: bytes, root: str) -> list[str]:
    if not isinstance(raw, bytes) or not raw.endswith(b'\0' + _SENTINEL + b'\0'):
        raise AdbInventoryError('NUL listing terminator missing; possible output truncation')
    chunks = raw.split(b'\0')
    if len(chunks) < 3 or chunks[-2:] != [_SENTINEL, b'']:
        raise AdbInventoryError('invalid listing terminator framing')
    payload = chunks[:-2]
    if payload and payload[-1] == b'':
        payload = payload[:-1]
    if any(not item for item in payload):
        raise AdbInventoryError('empty path in NUL-delimited listing')
    root_bytes = root.encode('utf-8', 'strict').rstrip(b'/') + b'/'
    paths = []
    for item in payload:
        if not item.startswith(root_bytes):
            raise AdbInventoryError('enumeration returned a path outside requested root')
        rel_bytes = item[len(root_bytes):]
        try:
            rel = rel_bytes.decode('utf-8', 'strict')
        except UnicodeError as exc:
            raise AdbInventoryError('device filename is not valid UTF-8') from exc
        try:
            paths.append(strict._path('AssetBundles/' + rel))
        except strict.InventoryError as exc:
            raise AdbInventoryError(f'unsafe path in device enumeration: {exc}') from exc
    if len(paths) != len(set(paths)):
        raise AdbInventoryError('device returned duplicate paths')
    return sorted(paths)


def enumerate_remote(adb: str, serial: str, remote_root: str) -> list[str]:
    if not isinstance(remote_root, str) or not remote_root.startswith('/') or "'" in remote_root:
        raise AdbInventoryError('unsafe exact remote root')
    root = remote_root.rstrip('/') + '/AssetBundles'
    # Android toybox find is NUL-delimited. A marker confirms the shell command
    # reached its end; shell set -e propagates find errors. No output cap bypass.
    command = ("set -e; test -d " + shlex.quote(root) + "; "
               "find " + shlex.quote(root) + " -type f -printf '%p\\0'; "
               "printf '\\0" + _SENTINEL.decode('ascii') + "\\0'")
    raw = _adb(adb, serial, ['exec-out', 'sh', '-c', command], timeout=300)
    return _decode_find(raw, root)


def _stat_one(adb: str, serial: str, remote_root: str, rel: str) -> dict:
    safe_rel = strict._path(rel)
    absolute = remote_root.rstrip('/') + '/' + safe_rel
    q = shlex.quote(absolute)
    # Reject symlinks explicitly. GNU/toybox stat output is newline framed;
    # any newline in a name will make the parsed path mismatch and fail closed.
    command = (f"if [ -L {q} ]; then echo __LINK__; exit 31; fi; "
               f"stat -c '%F|%s|%n' -- {q}")
    raw = _adb(adb, serial, ['shell', command], timeout=45)
    try:
        lines = raw.decode('utf-8', 'strict').splitlines()
    except UnicodeError as exc:
        raise AdbInventoryError('stat output is not UTF-8') from exc
    if len(lines) != 1:
        raise AdbInventoryError(f'ambiguous stat output for {rel}')
    fields = lines[0].split('|', 2)
    if len(fields) != 3 or fields[0] not in ('regular file', 'regular empty file') or not fields[1].isdigit():
        raise AdbInventoryError(f'not a regular file or invalid stat for {rel}')
    if fields[2] != absolute:
        raise AdbInventoryError(f'stat path mismatch for {rel}')
    digest_raw = _adb(adb, serial, ['shell', f'sha256sum -- {q}'], timeout=300)
    match = _SHA_LINE.fullmatch(digest_raw.rstrip(b'\r\n'))
    if not match:
        raise AdbInventoryError(f'invalid SHA-256 output for {rel}')
    try:
        reported = match.group(2).decode('utf-8', 'strict')
    except UnicodeError as exc:
        raise AdbInventoryError('hash filename is not UTF-8') from exc
    if reported != absolute:
        raise AdbInventoryError(f'hash path mismatch for {rel}')
    return {'size': int(fields[1]), 'sha256': match.group(1).decode('ascii').lower()}


def metadata_remote(adb: str, serial: str, remote_root: str, paths: Iterable[str]) -> dict:
    result = {}
    for path in paths:
        if path in result:
            raise AdbInventoryError('duplicate requested path')
        result[path] = _stat_one(adb, serial, remote_root, path)
    return result


def enumerate_local(local_root: str) -> tuple[list[str], dict[str, dict], dict[str, tuple]]:
    root = Path(local_root)
    bundle_root = root / 'AssetBundles'
    if not bundle_root.is_dir() or bundle_root.is_symlink():
        raise AdbInventoryError('local AssetBundles root unavailable or symlinked')
    found = []
    meta = {}
    signatures = {}
    def onerror(exc):
        raise exc
    for parent, dirs, files in os.walk(bundle_root, topdown=True, followlinks=False, onerror=onerror):
        parent_path = Path(parent)
        for name in list(dirs):
            path = parent_path / name
            if path.is_symlink() or (hasattr(os.path, 'isjunction') and os.path.isjunction(path)):
                raise AdbInventoryError('local symlink/junction directory rejected')
        for name in files:
            path = parent_path / name
            rel = 'AssetBundles/' + path.relative_to(bundle_root).as_posix()
            rel = strict._path(rel)
            if path.is_symlink() or not path.is_file() or rel in meta:
                raise AdbInventoryError('local non-regular file, link or duplicate path')
            before = path.stat()
            h = hashlib.sha256()
            with path.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    h.update(chunk)
            after = path.stat()
            sig = (after.st_size, after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns)
            if (before.st_size, before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns) != sig:
                raise AdbInventoryError(f'local file changed while hashing: {rel}')
            found.append(rel)
            meta[rel] = {'size': after.st_size, 'sha256': h.hexdigest()}
            signatures[rel] = sig
    return sorted(found), meta, signatures


def build_sample_inventory(*, adb: str, serial: str, remote_root: str, local_root: str,
                           pruned_json: str | bytes, samples: list[str]) -> dict:
    """Read only up to three named files, with two observations per side."""
    if not isinstance(samples, list) or not 1 <= len(samples) <= 3 or len(set(samples)) != len(samples):
        raise AdbInventoryError('sample inventory accepts 1–3 distinct paths only')
    paths = [strict._path(p) for p in samples]
    identity = device_identity(adb, serial, remote_root)
    local1_paths, local1_meta, local_sigs = enumerate_local(local_root)
    local_sample_meta = {p: local1_meta[p] for p in paths if p in local1_meta}
    remote1_paths = enumerate_remote(adb, serial, remote_root)
    remote1 = metadata_remote(adb, serial, remote_root, paths)
    local2_paths, local2_meta, local2_sigs = enumerate_local(local_root)
    remote2 = metadata_remote(adb, serial, remote_root, paths)
    remote2_paths = enumerate_remote(adb, serial, remote_root)
    if local1_paths != local2_paths or local_sigs != local2_sigs or local_sample_meta != {
            p: local2_meta[p] for p in paths if p in local2_meta}:
        raise AdbInventoryError('local state changed during sample scan')
    if remote1_paths != remote2_paths:
        raise AdbInventoryError('remote directory listing changed during sample scan')
    if remote1 != remote2:
        raise AdbInventoryError('remote state changed during sample scan')
    # Bind selected evidence through the existing model; scope remains sample
    # and the plan itself remains permanently non-executable.
    observations = []
    for path in paths:
        observations.append({'path': path,
                             'device': {'state': 'present', **remote1[path]},
                             'local': ({'state': 'present', **local1_meta[path]}
                                       if path in local1_meta else {'state': 'absent'})})
    import mumu_safe_plan as plan
    return plan.build_plan(scope='sample', serial=serial, remote_root=remote_root,
                           local_root=local_root, pruned_json=pruned_json,
                           observations=observations, scan_complete=False)
