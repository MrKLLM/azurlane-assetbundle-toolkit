# -*- coding: utf-8 -*-
"""Single-file staged installation with verified backup and durable journal.

CALLER CONTRACT: the caller exclusively controls target, staging, backup and
journal roots plus their ancestors for the entire call. This checks path and
file identity but is not a security boundary against uncooperative processes.
Existing targets have an unavoidable final check/replace race without OS CAS.
No ADB, downloading, directory creation, batch operation or user-data discovery.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
import uuid
from pathlib import Path

_SHA256 = re.compile(r'^[0-9a-fA-F]{64}$')
_RESERVED = re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$', re.I)
_REPARSE = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
_JOURNAL = 'transactions.jsonl'


class StoreError(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def _signature(st: os.stat_result) -> tuple[int, ...]:
    return (st.st_dev, st.st_ino, st.st_size, st.st_nlink, st.st_mtime_ns, st.st_ctime_ns)


def _is_link(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, 'st_file_attributes', 0) & _REPARSE)


def _check_dirs(path: Path) -> None:
    path = Path(os.path.abspath(path))
    for part in reversed([path, *path.parents]):
        try:
            st = os.lstat(part)
        except OSError as exc:
            raise StoreError('unsafe_directory', f'cannot inspect directory {part}: {exc}') from exc
        if _is_link(st) or not stat.S_ISDIR(st.st_mode):
            raise StoreError('unsafe_directory', f'directory is a link or not a directory: {part}')


def _independent_dirs(root: Path, other: Path, code='overlapping_roots') -> None:
    """Reject equal or ancestor-related roots, while allowing common parents."""
    def identity(path: Path) -> tuple[int, int]:
        st = os.stat(path)
        if not st.st_ino:
            raise StoreError('unverifiable_identity', f'no reliable directory identity: {path}')
        return st.st_dev, st.st_ino
    root_id, other_id = identity(root), identity(other)
    if (root_id == other_id
            or any(identity(part) == other_id for part in root.parents)
            or any(identity(part) == root_id for part in other.parents)):
        raise StoreError(code, 'target, backup and journal directories must be independent')


def _relative_parts(relative_path: str) -> list[str]:
    if not isinstance(relative_path, str) or not relative_path or '\\' in relative_path:
        raise StoreError('invalid_path', 'relative path must be non-empty and use / separators')
    parts = relative_path.split('/')
    for part in parts:
        if (part in ('', '.', '..') or part[-1:] in (' ', '.') or _RESERVED.fullmatch(part)
                or any(ord(c) < 32 or c in ':*?\"<>|' for c in part)):
            raise StoreError('invalid_path', 'relative path contains an unsafe component')
    return parts


def _digest_value(value: str, name: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise StoreError('invalid_digest', f'{name} must be a full SHA-256 hex digest')
    return value.lower()


def _regular(path: Path) -> os.stat_result:
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise StoreError('file_unavailable', f'cannot inspect {path}: {exc}') from exc
    if _is_link(st) or not stat.S_ISREG(st.st_mode):
        raise StoreError('unsafe_file', f'not a regular non-symlink file: {path}')
    if st.st_nlink != 1:
        raise StoreError('unsafe_hardlink', f'file must have exactly one hard link: {path}')
    return st


def _opened_file(path: Path):
    before = _regular(path)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0))
    except OSError as exc:
        raise StoreError('file_unavailable', f'cannot open {path}: {exc}') from exc
    try:
        actual = os.fstat(fd)
        if _signature(actual) != _signature(before) or not stat.S_ISREG(actual.st_mode) or actual.st_nlink != 1:
            raise StoreError('file_changed', f'file changed during open: {path}')
        return os.fdopen(fd, 'rb'), _signature(actual)
    except Exception:
        os.close(fd)
        raise


def _hash_file(path: Path) -> tuple[str, tuple[int, ...]]:
    source, before = _opened_file(path)
    h = hashlib.sha256()
    with source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            h.update(chunk)
        after = _signature(os.fstat(source.fileno()))
    if after != before or _signature(_regular(path)) != before:
        raise StoreError('file_changed', f'file changed during hashing: {path}')
    return h.hexdigest(), before


def _absent(path: Path) -> bool:
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError as exc:
        raise StoreError('file_unavailable', f'cannot inspect {path}: {exc}') from exc
    return False


def _copy_checked(source_path: Path, destination_fd: int, expected: str) -> None:
    try:
        source, before = _opened_file(source_path)
    except Exception:
        os.close(destination_fd)
        raise
    h = hashlib.sha256()
    with source, os.fdopen(destination_fd, 'wb') as destination:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            destination.write(chunk)
            h.update(chunk)
        destination.flush()
        os.fsync(destination.fileno())
        after = _signature(os.fstat(source.fileno()))
    if before != after or _signature(_regular(source_path)) != before:
        raise StoreError('file_changed', f'file changed during copy: {source_path}')
    if h.hexdigest() != expected:
        raise StoreError('hash_mismatch', f'copied source hash differs from expected: {source_path}')


def _check_target(path: Path, expected_old: str | None, identity: tuple[int, ...] | None) -> None:
    if expected_old is None:
        if not _absent(path):
            raise StoreError('target_appeared', 'target was expected absent but now exists')
        return
    if _absent(path):
        raise StoreError('target_missing', 'expected old target is missing')
    digest, signature = _hash_file(path)
    if digest != expected_old or (identity is not None and signature != identity):
        raise StoreError('target_changed', 'target differs from the explicitly expected old file')


def _flush_directory(path: Path) -> None:
    """Best effort directory metadata flush; Windows may not support opening dirs."""
    if os.name == 'nt':
        return
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _append_journal(journal_dir: Path, record: dict) -> None:
    path = journal_dir / _JOURNAL
    payload = json.dumps(record, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('ascii') + b'\n'
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    if not _absent(path):
        _regular(path)
    fd = os.open(path, flags, 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise StoreError('unsafe_journal', 'journal must be a singly linked regular file')
        view = memoryview(payload)
        while view:
            count = os.write(fd, view)
            if count <= 0:
                raise StoreError('journal_write_failed', 'journal write made no progress')
            view = view[count:]
        os.fsync(fd)
    finally:
        os.close(fd)
    _flush_directory(journal_dir)


def read_journal(journal_dir: str | os.PathLike) -> list[dict]:
    """Read complete JSONL events; malformed or truncated tail fails closed."""
    root = Path(os.path.abspath(os.fspath(journal_dir)))
    _check_dirs(root)
    path = root / _JOURNAL
    if _absent(path):
        return []
    _regular(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise StoreError('journal_unreadable', str(exc)) from exc
    if raw and not raw.endswith(b'\n'):
        raise StoreError('journal_truncated', 'journal ends with an incomplete event')
    events = []
    for line in raw.splitlines():
        try:
            value = json.loads(line.decode('ascii'))
        except (UnicodeError, ValueError) as exc:
            raise StoreError('journal_corrupt', 'journal contains invalid JSON') from exc
        if (not isinstance(value, dict) or not isinstance(value.get('event'), str)
                or not re.fullmatch(r'[0-9a-f]{32}', str(value.get('txid', '')))):
            raise StoreError('journal_corrupt', 'journal event has invalid shape')
        events.append(value)
    return events


def pending_transactions(journal_dir: str | os.PathLike) -> list[dict]:
    """Summarize transactions without performing recovery or modifying files."""
    states = {}
    for event in read_journal(journal_dir):
        txid = event['txid']
        kind = event['event']
        if kind == 'prepared':
            if txid in states:
                raise StoreError('journal_corrupt', 'duplicate transaction preparation')
            required = {'event', 'txid', 'relative_path', 'target_path', 'backup_path',
                        'expected_old_sha256', 'expected_new_sha256', 'backup_sha256', 'state'}
            if set(event) != required or event.get('state') != 'prepared' or event.get('backup_path') is not None:
                raise StoreError('journal_corrupt', 'invalid preparation event shape')
            _relative_parts(event['relative_path'])
            _digest_value(event['expected_new_sha256'], 'journal expected_new_sha256')
            if event['expected_old_sha256'] is not None:
                _digest_value(event['expected_old_sha256'], 'journal expected_old_sha256')
            elif event.get('backup_path') is not None or event.get('backup_sha256') is not None:
                raise StoreError('journal_corrupt', 'new-file transaction cannot have an old-file backup')
            states[txid] = event
        elif kind == 'progress':
            if txid not in states or states[txid].get('terminal'):
                raise StoreError('journal_corrupt', 'progress event lacks one pending preparation')
            allowed_fields = {'event', 'txid', 'relative_path', 'target_path',
                              'backup_path', 'expected_old_sha256', 'expected_new_sha256',
                              'backup_sha256', 'state'}
            if set(event) != allowed_fields:
                raise StoreError('journal_corrupt', 'progress event has unexpected fields')
            if states[txid].get('expected_old_sha256') is None:
                raise StoreError('journal_corrupt', 'new-file transaction cannot have backup progress')
            for key in ('relative_path', 'target_path', 'expected_old_sha256', 'expected_new_sha256'):
                if event.get(key) != states[txid].get(key):
                    raise StoreError('journal_corrupt', 'progress event changes transaction identity')
            current = states[txid].get('state')
            next_state = event.get('state')
            if next_state == 'backup_allocated':
                backup_path = event.get('backup_path')
                if (not isinstance(backup_path, str) or Path(backup_path).name != f"backup-{txid}.bin"
                        or event.get('backup_sha256') is not None):
                    raise StoreError('journal_corrupt', 'invalid backup allocation event')
            elif next_state == 'backup_verified':
                _digest_value(event.get('backup_sha256'), 'journal backup_sha256')
                if Path(str(event.get('backup_path'))).name != f"backup-{txid}.bin":
                    raise StoreError('journal_corrupt', 'verified backup path does not match transaction id')
            allowed = {'prepared': 'backup_allocated',
                       'backup_allocated': 'backup_verified'}
            if allowed.get(current) != next_state:
                raise StoreError('journal_corrupt', 'transaction progress is out of order')
            states[txid].update({k: event.get(k) for k in ('backup_path', 'backup_sha256', 'state')})
        elif kind in ('installed', 'recovered'):
            if kind == 'recovered' and txid in states and states[txid].get('terminal') == 'recovered':
                if (set(event) != {'event', 'txid', 'restored_sha256', 'recovery_id',
                                   'expected_old_sha256', 'expected_new_sha256'}
                        or event.get('recovery_id') != txid
                        or event.get('expected_old_sha256') != states[txid].get('expected_old_sha256')
                        or event.get('expected_new_sha256') != states[txid].get('expected_new_sha256')
                        or event.get('restored_sha256') != states[txid].get('expected_old_sha256')):
                    raise StoreError('journal_corrupt', 'repeated recovery event changes transaction identity')
                continue
            if txid not in states or states[txid].get('terminal'):
                raise StoreError('journal_corrupt', 'terminal event lacks one pending preparation')
            state = states[txid].get('state')
            if kind == 'installed' and (state != 'backup_verified' and states[txid].get('expected_old_sha256') is not None):
                raise StoreError('journal_corrupt', 'installed event lacks a verified backup')
            if kind == 'recovered' and state != 'backup_verified' and states[txid].get('expected_old_sha256') is not None:
                raise StoreError('journal_corrupt', 'recovery event lacks a verified backup')
            if kind == 'recovered' and event.get('recovery_id') != states[txid].get('txid'):
                raise StoreError('journal_corrupt', 'recovery event id does not match its transaction')
            required_terminal = {'event', 'txid', 'expected_old_sha256', 'expected_new_sha256'}
            required_terminal |= {'installed_sha256', 'backup_sha256', 'state'} if kind == 'installed' else {'restored_sha256', 'recovery_id'}
            if set(event) != required_terminal:
                raise StoreError('journal_corrupt', 'terminal event has unexpected fields')
            if (event.get('expected_old_sha256') != states[txid].get('expected_old_sha256')
                    or event.get('expected_new_sha256') != states[txid].get('expected_new_sha256')):
                raise StoreError('journal_corrupt', 'terminal event changes transaction identity')
            expected_digest = states[txid].get(
                'expected_new_sha256' if kind == 'installed' else 'expected_old_sha256')
            if event.get('installed_sha256', event.get('restored_sha256')) != expected_digest:
                raise StoreError('journal_corrupt', 'terminal digest does not match transaction expectation')
            if kind == 'installed' and event.get('backup_sha256') != states[txid].get('backup_sha256'):
                raise StoreError('journal_corrupt', 'installed event changes backup digest')
            states[txid]['terminal'] = kind
        else:
            raise StoreError('journal_corrupt', 'unknown journal event')
    return [event for event in states.values() if not event.get('terminal')]


def recover_one(*, target_root: str | os.PathLike, backup_dir: str | os.PathLike,
                journal_dir: str | os.PathLike, txid: str) -> dict:
    """Restore one pending, verified old-file backup; never overwrites unknown bytes.

    The caller must exclusively control all roots. Recovery requires the target
    to still hash as the transaction's installed new bytes, or to be absent when
    restoring a previously absent target. A crash after restoration but before
    the recovery event is safe to retry because the restored old hash is accepted.
    """
    try:
        root, backups, journal = (Path(os.path.abspath(os.fspath(p))) for p in
                                  (target_root, backup_dir, journal_dir))
        for path in (root, backups, journal):
            _check_dirs(path)
        _independent_dirs(root, backups)
        _independent_dirs(root, journal)
        _independent_dirs(backups, journal)
        matches = [e for e in pending_transactions(journal) if e['txid'] == txid]
        if len(matches) != 1:
            raise StoreError('recovery_not_pending', 'transaction is not uniquely pending')
        event = matches[0]
        parts = _relative_parts(event['relative_path'])
        target = root.joinpath(*parts)
        if Path(event.get('target_path', '')) != target:
            raise StoreError('journal_corrupt', 'journal target does not match relative path and configured root')
        if not target.parent.is_dir():
            raise StoreError('unsafe_directory', 'target parent is unavailable')
        _check_dirs(target.parent)
        old_hash = event['expected_old_sha256']
        new_hash = event['expected_new_sha256']
        if event.get('state') != 'backup_verified' and old_hash is not None:
            raise StoreError('recovery_backup_missing', 'transaction never verified its backup')
        _digest_value(new_hash, 'journal expected_new_sha256')
        if old_hash is not None:
            _digest_value(old_hash, 'journal expected_old_sha256')
        if old_hash is None:
            if not _absent(target):
                raise StoreError('recovery_conflict', 'new target is present; manual review required')
        else:
            if event.get('backup_path') is None:
                raise StoreError('recovery_backup_missing', 'backup allocation did not complete; manual review required')
            backup = Path(event['backup_path'])
            if (backup.parent != backups or backup.name != f"backup-{txid}.bin"
                    or event.get('state') != 'backup_verified'):
                raise StoreError('journal_corrupt', 'backup path escapes the configured backup directory')
            backup_hash, backup_identity = _hash_file(backup)
            if backup_hash != old_hash or backup_hash != event['backup_sha256']:
                raise StoreError('backup_hash_mismatch', 'journal backup does not match expected old digest')
            if _absent(target):
                raise StoreError('recovery_conflict', 'target missing; manual review required')
            target_hash, _ = _hash_file(target)
            if target_hash not in (new_hash, old_hash):
                raise StoreError('recovery_conflict', 'target has third-party bytes; manual review required')
            if target_hash != old_hash:
                fd, tmp_name = tempfile.mkstemp(prefix='.dsh-recover-', dir=target.parent)
                tmp = Path(tmp_name)
                try:
                    _copy_checked(backup, fd, old_hash)
                    check, _ = _hash_file(tmp)
                    if check != old_hash:
                        raise StoreError('restore_hash_mismatch', 'restored temp file is corrupt')
                    now_hash, now_identity = _hash_file(backup)
                    if now_hash != old_hash or now_identity != backup_identity:
                        raise StoreError('backup_changed', 'verified backup changed during recovery')
                    _check_target(target, new_hash, None)
                    os.replace(tmp, target)
                    _flush_directory(target.parent)
                    tmp = None
                finally:
                    if tmp is not None:
                        try:
                            os.unlink(tmp)
                        except OSError:
                            pass
        _append_journal(journal, {'event': 'recovered', 'txid': txid,
                                 'restored_sha256': old_hash, 'recovery_id': txid,
                                 'expected_old_sha256': old_hash,
                                 'expected_new_sha256': new_hash})
        return {'ok': True, 'code': 'recovered', 'txid': txid,
                'restored_sha256': old_hash, 'target_path': str(target)}
    except StoreError as exc:
        return {'ok': False, 'code': exc.code, 'error': str(exc)}
    except (OSError, ValueError, TypeError) as exc:
        return {'ok': False, 'code': 'io_error', 'error': f'{type(exc).__name__}: {exc}'}


def _before_commit() -> None:
    """Test-only fault injection seam; production implementation is a no-op."""


def _install_new(temporary: Path, target: Path) -> None:
    """Atomically install a new file without overwriting an existing target.

    Windows: os.rename refuses an existing destination (FileExistsError) and moves
    the temporary name itself, so no hard-linked temporary has to be unlinked.  A
    deletion redirector (WorkBuddy safe-delete -> Recycle Bin, docs §256) would keep
    that extra link alive and trip the nlink==1 checks.  On POSIX, rename would
    overwrite an existing target, so the hard-link then unlink pair stays there.
    """
    if os.name == 'nt':
        try:
            os.rename(temporary, target)
        except FileExistsError as exc:
            raise StoreError('target_appeared', 'target appeared before atomic installation') from exc
        return
    try:
        os.link(temporary, target, follow_symlinks=False)
    except FileExistsError as exc:
        raise StoreError('target_appeared', 'target appeared before atomic installation') from exc
    os.unlink(temporary)


def store_one(*, target_root: str | os.PathLike, backup_dir: str | os.PathLike,
              journal_dir: str | os.PathLike, relative_path: str,
              staging_file: str | os.PathLike, expected_new_sha256: str,
              expected_old_sha256: str | None) -> dict:
    """Install one staged file after a durable prepared event and verified backup.

    Roots and target parent must already exist and be exclusively controlled.
    For old files, a journal event is fsynced before backup creation; the event
    is updated with a uniquely allocated backup name before bytes are copied.
    A failure can return installed=True if the process failed after replacement.
    Existing-file replacement has an unfixable portable check/replace race.
    """
    result = {'ok': False, 'code': 'not_started', 'phase': 'validate', 'txid': None,
              'target_path': None, 'backup_path': None, 'backup_verified': False,
              'backup_sha256': None, 'staging_sha256': None, 'installed': False,
              'temp_path': None, 'error': None}
    temporary = None
    temporary_identity = None
    txid = uuid.uuid4().hex
    try:
        parts = _relative_parts(relative_path)
        new_hash = _digest_value(expected_new_sha256, 'expected_new_sha256')
        old_hash = None if expected_old_sha256 is None else _digest_value(expected_old_sha256, 'expected_old_sha256')
        root, backups, journal = (Path(os.path.abspath(os.fspath(p))) for p in
                                  (target_root, backup_dir, journal_dir))
        stage = Path(os.path.abspath(os.fspath(staging_file)))
        target = root.joinpath(*parts)
        result.update(target_path=str(target), txid=txid)
        for path in (root, backups, journal, stage.parent, target.parent):
            _check_dirs(path)
        _independent_dirs(root, backups)
        _independent_dirs(root, journal)
        _independent_dirs(backups, journal)
        if os.path.normcase(str(stage)) == os.path.normcase(str(target)):
            raise StoreError('same_source_target', 'staging and target must be independent files')
        stage_hash, stage_signature = _hash_file(stage)
        result['staging_sha256'] = stage_hash
        if stage_hash != new_hash:
            raise StoreError('staging_hash_mismatch', 'staging SHA-256 does not match expected new digest')
        result['phase'] = 'check_old'
        old_identity = None
        if old_hash is not None:
            if _absent(target):
                raise StoreError('target_missing', 'expected old target is missing')
            old_digest, old_identity = _hash_file(target)
            if old_digest != old_hash:
                raise StoreError('target_changed', 'target differs from expected old digest')
            if old_identity[:2] == stage_signature[:2]:
                raise StoreError('same_source_target', 'staging and target refer to the same file')
        else:
            _check_target(target, None, None)
        event = {'event': 'prepared', 'txid': txid, 'relative_path': relative_path,
                 'target_path': str(target), 'backup_path': None,
                 'expected_old_sha256': old_hash, 'expected_new_sha256': new_hash,
                 'backup_sha256': None, 'state': 'prepared'}
        _append_journal(journal, event)
        result['phase'] = 'journal_prepared'
        backup = None
        backup_identity = None
        if old_hash is not None:
            backup = backups / ('backup-' + txid + '.bin')
            event.update(event='progress', backup_path=str(backup), state='backup_allocated')
            _append_journal(journal, event)
            result['backup_path'] = str(backup)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
            fd = os.open(backup, flags, 0o600)
            _copy_checked(target, fd, old_hash)
            _flush_directory(backups)
            backup_hash, backup_identity = _hash_file(backup)
            result['backup_sha256'] = backup_hash
            if backup_hash != old_hash:
                raise StoreError('backup_hash_mismatch', 'backup verification failed')
            _check_target(target, old_hash, old_identity)
            result['backup_verified'] = True
            event.update(event='progress', backup_sha256=backup_hash, state='backup_verified')
            _append_journal(journal, event)
        result['phase'] = 'stage_target'
        fd, temporary_name = tempfile.mkstemp(prefix='.dsh-safe-', dir=target.parent)
        temporary = Path(temporary_name)
        result['temp_path'] = str(temporary)
        temporary_identity = _signature(_regular(temporary))[:2]
        _copy_checked(stage, fd, new_hash)
        copied_hash, _ = _hash_file(temporary)
        if copied_hash != new_hash:
            raise StoreError('temporary_hash_mismatch', 'target-directory temporary file differs')
        _before_commit()
        result['phase'] = 'precommit'
        for directory in (root, target.parent, backups, journal, stage.parent):
            _check_dirs(directory)
        stage_check, stage_now = _hash_file(stage)
        if stage_check != new_hash or stage_now != stage_signature:
            raise StoreError('staging_changed', 'staging file changed before installation')
        temp_hash, temp_signature = _hash_file(temporary)
        if temp_hash != new_hash or temp_signature[:2] != temporary_identity:
            raise StoreError('temporary_changed', 'temporary file changed before installation')
        if backup is not None:
            backup_hash, now = _hash_file(backup)
            if backup_hash != old_hash or now != backup_identity:
                result['backup_verified'] = False
                raise StoreError('backup_changed', 'backup changed before installation')
        _check_target(target, old_hash, old_identity)
        result['phase'] = 'install'
        if old_hash is None:
            _install_new(temporary, target)
            result['installed'] = True
        else:
            os.replace(temporary, target)
            result['installed'] = True
        temporary = None
        result['temp_path'] = None
        result['phase'] = 'verify_installed'
        final_hash, _ = _hash_file(target)
        if final_hash != new_hash:
            raise StoreError('installed_unverified', 'installed file failed verification')
        _append_journal(journal, {'event': 'installed', 'txid': txid,
                                  'installed_sha256': final_hash, 'backup_sha256': result['backup_sha256'],
                                  'expected_old_sha256': old_hash, 'expected_new_sha256': new_hash,
                                  'state': 'complete'})
        result.update(ok=True, code='ok', phase='complete', installed_sha256=final_hash)
    except StoreError as exc:
        result.update(code=exc.code, error=str(exc))
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        result.update(code='io_error', error=f'{type(exc).__name__}: {exc}')
    finally:
        if temporary is not None:
            try:
                current = os.lstat(temporary)
                if (not _is_link(current) and stat.S_ISREG(current.st_mode)
                        and (current.st_dev, current.st_ino) == temporary_identity):
                    os.unlink(temporary)
                    result['temp_path'] = None
            except FileNotFoundError:
                result['temp_path'] = None
            except OSError as exc:
                result['cleanup_error'] = str(exc)
    return result
