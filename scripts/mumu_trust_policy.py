# -*- coding: utf-8 -*-
"""Requirements a manifest source must meet before it may be called trusted.

An inventory that passes internal consistency checks is not a trusted source.
This module states the remaining requirements and reports exactly which ones are
unmet; it never upgrades evidence into trust and performs no device, filesystem
or asset action. ``inventory['complete']`` only means the two supplied
enumerations agreed, so it is never accepted as proof of completeness here.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any


class TrustError(ValueError):
    """Malformed inventory or evidence; trust cannot be assessed."""


_INVENTORY_KEYS = {'version', 'scope', 'complete', 'serial', 'remote_root', 'local_root',
                   'device_identity_sha256', 'pruned_ledger_sha256',
                   'remote_enumeration_sha256', 'local_enumeration_sha256',
                   'remote_metadata_sha256', 'local_metadata_sha256',
                   'items', 'executable', 'notice', 'inventory_id'}
_EVIDENCE_KEYS = {'remote_channels', 'local_channels', 'channel_independence_reviewed',
                  'remote_terminator', 'local_terminator',
                  'unreadable_entries', 'atomic_snapshot', 'device_identity_unique',
                  'full_content_hash_coverage'}


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'),
                          allow_nan=False).encode('ascii')
    except (TypeError, ValueError, UnicodeError) as exc:
        raise TrustError('inventory is not canonical JSON data') from exc


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _flag(value: Any, what: str) -> bool:
    if type(value) is not bool:
        raise TrustError(f'{what} must be an explicit boolean')
    return value


def _channels(value: Any, side: str) -> list[str]:
    if (not isinstance(value, list) or len(value) < 2
            or any(not isinstance(item, str) or not item for item in value)
            or len(set(value)) != len(value)):
        raise TrustError(f'{side} channels must be at least two distinct non-empty names')
    return value


def assess_trust(*, inventory: Any, evidence: Any, expected_inventory_id: str) -> dict[str, Any]:
    """Report which trust requirements an inventory plus evidence bundle fails.

    Returns a verdict with ``trusted`` false whenever any requirement is unmet.
    Every requirement is checked against caller-supplied evidence; nothing is
    inferred from the inventory's own labels.
    """
    if not isinstance(inventory, dict) or set(inventory) != _INVENTORY_KEYS:
        raise TrustError('invalid inventory shape')
    if inventory['scope'] != 'inventory' or inventory['executable'] is not False:
        raise TrustError('only a non-executable inventory may be assessed')
    body = {key: value for key, value in inventory.items() if key != 'inventory_id'}
    if _digest(body) != inventory['inventory_id']:
        raise TrustError('inventory content does not match its own id')
    if not isinstance(expected_inventory_id, str) or expected_inventory_id != inventory['inventory_id']:
        raise TrustError('inventory id differs from the independently expected id')
    if not isinstance(evidence, dict) or set(evidence) != _EVIDENCE_KEYS:
        raise TrustError('invalid evidence shape')
    remote_channels = _channels(evidence['remote_channels'], 'remote')
    local_channels = _channels(evidence['local_channels'], 'local')
    channel_reviewed = _flag(evidence['channel_independence_reviewed'],
                             'channel_independence_reviewed')
    remote_terminator = _flag(evidence['remote_terminator'], 'remote_terminator')
    local_terminator = _flag(evidence['local_terminator'], 'local_terminator')
    unreadable = evidence['unreadable_entries']
    if not isinstance(unreadable, list):
        raise TrustError('unreadable_entries must be an explicit list')
    atomic = _flag(evidence['atomic_snapshot'], 'atomic_snapshot')
    identity_unique = _flag(evidence['device_identity_unique'], 'device_identity_unique')
    full_hashes = _flag(evidence['full_content_hash_coverage'], 'full_content_hash_coverage')

    unmet: list[dict[str, str]] = []

    def require(name: str, ok: bool, reason: str, how: str) -> None:
        if not ok:
            unmet.append({'requirement': name, 'reason': reason, 'how_to_satisfy': how})

    require('enumeration_channel_independence', channel_reviewed,
            f'channel names ({remote_channels!r} / {local_channels!r}) are caller assertions '
            'and no reviewer has confirmed the two enumerations came from independent '
            'mechanisms; two identical listings prove only that the caller supplied the same '
            'result twice',
            'have a reviewer confirm that the named mechanisms are genuinely independent and '
            'record that confirmation')
    require('terminator_observed', remote_terminator and local_terminator,
            'an enumeration without an observed end marker may have been truncated',
            'require a complete terminator on every enumeration and fail closed when absent')
    require('unreadable_entries_empty', not unreadable,
            f'{len(unreadable)} unreadable or permission-denied entries were reported',
            'enumerate with enough privilege that no entry is unreadable, or list each one '
            'and treat the range as unknown')
    require('atomic_snapshot', atomic,
            'the inventory is not an atomic snapshot, so the range may have changed while '
            'it was being read',
            'take the snapshot inside a window where the device tree cannot change, or '
            're-verify every entry immediately before any write')
    require('device_identity_unique', identity_unique,
            'device identity evidence is not unique; serial, fingerprint and Android ID can '
            'be changed or copied',
            'bind the range to a hardware-backed identity that a reviewer has independently '
            'confirmed for this exact device')
    require('full_content_hash_coverage', full_hashes,
            'content hashes cover only part of the range, so same-size changes can be missed',
            'hash every candidate path on both sides under explicit authorization')

    return {'trusted': not unmet, 'unmet': unmet,
            'requirements_checked': ['enumeration_channel_independence', 'terminator_observed',
                                     'unreadable_entries_empty', 'atomic_snapshot',
                                     'device_identity_unique', 'full_content_hash_coverage'],
            'inventory_id': inventory['inventory_id'],
            'notes': ["inventory['complete'] records only that the two supplied enumerations "
                      'agreed; it is not evidence that the tree was fully enumerated',
                      'a trusted verdict is still not approval and grants no execution'],
            'notice': 'Trust assessment only; no approval, download, write or sync authority.'}
