"""B1 contract: synthetic file databases, no E1/MAX or user files."""
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
import errno
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from max_logistics_collector import backup, managed
from max_logistics_collector.backup import BackupError, BackupBusyError, BackupTimeoutError
from max_logistics_collector.managed import bootstrap_store, managed_open, pending_managed_closes, ManagedCleanupError
from max_logistics_collector.storage import (
    open_store, RunScope, RequestedPeriod, MessageKey, MessageObservation,
    TextReading, AuthorReading, MessageTimeReading, StorageError,
)

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Managed B1 uses Windows gate')
T = datetime(2030, 1, 2, tzinfo=UTC)
SCOPE = RunScope('max', 'max_link', 'Synthetic')
KEY = MessageKey('max', 'max_link', 'Synthetic', 'ID')
LOWER = MessageKey('max', 'max_link', 'Synthetic', 'id')
TABLES = ('runs','messages','message_versions','observations','sqlite_sequence')


def observe(value, tick=0, key=KEY):
    return MessageObservation(key,T+timedelta(seconds=tick),TextReading('complete',value),
        AuthorReading('Synthetic author','message_header'),
        MessageTimeReading('10:00','2030-01-02T10:00','minute','+03:00'))


@pytest.fixture
def ready(tmp_path):
    source = tmp_path/'source.sqlite3'
    profile = tmp_path/'profile'
    with open_store(source,create=True,clock=lambda:T+timedelta(days=2)) as store:
        run = store.start_run(SCOPE,'browser',RequestedPeriod(T,T+timedelta(days=1)))
        store.observe(run,'1',observe('\u03a9\n  synthetic \U0001f9ea '))
        store.observe(run,'2',observe('second',1))
        store.observe(run,'3',observe('second',2))
        store.observe(run,'4',observe('',3))
        store.observe(run,'lower',MessageObservation(LOWER,T,TextReading('absent')))
        store.finish_run(run,'succeeded','complete','synthetic coverage')
        store.start_run(SCOPE,'bot')
        failed = store.start_run(SCOPE,'browser')
        store.finish_run(failed,'failed',error_code='synthetic')
        partial = store.start_run(SCOPE,'browser',RequestedPeriod(T,T+timedelta(days=1)))
        store.finish_run(partial,'succeeded','partial','synthetic partial')
        interrupted = store.start_run(SCOPE,'browser',RequestedPeriod(T,T+timedelta(days=1)))
        store.mark_interrupted(interrupted,'partial','synthetic interruption')
    sid = bootstrap_store(source,profile_dir=profile).storage_id
    return source,profile,sid


def rows(connection):
    return {table:connection.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall() for table in TABLES}


def directory(path):
    return {p.name:p.read_bytes() for p in path.iterdir() if p.is_file()}


def gate_probe(profile):
    code = '''
import sys
from max_logistics_collector.access import session_gate,AccessBusyError
print('ready',flush=True)
try:
 with session_gate(profile_dir=sys.argv[1],timeout=0): print('acquired',flush=True)
except AccessBusyError: print('busy',flush=True)
'''
    child=subprocess.Popen([sys.executable,'-c',code,str(profile)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        out,err=child.communicate(timeout=10)
        assert child.returncode==0,err
        assert out.splitlines()[0]=='ready'
        return out.splitlines()[1]
    finally:
        if child.poll() is None:
            child.kill();child.communicate(timeout=5)


def test_complete_snapshot_values_history_and_ids(ready,tmp_path):
    source,profile,sid=ready
    before=source.read_bytes()
    target=tmp_path/'staging.sqlite3'
    prior=tmp_path/'previous.sqlite3';prior.write_bytes(b'previous verified file sentinel')
    with managed_open(sid,profile_dir=profile) as store:
        expected=rows(store._connection)
        message=store.get_message(KEY)
        versions=store.list_versions(KEY)
        observations={run:store.list_run_observations(run) for run in range(1,6)}
        runs=[store.get_run(run) for run in range(1,6)]
        assert [v.text for v in versions]==['\u03a9\n  synthetic \U0001f9ea ','second','']
        assert [o.effective_revision for o in observations[1]]==[1,2,2,3,1]
        result=store.backup_to(target)
        assert result.schema_version==1 and result.path==target
        assert result.size_bytes==target.stat().st_size
        assert result.sha256==hashlib.sha256(target.read_bytes()).hexdigest()
        assert store._connection.execute('PRAGMA busy_timeout').fetchone()[0]==5000
        assert not store._connection.in_transaction
        assert rows(store._connection)==expected
        assert source.read_bytes()==before
        assert prior.read_bytes()==b'previous verified file sentinel'
        with pytest.raises(FrozenInstanceError): result.sha256='changed'
    with open_store(target,create=False) as copied:
        assert rows(copied._connection)==expected
        assert copied.get_message(KEY)==message
        assert copied.list_versions(KEY)==versions
        assert copied.get_message(LOWER).current_version.text is None
        assert copied.get_message(KEY).current_version.text==''
        assert copied.get_message(KEY).current_version.message_time_zone=='+03:00'
        assert [copied.get_run(run) for run in range(1,6)]==runs
        assert {run:copied.list_run_observations(run) for run in range(1,6)}==observations
        assert copied.start_run(SCOPE,'browser')==6  # sqlite_sequence retained
    assert source.read_bytes()==before
    assert not any(Path(str(target)+s).exists() for s in ('-journal','-wal','-shm'))


@pytest.mark.parametrize('kind',['foreign','supported','source','directory','sidecar'])
def test_never_overwrites_existing_or_sidecars(ready,tmp_path,kind):
    source,profile,sid=ready
    target=tmp_path/'staging.sqlite3'
    if kind=='foreign':target.write_bytes(b'not our database')
    elif kind=='supported':
        with open_store(target,create=True): pass
    elif kind=='source':target=source
    elif kind=='directory':target.mkdir()
    else:Path(str(target)+'-journal').write_bytes(b'synthetic preserved journal')
    before=directory(tmp_path)
    with managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(BackupError):store.backup_to(target)
        assert directory(tmp_path)==before
        assert store.get_run(2).status=='running'


@pytest.mark.parametrize('timeout',[0,-1,True,float('nan'),float('inf'),'5'])
def test_invalid_deadline_no_files(ready,tmp_path,timeout):
    source,profile,sid=ready
    target=tmp_path/'invalid.sqlite3'
    with managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(BackupError):store.backup_to(target,timeout=timeout)
    assert not target.exists()


@pytest.mark.parametrize('transaction',['BEGIN','BEGIN IMMEDIATE'])
def test_active_transaction_refused_without_rollback(ready,tmp_path,transaction):
    source,profile,sid=ready
    with managed_open(sid,profile_dir=profile) as store:
        store._connection.execute(transaction)
        try:
            with pytest.raises(BackupError):store.backup_to(tmp_path/'forbidden.sqlite3')
            assert store._connection.in_transaction
        finally:store._connection.execute('ROLLBACK')
    assert not (tmp_path/'forbidden.sqlite3').exists()


def test_only_managed_live_owner_thread(ready,tmp_path):
    source,profile,sid=ready
    with open_store(source) as raw:
        assert not hasattr(raw,'backup_to')
    with managed_open(sid,profile_dir=profile) as store:
        with ThreadPoolExecutor(1) as pool:
            with pytest.raises(BackupError):pool.submit(store.backup_to,tmp_path/'thread.sqlite3').result(timeout=5)
        assert store.get_run(1).status=='succeeded'
    with pytest.raises(StorageError):store.backup_to(tmp_path/'expired.sqlite3')
    assert not (tmp_path/'thread.sqlite3').exists()
    assert not (tmp_path/'expired.sqlite3').exists()


def test_same_gate_held_during_backup_and_validation(ready,tmp_path,monkeypatch):
    source,profile,sid=ready
    copy,validate=backup._copy,backup._validate
    events=[]
    def copying(*args):
        assert gate_probe(profile)=='busy';events.append('copy')
        return copy(*args)
    def validating(*args):
        assert gate_probe(profile)=='busy';events.append('validate')
        return validate(*args)
    monkeypatch.setattr(backup,'_copy',copying)
    monkeypatch.setattr(backup,'_validate',validating)
    with managed_open(sid,profile_dir=profile) as store:
        store.backup_to(tmp_path/'copy.sqlite3',timeout=10)
        assert events==['copy','validate','validate']
        assert gate_probe(profile)=='busy'
    assert gate_probe(profile)=='acquired'


def test_real_source_lock_fails_bounded_and_connection_recovers(ready,tmp_path):
    source,profile,sid=ready
    with managed_open(sid,profile_dir=profile) as store:
        blocker=sqlite3.connect(source,autocommit=True,timeout=0)
        try:
            blocker.execute('BEGIN EXCLUSIVE')
            started=time.monotonic()
            with pytest.raises(BackupBusyError):store.backup_to(tmp_path/'blocked.sqlite3',timeout=.1)
            assert time.monotonic()-started < 2.0  # not the normal 5 s source busy handler
            assert not store._connection.in_transaction
            assert store._connection.execute('PRAGMA busy_timeout').fetchone()[0]==5000
        finally:blocker.execute('ROLLBACK');blocker.close()
        store.backup_to(tmp_path/'retry.sqlite3')
    assert not (tmp_path/'blocked.sqlite3').exists()


def test_source_sidecar_is_not_recovered_or_changed(ready,tmp_path,monkeypatch):
    source,profile,sid=ready
    with managed_open(sid,profile_dir=profile) as store:
        sidecar=Path(str(source)+'-journal')
        sidecar.write_bytes(b'synthetic journal, do not apply')
        before=directory(tmp_path)
        def forbidden(*args):pytest.fail('backup must not start')
        monkeypatch.setattr(backup,'_copy',forbidden)
        with pytest.raises(BackupError):store.backup_to(tmp_path/'no.sqlite3')
        assert directory(tmp_path)==before
    assert directory(tmp_path)==before


@pytest.mark.parametrize('fault',['enospc','readonly','cancel'])
def test_copy_fault_no_success_preserves_source_and_old_backup(ready,tmp_path,monkeypatch,fault):
    source,profile,sid=ready
    prior=tmp_path/'previous.sqlite3';prior.write_bytes(b'preserved')
    original=backup._copy
    def fail(src,dst,deadline):
        original(src,dst,deadline)
        if fault=='cancel':raise KeyboardInterrupt()
        raise OSError(errno.ENOSPC if fault=='enospc' else errno.EACCES,'synthetic failure')
    monkeypatch.setattr(backup,'_copy',fail)
    before=source.read_bytes()
    with managed_open(sid,profile_dir=profile) as store:
        expected=KeyboardInterrupt if fault=='cancel' else BackupError
        with pytest.raises(expected):store.backup_to(tmp_path/'failed.sqlite3')
        assert store.get_run(2).status=='running'
        assert not store._connection.in_transaction
        assert source.read_bytes()==before and prior.read_bytes()==b'preserved'
    (tmp_path/'failed.sqlite3').rename(tmp_path/'preserved-failed.sqlite3')


def test_real_readonly_target_error(ready,tmp_path,monkeypatch):
    source,profile,sid=ready
    connect=backup._connect
    monkeypatch.setattr(backup,'_connect',lambda path,mode:connect(path,'ro'))
    with managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(BackupError):store.backup_to(tmp_path/'readonly.sqlite3')
        assert store.get_run(1).status=='succeeded'


@pytest.mark.parametrize('corruption',['schema','json','time','fk','history','values'])
def test_verification_rejects_invalid_copy_even_if_source_unchanged(ready,tmp_path,monkeypatch,corruption):
    source,profile,sid=ready
    original=backup._copy
    mutated=[]
    checked=[]
    health=backup.validate_history
    def checking(connection):
        try:
            health(connection)
        except StorageError:
            checked.append('rejected')
            raise
        else:
            checked.append('accepted')
    monkeypatch.setattr(backup,'validate_history',checking)
    def changed(src,dst,deadline):
        original(src,dst,deadline)
        if corruption=='schema':dst.execute('PRAGMA user_version=2')
        elif corruption=='json':
            dst.execute("UPDATE observations SET payload_json=json_set(payload_json,'$.text.state','invalid') WHERE id=1")
        elif corruption=='time':
            dst.execute("UPDATE message_versions SET message_time_value='2030-02-31T10:00' WHERE message_id=1 AND revision=1")
        elif corruption=='fk':
            dst.execute('PRAGMA foreign_keys=OFF')
            dst.execute('UPDATE observations SET message_id=999 WHERE id=1')
        elif corruption=='history':
            dst.execute('BEGIN')
            dst.execute("UPDATE observations SET effective_revision=1 WHERE message_id=1 AND effective_revision=2")
            creator=dst.execute('SELECT created_by_observation_id FROM message_versions WHERE message_id=1 AND revision=2').fetchone()[0]
            dst.execute('DELETE FROM message_versions WHERE message_id=1 AND revision=2')
            dst.execute('DELETE FROM observations WHERE id=?',(creator,))
            dst.execute('COMMIT')
            assert dst.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
            assert dst.execute('PRAGMA foreign_key_check').fetchall()==[]
        else:
            dst.execute("UPDATE message_versions SET text='different but structurally valid' WHERE message_id=1 AND revision=3")
        if corruption in ('json','time','values'):
            assert dst.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
            assert dst.execute('PRAGMA foreign_key_check').fetchall()==[]
        mutated.append(True)  # SQL fault setup must not itself mask verification
    monkeypatch.setattr(backup,'_copy',changed)
    before=source.read_bytes()
    with managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(BackupError):store.backup_to(tmp_path/'bad.sqlite3')
        assert source.read_bytes()==before
        assert store.get_message(KEY).current_version.text==''
    assert mutated==[True]
    if corruption in ('json','time','history'):assert checked==['rejected']
    elif corruption=='values':assert checked==['accepted']
    else:assert checked==[]


def test_real_progress_cancellation_rolls_back_and_allows_next_backup(ready,tmp_path,monkeypatch):
    source,profile,sid=ready
    with managed_open(sid,profile_dir=profile) as store:
        run=store.get_run(2).id
        store.observe(run,'large',MessageObservation(
            MessageKey('max','max_link','Synthetic','Large'),T,TextReading('complete','x'*1_000_000)))
        before=source.read_bytes()
        progress=backup._Deadline.progress
        def cancel(self,status,remaining,total):
            assert remaining>0
            raise BackupTimeoutError('injected deadline at real page callback')
        monkeypatch.setattr(backup._Deadline,'progress',cancel)
        with pytest.raises(BackupTimeoutError):store.backup_to(tmp_path/'interrupted.sqlite3')
        assert source.read_bytes()==before and not store._connection.in_transaction
        with sqlite3.connect(tmp_path/'interrupted.sqlite3') as incomplete:
            assert incomplete.execute('SELECT name FROM sqlite_schema').fetchall()==[]
        monkeypatch.setattr(backup._Deadline,'progress',progress)
        store.backup_to(tmp_path/'next.sqlite3')


def test_expired_deadline_does_not_create_target(ready,tmp_path):
    source,profile,sid=ready
    with managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(BackupTimeoutError):store.backup_to(tmp_path/'expired.sqlite3',timeout=1e-12)
        assert not store._connection.in_transaction
        assert store.get_run(2).status=='running'
    assert not (tmp_path/'expired.sqlite3').exists()


@pytest.mark.parametrize('scenario',['before','after','final-fails'])
def test_target_close_failures_own_gate_and_never_return_success(ready,tmp_path,monkeypatch,scenario):
    source,profile,sid=ready
    primary,final=backup._primary_close,managed._final_close
    def fail_primary(connection):
        if scenario=='after':primary(connection)
        raise RuntimeError('injected primary target close')
    def fail_final(connection):raise RuntimeError('injected final close')
    monkeypatch.setattr(backup,'_primary_close',fail_primary)
    owner=None
    try:
        with pytest.raises(BaseException) as caught:
            with managed_open(sid,profile_dir=profile) as view:
                if scenario=='final-fails':
                    # Delay installing final failure until target cleanup only.
                    monkeypatch.setattr(managed,'_final_close',fail_final)
                view.backup_to(tmp_path/'close.sqlite3')
        if scenario=='final-fails':
            assert isinstance(caught.value,BaseExceptionGroup)
            owner=pending_managed_closes()[0]
            assert gate_probe(profile)=='busy'
            with pytest.raises(StorageError):view.get_run(1)
            with pytest.raises(ManagedCleanupError):owner.retry_close()
            assert gate_probe(profile)=='busy'
            monkeypatch.setattr(managed,'_final_close',final)
            owner.retry_close()
        else:
            assert isinstance(caught.value,ManagedCleanupError)
            assert caught.value.pending_close is None
        assert gate_probe(profile)=='acquired'
        monkeypatch.setattr(backup,'_primary_close',primary)
        monkeypatch.setattr(managed,'_final_close',final)
        with managed_open(sid,profile_dir=profile) as store:
            store.backup_to(tmp_path/'healthy-next.sqlite3')
    finally:
        monkeypatch.setattr(backup,'_primary_close',primary)
        monkeypatch.setattr(managed,'_final_close',final)
        for pending in pending_managed_closes():pending.retry_close()


def test_body_and_target_cleanup_errors_are_both_preserved(ready,tmp_path,monkeypatch):
    source,profile,sid=ready
    original=RuntimeError('synthetic copy body')
    def failed_copy(*args):raise original
    primary=backup._primary_close
    def after(connection):
        primary(connection)
        raise RuntimeError('synthetic cleanup')
    monkeypatch.setattr(backup,'_copy',failed_copy)
    monkeypatch.setattr(backup,'_primary_close',after)
    with managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(BaseExceptionGroup) as caught:store.backup_to(tmp_path/'group.sqlite3')
        assert caught.value.exceptions[0] is original
        assert isinstance(caught.value.exceptions[1],ManagedCleanupError)
        assert store.get_run(2).status=='running'


def test_real_backup_step_busy_aborts_without_internal_retry(ready,tmp_path,monkeypatch):
    source,profile,sid=ready
    copy,progress=backup._copy,backup._Deadline.progress
    statuses=[]
    def record(self,status,remaining,total):
        statuses.append(status)
        return progress(self,status,remaining,total)
    def locked(src,dst,deadline):
        target=Path(dst.execute('PRAGMA database_list').fetchone()[2])
        blocker=sqlite3.connect(target,autocommit=True,timeout=0)
        try:
            blocker.execute('BEGIN EXCLUSIVE')
            return copy(src,dst,deadline)
        finally:
            blocker.execute('ROLLBACK');blocker.close()
    monkeypatch.setattr(backup._Deadline,'progress',record)
    monkeypatch.setattr(backup,'_copy',locked)
    with managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(BackupBusyError):store.backup_to(tmp_path/'locked-target.sqlite3',timeout=.1)
        assert statuses and statuses[0] in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED)
        assert store.get_run(1).status=='succeeded'


@pytest.mark.parametrize(('code', 'error_type'), [
    (sqlite3.SQLITE_BUSY, BackupBusyError),
    (sqlite3.SQLITE_LOCKED, BackupBusyError),
    (sqlite3.SQLITE_IOERR, BackupError),
])
def test_backup_progress_preserves_sqlite_failure_code(code, error_type):
    deadline = backup._Deadline(60)
    with pytest.raises(error_type) as failure:
        deadline.progress(code, 1, 2)
    assert failure.value.sqlite_errorcode == code


def test_all_connections_must_close_before_owner_releases_gate(ready,tmp_path,monkeypatch):
    source,profile,sid=ready
    primary,final,source_close=backup._primary_close,managed._final_close,managed.Store.close
    def fail(*args):raise RuntimeError('synthetic unavailable close')
    monkeypatch.setattr(backup,'_primary_close',fail)
    monkeypatch.setattr(managed,'_final_close',fail)
    monkeypatch.setattr(managed.Store,'close',fail)
    owner=None
    try:
        with pytest.raises(BaseExceptionGroup):
            with managed_open(sid,profile_dir=profile) as view:
                source_connection=view._connection
                view.backup_to(tmp_path/'pending.sqlite3')
        owner=pending_managed_closes()[0]
        assert len(owner._extra_connections)==1 and gate_probe(profile)=='busy'
        def source_only(connection):
            if connection is source_connection:final(connection)
            else:raise RuntimeError('target still cannot close')
        monkeypatch.setattr(managed,'_final_close',source_only)
        with pytest.raises(ManagedCleanupError):owner.retry_close()
        assert managed._is_closed(source_connection)
        assert not managed._is_closed(owner._extra_connections[0])
        assert not owner.released and gate_probe(profile)=='busy'
        monkeypatch.setattr(managed,'_final_close',final)
        owner.retry_close()
        assert owner.released and gate_probe(profile)=='acquired'
    finally:
        monkeypatch.setattr(backup,'_primary_close',primary)
        monkeypatch.setattr(managed,'_final_close',final)
        monkeypatch.setattr(managed.Store,'close',source_close)
        for pending in pending_managed_closes():pending.retry_close()


def test_full_integrity_failure_is_checked_not_just_quick_check(ready,tmp_path,monkeypatch):
    source,profile,sid=ready
    connections=[]
    calls=[]
    class IntegrityFailure(sqlite3.Connection):
        def execute(self,sql,*args,**kwargs):
            if sql=='PRAGMA integrity_check':
                calls.append('full')
                return super().execute("SELECT 'synthetic index inconsistency'")
            return super().execute(sql,*args,**kwargs)
    def connect(path,mode):
        connection=sqlite3.connect(path.as_uri()+'?mode='+mode,uri=True,autocommit=True,
                                   timeout=0,factory=IntegrityFailure)
        connections.append(connection)
        return connection
    monkeypatch.setattr(backup,'_connect',connect)
    with managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(BackupError,match='integrity'):store.backup_to(tmp_path/'invalid.sqlite3')
        assert calls==['full']
        assert all(managed._is_closed(c) for c in connections)
        assert store.get_run(2).status=='running'


def test_reopen_failure_after_confirmed_first_close_is_not_success(ready,tmp_path,monkeypatch):
    source,profile,sid=ready
    connect=backup._connect
    connections=[]
    modes=[]
    def opening(path,mode):
        modes.append(mode)
        if mode=='ro':
            assert managed._is_closed(connections[0])
            raise PermissionError(errno.EACCES,'synthetic reopen denial')
        connection=connect(path,mode);connections.append(connection);return connection
    monkeypatch.setattr(backup,'_connect',opening)
    with managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(BackupError):store.backup_to(tmp_path/'not-reopened.sqlite3')
        assert modes==['rw','ro']
        assert store.get_run(1).status=='succeeded'


def test_backup_never_calls_service_clock(ready,tmp_path):
    source,profile,sid=ready
    def forbidden():pytest.fail('backup must not recalculate persisted service time')
    with managed_open(sid,profile_dir=profile,clock=forbidden) as store:
        result=store.backup_to(tmp_path/'no-clock.sqlite3')
        assert result.schema_version==1
