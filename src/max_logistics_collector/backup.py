"""B1: SQLite backup of an already open managed store; no journal recovery."""

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import threading
import time

from .storage.errors import ManualAuthorTimestampError, StorageError
from .storage.health import validate_history
from .storage.schema import SCHEMA_VERSION
from .storage.sqlite import _check_schema, _check_sidecars

_TABLES = ('runs', 'messages', 'message_versions', 'observations', 'sqlite_sequence')


class BackupError(StorageError):
    """Backup failed; existing data and unsuccessful staging files are preserved."""


class BackupBusyError(BackupError):
    """A SQLite lock prevented this attempt; no unbounded retry."""


class BackupTimeoutError(BackupError):
    """Cooperative deadline expired; not a hard timeout on OS/disk calls."""


@dataclass(frozen=True)
class VerifiedBackup:
    path: Path
    size_bytes: int
    sha256: str
    data_sha256: str
    schema_version: int


class _Deadline:
    def __init__(self, seconds):
        self.until = time.monotonic() + seconds

    def expired(self):
        return time.monotonic() >= self.until

    def check(self):
        if self.expired():
            raise BackupTimeoutError('Backup deadline expired')

    def progress(self, status, remaining, total):
        self.check()
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            error = BackupBusyError('Backup is busy')
        elif status not in (sqlite3.SQLITE_OK, sqlite3.SQLITE_DONE):
            error = BackupError('SQLite backup step failed')
        else:
            return
        error.sqlite_errorcode = status
        raise error


def _connect(path, mode):
    return sqlite3.connect(path.as_uri() + '?mode=' + mode, uri=True,
                           autocommit=True, timeout=0.0)


def _primary_close(connection):
    connection.close()


def _close_owned(owner, connection):
    from . import managed
    errors = []
    try:
        connection.set_progress_handler(None, 0)
    except BaseException as exc:
        errors.append(exc)
    try:
        _primary_close(connection)
    except BaseException as exc:
        errors.append(exc)
    def closed():
        try:
            return managed._is_closed(connection)
        except BaseException as exc:
            errors.append(exc)
            return False
    confirmed = closed()
    if not confirmed:
        try:
            managed._final_close(connection)
        except BaseException as exc:
            errors.append(exc)
        confirmed = closed()
    if confirmed:
        owner._extra_connections.remove(connection)
    else:
        owner._view._active = False
        managed._pending_closes[owner.id] = owner
    if errors or not confirmed:
        if not errors:
            errors.append(BackupError('Backup connection closure is unconfirmed'))
        raise managed.ManagedCleanupError(errors, None if confirmed else owner)


@contextmanager
def _owned_connection(owner, path, mode, deadline):
    connection = _connect(path, mode)
    owner._extra_connections.append(connection)
    try:
        connection.set_progress_handler(lambda: int(deadline.expired()), 1000)
        yield connection
    except BaseException as original:
        try:
            _close_owned(owner, connection)
        except BaseException as cleanup:
            raise BaseExceptionGroup('Backup operation and cleanup failed', [original, cleanup]) from None
        raise
    else:
        _close_owned(owner, connection)


def _restore_source(view, source, busy_timeout):
    errors = []
    for action in (
        lambda: source.set_progress_handler(None, 0),
        lambda: source.execute('ROLLBACK') if source.in_transaction else None,
        lambda: source.execute(f'PRAGMA busy_timeout={busy_timeout}'),
    ):
        try:
            action()
        except BaseException as exc:
            errors.append(exc)
    if errors:
        view._active = False
        raise BackupError('Source connection restoration failed') from BaseExceptionGroup(
            'Source restoration errors', errors)


@contextmanager
def _source_snapshot(view, deadline):
    source = view._connection
    if source.in_transaction:
        raise BackupError('Backup requires a committed idle connection')
    old_timeout = source.execute('PRAGMA busy_timeout').fetchone()[0]
    try:
        source.execute('PRAGMA busy_timeout=0')
        source.set_progress_handler(lambda: int(deadline.expired()), 1000)
        source.execute('BEGIN')
        yield source
    except BaseException as original:
        try:
            _restore_source(view, source, old_timeout)
        except BaseException as cleanup:
            raise BaseExceptionGroup('Backup and source restoration failed', [original, cleanup]) from None
        raise
    else:
        _restore_source(view, source, old_timeout)


def _data_digest(connection, deadline):
    digest = hashlib.sha256()
    from .storage.schema import CATALOG_TABLES,REPLY_TABLES,CASE_TABLES,FLIGHT_TABLES,DIRECTORY_TABLES,STRUCTURE_TABLES
    version=connection.execute('PRAGMA user_version').fetchone()[0]
    for table in _TABLES + (CATALOG_TABLES if version >= 3 else ()) + (REPLY_TABLES if version >= 4 else ()) + (CASE_TABLES if version >= 5 else ()) + (FLIGHT_TABLES if version in (7,8,9,10,11) else ()) + (DIRECTORY_TABLES if version in (9,10,11) else ()) + (STRUCTURE_TABLES if version in (10,11) else ()) + (('manual_author_events',) if version == 11 else ()):
        deadline.check()
        digest.update(table.encode('ascii') + b'\0')
        cursor = connection.execute(f'SELECT * FROM {table} ORDER BY rowid')
        try:
            for row in cursor:
                deadline.check()
                digest.update(json.dumps(row, ensure_ascii=True, separators=(',', ':')).encode('ascii') + b'\n')
        finally:
            cursor.close()
    return digest.hexdigest()


def _validate(connection, expected, deadline):
    deadline.check()
    if _check_schema(connection):
        raise BackupError('Backup has no supported schema')
    if connection.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        raise BackupError('Backup integrity check failed')
    deadline.check()
    if connection.execute('PRAGMA foreign_key_check').fetchall():
        raise BackupError('Backup foreign key check failed')
    validate_history(connection)
    deadline.check()
    if _data_digest(connection, deadline) != expected:
        raise BackupError('Backup stored values differ from source snapshot')


def _copy(source, target, deadline):
    source.backup(target, pages=64, name='main', progress=deadline.progress, sleep=0.0)


def failure_details(error, *, stage=None, started=None):
    """Read only structured backup metadata and numeric codes from caught errors."""
    pending, visited = [error], set()
    details = None
    codes = {}
    while pending and len(visited) < 16:
        current = pending.pop()
        if current is None or id(current) in visited:
            continue
        visited.add(id(current))
        if details is None:
            details = getattr(current, 'backup_diagnostic', None)
        for key in ('sqlite_errorcode', 'winerror'):
            value = getattr(current, key, None)
            if type(value) is int and 0 <= value <= 0xffffffff:
                codes.setdefault(key, value)
        pending.append(current.__cause__ or current.__context__)
        if isinstance(current, BaseExceptionGroup):
            pending.extend(reversed(current.exceptions[:4]))
    if details is None:
        if stage is None or started is None:
            return None
        details = {'stage': stage, 'elapsed_s': round(time.monotonic() - started, 3)}
    return {**codes, **details}


def _backup_to(view, owner, staging_path, *, timeout=5.0):
    view._check_active()
    if threading.get_ident() != owner._thread:
        raise BackupError('Backup must run on the managed owner thread')
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise BackupError('Backup timeout must be finite and positive')
    if not isinstance(staging_path, (str, Path)) or not str(staging_path) or '\0' in str(staging_path):
        raise BackupError('An explicit new staging file is required')
    from .managed import ManagedCleanupError, RegistrationError
    deadline = _Deadline(timeout)
    started = time.monotonic()
    stage = 'prepare'
    try:
        raw = Path(staging_path).absolute()
        if raw.exists() or raw.is_symlink():
            raise BackupError('Staging path already exists')
        target = raw.parent.resolve(strict=True) / raw.name
        if str(target).startswith('\\\\') or ':' in str(target)[2:]:
            raise BackupError('A local staging path is required')
        from .managed import _fixed_ntfs
        try:
            _fixed_ntfs(target.parent)
        except RegistrationError:
            raise BackupError('Unsupported staging filesystem') from None
        _check_sidecars(target)
        _check_sidecars(owner._source_path)
        stage = 'source_snapshot'
        with _source_snapshot(view, deadline) as source:
            # Force a read snapshot and retain it through copy and verification.
            expected = _data_digest(source, deadline)
            schema_version = source.execute("PRAGMA user_version").fetchone()[0]
            stage = 'create'
            with target.open('x+b') as reservation:
                _check_sidecars(target)
                with _owned_connection(owner, target, 'rw', deadline) as copied:
                    copied.execute('PRAGMA foreign_keys=ON')
                    copied.execute('PRAGMA synchronous=FULL')
                    _copy(source, copied, deadline)
                    stage = 'validate_created'
                    _validate(copied, expected, deadline)
                _check_sidecars(target)
                stage = 'validate_reopened'
                with _owned_connection(owner, target, 'ro', deadline) as reopened:
                    _validate(reopened, expected, deadline)
                _check_sidecars(target)
                stage = 'checksum'
                digest = hashlib.sha256()
                reservation.seek(0)
                while block := reservation.read(65536):
                    deadline.check()
                    digest.update(block)
                size = os.fstat(reservation.fileno()).st_size
                result = VerifiedBackup(target, size, digest.hexdigest(), expected, schema_version)
        deadline.check()
        return result
    except (sqlite3.Error, OSError, ValueError, TypeError, StorageError) as exc:
        exc.backup_diagnostic = failure_details(exc, stage=stage, started=started)
        if isinstance(exc, (BackupError, ManagedCleanupError, ManualAuthorTimestampError)):
            raise
        if deadline.expired():
            raise BackupTimeoutError('Backup deadline expired') from None
        if getattr(exc, 'sqlite_errorcode', 0) & 0xff in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise BackupBusyError('Backup is busy') from None
        raise BackupError('Backup failed; staging and source files preserved') from None
    except Exception as exc:
        exc.backup_diagnostic = failure_details(exc, stage=stage, started=started)
        raise
