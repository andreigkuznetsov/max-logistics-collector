"""Synthetic application-state recovery. Not SQLite journal recovery or MAX."""
from contextlib import contextmanager, closing
from datetime import UTC,datetime,timedelta
from pathlib import Path
from uuid import uuid4
import json,os,sqlite3,subprocess,sys,time
import pytest
from max_logistics_collector import managed,backup_catalog as catalog
from max_logistics_collector import collection_workflow as b5
from max_logistics_collector import run_recovery as recovery
from max_logistics_collector import restore_candidate as prep,restore_activation as activation
from max_logistics_collector.access import AccessBusyError
from max_logistics_collector.storage import open_store,RunScope,RequestedPeriod,MessageKey,MessageObservation,TextReading
from max_logistics_collector.storage.errors import RunStateError,RunNotFoundError,ValidationError
pytestmark=pytest.mark.skipif(os.name!='nt',reason='Windows managed run recovery')
T=datetime(2030,1,1,tzinfo=UTC);S=RunScope('max','max_link','Synthetic');P=RequestedPeriod(T,T+timedelta(days=1))
K=MessageKey('max','max_link','Synthetic','ID')

@pytest.fixture
def registered(tmp_path):
    db=tmp_path/'source.sqlite3';profile=tmp_path/'profile'
    with open_store(db,create=True):pass
    sid=managed.bootstrap_store(db,profile_dir=profile).storage_id
    return db,profile,sid

def managed_store(r):return managed.managed_open(r[2],profile_dir=r[1],clock=lambda:T)
def maintenance(r,**kwargs):return recovery.run_maintenance(r[2],profile_dir=r[1],clock=lambda:T+timedelta(days=2),**kwargs)

def interrupt(audit, ids, **kwargs):
    # Normal fresh-context calls. The stale-registration test passes saved proof explicitly.
    return audit.interrupt_runs(ids, expected_registration=audit.registration, **kwargs)


def rows(r):
    with closing(sqlite3.connect(r[0])) as conn:
        return {name:conn.execute('SELECT * FROM '+name+' ORDER BY 1').fetchall() for name in ('runs','messages','message_versions','observations')}


def test_search_filters_reopen_exact_selection_and_repeat(registered):
    with managed_store(registered) as store:
        ids=[store.start_run(scope,adapter,P) for scope,adapter in ((S,'browser'),(S,'bot'),(RunScope('max','max_link','synthetic'),'browser'))]
        store.observe(ids[0],'a',MessageObservation(K,T,TextReading('complete','synthetic first')))
        store.observe(ids[0],'b',MessageObservation(K,T+timedelta(seconds=1),TextReading('complete','synthetic second')))
        before=(store.get_message(K),store.list_versions(K),store.list_run_observations(ids[0]))
    with maintenance(registered) as audit:
        assert [r.id for r in audit.list_running_runs()]==ids
        assert [r.id for r in audit.list_running_runs(source_system='max',identity_namespace='max_link',chat_id='Synthetic',adapter='browser')]==[ids[0]]
        assert [r.id for r in audit.list_running_runs(adapter='bot')]==[ids[1]]
        assert [r.id for r in audit.list_running_runs(chat_id='synthetic')]==[ids[2]]
        assert audit.list_running_runs(chat_id='unknown')==()
        result=interrupt(audit, [ids[1],ids[0]],confirm=True)
        assert [r.id for r in result]==[ids[1],ids[0]]
        assert all(r.status=='interrupted' and r.coverage_status=='unknown' and r.coverage_reason is None for r in result)
        assert [r.id for r in audit.list_running_runs()]==[ids[2]]
        with pytest.raises(RunStateError):interrupt(audit, [ids[0]],confirm=True)
        assert audit.get_run(ids[0])==result[1]
    with managed_store(registered) as store:
        assert (store.get_message(K),store.list_versions(K),store.list_run_observations(ids[0]))==before
        assert store.get_run(ids[2]).status=='running'
    with pytest.raises(recovery.ActivityUnprovenError):audit.list_running_runs()

@pytest.mark.parametrize('selection',[[],[0],[True],[1,1],[2**63],None,'1'])
def test_invalid_selection_is_atomic(registered,selection):
    with managed_store(registered) as store:store.start_run(S,'browser',P)
    before=rows(registered)
    with maintenance(registered) as audit:
        with pytest.raises(ValidationError):interrupt(audit, selection,confirm=True)
    assert rows(registered)==before

@pytest.mark.parametrize('filters',[{'source_system':'other'},{'identity_namespace':'other'},{'chat_id':''},{'adapter':'other'}])
def test_invalid_filters_do_not_mutate(registered,filters):
    before=rows(registered)
    with maintenance(registered) as audit:
        with pytest.raises(ValidationError):audit.list_running_runs(**filters)
    assert rows(registered)==before


@pytest.mark.parametrize('terminal',['succeeded','failed','interrupted'])
def test_confirmation_unknown_and_terminal_status_recheck(registered,terminal):
    with managed_store(registered) as store:
        first=store.start_run(S,'browser',P);second=store.start_run(S,'bot',P)
    with maintenance(registered) as audit:displayed=audit.list_running_runs()
    with managed_store(registered) as store:
        if terminal=='interrupted':store.mark_interrupted(second,'partial','synthetic reason')
        else:store.finish_run(second,terminal,'partial','synthetic reason','synthetic failure' if terminal=='failed' else None)
    before=rows(registered)
    with maintenance(registered) as audit:
        with pytest.raises(recovery.RunRecoveryError):interrupt(audit, [first])
        with pytest.raises(RunNotFoundError):interrupt(audit, [first,9999],confirm=True)
        with pytest.raises(RunStateError):interrupt(audit, [r.id for r in displayed],confirm=True)
        assert audit.get_run(first).status=='running'
        assert audit.get_run(second).status==terminal
    assert rows(registered)==before


def test_normal_session_cannot_claim_maintenance_inactivity(registered):
    with managed_store(registered) as store:
        run=store.start_run(S,'browser',P)
        fake=recovery.RunMaintenance(store)
        with pytest.raises(recovery.ActivityUnprovenError):fake.interrupt_runs([run],confirm=True)
        assert store.get_run(run).status=='running'


def test_clock_rollback_refuses_whole_batch(registered):
    with managed_store(registered) as store:
        ids=[store.start_run(S,'browser',P),store.start_run(S,'bot',P)]
    before=rows(registered)
    with recovery.run_maintenance(registered[2],profile_dir=registered[1],clock=lambda:T-timedelta(days=1)) as audit:
        with pytest.raises(ValidationError):interrupt(audit, ids,confirm=True)
    assert rows(registered)==before


def test_write_error_and_commit_error_rollback_then_connection_works(registered):
    with managed_store(registered) as store:ids=[store.start_run(S,'browser',P),store.start_run(S,'bot',P)]
    with maintenance(registered) as audit:
        connection=audit._store._connection
        connection.execute(f"CREATE TEMP TRIGGER fail_selected BEFORE UPDATE OF status ON main.runs WHEN NEW.id={ids[1]} BEGIN SELECT RAISE(ABORT,'SENSITIVE_UPDATE'); END")
        with pytest.raises(recovery.RunRecoveryError) as caught:interrupt(audit, ids,confirm=True)
        assert 'SENSITIVE_UPDATE' not in str(caught.value)
        assert all(audit.get_run(i).status=='running' for i in ids)
        connection.execute('DROP TRIGGER fail_selected')
        def deny_commit(action,arg1,arg2,db,origin):
            return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_TRANSACTION and arg1=='COMMIT' else sqlite3.SQLITE_OK
        connection.set_authorizer(deny_commit)
        try:
            with pytest.raises(recovery.RunRecoveryError):interrupt(audit, ids,confirm=True)
        finally:connection.set_authorizer(None)
        assert all(audit.get_run(i).status=='running' for i in ids)
        assert all(r.status=='interrupted' for r in interrupt(audit, ids,confirm=True))


def test_lost_response_after_commit_and_strict_repeat(registered,monkeypatch):
    with managed_store(registered) as store:run=store.start_run(S,'browser',P)
    with maintenance(registered) as audit:
        original=audit._store._write
        @contextmanager
        def lost():
            with original():yield
            raise OSError('SENSITIVE_LOST_RESPONSE')
        monkeypatch.setattr(audit._store,'_write',lost)
        with pytest.raises(recovery.RunRecoveryError) as caught:interrupt(audit, [run],confirm=True)
        assert 'SENSITIVE_LOST_RESPONSE' not in str(caught.value)
        saved=audit.get_run(run);assert saved.status=='interrupted'
        monkeypatch.setattr(audit._store,'_write',original)
        with pytest.raises(RunStateError):interrupt(audit, [run],confirm=True)
        assert audit.get_run(run)==saved
    with maintenance(registered) as audit:assert audit.get_run(run)==saved


def test_handoff_preserves_b5_backup_debt(registered,monkeypatch):
    with b5.managed_collection(registered[2],profile_dir=registered[1],clock=lambda:T) as flow:
        flow.retry_backup();flow.backup_status()
    with managed_store(registered) as store:
        abandoned=store.start_run(S,'browser',P)
        other=store.start_run(S,'bot',P);store.finish_run(other,'succeeded')
    with maintenance(registered) as audit:
        interrupt(audit, [abandoned],confirm=True)
        flow=audit.resume_collection()
        with pytest.raises(recovery.ActivityUnprovenError):audit.list_running_runs()
        with pytest.raises(b5.BackupRequiredError):flow.start_run(S,'browser',P)
        assert flow.backup_status().run_id==other
        flow.retry_backup()
        assert flow.start_run(S,'browser',P)==3
    with pytest.raises(b5.CollectionError):flow.backup_status()


def test_running_from_restored_copy_requires_explicit_selection(registered):
    with b5.managed_collection(registered[2],profile_dir=registered[1],clock=lambda:T) as flow:
        first=flow.start_run(S,'browser',P);flow.finish_run(first,'succeeded')
        second=flow.start_run(S,'browser',P)
        flow.observe(second,'a',MessageObservation(K,T,TextReading('complete','synthetic restored')))
    bid=str(uuid4())
    with managed_store(registered) as store:store.publish_backup(bid,trigger='run',run_id=first)
    with prep.restore_preparation(registered[2],profile_dir=registered[1]) as p:
        selected=p.inspect_backup(bid);candidate=p.prepare_backup(selected,str(uuid4()),confirm_data_loss=True)
    with b5.managed_collection(registered[2],profile_dir=registered[1],clock=lambda:T+timedelta(days=1)) as flow:flow.finish_run(second,'succeeded')
    activation.activate_candidate(registered[2],candidate.attempt_id,str(uuid4()),candidate.report_sha256,
        confirm_restore=True,confirm_format_migration=True,profile_dir=registered[1])
    with maintenance(registered) as audit:
        assert [r.id for r in audit.list_running_runs()]==[second]
        assert audit.get_run(second).status=='running'  # opening did not change it
        interrupt(audit, [second],confirm=True)
        flow=audit.resume_collection()
        assert flow.get_message(K).current_version.text=='synthetic restored'
        assert flow.get_run(first).status=='succeeded' and flow.get_run(second).status=='interrupted'
        assert flow.start_run(S,'browser',P)==3


def test_unsafe_database_not_opened_for_running_search(registered):
    journal=Path(str(registered[0])+'-journal');journal.write_bytes(b'synthetic journal')
    before=registered[0].read_bytes()
    with pytest.raises(managed.RegistrationError):
        with maintenance(registered):pass
    assert registered[0].read_bytes()==before and journal.read_bytes()==b'synthetic journal'
    from max_logistics_collector.access import session_gate
    with session_gate(mode='maintenance',profile_dir=registered[1],timeout=0) as token:assert token._active


def wait_file(path, child, timeout=20):
    end=time.monotonic()+timeout
    while not path.exists():
        if child.poll() is not None:pytest.fail(str(child.communicate(timeout=3)))
        if time.monotonic()>end:pytest.fail('Child did not reach signalled operation')
        time.sleep(.02)


def test_real_kill_active_executor_lost_run_id_then_explicit_recovery(registered,tmp_path):
    signal=tmp_path/'ready'
    code=r'''
import sys,time
from pathlib import Path
from datetime import UTC,datetime,timedelta
from max_logistics_collector.collection_workflow import managed_collection
sid,profile,signal=sys.argv[1:]
T=datetime(2030,1,1,tzinfo=UTC)
with managed_collection(sid,profile_dir=profile,clock=lambda:T) as flow:
 flow.start_run(__import__('max_logistics_collector.storage',fromlist=['RunScope']).RunScope('max','max_link','Synthetic'),'browser')
 Path(signal).write_text('start committed; run_id not delivered')
 while True:time.sleep(.02)
'''
    child=subprocess.Popen([sys.executable,'-c',code,registered[2],str(registered[1]),str(signal)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        wait_file(signal,child)
        with pytest.raises(AccessBusyError):
            with maintenance(registered,timeout=0):pass
        child.kill();child.communicate(timeout=5)
        with maintenance(registered) as audit:
            found=audit.list_running_runs();assert len(found)==1 and found[0].status=='running'
            result=interrupt(audit, [found[0].id],confirm=True)
            assert result[0].status=='interrupted' and result[0].coverage_status=='unknown'
            flow=audit.resume_collection();assert flow.start_run(S,'browser',P)==2
    finally:
        if child.poll() is None:child.kill();child.communicate(timeout=5)


def test_actual_contender_cannot_enter_between_audit_interrupt_and_b5_handoff(registered,tmp_path):
    with managed_store(registered) as store:run=store.start_run(S,'browser',P)
    contended=tmp_path/'contended'
    transitioned=tmp_path/'transitioned';after=tmp_path/'after'
    code=r'''
import sys,ctypes
from pathlib import Path
from max_logistics_collector import access
from max_logistics_collector.collection_workflow import managed_collection
sid,profile,signal,transitioned,after=sys.argv[1:]
api=access._api();original=api.LockFileEx
signalled=False
def lock(*args):
 global signalled
 result=original(*args);error=ctypes.get_last_error()
 if not result and error==33 and not signalled:
  signalled=True;Path(signal).write_text('real lock refused')
 if not result and error==33 and Path(transitioned).exists():
  Path(after).write_text('real refusal after handoff')
  raise access.AccessBusyError('observed real post-transition refusal')
 ctypes.set_last_error(error);return result
api.LockFileEx=lock;access._api=lambda:api
try:
 with managed_collection(sid,profile_dir=profile,timeout=10):print('acquired',flush=True)
except access.AccessBusyError:print('busy',flush=True)
'''
    with maintenance(registered) as audit:
        assert [r.id for r in audit.list_running_runs()]==[run]
        child=subprocess.Popen([sys.executable,'-c',code,registered[2],str(registered[1]),str(contended),str(transitioned),str(after)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            wait_file(contended,child)
            token=audit._store._owner._gate_token
            interrupt(audit, [run],confirm=True)
            flow=audit.resume_collection()
            assert flow._store._owner._gate_token is token and token._active
            transitioned.write_text('handoff complete')
            wait_file(after,child)
            assert flow.start_run(S,'browser',P)==2
            out,err=child.communicate(timeout=5)
            assert child.returncode==0 and out.strip()==b'busy',err
        finally:
            if child.poll() is None:child.kill();child.communicate(timeout=5)
    with maintenance(registered) as audit:assert audit.get_run(run).status=='interrupted'


def test_body_and_cleanup_failure_retain_owner_until_explicit_close(registered,monkeypatch):
    with managed_store(registered) as store:run=store.start_run(S,'browser',P)
    original=managed._final_close
    def fail(*args):raise RuntimeError('SENSITIVE_CLEANUP')
    try:
        with pytest.raises(BaseExceptionGroup) as caught:
            with maintenance(registered) as audit:
                connection=audit._store._connection
                monkeypatch.setattr(audit._store._owner._store,'close',fail)
                monkeypatch.setattr(managed,'_final_close',fail)
                raise ValueError('synthetic body failure')
        assert any(isinstance(exc,ValueError) for exc in caught.value.exceptions)
        owner=managed.pending_managed_closes()[0];assert not owner.released
        assert not managed._is_closed(connection)
        with pytest.raises(recovery.ActivityUnprovenError):audit.list_running_runs()
        with pytest.raises(AccessBusyError):
            with maintenance(registered,timeout=0):pass
    finally:
        monkeypatch.setattr(managed,'_final_close',original)
        for owner in managed.pending_managed_closes():owner.retry_close()
    assert owner.released and managed._is_closed(connection)
    with maintenance(registered) as reopened:assert reopened.get_run(run).status=='running'

def test_old_ids_after_restore_cannot_interrupt_reused_run(registered):
    # Initial snapshot has no runs. A later run 1 is displayed to the user.
    with b5.managed_collection(registered[2],profile_dir=registered[1],clock=lambda:T) as flow:
        initial=flow.retry_backup().backup_id
        old=flow.start_run(S,'browser',P)
    with maintenance(registered) as audit:
        old_record=audit.list_running_runs()[0]
        old_registration=audit.registration
    with prep.restore_preparation(registered[2],profile_dir=registered[1]) as p:
        candidate=p.prepare_backup(p.inspect_backup(initial),str(uuid4()),confirm_data_loss=True)
    activation.activate_candidate(registered[2],candidate.attempt_id,str(uuid4()),candidate.report_sha256,
        confirm_restore=True,confirm_format_migration=True,profile_dir=registered[1])
    with b5.managed_collection(registered[2],profile_dir=registered[1],clock=lambda:T+timedelta(days=1)) as flow:
        replacement=flow.start_run(S,'bot',P)
    assert replacement==old==old_record.id
    with maintenance(registered) as audit:
        with pytest.raises(recovery.ActivityUnprovenError):
            audit.interrupt_runs([old_record.id],confirm=True)
        with pytest.raises(recovery.SelectionContextError):
            audit.interrupt_runs([old_record.id],expected_registration=old_registration,confirm=True)
        with pytest.raises(recovery.SelectionContextError):
            audit.get_run(old_record.id,expected_registration=old_registration)
        assert audit.get_run(replacement).status=='running'
        assert interrupt(audit, [replacement],confirm=True)[0].status=='interrupted'

def test_failed_commit_and_rollback_never_expose_uncommitted_result(registered):
    with managed_store(registered) as store:run=store.start_run(S,'browser',P)
    with maintenance(registered) as audit:
        stamp=audit.registration;connection=audit._store._connection
        def deny_end(action,arg1,arg2,db,origin):
            return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_TRANSACTION and arg1 in ('COMMIT','ROLLBACK') else sqlite3.SQLITE_OK
        connection.set_authorizer(deny_end)
        try:
            with pytest.raises(recovery.RunRecoveryError):
                audit.interrupt_runs([run],expected_registration=stamp,confirm=True)
        finally:connection.set_authorizer(None)
        assert connection.in_transaction  # UPDATE happened, neither end statement succeeded.
        with pytest.raises(recovery.RunRecoveryError):audit.get_run(run,expected_registration=stamp)
        with pytest.raises(recovery.RunRecoveryError):audit.list_running_runs()
        with pytest.raises(recovery.RunRecoveryError):_ = audit.registration
        with pytest.raises(recovery.RunRecoveryError):audit.resume_collection()
        with pytest.raises(recovery.RunRecoveryError):audit.interrupt_runs([run],expected_registration=stamp,confirm=True)
        assert audit._store._owner._gate_token.mode=='maintenance'
        with pytest.raises(AccessBusyError):
            with maintenance(registered,timeout=0):pass
    assert managed._is_closed(connection)
    with maintenance(registered) as audit:
        assert audit.get_run(run,expected_registration=stamp).status=='running'
        assert interrupt(audit,[run],confirm=True)[0].status=='interrupted'

def test_access_denied_lock_is_not_busy_or_inactivity_proof(registered,monkeypatch):
    import ctypes
    from max_logistics_collector import access
    with managed_store(registered) as store:run=store.start_run(S,'browser',P)
    source_before=registered[0].read_bytes()
    original_api=access._api;original_healthy=managed._healthy_file
    api=original_api();real_close=api.CloseHandle
    calls=[];closed=[]
    def denied(*args):
        calls.append(True);ctypes.set_last_error(5);return False
    def close(handle):
        closed.append(handle);return real_close(handle)
    def forbidden(*args,**kwargs):pytest.fail('Database preflight must not follow a failed lock')
    api.LockFileEx=denied;api.CloseHandle=close
    monkeypatch.setattr(access,'_api',lambda:api)
    monkeypatch.setattr(managed,'_healthy_file',forbidden)
    with pytest.raises(OSError) as caught:
        with maintenance(registered,timeout=0):pass
    assert caught.value.winerror==5 and len(calls)==len(closed)==1
    assert registered[0].read_bytes()==source_before
    monkeypatch.setattr(access,'_api',original_api)
    monkeypatch.setattr(managed,'_healthy_file',original_healthy)
    with maintenance(registered,timeout=0) as audit:assert audit.get_run(run).status=='running'


def test_selection_list_mutation_after_snapshot_cannot_change_target(registered):
    with managed_store(registered) as store:
        first=store.start_run(S,'browser',P);other=store.start_run(S,'bot',P)
    chosen=[first]
    def clock():
        chosen[:]=[other]  # injected after selection validation, before the UPDATE
        return T+timedelta(days=2)
    with recovery.run_maintenance(registered[2],profile_dir=registered[1],clock=clock) as audit:
        result=audit.interrupt_runs(chosen,expected_registration=audit.registration,confirm=True)
        assert chosen==[other] and [r.id for r in result]==[first]
        assert audit.get_run(first).status=='interrupted' and audit.get_run(other).status=='running'
