# -*- coding: utf-8 -*-
"""Single-file staged installation with independent, verified old-file backup.

CALLER CONTRACT: the caller must exclusively control the target, staging, backup
and their ancestor directories for the entire call. This module checks link
and path identities and rechecks both byte streams immediately before install,
other than the inherent final race described below; it is not an OS-enforced
lock or a security boundary against uncooperative processes.

There is no portable atomic compare-and-swap for replacing an existing file:
those processes can change the target between the final check and os.replace.
Use only when exclusive writing and stable directory names are guaranteed.
For a new file os.link provides atomic no-overwrite installation; if hard links
are unsupported, the operation fails rather than falling back to overwrite.
No ADB, downloads, directory creation, batch operation or user data discovery.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
import uuid
from pathlib import Path

_SHA256 = re.compile(r'^[0-9a-fA-F]{64}$')
_RESERVED = re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$', re.I)
_REPARSE = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)


class StoreError(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def _signature(st: os.stat_result) -> tuple[int, ...]:
    return (st.st_dev, st.st_ino, st.st_size, st.st_nlink,
            st.st_mtime_ns, st.st_ctime_ns)


def _is_link(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, 'st_file_attributes', 0) & _REPARSE)


def _check_dirs(path: Path) -> None:
    """Reject symbolic links and Windows reparse points in every ancestor."""
    path = Path(os.path.abspath(path))
    chain = [path, *path.parents]
    for part in reversed(chain):
        try:
            st = os.lstat(part)
        except OSError as exc:
            raise StoreError('unsafe_directory', f'cannot inspect directory {part}: {exc}') from exc
        if _is_link(st) or not stat.S_ISDIR(st.st_mode):
            raise StoreError('unsafe_directory', f'directory is a link or not a directory: {part}')


def _independent_dirs(root: Path, backups: Path) -> None:
    """Reject physical overlap, including aliases not apparent in path strings."""
    def identity(path: Path) -> tuple[int, int]:
        st = os.stat(path)
        if not st.st_ino:
            raise StoreError('unverifiable_identity', f'no reliable directory identity: {path}')
        return st.st_dev, st.st_ino

    root_id, backup_id = identity(root), identity(backups)
    if (any(identity(part) == backup_id for part in (root, *root.parents))
            or any(identity(part) == root_id for part in (backups, *backups.parents))):
        raise StoreError('overlapping_roots', 'target and backup directories must be independent')


def _relative_parts(relative_path: str) -> list[str]:
    if not isinstance(relative_path, str) or not relative_path or '\\' in relative_path:
        raise StoreError('invalid_path', 'relative path must be non-empty and use / separators')
    parts = relative_path.split('/')
    for part in parts:
        if (part in ('', '.', '..') or part[-1:] in (' ', '.') or _RESERVED.fullmatch(part)
                or any(ord(c) < 32 or c in ':*?"<>|' for c in part)):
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
    """Open a checked file; compare the opened object to the non-following stat."""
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
    """Stream a verified source into an already exclusively created file."""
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


def _before_commit() -> None:
    """Internal fault-injection seam; production implementation is a no-op."""


def store_one(*, target_root: str | os.PathLike, backup_dir: str | os.PathLike,
              relative_path: str, staging_file: str | os.PathLike,
              expected_new_sha256: str, expected_old_sha256: str | None) -> dict:
    """Install one file and return evidence; caller must hold exclusive access.

    ``expected_old_sha256`` is mandatory: pass None to explicitly assert the
    target does not exist, or its full expected SHA-256 to update an old file.
    Root, backup dir and target parent must already exist. Backups are uniquely
    named and never overwritten. A failed result can have ``installed=True`` if
    an error happens after installation; consult ``backup_verified`` and paths.
    No function here guarantees atomic CAS for an existing target.
    """
    result = {'ok': False, 'code': 'not_started', 'phase': 'validate',
              'target_path': None, 'backup_path': None, 'backup_verified': False,
              'backup_sha256': None, 'staging_sha256': None,
              'installed': False, 'temp_path': None, 'error': None}
    temporary = None
    temporary_identity = None
    try:
        parts = _relative_parts(relative_path)
        new_hash = _digest_value(expected_new_sha256, 'expected_new_sha256')
        old_hash = (None if expected_old_sha256 is None else
                    _digest_value(expected_old_sha256, 'expected_old_sha256'))
        root = Path(os.path.abspath(os.fspath(target_root)))
        backups = Path(os.path.abspath(os.fspath(backup_dir)))
        stage = Path(os.path.abspath(os.fspath(staging_file)))
        target = root.joinpath(*parts)
        result['target_path'] = str(target)
        root_norm, backup_norm = os.path.normcase(str(root)), os.path.normcase(str(backups))
        try:
            common = os.path.commonpath([root_norm, backup_norm])
        except ValueError:
            common = None
        if common in (root_norm, backup_norm):
            raise StoreError('overlapping_roots', 'target and backup directories must be independent')
        _check_dirs(root)
        _check_dirs(target.parent)
        _check_dirs(backups)
        _check_dirs(stage.parent)
        _independent_dirs(root, backups)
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
                raise StoreError('target_changed', 'target differs from the expected old digest')
            if old_identity[:2] == stage_signature[:2]:
                raise StoreError('same_source_target', 'staging and target refer to the same file')
        else:
            _check_target(target, None, None)
        if old_hash is not None:
            result['phase'] = 'backup'
            backup = backups / ('backup-' + uuid.uuid4().hex + '.bin')
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
            fd = os.open(backup, flags, 0o600)
            result['backup_path'] = str(backup)
            _copy_checked(target, fd, old_hash)
            backup_hash, backup_identity = _hash_file(backup)
            result['backup_sha256'] = backup_hash
            if backup_hash != old_hash:
                raise StoreError('backup_hash_mismatch', 'backup verification failed')
            _check_target(target, old_hash, old_identity)
            result['backup_verified'] = True
        else:
            backup = None
            backup_identity = None
        result['phase'] = 'stage_target'
        fd, temporary_name = tempfile.mkstemp(prefix='.dsh-safe-', dir=target.parent)
        temporary = Path(temporary_name)
        result['temp_path'] = str(temporary)
        try:
            temporary_identity = _signature(_regular(temporary))[:2]
        except Exception:
            os.close(fd)
            raise
        _copy_checked(stage, fd, new_hash)
        copied_hash, _ = _hash_file(temporary)
        if copied_hash != new_hash:
            raise StoreError('temporary_hash_mismatch', 'target-directory temporary file differs')
        _before_commit()
        result['phase'] = 'precommit'
        for directory in (root, target.parent, backups, stage.parent):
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
            try:
                os.link(temporary, target, follow_symlinks=False)
            except FileExistsError as exc:
                raise StoreError('target_appeared', 'target appeared before atomic installation') from exc
            result['installed'] = True
            os.unlink(temporary)
        else:
            os.replace(temporary, target)
            result['installed'] = True
        temporary = None
        result['temp_path'] = None
        result['phase'] = 'verify_installed'
        final_hash, _ = _hash_file(target)
        if final_hash != new_hash:
            raise StoreError('installed_unverified', 'installed file failed verification')
        result.update(ok=True, code='ok', phase='complete', installed_sha256=final_hash)
    except StoreError as exc:
        result.update(code=exc.code, error=str(exc))
    except (OSError, ValueError, TypeError) as exc:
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
