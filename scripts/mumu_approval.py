# -*- coding: utf-8 -*-
"""One-time human approval credential: commitment-bound, verification only.

A credential binds one exact intent -- device serial, both roots, inventory id,
the exact path set, one operation, an expiry and a nonce -- to a commitment over
a secret only the approver knows. The secret is never stored, so a credential
file on its own authorizes nothing and the executor cannot derive a credential
from the plan it is about to run: a human must present the secret again.

A verified credential is still not permission to execute. This module performs
no device, filesystem or asset action and never returns an executable flag.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import unicodedata
from typing import Any, Iterable

from mumu_safe_plan import PlanError, validate_identity, validate_path


class ApprovalError(ValueError):
    """Malformed, unbound, expired, replayed or unverified approval credential."""


_HEX = re.compile(r'[0-9a-f]{64}\Z')
_OPERATIONS = ('replace_local_from_device', 'download_to_staging')
_KDF = 'pbkdf2_hmac_sha256'
_ITERATIONS = 200_000
_MIN_ITERATIONS = 100_000
_MAX_ITERATIONS = 1_000_000
_MIN_SECRET = 12
_MAX_SECRET = 256
_MAX_TTL = 24 * 3600
_INTENT_KEYS = {'serial', 'remote_root', 'local_root', 'inventory_id',
                'pruned_ledger_sha256', 'paths', 'operation'}
_BODY_KEYS = {'version', 'kind', 'intent', 'nonce', 'issued_at', 'expires_at',
              'kdf', 'salt', 'commitment'}


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'),
                          allow_nan=False).encode('ascii')
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ApprovalError('credential is not canonical JSON data') from exc


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _hex(value: Any, what: str) -> str:
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise ApprovalError(f'{what} must be 64 lowercase hex characters')
    return value


def _timestamp(value: Any, what: str) -> int:
    if type(value) is not int or value < 0:
        raise ApprovalError(f'{what} must be a non-negative integer second count')
    return value


def _secret_bytes(secret: Any) -> bytes:
    if not isinstance(secret, str) or not _MIN_SECRET <= len(secret) <= _MAX_SECRET:
        raise ApprovalError(f'approval secret must be {_MIN_SECRET}-{_MAX_SECRET} characters')
    if secret != secret.strip():
        raise ApprovalError('approval secret must not start or end with whitespace')
    if any(unicodedata.category(c).startswith('C') for c in secret):
        raise ApprovalError('approval secret must not contain control characters')
    return secret.encode('utf-8')


def _commit(secret: bytes, salt: str, iterations: int) -> str:
    return hashlib.pbkdf2_hmac('sha256', secret, bytes.fromhex(salt), iterations).hex()


def _paths(paths: Any) -> list[str]:
    if not isinstance(paths, (list, tuple)) or not paths:
        raise ApprovalError('an approval must name at least one exact path')
    try:
        cleaned = [validate_path(path) for path in paths]
    except PlanError as exc:
        raise ApprovalError(f'approval path rejected: {exc}') from exc
    if len(cleaned) != len(set(cleaned)):
        raise ApprovalError('approval paths must be distinct')
    return sorted(cleaned)


def _intent(*, serial: Any, remote_root: Any, local_root: Any, inventory_id: Any,
            pruned_ledger_sha256: Any, paths: Any, operation: Any) -> dict[str, Any]:
    try:
        serial, remote_root, local_root = validate_identity(serial, remote_root, local_root)
    except PlanError as exc:
        raise ApprovalError(f'approval identity rejected: {exc}') from exc
    if operation not in _OPERATIONS:
        raise ApprovalError(f'operation must be one of {_OPERATIONS}')
    return {'serial': serial, 'remote_root': remote_root, 'local_root': local_root,
            'inventory_id': _hex(inventory_id, 'inventory_id'),
            'pruned_ledger_sha256': _hex(pruned_ledger_sha256, 'pruned_ledger_sha256'),
            'paths': _paths(paths), 'operation': operation}


def build_credential(*, serial: str, remote_root: str, local_root: str, inventory_id: str,
                     pruned_ledger_sha256: str, paths: Iterable[str], operation: str,
                     secret: str, now: int, ttl: int = _MAX_TTL) -> dict[str, Any]:
    """Create a credential for one exact intent; the secret is never stored.

    ``now`` is an explicit integer second count so no hidden clock decides
    validity. ``ttl`` bounds the approval window and may not exceed a day.
    """
    intent = _intent(serial=serial, remote_root=remote_root, local_root=local_root,
                     inventory_id=inventory_id, pruned_ledger_sha256=pruned_ledger_sha256,
                     paths=list(paths), operation=operation)
    issued_at = _timestamp(now, 'issued_at')
    if type(ttl) is not int or not 0 < ttl <= _MAX_TTL:
        raise ApprovalError(f'ttl must be a positive integer of at most {_MAX_TTL} seconds')
    salt = secrets.token_hex(32)
    body = {'version': 1, 'kind': 'one_time_approval', 'intent': intent,
            'nonce': secrets.token_hex(32), 'issued_at': issued_at,
            'expires_at': issued_at + ttl,
            'kdf': {'algorithm': _KDF, 'iterations': _ITERATIONS},
            'salt': salt,
            'commitment': _commit(_secret_bytes(secret), salt, _ITERATIONS)}
    return {**body, 'credential_id': _digest(body)}


def spent_nonces_from_jsonl(raw: str | bytes) -> set[str]:
    """Read an append-only spent-nonce ledger; any malformed record fails closed."""
    if not isinstance(raw, (str, bytes)):
        raise ApprovalError('spent ledger must be raw JSONL text or UTF-8 bytes')
    if isinstance(raw, bytes):
        try:
            raw = raw.decode('utf-8', 'strict')
        except UnicodeError as exc:
            raise ApprovalError('spent ledger is not valid UTF-8') from exc
    spent: set[str] = set()
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError as exc:
            raise ApprovalError('spent ledger contains invalid JSON') from exc
        if (not isinstance(record, dict) or set(record) != {'nonce', 'spent_at'}
                or not _HEX.fullmatch(str(record.get('nonce', '')))
                or type(record.get('spent_at')) is not int):
            raise ApprovalError('spent ledger record shape invalid')
        spent.add(record['nonce'])
    return spent


def verify_credential(credential: Any, *, secret: str, serial: str, remote_root: str,
                      local_root: str, inventory_id: str, pruned_ledger_sha256: str,
                      paths: Iterable[str], operation: str, now: int,
                      spent_nonces: Iterable[str] = ()) -> dict[str, Any]:
    """Check a credential against independently supplied intent and the secret.

    Every binding is compared against what the caller supplies now, not against
    the credential's own copy, so a credential for another device, inventory,
    path set, operation or window cannot be reused. Raises ApprovalError on any
    mismatch, expiry or replay. A returned credential is still not permission to
    execute anything.
    """
    if not isinstance(credential, dict) or set(credential) != _BODY_KEYS | {'credential_id'}:
        raise ApprovalError('invalid credential shape')
    if credential['version'] != 1 or credential['kind'] != 'one_time_approval':
        raise ApprovalError('unsupported credential version or kind')
    kdf = credential['kdf']
    if (not isinstance(kdf, dict) or set(kdf) != {'algorithm', 'iterations'}
            or kdf['algorithm'] != _KDF or type(kdf['iterations']) is not int
            or not _MIN_ITERATIONS <= kdf['iterations'] <= _MAX_ITERATIONS):
        raise ApprovalError('credential KDF parameters are invalid or out of range')
    salt = _hex(credential['salt'], 'salt')
    nonce = _hex(credential['nonce'], 'nonce')
    commitment = _hex(credential['commitment'], 'commitment')
    issued_at = _timestamp(credential['issued_at'], 'issued_at')
    expires_at = _timestamp(credential['expires_at'], 'expires_at')
    if not 0 < expires_at - issued_at <= _MAX_TTL:
        raise ApprovalError('credential validity window is invalid')
    body = {key: value for key, value in credential.items() if key != 'credential_id'}
    if not hmac.compare_digest(_digest(body), _hex(credential['credential_id'], 'credential_id')):
        raise ApprovalError('credential content does not match its own id')
    if not isinstance(credential['intent'], dict) or set(credential['intent']) != _INTENT_KEYS:
        raise ApprovalError('invalid credential intent shape')
    expected = _intent(serial=serial, remote_root=remote_root, local_root=local_root,
                       inventory_id=inventory_id, pruned_ledger_sha256=pruned_ledger_sha256,
                       paths=list(paths), operation=operation)
    stored = credential['intent']
    for key in ('serial', 'remote_root', 'local_root', 'operation'):
        if stored[key] != expected[key]:
            raise ApprovalError(f'credential {key} differs from the requested intent')
    for key in ('inventory_id', 'pruned_ledger_sha256'):
        if not hmac.compare_digest(str(stored[key]), expected[key]):
            raise ApprovalError(f'credential {key} differs from the requested intent')
    # Exact set equality: neither a subset nor a superset may be authorized.
    if stored['paths'] != expected['paths']:
        raise ApprovalError('credential path set differs from the requested exact paths')
    if _timestamp(now, 'now') > expires_at:
        raise ApprovalError('credential has expired')
    spent = set(spent_nonces)
    if any(not isinstance(item, str) for item in spent):
        raise ApprovalError('spent nonce entries must be text')
    if nonce in spent:
        raise ApprovalError('credential nonce was already spent')
    if not hmac.compare_digest(_commit(_secret_bytes(secret), salt, kdf['iterations']), commitment):
        raise ApprovalError('approval secret does not match the credential commitment')
    return dict(credential)
