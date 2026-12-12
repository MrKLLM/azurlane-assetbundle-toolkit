# -*- coding: utf-8 -*-
"""Sample-only difference model; not a scanner, approval or sync facility.

The caller supplies observations for display/testing; this cannot prove full
coverage. The digest is unkeyed and is not a signature. Every plan remains
non-executable, and this module performs no device, filesystem or write actions.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import ntpath
import re
import unicodedata
from collections import Counter
from typing import Any


class PlanError(ValueError):
    """Malformed, contradictory, untrusted or non-executable plan input."""


_ALWAYS_EXCLUDED_CATEGORIES = ('dorm3d',)
_MISSING_LOCAL_EXCLUDED_CATEGORIES = ('char', 'island', 'ui')
_CLASSES = ('new', 'size_changed', 'same_size_hash_changed', 'same', 'excluded', 'unknown')
_HEX = re.compile(r'[0-9a-fA-F]{64}\Z')
_ID = re.compile(r'[0-9a-f]{64}\Z')
_SERIAL = re.compile(r'[A-Za-z0-9._:-]{1,256}\Z')
_WINDOWS_DEVICE = re.compile(r'(?:CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])\Z', re.I)


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'),
                          allow_nan=False).encode('ascii')
    except (TypeError, ValueError, UnicodeError) as exc:
        raise PlanError('input is not canonical JSON data') from exc


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _text(s: Any, what: str) -> str:
    if not isinstance(s, str) or not s or any(unicodedata.category(c).startswith('C') for c in s):
        raise PlanError(f'{what} must be nonempty text without control characters')
    return s


def _part(part: str) -> None:
    _text(part, 'path component')
    if (part in ('.', '..') or part[-1] in ' .' or len(part) > 255
            or any(c in '<>:"/\\|?*~' for c in part)
            or unicodedata.normalize('NFKC', part) != part):
        raise PlanError('unsafe, ambiguous or Windows-aliased path component')
    # Windows reserves device basenames even with an extension.
    if _WINDOWS_DEVICE.fullmatch(part.split('.', 1)[0].rstrip(' ')):
        raise PlanError('reserved Windows device name')


def validate_path(path: Any) -> str:
    """Accept only canonical files/ relative paths in the permitted sync scope."""
    value = _text(path, 'path')
    if value.startswith('/') or '\\' in value or len(value) > 4096:
        raise PlanError('path must be a bounded forward-slash relative path')
    parts = value.split('/')
    for part in parts:
        _part(part)
    if len(parts) >= 2 and parts[0] == 'AssetBundles':
        return value
    if len(parts) == 1 and (parts[0].startswith('hashes') or parts[0].startswith('version')):
        return value
    raise PlanError('path is outside AssetBundles/ and root hashes*/version*')


def _identity(serial: Any, remote_root: Any, local_root: Any) -> tuple[str, str, str]:
    serial = _text(serial, 'serial')
    if not _SERIAL.fullmatch(serial):
        raise PlanError('invalid exact ADB serial')
    remote_root = _text(remote_root, 'remote_root')
    if (not remote_root.startswith('/') or remote_root == '/' or remote_root.endswith('/')
            or '\\' in remote_root):
        raise PlanError('remote_root must be an exact canonical absolute POSIX directory')
    for part in remote_root[1:].split('/'):
        _part(part)
    local_root = _text(local_root, 'local_root')
    if re.match(r'^[A-Za-z]:\\', local_root):
        if ntpath.normpath(local_root) != local_root or local_root.startswith('\\\\'):
            raise PlanError('local_root must be a canonical drive-absolute path')
        for part in local_root[3:].split('\\'):
            if part:
                _part(part)
        if local_root.endswith('\\') and len(local_root) > 3:
            raise PlanError('local_root must not have a trailing separator')
    elif local_root.startswith('/') and not local_root.startswith('//') and '\\' not in local_root:
        if local_root == '/' or local_root.endswith('/'):
            raise PlanError('local_root must name a canonical directory')
        for part in local_root[1:].split('/'):
            _part(part)
    else:
        raise PlanError('local_root must be an absolute local path')
    return serial, remote_root, local_root


def validate_identity(serial: Any, remote_root: Any, local_root: Any) -> tuple[str, str, str]:
    """Public wrapper around the exact serial and canonical root checks."""
    return _identity(serial, remote_root, local_root)


def rebuild_and_compare(plan: Any, *, serial: str, remote_root: str, local_root: str,
                        pruned_json: str | bytes) -> dict[str, Any]:
    """Recompute a sample report from its own items and require an exact match.

    This is a self-consistency check only: it shows the report is unaltered and
    still matches its own items, the supplied context and the ledger. It is NOT an
    approval check -- no independently approved ID is involved -- so it must never
    be reported as verification against a user decision.
    """
    if not isinstance(plan, dict) or set(plan) != {
            'version', 'scope', 'serial', 'remote_root', 'local_root', 'pruned_sha256',
            'policy', 'scan_complete', 'items', 'summary', 'eligible_action_count',
            'structurally_actionable', 'executable', 'plan_id'}:
        raise PlanError('invalid plan shape')
    if not isinstance(plan['plan_id'], str) or not _ID.fullmatch(plan['plan_id']):
        raise PlanError('invalid embedded plan ID')
    body = {key: value for key, value in plan.items() if key != 'plan_id'}
    if not hmac.compare_digest(_digest(body), plan['plan_id']):
        raise PlanError('plan content hash does not match its embedded ID')
    if not isinstance(plan['items'], list):
        raise PlanError('plan items must be a list')
    obs = []
    for item in plan['items']:
        if not isinstance(item, dict) or set(item) != {'path', 'device', 'local',
                                                       'classification', 'exclusion_reasons'}:
            raise PlanError('invalid plan item shape')
        obs.append({'path': item['path'], 'device': item['device'], 'local': item['local']})
    if plan.get('scope') != 'sample' or plan.get('scan_complete') is not False:
        raise PlanError('rebuild accepts sample reports only')
    rebuilt = build_plan(scope=plan['scope'], serial=serial, remote_root=remote_root,
                         local_root=local_root, pruned_json=pruned_json,
                         observations=obs, scan_complete=plan['scan_complete'])
    if _canonical(rebuilt) != _canonical(plan):
        raise PlanError('plan does not match its own items, context, ledger or policy')
    return rebuilt


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise PlanError('duplicate JSON object key')
        result[key] = value
    return result


def _pruned(raw: Any) -> tuple[dict[str, Any], str]:
    # Raw JSON is mandatory: a pre-parsed dict cannot reveal duplicate JSON keys.
    if not isinstance(raw, (str, bytes)):
        raise PlanError('pruned_json must be raw JSON text or UTF-8 bytes, not a guessed mapping')
    try:
        if isinstance(raw, bytes):
            raw = raw.decode('utf-8', 'strict')
        data = json.loads(raw, object_pairs_hook=_unique_object,
                          parse_constant=lambda value: (_ for _ in ()).throw(PlanError('invalid JSON constant')))
    except (UnicodeError, ValueError, TypeError) as exc:
        raise PlanError('invalid or duplicate-key pruned JSON') from exc
    if (not isinstance(data, dict) or not {'schema', 'pruned'} <= set(data)
            or set(data) - {'schema', 'updated', 'pruned'}
            or type(data['schema']) is not int or data['schema'] != 1
            or not isinstance(data['pruned'], dict)):
        raise PlanError('invalid pruned ledger schema')
    if 'updated' in data:
        _text(data['updated'], 'ledger updated')
    for path, record in data['pruned'].items():
        validate_path(path)
        if not path.startswith('AssetBundles/'):
            raise PlanError('pruned ledger entries must be AssetBundles paths')
        if (not isinstance(record, list) or len(record) != 3 or type(record[0]) is not int
                or record[0] < 0 or not isinstance(record[1], str) or not isinstance(record[2], str)):
            raise PlanError('invalid pruned ledger entry')
        _text(record[1], 'pruned reason')
        _text(record[2], 'pruned timestamp')
    return data, _digest(data)


def _register(path: str, prefixes: dict[str, str]) -> None:
    parts = path.split('/')
    for i in range(1, len(parts) + 1):
        prefix = '/'.join(parts[:i])
        folded = unicodedata.normalize('NFKC', prefix).casefold()
        if folded in prefixes and prefixes[folded] != prefix:
            raise PlanError('case-insensitive path or directory collision')
        prefixes[folded] = prefix


def _evidence(value: Any, side: str) -> dict[str, Any]:
    if not isinstance(value, dict) or 'state' not in value:
        raise PlanError(f'{side} evidence needs an explicit state')
    state = value['state']
    if state == 'present':
        if set(value) != {'state', 'size', 'sha256'}:
            raise PlanError(f'{side} present requires only state, size and sha256')
        if type(value['size']) is not int or value['size'] < 0:
            raise PlanError(f'{side} size is invalid')
        if not isinstance(value['sha256'], str) or not _HEX.fullmatch(value['sha256']):
            raise PlanError(f'{side} sha256 is invalid')
        return {'state': 'present', 'size': value['size'], 'sha256': value['sha256'].lower()}
    if state == 'absent' and set(value) == {'state'}:
        return {'state': 'absent'}
    if state == 'unknown' and set(value) == {'state', 'reason'}:
        return {'state': 'unknown', 'reason': _text(value['reason'], f'{side} unknown reason')}
    raise PlanError(f'{side} evidence has an invalid state or fields')


def build_plan(*, scope: str, serial: str, remote_root: str, local_root: str,
               pruned_json: str | bytes, observations: list[dict[str, Any]],
               scan_complete: bool) -> dict[str, Any]:
    """Construct a digest-bound sample report; never create a full plan or sync.

    Each observation is caller-supplied evidence and is not authenticated by
    this function. The scope is forcibly sample and scan_complete must be false;
    a full-scope request is rejected. Device absence is unknown, never a delete.
    The resulting plan is always non-executable; its digest is not approval.
    """
    if scope != 'sample':
        raise PlanError('this prototype accepts sample reports only; no full plan can be built')
    if type(scan_complete) is not bool or scan_complete:
        raise PlanError('sample reports cannot claim full scan completeness')
    serial, remote_root, local_root = _identity(serial, remote_root, local_root)
    ledger, ledger_hash = _pruned(pruned_json)
    if not isinstance(observations, list):
        raise PlanError('observations must be an explicit list')
    prefixes: dict[str, str] = {}
    for path in ledger['pruned']:
        _register(path, prefixes)
    seen: set[str] = set()
    items = []
    for raw in observations:
        if not isinstance(raw, dict) or set(raw) != {'path', 'device', 'local'}:
            raise PlanError('each observation must contain exactly path, device and local')
        path = validate_path(raw['path'])
        if path in seen:
            raise PlanError('duplicate observation path')
        seen.add(path)
        _register(path, prefixes)
        device = _evidence(raw['device'], 'device')
        local = _evidence(raw['local'], 'local')
        if (device['state'] == local['state'] == 'present'
                and device['size'] != local['size'] and device['sha256'] == local['sha256']):
            raise PlanError('contradictory size and hash evidence')
        parts = path.split('/')
        reasons = []
        if len(parts) >= 2 and parts[0] == 'AssetBundles':
            category = parts[1].casefold()
            if category in _ALWAYS_EXCLUDED_CATEGORIES:
                reasons.append('excluded_category')
            elif category in _MISSING_LOCAL_EXCLUDED_CATEGORIES and local['state'] == 'absent':
                reasons.append('excluded_when_local_absent')
        if path in ledger['pruned']:
            reasons.append('pruned_path')
        # Unknown and device absence remain explicit, even when an exclusion also applies.
        if device['state'] != 'present' or local['state'] == 'unknown':
            classification = 'unknown'
        elif reasons:
            classification = 'excluded'
        elif local['state'] == 'absent':
            classification = 'new'
        elif local['size'] != device['size']:
            classification = 'size_changed'
        elif local['sha256'] != device['sha256']:
            classification = 'same_size_hash_changed'
        else:
            classification = 'same'
        items.append({'path': path, 'device': device, 'local': local,
                      'classification': classification, 'exclusion_reasons': reasons})
    # One path cannot simultaneously denote a file and an ancestor directory.
    all_leaves = seen | set(ledger['pruned'])
    for path in all_leaves:
        parts = path.split('/')
        if any('/'.join(parts[:i]) in all_leaves for i in range(1, len(parts))):
            raise PlanError('file and directory paths collide')
    items.sort(key=lambda item: item['path'])
    counts = Counter(item['classification'] for item in items)
    summary = {kind: counts[kind] for kind in _CLASSES}
    eligible_action_count = sum(counts[kind] for kind in ('new', 'size_changed', 'same_size_hash_changed'))
    # A bounded sample never establishes a full-scan actionable range.
    structurally_actionable = False
    sample_data_shape_checked = bool(items and not counts['unknown'])
    body = {'version': 1, 'scope': scope, 'serial': serial, 'remote_root': remote_root,
            'local_root': local_root, 'pruned_sha256': ledger_hash,
            'policy': {'always_excluded_asset_categories': list(_ALWAYS_EXCLUDED_CATEGORIES),
                       'excluded_when_local_absent_categories': list(_MISSING_LOCAL_EXCLUDED_CATEGORIES),
                       'exclude_pruned': True},
            'scan_complete': scan_complete, 'items': items, 'summary': summary,
            'eligible_action_count': eligible_action_count,
            'structurally_actionable': structurally_actionable,
            'executable': False}
    return {**body, 'plan_id': _digest(body)}


def verify_plan(plan: Any, *, expected_plan_id: str, serial: str, remote_root: str,
                local_root: str, pruned_json: str | bytes,
                require_executable: bool = True) -> dict[str, Any]:
    """Rebuild and check the plan against independently supplied approval/context.

    Raises PlanError on altered or malformed inputs; returns a newly constructed
    verified copy. ``expected_plan_id`` must come from an independent approval,
    not from the potentially modified plan itself. This prototype never permits
    execution: ``require_executable=True`` always raises. Set it to False only
    to inspect data, not to grant permission or initiate writes.
    """
    if type(require_executable) is not bool:
        raise PlanError('require_executable must be boolean')
    if not isinstance(expected_plan_id, str) or not _ID.fullmatch(expected_plan_id):
        raise PlanError('independently approved plan ID is invalid')
    if not isinstance(plan, dict) or set(plan) != {
        'version', 'scope', 'serial', 'remote_root', 'local_root', 'pruned_sha256',
        'policy', 'scan_complete', 'items', 'summary', 'eligible_action_count',
        'structurally_actionable', 'executable', 'plan_id'
    }:
        raise PlanError('invalid plan shape')
    if not isinstance(plan['plan_id'], str) or not _ID.fullmatch(plan['plan_id']):
        raise PlanError('invalid embedded plan ID')
    if not hmac.compare_digest(plan['plan_id'], expected_plan_id):
        raise PlanError('plan ID differs from approved ID')
    body = {key: value for key, value in plan.items() if key != 'plan_id'}
    if not hmac.compare_digest(_digest(body), expected_plan_id):
        raise PlanError('plan content hash differs from approved ID')
    if not isinstance(plan['items'], list):
        raise PlanError('plan items must be a list')
    obs = []
    for item in plan['items']:
        if not isinstance(item, dict) or set(item) != {'path', 'device', 'local', 'classification', 'exclusion_reasons'}:
            raise PlanError('invalid plan item shape')
        obs.append({'path': item['path'], 'device': item['device'], 'local': item['local']})
    if plan.get('scope') != 'sample' or plan.get('scan_complete') is not False:
        raise PlanError('verification accepts sample reports only; full scans need a trusted scanner')
    rebuilt = build_plan(scope=plan['scope'], serial=serial, remote_root=remote_root,
                         local_root=local_root, pruned_json=pruned_json,
                         observations=obs, scan_complete=plan['scan_complete'])
    if _canonical(rebuilt) != _canonical(plan):
        raise PlanError('plan, classifications, context, ledger or policy do not match')
    if require_executable:
        raise PlanError('this prototype never authorizes plan execution')
    return rebuilt
