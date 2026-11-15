"""Detach a read-only view from an explicitly registered demonstration copy."""
from dataclasses import dataclass
import json
from pathlib import Path

from .desktop_workspace import outside, digest
from .managed import managed_open, _load as load_registration
from .private_files import check_private


@dataclass(frozen=True)
class OfflineSnapshot:
    messages: tuple
    terminal_codes: frozenset[str]
    sha256: str
    decisions: dict | None = None
    directory: dict | None = None
    collection_runs: tuple = ()
    collection_backup: dict | None = None


def read_saved(workspace):
    """No migration, observation, decision, catalog import, or MAX invocation.

    The existing managed gate/pin/health validation stays in force. query_only
    additionally denies database writes throughout the public Store reads.
    """
    workspace = outside(workspace)
    check_private(workspace)
    meta = json.loads((workspace/'workspace.json').read_text(encoding='utf8'))
    if meta.get('format') != 1 or meta.get('database') != 'messages.sqlite3':
        raise ValueError('invalid_offline_workspace')
    database = workspace/'messages.sqlite3'
    if database.is_symlink() or database.is_junction():
        raise ValueError('linked_offline_database')
    registration = load_registration(workspace/'control')
    if registration.storage_id != meta['storage_id'] or Path(registration.active.path).resolve() != database.resolve():
        raise ValueError('registration_outside_offline_workspace')
    with managed_open(meta['storage_id'], profile_dir=workspace/'control', timeout=0) as store:
        if Path(store.storage_identity()['active']['path']).resolve() != database.resolve():
            raise ValueError('registration_outside_offline_workspace')
        store._connection.execute('PRAGMA query_only=ON')
        before = (database.stat().st_size, database.stat().st_mtime_ns, digest(database))
        state=store.saved_flight_snapshot()
        from .refresh_state import with_backup_state
        state=with_backup_state(store,state)
        messages=state.messages;codes=state.terminal_codes
        directory=state.directory;decisions=state.decisions
        if any(message is None for message in messages):
            raise ValueError('missing_saved_message')
        if before != (database.stat().st_size, database.stat().st_mtime_ns, digest(database)):
            raise ValueError('offline_database_changed_during_read')
    if before != (database.stat().st_size, database.stat().st_mtime_ns, digest(database)):
        raise ValueError('offline_database_changed_on_close')
    return OfflineSnapshot(messages, codes, before[2], decisions, directory, state.collection_runs,state.collection_backup)
