"""B5 orchestration over one managed session; no MAX or automatic run recovery."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4
import os
import sqlite3
import math
import time
import re

from .private_files import private_directory, check_private, PrivateDirectoryError

from . import managed, backup, backup_catalog as catalog
from .restore_candidate import _exists
from .storage import RunScope, RequestedPeriod
from .storage.models import Adapter, RunStatus, RunRecord, CoverageStatus, _utc
from .storage.errors import StorageError, RunStateError, ValidationError


class CollectionError(StorageError):
    """Fixed diagnostic; no raw SQLite, paths, or input values."""


class BackupRequiredError(CollectionError):
    pass


class UnresolvedRunError(CollectionError):
    pass


@dataclass(frozen=True)
class BackupState:
    state: str
    run_id: int | None
    latest_backup_id: str | None
    running_run_ids: tuple[int, ...] = field(repr=False)
    unbacked_run_ids: tuple[int, ...] = field(default=(),repr=False)
    verified_copies: int = 0


@dataclass(frozen=True)
class CollectionFinish:
    run: RunRecord = field(repr=False)
    backup_state: str
    publication: catalog.BackupPublication | None = None
    backup_diagnostic: dict | None = None


@dataclass(frozen=True)
class RecollectionPlan:
    scope: RunScope = field(repr=False)
    adapter: Adapter
    requested: RequestedPeriod
    confirmed_intervals: tuple[RequestedPeriod, ...]
    gaps: tuple[RequestedPeriod, ...]
    first_gap: datetime
    proposed: RequestedPeriod
    overlap: timedelta
    overlap_truncated: bool
    history_from: datetime | None


def _safe(operation):
    try:
        return operation()
    except (CollectionError, managed.ManagedCleanupError, ValidationError, RunStateError):
        raise
    except (sqlite3.Error, OSError, ValueError, TypeError, StorageError, PrivateDirectoryError):
        raise CollectionError('Collection operation refused; inspect saved state safely') from None


class CollectionSession:
    """A revoked-on-exit coordinator. Raw Store remains a separate low-level API."""
    def __init__(self, store):
        self._store = store
        self._active = True

    def _check(self):
        if not self._active:
            raise CollectionError('Collection session is outside its lifetime')
        self._store._check_active()
        # COMMIT and its compensating ROLLBACK can both fail. Reads on that
        # connection would then expose provisional state as if it were saved.
        try:
            unresolved = self._store._connection.in_transaction
        except sqlite3.Error:
            raise CollectionError('Collection connection unavailable; close and reopen safely') from None
        if unresolved:
            raise CollectionError('Unresolved SQLite transaction; close collection and reopen before inspecting results')

    def _inspect(self, timeout, *, read_only=False, snapshot_runs=None):
        self._check()
        owner, root, deadline = catalog._context(self._store, timeout,read_only=read_only)
        if snapshot_runs is None:
            with self._store._read():
                rows = self._store._connection.execute('SELECT * FROM runs ORDER BY id').fetchall()
            running = tuple(row[0] for row in rows if row[7] == 'running')
            succeeded=tuple(row[0] for row in rows if row[7]=='succeeded')
        else:
            # These immutable RunRecords belong to the detached SQL snapshot.
            # Never mix them with a newer read of the active database.
            if not read_only:
                raise CollectionError('Snapshot backup inspection must be read-only')
            running = tuple(run.id for run in snapshot_runs if run.status == 'running')
            succeeded = tuple(run.id for run in snapshot_runs if run.status == 'succeeded')
        if not root.exists():
            return BackupState('initial_required',None,None,running,succeeded),None,set()
        if not _exists(root / 'index.json'):
            if any(root.iterdir()):
                raise CollectionError('Missing backup index in nonempty catalog')
            return BackupState('initial_required', None, None, running,succeeded), None, set()
        index = catalog._read(self._store, owner, root, deadline)
        if index['latest'] is None:
            return BackupState('initial_required', None, None, running,succeeded), index, set()
        copies = 1 + int(index['previous'] is not None)
        ref = index['latest']
        folder = root / ref['backup_id']
        manifest, _ = catalog._load(folder / 'manifest.json')
        if (copies < 2 or manifest['source_generation'] != owner._descriptor.generation
                or not self._baseline(index, manifest, ref,read_only=read_only)):
            return BackupState('initial_required', None, ref['backup_id'], running,succeeded,copies), index, set()
        with backup._owned_connection(owner, folder / 'database.sqlite3', 'ro', deadline) as connection:
            if snapshot_runs is None:
                covered = set(connection.execute('SELECT * FROM runs ORDER BY id').fetchall())
            else:
                from .storage.sqlite import Store
                backup_store = Store(connection)
                covered = {backup_store._fetch_run(row[0]) for row in
                           connection.execute('SELECT id FROM runs ORDER BY id')}
        missing = ([row[0] for row in rows if row[7] == 'succeeded' and row not in covered]
                   if snapshot_runs is None else
                   [run.id for run in snapshot_runs if run.status == 'succeeded' and run not in covered])
        state = BackupState('backup_required' if missing else 'ready',
                            max(missing) if missing else None, ref['backup_id'], running,tuple(missing),copies)
        deadline.check()
        return state, index, covered

    def _control_root(self, *, read_only=False):
        owner = self._store._owner
        descriptor_hash = catalog._hash(catalog._json(asdict(owner._descriptor)))
        root = owner._profile_root
        # Managed profiles are on a local, absolute NTFS drive. The workflow
        # adds a descriptor hash and UUID-based receipt names to this path.
        if os.name == 'nt' and len(root.drive) == 2 and root.is_absolute():
            root = Path('\\\\?\\' + str(root))
        for name in ('collection-workflow', owner._descriptor.storage_id, descriptor_hash):
            root = root / name
            if read_only:
                if root.is_symlink() or root.is_junction():raise CollectionError('Control links are not supported')
                if root.exists():check_private(root)
            else:private_directory(root)
        return root, descriptor_hash

    def _baseline(self, index, manifest, ref, *, read_only=False):
        root, descriptor_hash = self._control_root(read_only=read_only)
        path = root / 'baseline.json'
        if _exists(path):
            value, _ = catalog._load(path)
            if (not isinstance(value, dict) or set(value) != {
                    'format','storage_id','descriptor_sha256','backup_id','manifest_sha256','index_generation'}
                    or type(value['format']) is not int or value['format'] != 1
                    or value['storage_id'] != self._store._owner._descriptor.storage_id
                    or value['descriptor_sha256'] != descriptor_hash
                    or type(value['index_generation']) is not int
                    or not 1 <= value['index_generation'] <= index['generation']
                    or not isinstance(value['manifest_sha256'], str)
                    or not re.fullmatch('[0-9a-f]{64}', value['manifest_sha256'])):
                raise CollectionError('Invalid initial backup receipt')
            catalog._uuid(value['backup_id'])
            saved_ref = {'backup_id':value['backup_id'], 'manifest_sha256':value['manifest_sha256']}
            if saved_ref == index['latest']:
                generation = index['generation']
            elif saved_ref == index['previous']:
                generation = index['generation'] - 1
            elif value['backup_id'] in index['retired_ids']:
                generation = index['retired_ids'].index(value['backup_id']) + 1
            else:
                raise CollectionError('Initial receipt contradicts published catalog')
            if value['index_generation'] != generation:
                raise CollectionError('Initial receipt generation contradicts catalog')
            if saved_ref in (index['latest'], index['previous']):
                folder = self._store._owner._profile_root / 'backups' / value['storage_id'] / value['backup_id']
                original, _ = catalog._load(folder / 'manifest.json')
                if (original['trigger'] != 'initial' or original['source_generation'] != self._store._owner._descriptor.generation
                        or original['index_generation'] != generation):
                    raise CollectionError('Initial receipt does not refer to an initial snapshot')
            return True
        if read_only or manifest['trigger'] != 'initial':
            return False
        value = {'format':1, 'storage_id':self._store._owner._descriptor.storage_id,
                 'descriptor_sha256':descriptor_hash, **ref, 'index_generation':index['generation']}
        temporary = root / ('.baseline-' + str(uuid4()) + '.tmp')
        catalog._write(temporary, value)
        os.rename(temporary, path)  # exclusive atomic receipt; orphan temps are not selected
        return True

    def _initial_request(self, *, create=False):
        root, descriptor_hash = self._control_root()
        owner = self._store._owner
        path = root / 'initial-request.json'
        expected = {'format': 1, 'storage_id': owner._descriptor.storage_id,
                    'descriptor_sha256': descriptor_hash}
        if _exists(path):
            value, _ = catalog._load(path)
            if catalog._json(value) != catalog._json(expected):
                raise CollectionError('Invalid initial backup request')
            return True
        if create:
            temporary = root / ('.initial-' + str(uuid4()) + '.tmp')
            catalog._write(temporary, expected)
            os.rename(temporary, path)  # Windows exclusive atomic publication; never choose temps
        return False

    def backup_status(self, *, timeout=30.0, read_only=False):
        return _safe(lambda: self._inspect(timeout,read_only=read_only)[0])

    def snapshot_backup_status(self, runs, *, timeout=30.0):
        """Verify catalog copies against the runs of one detached SQL snapshot.

        The managed gate pins the catalog; newer independent SQLite commits do
        not change the run universe of an already detached UI/Excel result.
        """
        runs = tuple(runs)
        return _safe(lambda: self._inspect(timeout, read_only=True, snapshot_runs=runs)[0])

    def retry_backup(self, *, timeout=30.0):
        """Inspect durable DB/index first; publish only if a snapshot is still owed."""
        def operation():
            state, index, _ = self._inspect(timeout)
            if state.state == 'ready':
                return catalog._result(index, state.latest_backup_id)
            trigger = 'initial' if state.state == 'initial_required' else 'run'
            if trigger == 'initial':
                self._initial_request(create=True)
            # Publication rotates only after a verified snapshot is durable.
            # A retry after the first successful publication fills only the
            # missing slot and keeps that first copy as previous.
            publication = self._store.publish_backup(
                str(uuid4()), trigger=trigger, run_id=state.run_id, timeout=timeout)
            if trigger == 'initial' and publication.previous is None:
                publication = self._store.publish_backup(str(uuid4()), trigger='initial', timeout=timeout)
            if trigger == 'initial' and self._inspect(timeout)[0].state != 'ready':
                raise BackupRequiredError('Initial backup pair is not verified')
            return publication
        return _safe(operation)

    def start_run(self, scope, adapter, requested_period=None, *, timeout=30.0, context_reason=None):
        def operation():
            state = self.backup_status(timeout=timeout)
            if state.running_run_ids:
                raise UnresolvedRunError('Running runs require separate explicit resolution (Issue 7)')
            if state.state == 'initial_required':
                if self._initial_request():
                    raise BackupRequiredError('Initial backup must be explicitly retried')
                self._initial_request(create=True)
                self.retry_backup(timeout=timeout)
                state = self.backup_status(timeout=timeout)
            if state.state != 'ready':
                raise BackupRequiredError('Verified backup required before another collection')
            return self._store.start_run(scope, adapter, requested_period,context_reason=context_reason)
        return _safe(operation)

    def finish_run(self, run_id, status, coverage_status='unknown', coverage_reason=None,
                   error_code=None, *, timeout=30.0):
        def operation():
            self._check()
            if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
                raise ValidationError('Positive finite backup timeout required')
            if RunStatus(status) not in (RunStatus.SUCCEEDED, RunStatus.FAILED):
                raise RunStateError('Finish supports succeeded or failed only')
            saved = self._store.get_run(run_id)
            if saved.status == 'running':
                saved = self._store.finish_run(run_id, status, coverage_status, coverage_reason, error_code)
            elif (saved.status, saved.coverage_status, saved.coverage_reason, saved.error_code) != (
                    RunStatus(status), CoverageStatus(coverage_status), coverage_reason, error_code):
                raise RunStateError('Finish retry conflicts with committed run')
            if saved.status != 'succeeded':
                return CollectionFinish(saved, 'not_required')
            # SQL COMMIT is complete. A backup failure never rewrites succeeded.
            with self._store._read():
                row = self._store._connection.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
            started = time.monotonic()
            try:
                state, index, covered = self._inspect(timeout)
                if row in covered:
                    publication = catalog._result(index, state.latest_backup_id)
                elif state.run_id == run_id or state.state == 'initial_required':
                    publication = self.retry_backup(timeout=timeout)
                else:
                    raise BackupRequiredError('Another unbacked run requires explicit backup retry')
                return CollectionFinish(saved, 'published', publication)
            except managed.ManagedCleanupError:
                raise
            except (CollectionError, StorageError) as error:
                error.backup_diagnostic = backup.failure_details(error, stage='publish', started=started)
                # A publication may have committed before the caller saw an error.
                # Resolve it from the checked snapshot; inability to inspect is an
                # exception/unknown outcome, never a false claim that no copy exists.
                state, index, covered = self._inspect(timeout)
                if row in covered:
                    return CollectionFinish(saved, 'published',
                        catalog._result(index, state.latest_backup_id))
                return CollectionFinish(saved, 'failed', backup_diagnostic=error.backup_diagnostic)
        return _safe(operation)

    def observe(self, *args, **kwargs):
        self._check()
        return self._store.observe(*args, **kwargs)

    def get_run(self, run_id):
        self._check()
        return self._store.get_run(run_id)

    def get_message(self, key):
        self._check()
        return self._store.get_message(key)

    def list_versions(self, key):
        self._check()
        return self._store.list_versions(key)

    def list_run_observations(self, run_id):
        self._check()
        return self._store.list_run_observations(run_id)

    def plan_recollection(self, scope, adapter, period, overlap, *, history_from=None):
        """Read the current/restored snapshot; no backup timestamps or MAX actions."""
        def operation():
            self._check()
            if not isinstance(scope, RunScope) or not isinstance(period, RequestedPeriod):
                raise ValidationError('Explicit scope and aware period required')
            if not isinstance(overlap, timedelta) or overlap <= timedelta(0):
                raise ValidationError('Explicit positive overlap required')
            kind = Adapter(adapter)
            lower = _utc(history_from) if history_from is not None else None
            if lower is not None and lower > period.requested_from:
                raise ValidationError('History boundary must not exceed requested start')
            with self._store._read():
                ids = [r[0] for r in self._store._connection.execute('SELECT id FROM runs ORDER BY id')]
                runs = [self._store._fetch_run(i) for i in ids]
            from .refresh_state import confirmed
            intervals = sorted(interval for r in runs
                if (r.source_system,r.identity_namespace,r.chat_id,r.adapter) == (
                    scope.source_system,scope.identity_namespace,scope.chat_id,kind)
                for interval in confirmed(r))
            merged = []
            for start, end in intervals:
                if merged and start <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
                else:
                    merged.append((start, end))
            cursor = period.requested_from
            gaps = []
            for start, end in merged:
                if end <= cursor or start >= period.requested_to:
                    continue
                if start > cursor:
                    gaps.append(RequestedPeriod(cursor, start))
                cursor = max(cursor, min(end, period.requested_to))
            if cursor < period.requested_to:
                gaps.append(RequestedPeriod(cursor, period.requested_to))
            first = gaps[0].requested_from if gaps else period.requested_to
            try:
                start = first - overlap
            except OverflowError:
                raise ValidationError('Overlap exceeds supported calendar range') from None
            truncated = lower is not None and start < lower
            if truncated:
                start = lower
            return RecollectionPlan(scope, kind, period,
                tuple(RequestedPeriod(a,b) for a,b in merged), tuple(gaps), first,
                RequestedPeriod(start, period.requested_to), overlap, truncated, lower)
        return _safe(operation)


@contextmanager
def managed_collection(storage_id, *, profile_dir=None, timeout=5.0, clock=None):
    """One gate for inspection, initial backup, collection, COMMIT and publication."""
    with managed.managed_open(storage_id, profile_dir=profile_dir, timeout=timeout, clock=clock) as store:
        session = CollectionSession(store)
        try:
            yield session
        finally:
            session._active = False
