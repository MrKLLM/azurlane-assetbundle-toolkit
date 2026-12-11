# -*- coding: utf-8 -*-
"""Fail-closed inventory collector for explicitly supplied local/ADB adapters.

This module deliberately does not connect to MuMu, invoke ADB, write plans, or
approve/apply updates. A caller must supply two independent enumerations and
metadata readers. This only authenticates internal consistency and completeness
claims against those enumerations; adapters must be separately reviewed.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any, Callable


class InventoryError(ValueError):
    """Incomplete, contradictory or unsafe inventory evidence."""


_HEX = re.compile(r'^[0-9a-f]{64}$')


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'),
                          allow_nan=False).encode('ascii')
    except (TypeError, ValueError, UnicodeError) as exc:
        raise InventoryError('inventory is not canonical JSON') from exc


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise InventoryError('duplicate JSON object key')
        result[key] = value
    return result


def _path(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise InventoryError('path must be bounded text')
    if value.startswith('/') or '\\' in value or any(unicodedata.category(c).startswith('C') for c in value):
        raise InventoryError('path must be a clean relative POSIX path')
    parts = value.split('/')
    if len(parts) < 2 or parts[0] != 'AssetBundles' or any(p in ('', '.', '..') for p in parts):
        raise InventoryError('only nested AssetBundles files are allowed')
    for part in parts:
        if part[-1:] in (' ', '.') or any(c in ':*?"<>|~' for c in part):
            raise InventoryError('unsafe or ambiguous path component')
        if unicodedata.normalize('NFKC', part) != part:
            raise InventoryError('non-canonical Unicode path component')
    return value


def _stable_names(first: list[str], second: list[str], *, side: str) -> list[str]:
    if not isinstance(first, list) or not isinstance(second, list):
        raise InventoryError(f'{side} enumerations must be explicit lists')
    a = [_path(item) for item in first]
    b = [_path(item) for item in second]
    if len(a) != len(set(a)) or len(b) != len(set(b)):
        raise InventoryError(f'{side} enumeration contains duplicate paths')
    if set(a) != set(b):
        raise InventoryError(f'{side} path set changed between enumerations')
    # Reject case/normalization aliases and file-as-parent conflicts.
    folded = {}
    leaves = set(a)
    for item in a:
        key = unicodedata.normalize('NFKC', item).casefold()
        if key in folded and folded[key] != item:
            raise InventoryError(f'{side} case-insensitive alias collision')
        folded[key] = item
        parts = item.split('/')
        for i in range(1, len(parts)):
            if '/'.join(parts[:i]) in leaves:
                raise InventoryError(f'{side} file and directory path collision')
    return sorted(a)


def _metadata(rows: dict, expected_paths: list[str], *, side: str) -> dict[str, dict]:
    if not isinstance(rows, dict) or set(rows) != set(expected_paths):
        raise InventoryError(f'{side} metadata paths do not exactly match enumeration')
    out = {}
    for path in expected_paths:
        row = rows[path]
        if not isinstance(row, dict) or set(row) != {'size', 'sha256'}:
            raise InventoryError(f'{side} metadata shape invalid for {path}')
        size, digest = row['size'], row['sha256']
        if type(size) is not int or size < 0:
            raise InventoryError(f'{side} size invalid for {path}')
        if not isinstance(digest, str) or not _HEX.fullmatch(digest):
            raise InventoryError(f'{side} SHA-256 invalid for {path}')
        out[path] = {'size': size, 'sha256': digest}
    return out


def build_inventory(*, serial: str, remote_root: str, local_root: str,
                    remote_enum_a: list[str], remote_enum_b: list[str],
                    local_enum_a: list[str], local_enum_b: list[str],
                    remote_meta_a: dict, remote_meta_b: dict,
                    local_meta_a: dict, local_meta_b: dict,
                    independent_remote_sizes: dict | None = None,
                    independent_local_sizes: dict | None = None,
                    pruned_json: str | bytes,
                    remote_identity: dict,
                    remote_reader: Callable[[str], dict] | None = None,
                    local_reader: Callable[[str], dict] | None = None) -> dict:
    """Build a read-only complete inventory from caller-supplied snapshots.

    Inputs must represent two independently obtained path listings and two
    metadata passes on each side. If file bytes changed between those passes,
    or paths drifted, the inventory is rejected. Hash observation can be backed
    by callbacks that independently re-read sampled/all bytes; absent callbacks,
    the caller-provided metadata is not cryptographically trusted as provenance.
    Even a valid result is not approval and cannot be executed by this module.
    """
    if not isinstance(serial, str) or not serial or not isinstance(remote_root, str) or not remote_root.startswith('/'):
        raise InventoryError('device serial and absolute remote root are required')
    if not isinstance(local_root, str) or not local_root:
        raise InventoryError('local root is required')
    if not isinstance(remote_identity, dict) or not remote_identity:
        raise InventoryError('device identity evidence is required')
    identity = _canonical(remote_identity)
    if not isinstance(pruned_json, (str, bytes)):
        raise InventoryError('raw pruning ledger JSON is mandatory')
    try:
        if isinstance(pruned_json, bytes):
            pruned_json = pruned_json.decode('utf-8', 'strict')
        ledger = json.loads(pruned_json, object_pairs_hook=_unique_object)
    except (UnicodeError, ValueError) as exc:
        raise InventoryError('invalid pruning ledger') from exc
    if (not isinstance(ledger, dict) or set(ledger) - {'schema', 'updated', 'pruned'}
            or type(ledger.get('schema')) is not int or ledger.get('schema') != 1
            or not isinstance(ledger.get('pruned'), dict)):
        raise InventoryError('invalid pruning ledger schema')
    if 'updated' in ledger and not isinstance(ledger['updated'], str):
        raise InventoryError('invalid pruning ledger timestamp')
    for archived_path, record in ledger['pruned'].items():
        _path(archived_path)
        if (not isinstance(record, list) or len(record) != 3 or type(record[0]) is not int
                or record[0] < 0 or not isinstance(record[1], str) or not isinstance(record[2], str)):
            raise InventoryError('invalid pruning ledger record')
    pruned_digest = _digest(ledger)

    remote_paths = _stable_names(remote_enum_a, remote_enum_b, side='remote')
    local_paths = _stable_names(local_enum_a, local_enum_b, side='local')
    r1 = _metadata(remote_meta_a, remote_paths, side='remote pass 1')
    r2 = _metadata(remote_meta_b, remote_paths, side='remote pass 2')
    l1 = _metadata(local_meta_a, local_paths, side='local pass 1')
    l2 = _metadata(local_meta_b, local_paths, side='local pass 2')
    if r1 != r2 or l1 != l2:
        raise InventoryError('file metadata changed between passes')
    # A complete inventory must always be corroborated by a separate size-only
    # traversal; caller-supplied metadata and a self-asserted complete flag alone
    # cannot establish that all entries were enumerated.
    if independent_remote_sizes is None or independent_local_sizes is None:
        raise InventoryError('independent remote and local size maps are mandatory')
    for records, expected, side in ((independent_remote_sizes, r1, 'remote'),
                                   (independent_local_sizes, l1, 'local')):
        if records is None:
            continue
        if not isinstance(records, dict) or set(records) != set(expected):
            raise InventoryError(f'independent {side} size paths do not exactly match')
        if any(type(records[path]) is not int or records[path] != expected[path]['size']
               for path in expected):
            raise InventoryError(f'independent {side} size records disagree')

    if remote_reader:
        for path in remote_paths:
            observed = remote_reader(path)
            if observed != r1[path]:
                raise InventoryError(f'remote byte reader disagrees for {path}')
    if local_reader:
        for path in local_paths:
            observed = local_reader(path)
            if observed != l1[path]:
                raise InventoryError(f'local byte reader disagrees for {path}')

    observed = sorted(set(remote_paths) | set(local_paths))
    items = []
    for path in observed:
        remote, local = r1.get(path), l1.get(path)
        if path in ledger['pruned']:
            classification = 'excluded_pruned'
        elif remote is None:
            classification = 'local_only'
        elif local is None:
            classification = 'device_only'
        elif remote == local:
            classification = 'same'
        elif remote['size'] != local['size']:
            classification = 'size_changed'
        else:
            classification = 'same_size_hash_changed'
        items.append({'path': path, 'device': remote, 'local': local,
                      'classification': classification})
    body = {'version': 1, 'scope': 'inventory', 'complete': True,
            'serial': serial, 'remote_root': remote_root, 'local_root': local_root,
            'device_identity_sha256': hashlib.sha256(identity).hexdigest(),
            'pruned_ledger_sha256': pruned_digest,
            'remote_enumeration_sha256': _digest(remote_paths),
            'local_enumeration_sha256': _digest(local_paths),
            'remote_metadata_sha256': _digest(r1), 'local_metadata_sha256': _digest(l1),
            'items': items, 'executable': False,
            'notice': 'Inventory evidence only; no approval, download, write or sync authority.'}
    return {**body, 'inventory_id': _digest(body)}
