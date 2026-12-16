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
                              timeout=timeout, check=False,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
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


def _read_adb_stream(adb: str, serial: str, args: list[str], *, timeout: int, max_output: int) -> tuple[bytes, bytes]:
    """Read a raw stdout stream with a hard output ceiling; return stdout/stderr."""
    if not _ALLOWED_SERIAL.fullmatch(serial):
        raise AdbInventoryError('an exact, safe device serial is mandatory')
    try:
        proc = subprocess.Popen([adb, '-s', serial, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        stdout, stderr = proc.communicate(timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        try:
            proc.kill()
        except Exception:
            pass
        raise AdbInventoryError(f'ADB streaming command failed: {exc}') from exc
    if proc.returncode != 0:
        raise AdbInventoryError(f'ADB streaming rc={proc.returncode}: {stderr[-300:]!r}')
    if stderr.strip():
        raise AdbInventoryError(f'ADB streaming stderr not empty: {stderr[-300:]!r}')
    if len(stdout) > max_output:
        raise AdbInventoryError('ADB streaming output exceeded configured cap')
    return stdout, stderr


def enumerate_remote(adb: str, serial: str, remote_root: str) -> list[str]:
    if not isinstance(remote_root, str) or not remote_root.startswith('/') or "'" in remote_root:
        raise AdbInventoryError('unsafe exact remote root')
    root = remote_root.rstrip('/') + '/AssetBundles'
    # Android toybox find is NUL-delimited. A marker confirms the shell command
    # reached its end; shell set -e propagates find errors. No output cap bypass.
    # First enumerate a sorted NUL name stream plus a sentinel. In parallel, a
    # separate find walk emits only a file count on stderr; counts must agree.
    command = ("set -e; test -d " + shlex.quote(root) + "; "
               "find " + shlex.quote(root) + " -type f -printf '%p\\0'; "
               "printf '\\0" + _SENTINEL.decode('ascii') + "\\0'")
    raw, _ = _read_adb_stream(adb, serial, ['exec-out', 'sh', '-c', command],
                              timeout=900, max_output=64 * 1024 * 1024)
    paths = _decode_find(raw, root)
    count_cmd = ("set -e; test -d " + shlex.quote(root) + "; "
                 "find " + shlex.quote(root) + " -type f | wc -l")
    count_raw = _adb(adb, serial, ['shell', count_cmd], timeout=900)
    try:
        count_text = count_raw.decode('ascii', 'strict').strip()
    except UnicodeError as exc:
        raise AdbInventoryError('independent count output is not ASCII') from exc
    if not count_text.isdigit() or int(count_text) != len(paths):
        raise AdbInventoryError('independent file count disagrees with NUL enumeration')
    return paths


def metadata_remote_sizes(adb: str, serial: str, remote_root: str, paths: Iterable[str], *, batch_size: int = 32) -> dict:
    """Verify path/size records independently, batching commands to avoid ARG_MAX."""
    if type(batch_size) is not int or not 1 <= batch_size <= 64:
        raise AdbInventoryError('batch_size must be between 1 and 64')
    wanted = list(paths)
    if len(wanted) != len(set(wanted)):
        raise AdbInventoryError('duplicate path in size verification request')
    root = remote_root.rstrip('/')
    result = {}
    for start in range(0, len(wanted), batch_size):
        batch = wanted[start:start + batch_size]
        absolute = [root + '/' + strict._path(rel) for rel in batch]
        quoted = ' '.join(shlex.quote(path) for path in absolute)
        command = ("set -e; for f in " + quoted + "; do "
                   'if [ -L "$f" ]; then echo __LINK__; exit 31; fi; '
                   'stat -c \'%s|%n\' -- "$f"; done')
        raw = _adb(adb, serial, ['shell', command], timeout=300)
        try:
            lines = raw.decode('utf-8', 'strict').splitlines()
        except UnicodeError as exc:
            raise AdbInventoryError('batched stat output is not UTF-8') from exc
        if len(lines) != len(batch):
            raise AdbInventoryError('batched stat line count mismatch')
        expected = set(absolute)
        for line in lines:
            fields = line.split('|', 1)
            if len(fields) != 2 or not fields[0].isdigit() or fields[1] not in expected:
                raise AdbInventoryError('unexpected or malformed batched stat record')
            if fields[1] in result:
                raise AdbInventoryError('duplicate batched stat record')
            result[fields[1]] = int(fields[0])
    if set(result) != set(root + '/' + rel for rel in wanted):
        raise AdbInventoryError('batched stat path set mismatch')
    return {rel: result[root + '/' + rel] for rel in wanted}


def remote_tree_summary(adb: str, serial: str, remote_root: str, *, batch_size: int = 256) -> dict:
    """Compare NUL-path listing with independent count and bounded size summaries.

    Device-side `find -exec ... +` receives OS-sized batches; any stderr (e.g.
    ARG_MAX failures), nonzero status, malformed count/size record or mismatch
    fails closed. This is not an atomic snapshot or proof against traversal gaps.
    """
    if type(batch_size) is not int or batch_size != 256:
        raise AdbInventoryError('the tested Android-safe summary batch size is fixed at 256')
    if not isinstance(remote_root, str) or not remote_root.startswith('/') or "'" in remote_root:
        raise AdbInventoryError('unsafe exact remote root')
    root = remote_root.rstrip('/') + '/AssetBundles'
    # The size/count channel is independent of the NUL path stream; a separate
    # count command below guards against missing stat records.
    command = (
        "set -e; root=" + shlex.quote(root) + "; test -d \"$root\"; "
        "find \"$root\" -type f -print0 | xargs -0 -n 256 stat -c '%s' | "
        "awk 'NR%256==0{print NR, sum; sum=0} "
        "{if($0 !~ /^[0-9]+$/) exit 21; sum+=$0} END{if(NR%256) print NR, sum}'; "
        "echo " + shlex.quote(_SENTINEL.decode('ascii'))
    )
    raw = _adb(adb, serial, ['shell', command], timeout=900)
    try:
        lines = raw.decode('ascii', 'strict').splitlines()
    except UnicodeError as exc:
        raise AdbInventoryError('device summary output not ASCII') from exc
    if not lines or lines[-1] != _SENTINEL.decode('ascii'):
        raise AdbInventoryError('device summary final marker missing')
    chunks = []
    for line in lines[:-1]:
        fields = line.split()
        if len(fields) != 2 or not all(part.isdigit() for part in fields):
            raise AdbInventoryError('malformed device chunk summary')
        chunks.append((int(fields[0]), int(fields[1])))
        if chunks[-1][0] <= (chunks[-2][0] if len(chunks) > 1 else 0):
            raise AdbInventoryError('device summary chunk sequence is not increasing')
    if not chunks:
        raise AdbInventoryError('device summary returned no records')
    count = chunks[-1][0]
    total_bytes = sum(size for _, size in chunks)
    if count <= 0:
        raise AdbInventoryError('device summary returned no file records')
    count_cmd = ('set -e; find ' + shlex.quote(root) +
                 ' -type f -print0 | xargs -0 -n 256 stat -c %s | wc -l')
    count_out = _adb(adb, serial, ['shell', count_cmd], timeout=900)
    count_text = count_out.decode('ascii', 'strict').strip()
    if not count_text.isdigit() or int(count_text) != count:
        raise AdbInventoryError(f'independent NUL/xargs file count disagrees with stat summary: {count_text} vs {count}')
    return {'file_count': count, 'size_total': total_bytes,
            'chunk_count': len(chunks), 'chunks': chunks}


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


def enumerate_local_sizes(local_root: str) -> dict[str, int]:
    """Independent size-only traversal, fail-closed on every filesystem error."""
    root = Path(local_root) / 'AssetBundles'
    if not root.is_dir() or root.is_symlink():
        raise AdbInventoryError('local AssetBundles root unavailable or symlinked')
    result = {}
    def onerror(exc):
        raise exc
    for parent, dirs, files in os.walk(root, topdown=True, followlinks=False, onerror=onerror):
        parent_path = Path(parent)
        for name in dirs:
            item = parent_path / name
            if item.is_symlink() or (hasattr(os.path, 'isjunction') and os.path.isjunction(item)):
                raise AdbInventoryError('local symlink or junction rejected')
        for name in files:
            item = parent_path / name
            rel = strict._path('AssetBundles/' + item.relative_to(root).as_posix())
            if item.is_symlink() or not item.is_file() or rel in result:
                raise AdbInventoryError('local file path collision or link')
            result[rel] = item.stat().st_size
    return result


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
