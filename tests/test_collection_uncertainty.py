"""B5 real SQLite fault injection on new temporary databases only."""
from contextlib import closing
from datetime import datetime, timedelta, UTC
from pathlib import Path
import json
import os
import sqlite3

import pytest

from max_logistics_collector import collection_workflow as b5, managed, run_recovery
from max_logistics_collector.access import AccessBusyError
from max_logistics_collector.storage import (
    open_store, RunScope, RequestedPeriod, MessageKey, MessageObservation, TextReading, StorageError,
)

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows managed workflow')
T = datetime(2030, 1, 2, tzinfo=UTC)
SCOPE = RunScope('max', 'max_link', 'Synthetic')
PERIOD = RequestedPeriod(T, T+timedelta(days=1))
KEY = MessageKey('max', 'max_link', 'Synthetic', 'Message-A')


@pytest.fixture
def registered(tmp_path):
    database = tmp_path/'synthetic.sqlite3'
    control = tmp_path/'control'
    with open_store(database, create=True):
        pass
    sid = managed.bootstrap_store(database, profile_dir=control).storage_id
    return database, control, sid


def session(registered):
    return b5.managed_collection(registered[2], profile_dir=registered[1], clock=lambda: T)


def failed_finish(flow, run, *, rollback_denied=True, status='failed'):
    connection = flow._store._connection
    denied = []
    endings = []
    def authorizer(action, arg1, arg2, database, origin):
        if action == sqlite3.SQLITE_TRANSACTION and arg1 in ('COMMIT', 'ROLLBACK'):
            endings.append(arg1)
            if arg1 == 'COMMIT' or rollback_denied:
                denied.append(arg1)
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    connection.set_authorizer(authorizer)
    try:
        with pytest.raises(b5.CollectionError):
            flow.finish_run(run, status, error_code='synthetic' if status == 'failed' else None)
    finally:
        connection.set_authorizer(None)
    assert endings == ['COMMIT', 'ROLLBACK']
    assert denied == (['COMMIT', 'ROLLBACK'] if rollback_denied else ['COMMIT'])
    assert connection.in_transaction is rollback_denied
    return connection


def disk_run(database, run):
    # Independent readonly oracle on this test's own database. The public B5
    # gate intentionally prevents a second managed session while flow is alive.
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro', uri=True, autocommit=True)) as reader:
        return reader.execute('SELECT status,finished_at FROM runs WHERE id=?', (run,)).fetchone()


def index(registered):
    return json.loads((registered[1]/'backups'/registered[2]/'index.json').read_bytes())


def control_files(registered):
    root = registered[1]
    # Gate lock handles intentionally deny reads while the session owns them.
    # Check all publication/receipt bytes; gate lifetime is asserted separately.
    paths = [root/'store.json']
    for folder in (root/'backups', root/'collection-workflow'):
        paths.extend(p for p in folder.rglob('*') if p.is_file())
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in paths}


@pytest.mark.parametrize('operation', ['read', 'finish_retry'])
def test_pending_failed_result_never_reported_as_saved(registered, operation):
    database, control, sid = registered
    with session(registered) as flow:
        run = flow.start_run(SCOPE, 'browser', PERIOD)
        connection = failed_finish(flow, run)
        assert disk_run(database, run) == ('running', None)
        reported = None
        blocked = False
        try:
            if operation == 'read':
                reported = {'run_status': flow.get_run(run).status}
            else:
                value = flow.finish_run(run, 'failed', error_code='synthetic')
                reported = {'run_status': value.run.status, 'backup_state': value.backup_state}
        except b5.CollectionError:
            blocked = True
        assert blocked, {'provisional_result': reported, 'saved_result': disk_run(database, run),
            'transaction_still_open': connection.in_transaction}
        assert connection.in_transaction
    assert managed._is_closed(connection)
    with session(registered) as reopened:
        saved = reopened.get_run(run)
        assert saved.status == 'running' and saved.finished_at is None
        with pytest.raises(b5.UnresolvedRunError):
            reopened.start_run(SCOPE, 'browser', PERIOD)


@pytest.mark.parametrize('status', ['failed', 'succeeded'])
def test_unresolved_transaction_blocks_all_b5_access_without_sql_or_publication(registered, status):
    with session(registered) as flow:
        run = flow.start_run(SCOPE, 'browser', PERIOD)
        observation = MessageObservation(KEY, T, TextReading('complete', 'synthetic saved text'))
        flow.observe(run, 'seed', observation)
        before = control_files(registered)
        connection = failed_finish(flow, run, status=status)
        traces = []
        connection.set_trace_callback(traces.append)
        operations = [
            lambda: flow.get_run(run),
            lambda: flow.finish_run(run, status, error_code='synthetic' if status == 'failed' else None),
            flow.backup_status,
            flow.retry_backup,
            lambda: flow.start_run(SCOPE, 'browser', PERIOD),
            lambda: flow.observe(run, 'must-not-write', observation),
            lambda: flow.get_message(KEY),
            lambda: flow.list_versions(KEY),
            lambda: flow.list_run_observations(run),
            lambda: flow.plan_recollection(SCOPE, 'browser', PERIOD, timedelta(days=1)),
        ]
        for operation in operations:
            with pytest.raises(b5.CollectionError, match='Unresolved SQLite transaction'):
                operation()
            assert connection.in_transaction
        assert traces == []  # No SELECT, recovery COMMIT/ROLLBACK or new BEGIN.
        connection.set_trace_callback(None)
        assert control_files(registered) == before
        assert disk_run(registered[0], run) == ('running', None)
        with pytest.raises(AccessBusyError):
            with b5.managed_collection(registered[2], profile_dir=registered[1], timeout=0):
                pass
    with session(registered) as reopened:
        assert reopened.get_message(KEY).current_version.text == 'synthetic saved text'
        assert len(reopened.list_versions(KEY)) == 1
        assert len(reopened.list_run_observations(run)) == 1
        assert reopened.get_run(run).status == 'running'


@pytest.mark.parametrize('status', ['failed', 'succeeded'])
def test_successful_rollback_keeps_connection_usable_and_saved_running(registered, status):
    with session(registered) as flow:
        run = flow.start_run(SCOPE, 'browser', PERIOD)
        connection = failed_finish(flow, run, rollback_denied=False, status=status)
        assert not connection.in_transaction
        assert flow.get_run(run).status == 'running'
        assert disk_run(registered[0], run) == ('running', None)
        finished = flow.finish_run(run, status, error_code='synthetic' if status == 'failed' else None)
        assert finished.run.status == status
        assert finished.backup_state == ('published' if status == 'succeeded' else 'not_required')
        assert flow.start_run(SCOPE, 'browser', PERIOD) == run+1
    with session(registered) as reopened:
        assert reopened.get_run(run) == finished.run


@pytest.mark.parametrize('status', ['failed', 'succeeded'])
def test_ordinary_finish_repeat_and_reopen_use_durable_state(registered, status):
    with session(registered) as flow:
        run = flow.start_run(SCOPE, 'browser', PERIOD)
        flow.observe(run, 'seed', MessageObservation(KEY, T, TextReading('complete', 'synthetic text')))
        finished = flow.finish_run(run, status, error_code='synthetic' if status == 'failed' else None)
        published = index(registered)
        again = flow.finish_run(run, status, error_code='synthetic' if status == 'failed' else None)
        assert again.run == finished.run
        assert again.backup_state == ('published' if status == 'succeeded' else 'not_required')
        assert index(registered) == published
    with session(registered) as reopened:
        assert reopened.get_run(run) == finished.run
        assert reopened.finish_run(run, status, error_code='synthetic' if status == 'failed' else None).run == finished.run
        assert len(reopened.list_versions(KEY)) == len(reopened.list_run_observations(run)) == 1
        assert reopened.get_message(KEY).current_version.text == 'synthetic text'
        assert index(registered) == published


@pytest.mark.parametrize('status', ['failed', 'succeeded'])
def test_lost_response_after_actual_commit_can_be_reconciled(registered, monkeypatch, status):
    with session(registered) as flow:
        run = flow.start_run(SCOPE, 'browser', PERIOD)
        original = flow._store.finish_run
        def lost_response(*args, **kwargs):
            original(*args, **kwargs)
            raise StorageError('SENSITIVE_SYNTHETIC_RESPONSE_LOST')
        with monkeypatch.context() as patch:
            patch.setattr(flow._store, 'finish_run', lost_response)
            with pytest.raises(b5.CollectionError) as caught:
                flow.finish_run(run, status, error_code='synthetic' if status == 'failed' else None)
        assert 'SENSITIVE_SYNTHETIC_RESPONSE_LOST' not in str(caught.value)
        assert not flow._store._connection.in_transaction
        assert flow.get_run(run).status == status
        if status == 'succeeded':
            with pytest.raises(b5.BackupRequiredError):
                flow.start_run(SCOPE, 'browser', PERIOD)
        result = flow.finish_run(run, status, error_code='synthetic' if status == 'failed' else None)
        published = index(registered)
        assert published['generation'] == (2 if status == 'succeeded' else 1)
        assert result.backup_state == ('published' if status == 'succeeded' else 'not_required')
    with session(registered) as reopened:
        assert reopened.get_run(run) == result.run
        assert reopened.finish_run(run, status, error_code='synthetic' if status == 'failed' else None).run == result.run
        assert index(registered) == published


def test_close_reopen_then_explicit_maintenance_preserves_data_and_resumes(registered):
    with session(registered) as flow:
        run = flow.start_run(SCOPE, 'browser', PERIOD)
        flow.observe(run, 'seed', MessageObservation(KEY, T, TextReading('complete', 'saved before failure')))
        message = flow.get_message(KEY)
        versions = flow.list_versions(KEY)
        observations = flow.list_run_observations(run)
        connection = failed_finish(flow, run)
    assert managed._is_closed(connection)
    with pytest.raises(b5.CollectionError, match='outside its lifetime'):
        flow.get_run(run)
    with session(registered) as reopened:
        assert reopened.get_run(run).status == 'running'
        with pytest.raises(b5.UnresolvedRunError):
            reopened.start_run(SCOPE, 'browser', PERIOD)
    with run_recovery.run_maintenance(registered[2], profile_dir=registered[1], clock=lambda: T) as maintenance:
        assert [r.id for r in maintenance.list_running_runs()] == [run]
        interrupted = maintenance.interrupt_runs([run], expected_registration=maintenance.registration, confirm=True)
        assert interrupted[0].status == 'interrupted'
        resumed = maintenance.resume_collection()
        assert resumed.get_message(KEY) == message
        assert resumed.list_versions(KEY) == versions
        assert resumed.list_run_observations(run) == observations
        next_run = resumed.start_run(SCOPE, 'browser', PERIOD)
        resumed.finish_run(next_run, 'succeeded')
    with session(registered) as verified:
        assert verified.get_run(run).status == 'interrupted'
        assert verified.get_run(next_run).status == 'succeeded'
        assert verified.get_message(KEY) == message
        assert verified.list_versions(KEY) == versions
        assert verified.list_run_observations(run) == observations
        assert verified.backup_status().state == 'ready'


def test_unavailable_connection_has_fixed_error_without_saved_result(registered):
    with session(registered) as flow:
        run = flow.start_run(SCOPE, 'browser', PERIOD)
        flow._store._connection.close()  # Explicit synthetic connection-loss fault.
        with pytest.raises(b5.CollectionError, match='Collection connection unavailable'):
            flow.get_run(run)
        with pytest.raises(b5.CollectionError, match='Collection connection unavailable'):
            flow.finish_run(run, 'failed', error_code='synthetic')
    with session(registered) as reopened:
        assert reopened.get_run(run).status == 'running'
