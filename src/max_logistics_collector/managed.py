"""Explicit Windows managed profile. No registration or I/O at import time.

Cooperating processes share the default profile; external clients must be closed.
This is not capture, SQLite recovery, activation, or run-state recovery.
"""

from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sqlite3
import stat
import threading
from uuid import UUID, uuid4

from .access import _api, _open, freeze_files, session_gate
from .storage import open_store
from .storage.errors import StorageError
from .storage.sqlite import Store
from .storage.sqlite import _check_schema
from .storage.health import validate_history


class RegistrationError(RuntimeError):
    """Missing, unsupported, conflicting or unsafe registration/database."""


class ManagedCleanupError(StorageError):
    """Close failed; pending_close owns protection if closure is unconfirmed."""

    def __init__(self, errors, pending_close=None):
        super().__init__('Managed cleanup failed; inspect pending_close before continuing')
        self.errors = tuple(errors)
        self.pending_close = pending_close


class _ManagedStore(Store):
    """Store-compatible view, permanently revoked when its managed scope exits."""

    _active = True

    def _check_active(self):
        if not self._active:
            raise StorageError('Managed Store is outside its lifetime')

    def storage_identity(self):
        """Detached identity of this verified, pinned managed storage session."""
        self._check_active()
        descriptor=self._owner._descriptor
        return {'storage_id':descriptor.storage_id,'generation':descriptor.generation,
                'active':asdict(descriptor.active)}

    def backup_to(self, staging_path, *, timeout=5.0):
        """Verified standalone copy using this session's already held gate."""
        self._check_active()
        from .backup import _backup_to
        return _backup_to(self, self._owner, staging_path, timeout=timeout)

    def enable_reply_authors(self, backup_path, *, timeout=30.0):
        """Explicit v1→v2 extension, only after verified/reopened native backup.

        Backup retains the old schema and full history. No automatic migration
        on open, registration, restore or normal observation.
        """
        return self._verified_migration(backup_path, self._enable_reply_authors, timeout=timeout)

    def enable_terminal_catalog(self, backup_path, *, timeout=30.0):
        """Explicit v2→v3 extension; never automatic on open/import/report."""
        return self._verified_migration(backup_path, self._enable_terminal_catalog, timeout=timeout)

    def enable_reply_relations(self,backup_path,*,timeout=30.0):
        """Explicit additive v3→v4, after verified/reopened native backup."""
        return self._verified_migration(backup_path,self._enable_reply_relations,timeout=timeout)

    def enable_cases(self,backup_path,*,timeout=30.0):
        """Explicit v4→v5 on the registered DB, after verified native backup."""
        return self._verified_migration(backup_path,self._enable_cases,timeout=timeout)

    def enable_flight_decisions(self, backup_path, *, timeout=30.0):
        """Explicit v5→v7; verified native backup precedes the first schema write."""
        return self._verified_migration(backup_path, self._enable_flight_decisions, timeout=timeout)

    def enable_flight_exclusions(self, backup_path, *, timeout=30.0):
        """Explicit v7→v8 with verified backup; never on normal open."""
        return self._verified_migration(backup_path, self._enable_flight_exclusions, timeout=timeout)

    def enable_terminal_directory(self, backup_path, *, timeout=30.0):
        """Explicit additive v8→v9 after verified backup; no automatic migration."""
        return self._verified_migration(backup_path,self._enable_terminal_directory,timeout=timeout)

    def enable_manual_authors(self, backup_path, *, timeout=30.0):
        return self._verified_migration(backup_path, self._enable_manual_authors, timeout=timeout)

    def enable_catalog_structure(self,backup_path,*,timeout=30.0):
        return self._verified_migration(backup_path,self._enable_catalog_structure,timeout=timeout)

    def _verified_migration(self, backup_path, migrate, *, timeout):
        self._check_active()
        from .backup import _Deadline, _owned_connection
        deadline = _Deadline(timeout)
        verified = self.backup_to(backup_path, timeout=timeout)
        # Native backup already verifies application history and a readonly
        # reopen. Exercise the public reader too before the first source write.
        deadline.check()
        with _owned_connection(self._owner, verified.path, 'ro', deadline) as connection:
            copied = Store(connection)
            with self._read():
                run_ids = [row[0] for row in self._connection.execute('SELECT id FROM runs')]
            for run_id in run_ids:
                deadline.check()
                if copied.get_run(run_id) != self.get_run(run_id):
                    raise StorageError('Backup public run verification failed')
                if copied.list_run_observations(run_id) != self.list_run_observations(run_id):
                    raise StorageError('Backup public observation verification failed')
        deadline.check()
        migrate()
        return verified

    def publish_backup(self, backup_id, *, trigger='initial', run_id=None, timeout=30.0):
        """Create/verify/publish one attempt; retry by the same explicit UUID."""
        self._check_active()
        from .backup_catalog import publish_backup
        return publish_backup(self, backup_id, trigger=trigger, run_id=run_id, timeout=timeout)

    def backup_catalog(self, *, timeout=30.0):
        """Validate and return the current index; no fallback to directory names."""
        self._check_active()
        from .backup_catalog import read_catalog
        return read_catalog(self, timeout=timeout)

    def _read(self):
        self._check_active()
        return super()._read()

    def _write(self):
        self._check_active()
        return super()._write()

    def _fetch_run(self, run_id):
        self._check_active()
        return super()._fetch_run(run_id)

    def close(self):
        self._check_active()
        return super().close()

    def __enter__(self):
        self._check_active()
        return self


def _final_close(connection):
    """One explicit final close, independent of the Store.close wrapper."""
    sqlite3.Connection.close(connection)


def _is_closed(connection):
    """CPython sqlite3 closed-state check without SQL, clock or message matching."""
    try:
        sqlite3.Connection.in_transaction.__get__(connection)
    except sqlite3.ProgrammingError:
        return True
    return False


_pending_closes = {}  # strong ownership, never rely on exception lifetime/GC/__del__


def pending_managed_closes():
    """Return this process's retained close owners; retry on their owning thread."""
    return tuple(_pending_closes.values())


class PendingManagedClose:
    """Own raw SQLite, identity pin and gate until closure is confirmed.

    retry_close performs at most ONE final close per explicit call. It cannot
    release protection while SQLite is still open. Not a Store/connection API.
    """

    def __init__(self):
        self._id = str(uuid4())
        self._thread = threading.get_ident()
        self._resources = None
        self._store = None
        self._view = None
        self._released = False
        self._extra_connections = []
        self._source_path = None

    @property
    def id(self):
        return self._id

    @property
    def released(self):
        return self._released

    def _complete(self, *, initial):
        if self._released:
            return
        if threading.get_ident() != self._thread:
            raise RuntimeError('Managed cleanup must run on its owning thread')
        if self._view is not None:
            self._view._active = False
        _pending_closes[self.id] = self
        errors = []
        def confirmed_closed(connection):
            try:
                return _is_closed(connection)
            except BaseException as exc:
                errors.append(exc)
                return False
        all_closed = True
        if self._store is not None:
            connection = self._store._connection
            if initial:
                try:
                    self._store.close()
                except BaseException as exc:
                    errors.append(exc)
            closed = confirmed_closed(connection)
            if not closed:
                try:
                    _final_close(connection)
                except BaseException as exc:
                    errors.append(exc)
                closed = confirmed_closed(connection)
            all_closed = closed
        for connection in tuple(self._extra_connections):
            closed = confirmed_closed(connection)
            # Backup already made its bounded primary/final attempts. Context
            # exit probes only; an explicit retry_close gets one further attempt.
            if not closed and not initial:
                try:
                    _final_close(connection)
                except BaseException as exc:
                    errors.append(exc)
                closed = confirmed_closed(connection)
            if closed:
                self._extra_connections.remove(connection)
            else:
                all_closed = False
        if not all_closed:
            if not errors:
                errors.append(StorageError('SQLite closure could not be confirmed'))
            failure = ManagedCleanupError(errors, self)
            raise failure from BaseExceptionGroup('SQLite close attempts', errors)
        self._resources.close()
        self._released = True
        _pending_closes.pop(self.id, None)
        if errors:
            failure = ManagedCleanupError(errors)
            raise failure from BaseExceptionGroup('SQLite close attempts', errors)

    def retry_close(self):
        """Explicit bounded retry; view stays revoked, success releases pin/gate."""
        self._complete(initial=False)


@dataclass(frozen=True)
class FileReference:
    path: str
    volume_serial: str
    file_id: str


@dataclass(frozen=True)
class Descriptor:
    format: int
    storage_id: str
    generation: int
    phase: str
    profile: str
    active: FileReference
    switch: None = None


POLICY = 'sqlite-v1-single-main-delete'


class _FileInfo(ctypes.Structure):
    _fields_ = [('attributes', wintypes.DWORD), ('created', wintypes.FILETIME),
                ('accessed', wintypes.FILETIME), ('written', wintypes.FILETIME),
                ('volume', wintypes.DWORD), ('size_high', wintypes.DWORD),
                ('size_low', wintypes.DWORD), ('links', wintypes.DWORD),
                ('index_high', wintypes.DWORD), ('index_low', wintypes.DWORD)]


def _root(profile_dir):
    root = (Path(profile_dir) if profile_dir is not None else
            Path(os.environ['LOCALAPPDATA']) / 'max-logistics-collector').resolve()
    _fixed_ntfs(root)
    return root


def _local_path(path):
    path = Path(path).resolve(strict=True)
    if str(path).startswith('\\\\') or not path.is_file():
        raise RegistrationError('An existing local database file is required')
    _fixed_ntfs(path)
    if ':' in str(path)[2:]:
        raise RegistrationError('Alternate data streams are not supported')
    return path


def _fixed_ntfs(path):
    if str(path).startswith('\\\\'):
        raise RegistrationError('Network profiles/databases are not supported')
    api = _api()
    existing = path
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    api.GetVolumePathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    api.GetVolumePathNameW.restype = wintypes.BOOL
    volume = ctypes.create_unicode_buffer(32768)
    if not api.GetVolumePathNameW(str(existing), volume, len(volume)):
        raise ctypes.WinError(ctypes.get_last_error())
    api.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    api.GetDriveTypeW.restype = wintypes.UINT
    if api.GetDriveTypeW(volume.value) != 3:  # DRIVE_FIXED; no network/removable media
        raise RegistrationError('A fixed local drive is required')
    api.GetVolumeInformationW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR,
        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
    api.GetVolumeInformationW.restype = wintypes.BOOL
    filesystem = ctypes.create_unicode_buffer(32)
    if not api.GetVolumeInformationW(volume.value, None, 0, None, None, None,
                                     filesystem, len(filesystem)):
        raise ctypes.WinError(ctypes.get_last_error())
    if filesystem.value != 'NTFS':
        raise RegistrationError('Managed profiles require local NTFS')


def _reference(api, handle, path):
    api.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(_FileInfo)]
    api.GetFileInformationByHandle.restype = wintypes.BOOL
    info = _FileInfo()
    if not api.GetFileInformationByHandle(handle, ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    if info.links != 1:
        raise RegistrationError('Hard-linked databases are not supported')
    return FileReference(str(path), f'{info.volume:08x}',
                         f'{info.index_high:08x}{info.index_low:08x}')


def _unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise RegistrationError('Duplicate descriptor key')
        result[name] = value
    return result


def _decode(raw):
    try:
        if len(raw) > 65536:
            raise ValueError('descriptor too large')
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object)
        if not isinstance(data, dict) or set(data) != {
            'format', 'storage_id', 'generation', 'phase', 'profile', 'active', 'switch'
        }:
            raise ValueError('keys')
        if type(data['format']) is not int or data['format'] != 1:
            raise ValueError('format')
        if not isinstance(data['storage_id'], str) or str(UUID(data['storage_id'])) != data['storage_id']:
            raise ValueError('storage id')
        if type(data['generation']) is not int or data['generation'] < 1:
            raise ValueError('generation')
        if data['phase'] != 'active' or data['switch'] is not None or data['profile'] != POLICY:
            raise ValueError('unsupported/pending state')
        ref = data['active']
        if not isinstance(ref, dict) or set(ref) != {'path', 'volume_serial', 'file_id'}:
            raise ValueError('file reference')
        import re
        if (not isinstance(ref['path'], str) or '\x00' in ref['path']
                or not Path(ref['path']).is_absolute()
                or str(Path(ref['path'])).startswith('\\\\')
                or not isinstance(ref['volume_serial'], str)
                or not re.fullmatch('[0-9a-f]{8}', ref['volume_serial'])
                or not isinstance(ref['file_id'], str)
                or not re.fullmatch('[0-9a-f]{16}', ref['file_id'])):
            raise ValueError('file reference values')
        return Descriptor(**{**data, 'active': FileReference(**ref)})
    except (ValueError, TypeError, AttributeError, KeyError, UnicodeError, RecursionError) as exc:
        raise RegistrationError('Invalid, unsupported or ambiguous descriptor') from exc


def _load_control(root):
    from .descriptor_control import decode_control
    try:
        path=root/'store.json'
        if os.lstat(path).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise RegistrationError('Descriptor links are not supported')
        with path.open('rb') as stream:
            return decode_control(stream.read(65537))
    except OSError as exc:
        raise RegistrationError('Registration is absent or inaccessible; no automatic fallback') from exc


def _load(root):
    descriptor=_load_control(root)
    if descriptor.phase!='active':
        raise RegistrationError('Pending activation blocks ordinary access')
    return descriptor


def _publish(root, descriptor, *, previous=None):
    """Gate is held. Initial rename must not overwrite an existing registration."""
    target = root / 'store.json'
    temporary = root / f'.store-{uuid4()}.tmp'
    raw = json.dumps(asdict(descriptor), ensure_ascii=True, sort_keys=True).encode('utf-8')
    from .descriptor_control import decode_control
    decode_control(raw)
    try:
        with temporary.open('xb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if previous is None:
            os.rename(temporary, target)  # Windows: atomic no-overwrite, unlike replace
        else:
            if _load_control(root) != previous:
                raise RegistrationError('Registration changed before publication')
            os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _no_sidecars(path):
    if any(Path(str(path) + suffix).exists() for suffix in ('-journal', '-wal', '-shm')):
        raise RegistrationError('Sidecars require a separate recovery procedure; preserved')


@contextmanager
def _healthy_file(path):
    """Validate a frozen healthy main in memory; retain identity pin during use.

    No source SQLite connection during validation. No atomic namespace capture
    claim: independent external clients must remain closed throughout the call.
    """
    path = _local_path(path)
    api = _api()
    pin = _open(api, path, 0x80000000, 3, 3)  # allow SQLite writes, deny replacement
    try:
        reference = _reference(api, pin, path)
        _no_sidecars(path)
        with freeze_files(path) as frozen:
            if _reference(api, frozen._handles[path], path) != reference:
                raise RegistrationError('File identity changed during validation')
            _no_sidecars(path)
            image = frozen.read_bytes(path)
            if not image.startswith(b'SQLite format 3\x00') or image[18:20] != b'\x01\x01':
                raise RegistrationError('Only supported rollback-format databases are accepted')
            with _memory_database(image) as memory:
                if _check_schema(memory, check_journal_mode=False):
                    raise RegistrationError('Empty databases cannot be registered')
                if memory.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                    raise RegistrationError('Database integrity check failed')
                validate_history(memory)
            _no_sidecars(path)
        yield reference
    finally:
        api.CloseHandle(pin)


@contextmanager
def _memory_database(image):
    memory = sqlite3.connect(':memory:', autocommit=True)
    try:
        memory.deserialize(image)
        yield memory
    except sqlite3.Error as exc:
        raise RegistrationError('Invalid or unreadable SQLite snapshot') from exc
    finally:
        memory.close()


def bootstrap_store(path, *, profile_dir=None, timeout=5.0):
    """Explicitly register an existing healthy database; never overwrite registration."""
    root = _root(profile_dir)
    with session_gate(mode='maintenance', timeout=timeout, profile_dir=root):
        if (root / 'store.json').exists() or (root / 'store.json').is_symlink():
            raise RegistrationError('Registration already exists; bootstrap will not overwrite it')
        with _healthy_file(path) as reference:
            descriptor = Descriptor(1, str(uuid4()), 1, 'active', POLICY, reference)
            _no_sidecars(Path(reference.path))
            _publish(root, descriptor)
            return descriptor


def rebind_store(path, *, profile_dir=None, timeout=5.0):
    """Explicit healthy rename/rebind, same physical identity and logical storage ID."""
    root = _root(profile_dir)
    with session_gate(mode='maintenance', timeout=timeout, profile_dir=root):
        previous = _load(root)
        with _healthy_file(path) as reference:
            if (reference.volume_serial, reference.file_id) != (
                previous.active.volume_serial, previous.active.file_id
            ):
                raise RegistrationError('Rebind requires the same physical file')
            if reference == previous.active:
                raise RegistrationError('Path has not changed')
            descriptor = type(previous)(previous.format, previous.storage_id, previous.generation + 1,
                                    'active', POLICY, reference)
            _no_sidecars(Path(reference.path))
            _publish(root, descriptor, previous=previous)
            return descriptor


@contextmanager
def _managed_open(storage_id, *, profile_dir=None, timeout=5.0, clock=None, mode='session'):
    """Open only the registered path; close Store before releasing the session gate."""
    try:
        if not isinstance(storage_id, str) or str(UUID(storage_id)) != storage_id:
            raise ValueError
    except (ValueError, AttributeError) as exc:
        raise RegistrationError('An explicit canonical storage UUID is required') from exc
    root = _root(profile_dir)
    with ExitStack() as resources:
        token = resources.enter_context(session_gate(mode=mode, timeout=timeout, profile_dir=root))
        descriptor = _load(root)
        if descriptor.storage_id != storage_id:
            raise RegistrationError('Logical storage identity does not match registration')
        reference = resources.enter_context(_healthy_file(descriptor.active.path))
        if reference != descriptor.active:
            raise RegistrationError('Registered file path or identity does not match')
        _no_sidecars(Path(reference.path))
        owner = PendingManagedClose()
        owner._resources = resources.pop_all()
        owner._source_path = Path(reference.path)
        owner._gate_token = token
        owner._profile_root = root
        owner._descriptor = descriptor
        try:
            owner._store = open_store(reference.path, create=False, clock=clock)
            owner._view = _ManagedStore(owner._store._connection, clock=owner._store._clock)
            owner._view._owner = owner
            yield owner._view
        except BaseException as body_error:
            try:
                owner._complete(initial=True)
            except BaseException as cleanup_error:
                raise BaseExceptionGroup('Managed operation and cleanup failed',
                                         [body_error, cleanup_error]) from None
            raise
        else:
            owner._complete(initial=True)


@contextmanager
def managed_open(storage_id, *, profile_dir=None, timeout=5.0, clock=None):
    """Existing session API; no automatic run-state changes."""
    with _managed_open(storage_id, profile_dir=profile_dir, timeout=timeout, clock=clock) as store:
        yield store
