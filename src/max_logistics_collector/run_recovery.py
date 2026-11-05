"""Explicit application run recovery under one managed maintenance gate.

Proof is conditional on cooperating executors holding the same profile gate for
all active work. Raw/foreign clients and alternate profiles are outside this model.
This is not SQLite journal recovery. No I/O on import.
"""
from contextlib import contextmanager
from dataclasses import asdict
import threading
import sqlite3

from . import managed, backup_catalog as catalog
from .collection_workflow import CollectionSession
from .storage.models import Adapter, RunRecord, _nonempty, _utc_text
from .storage.errors import StorageError, ValidationError, RunStateError, RunNotFoundError


class RunRecoveryError(StorageError):
    """Fixed diagnostic; groups must be handled programmatically, never dumped."""


class ActivityUnprovenError(RunRecoveryError):
    pass


class SelectionContextError(ActivityUnprovenError):
    pass


def _safe(operation):
    try:
        return operation()
    except (RunRecoveryError, ValidationError, RunStateError, RunNotFoundError, managed.ManagedCleanupError):
        raise
    except (sqlite3.Error, OSError, ValueError, TypeError, StorageError):
        raise RunRecoveryError('Run recovery refused or outcome uncertain; inspect saved run state') from None


class RunMaintenance:
    """View supplied by run_maintenance, not by arbitrary Store construction."""
    def __init__(self, store):
        self._store = store
        self._active = True
        self._collection = None

    def _check(self):
        if not self._active:
            raise ActivityUnprovenError('Active maintenance ownership required')
        if not isinstance(self._store, managed._ManagedStore):
            raise ActivityUnprovenError('Managed maintenance ownership required')
        self._store._check_active()
        owner = self._store._owner
        token = getattr(owner, '_gate_token', None)
        if (threading.get_ident() != owner._thread or token is None
                or not token._active or token.mode != 'maintenance' or owner.released):
            raise ActivityUnprovenError('Maintenance gate ownership required; inactivity unproven')
        # A failed COMMIT AND ROLLBACK can leave provisional updates visible on
        # this connection. Never expose them as saved state or hand it to B5.
        try:
            unresolved = self._store._connection.in_transaction
        except sqlite3.Error:
            raise RunRecoveryError('Maintenance connection unavailable; close and reopen safely') from None
        if unresolved:
            raise RunRecoveryError('Unresolved SQLite transaction; close maintenance and reopen before inspecting results')

    @property
    def registration(self) -> str:
        """Opaque selection stamp; preserve it WITH chosen IDs before acting."""
        self._check()
        return catalog._hash(catalog._json(asdict(self._store._owner._descriptor)))

    def _require_registration(self, expected):
        if not isinstance(expected, str) or expected != self.registration:
            raise SelectionContextError('Selection registration missing or changed; refresh and confirm chosen runs')

    def list_running_runs(self, *, source_system=None, identity_namespace=None, chat_id=None, adapter=None) -> tuple[RunRecord, ...]:
        """All matching running rows ordered by SQL id ASC; no age or hidden limit."""
        def operation():
            self._check()
            if source_system is not None and source_system != 'max':
                raise ValidationError('Unsupported source filter')
            if identity_namespace is not None and identity_namespace != 'max_link':
                raise ValidationError('Unsupported namespace filter')
            if chat_id is not None:
                _nonempty(chat_id)
            kind = None
            if adapter is not None:
                try:
                    kind = Adapter(adapter)
                except (ValueError, TypeError):
                    raise ValidationError('Unsupported adapter filter') from None
            clauses, parameters = ["status='running'"], []
            for column, value in (('source_system',source_system), ('identity_namespace',identity_namespace),
                                  ('chat_id',chat_id), ('adapter',kind)):
                if value is not None:
                    clauses.append(column+'=?'); parameters.append(value)
            with self._store._read():
                ids = [row[0] for row in self._store._connection.execute(
                    'SELECT id FROM runs WHERE '+' AND '.join(clauses)+' ORDER BY id', parameters)]
                result = tuple(self._store._fetch_run(i) for i in ids)
            return result
        return _safe(operation)

    def get_run(self, run_id, *, expected_registration=None) -> RunRecord:
        def operation():
            self._check()
            if expected_registration is not None:
                self._require_registration(expected_registration)
            return self._store.get_run(run_id)
        return _safe(operation)

    def interrupt_runs(self, run_ids, *, expected_registration=None, confirm=False) -> tuple[RunRecord, ...]:
        """Explicit atomic selection. Any non-running/unknown ID rejects the batch.

        Retrying an already terminal selection is a RunStateError; get_run resolves
        a lost response. Coverage, observations and message history are unchanged.
        """
        def operation():
            self._check()
            if confirm is not True:
                raise RunRecoveryError('Explicit confirmation of selected runs required')
            self._require_registration(expected_registration)
            if not isinstance(run_ids, (tuple,list)):
                raise ValidationError('Explicit nonempty unique run identifiers required')
            selected = tuple(run_ids)
            if (not selected or any(type(i) is not int or not 0 < i <= 2**63-1 for i in selected)
                    or len(set(selected)) != len(selected)):
                raise ValidationError('Explicit nonempty unique run identifiers required')
            with self._store._write():
                # Gate excludes managed executors; BEGIN IMMEDIATE also protects
                # SQL check+update. A previously displayed list is never authority.
                records = tuple(self._store._fetch_run(i) for i in selected)
                if any(record.status != 'running' for record in records):
                    raise RunStateError('Selected run is no longer running; inspect saved state')
                finished = self._store._service_time()
                if any(finished < record.started_at for record in records):
                    raise ValidationError('Finish clock precedes selected run start')
                for i in selected:
                    changed = self._store._connection.execute(
                        "UPDATE runs SET status='interrupted',finished_at=? WHERE id=? AND status='running'",
                        (_utc_text(finished),i)).rowcount
                    if changed != 1:
                        raise RunStateError('Selected run changed; no interruption committed')
                result = tuple(self._store._fetch_run(i) for i in selected)
            return result  # only after COMMIT, never from the write context
        return _safe(operation)

    def resume_collection(self) -> CollectionSession:
        """One-way handoff to B5, retaining the same handle, SQLite and gate."""
        self._check()
        self._store._owner._gate_token.resume_session()
        self._active = False
        self._collection = CollectionSession(self._store)
        return self._collection


@contextmanager
def run_maintenance(storage_id, *, profile_dir=None, timeout=5.0, clock=None):
    """Explicit safe opening in maintenance mode. Opening never interrupts runs."""
    with managed._managed_open(storage_id, profile_dir=profile_dir, timeout=timeout,
                               clock=clock, mode='maintenance') as store:
        view = RunMaintenance(store)
        try:
            yield view
        finally:
            view._active = False
            if view._collection is not None:
                view._collection._active = False
