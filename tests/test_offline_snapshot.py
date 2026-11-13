"""Real managed copies: no source/quote/case decision writes from the reader."""
import sqlite3
import pytest
from max_logistics_collector.desktop_workspace import create_copy
from max_logistics_collector.offline_snapshot import read_saved
from max_logistics_collector.saved_flights import classify
from max_logistics_collector.managed import _ManagedStore
from tests.offline_fixture import populate


@pytest.fixture
def saved_copy(tmp_path):
    source = populate(tmp_path/'source.sqlite3')
    workspace = tmp_path/'demo'
    create_copy(source, workspace)
    before = (source.read_bytes(), source.stat().st_mtime_ns)
    db = workspace/'messages.sqlite3'
    saved = (db.read_bytes(), db.stat().st_mtime_ns)
    yield source, workspace
    assert (source.read_bytes(), source.stat().st_mtime_ns) == before
    assert (db.read_bytes(), db.stat().st_mtime_ns) == saved
    assert not any(db.with_name(db.name+s).exists() for s in ('-wal', '-shm', '-journal'))


def test_reopen_quote_own_reply_duplicate_observation_and_cases_do_not_change_rows(saved_copy):
    _, workspace = saved_copy
    one = read_saved(workspace)
    two = read_saved(workspace)
    assert one == two and len(one.messages) == 19
    out = classify(one.messages, one.terminal_codes)
    assert len(out.accepted) == 5 and len(out.clarification) == 10 and out.not_included == 4
    accepted = {r.key[-1] for r in out.accepted}
    assert accepted == {'A', 'B', 'OWN_REPLY', 'CAPTION', 'REPEAT'}
    assert 'QUOTE_ONLY' not in {r.key[-1] for r in out.clarification}
    assert out.reason_counts == {'format': 4, 'unknown_terminal': 1, 'date_invalid': 1,
        'date_window': 1, 'multiple_flights': 1, 'date_context': 1, 'source_unavailable': 1}


def test_query_only_enforced_during_public_reads(saved_copy, monkeypatch):
    original = _ManagedStore.saved_flight_snapshot
    attempts = []
    def inspect(store):
        assert store._connection.execute('PRAGMA query_only').fetchone() == (1,)
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            store._connection.execute("DELETE FROM messages")
        attempts.append(True)
        return original(store)
    monkeypatch.setattr(_ManagedStore, 'saved_flight_snapshot', inspect)
    assert len(read_saved(saved_copy[1]).messages) == 19 and attempts == [True]


def test_missing_workspace_and_external_registration_refused(saved_copy, tmp_path):
    with pytest.raises((OSError, ValueError)):
        read_saved(tmp_path/'missing')
    _, workspace = saved_copy
    import json
    meta = json.loads((workspace/'workspace.json').read_text(encoding='utf8'))
    meta['storage_id'] = '00000000-0000-0000-0000-000000000000'
    (workspace/'workspace.json').write_text(json.dumps(meta), encoding='utf8')
    with pytest.raises(ValueError, match='registration_outside'):
        read_saved(workspace)


def test_old_snapshot_without_catalog_is_read_without_migration(tmp_path):
    from datetime import UTC, datetime
    from max_logistics_collector.storage import open_store, RunScope, MessageKey, MessageObservation, TextReading, MessageTimeReading
    source = tmp_path/'v1.sqlite3'
    with open_store(source, create=True) as store:
        run = store.start_run(RunScope('max', 'max_link', 'OLD'), 'browser')
        store.observe(run, 'old', MessageObservation(MessageKey('max', 'max_link', 'OLD', 'A'), datetime.now(UTC),
            TextReading('complete', '0711GOJMOI1'), message_time=MessageTimeReading('clock', '2026-11-07T10:00', 'minute', '+03:00')))
        store.finish_run(run, 'succeeded')
    workspace = tmp_path/'old-demo'
    create_copy(source, workspace)
    database = workspace/'messages.sqlite3'
    before = database.read_bytes()
    snapshot = read_saved(workspace)
    assert not snapshot.terminal_codes
    out = classify(snapshot.messages, snapshot.terminal_codes)
    assert not out.accepted and out.clarification[0].reasons == ('catalog_missing',)
    assert database.read_bytes() == before and source.read_bytes() == before
