"""Synthetic Store v4 evidence/history only; never user files or MAX."""
from datetime import UTC,datetime,timedelta
from uuid import uuid4
import pytest
from max_logistics_collector.storage import (open_store,RunScope,MessageKey,MessageObservation,TextReading,AuthorReading,MessageTimeReading,ReplyReading,ValidationError,IdempotencyConflictError,StaleObservationError,StorageError)
from max_logistics_collector.managed import bootstrap_store,managed_open
from max_logistics_collector.period_trial import snapshot
from max_logistics_collector.terminal_catalog import Terminal,CatalogSource
from max_logistics_collector.backup import BackupError

SCOPE=RunScope('max','max_link','TEST')
T=datetime(2026,11,8,8,tzinfo=UTC)
def key(value):return MessageKey('max','max_link','TEST',value)

@pytest.fixture
def ready(tmp_path):
    db=tmp_path/'messages.sqlite3';control=tmp_path/'control'
    with open_store(db,create=True) as store:
        run=store.start_run(SCOPE,'browser')
        for ident,text in [('A','0311AAAB011'),('B','Reply body'),('C','0411AAAB012')]:
            store.observe(run,ident,MessageObservation(key(ident),T,TextReading('complete',text),AuthorReading('Synthetic '+ident,'message_header'),MessageTimeReading('09:00','2026-11-03T09:00','minute',None)))
        store.finish_run(run,'succeeded')
    sid=bootstrap_store(db,profile_dir=control).storage_id
    with managed_open(sid,profile_dir=control) as store:
        store.enable_reply_authors(tmp_path/'v1.sqlite3');store.enable_terminal_catalog(tmp_path/'v2.sqlite3')
        p=store.preview_terminal_import(CatalogSource('fixture.xlsx','a'*64),((2,Terminal('AAA','A',None,None,'01','Region')),(3,Terminal('B01','B',None,None,'01','Region'))))
        store.apply_terminal_import(p,confirmation=p.digest)
        before=snapshot(store,[run]);catalog=store.list_terminals()
        store.enable_reply_relations(tmp_path/'v3.sqlite3')
    return db,control,sid,run,before,catalog


def reading(ident='B',state='confirmed',source='A',tick=0):
    return ReplyReading(key(ident),T+timedelta(seconds=tick),state,key(source) if source else None,'target_unavailable' if state=='failed' else None,'a'*40)


def test_confirm_repeat_failed_conflict_preserve_source_and_history(ready):
    db,control,sid,base_run,before,catalog=ready
    with managed_open(sid,profile_dir=control) as store:
        assert store.list_terminals()==catalog
        assert store.get_reply_relation(key('B')).state=='unchecked'
        run=store.start_run(SCOPE,'browser')
        a=store.observe_reply(run,'one',reading());assert a.result=='accepted'
        assert store.observe_reply(run,'one',reading())==a
        assert store.observe_reply(run,'two',reading(tick=1)).result=='no_change'
        assert store.observe_reply(run,'fail',reading(state='failed',source=None,tick=2)).result=='failed'
        rec=store.get_reply_relation(key('B'))
        assert rec.current.source==key('A') and rec.latest.reading.state=='failed'
        assert store.observe_reply(run,'conflict',reading(source='C',tick=3)).result=='conflict'
        assert store.get_reply_relation(key('B')).conflicted
        assert store.get_reply_relation(key('B')).current.source==key('A')
        assert len(store.list_reply_versions(key('B')))==1
        assert len(store.list_reply_observations(key('B')))==4
        store.finish_run(run,'succeeded')
        assert snapshot(store,[base_run])==before
    with managed_open(sid,profile_dir=control) as store:
        assert store.get_reply_relation(key('B')).current.source==key('A')
        assert len(store.list_reply_observations(key('B')))==4
        assert snapshot(store,[base_run])==before and store.list_terminals()==catalog


def test_no_quote_and_failed_are_distinct_and_conflict_is_not_silent(ready):
    _,control,sid,_,_,_=ready
    with managed_open(sid,profile_dir=control) as store:
        run=store.start_run(SCOPE,'browser')
        store.observe_reply(run,'absence',reading('A','no_quote_checked',None))
        store.observe_reply(run,'failed',reading('B','failed',None))
        assert store.get_reply_relation(key('A')).state=='no_quote_checked'
        assert store.get_reply_relation(key('B')).state=='failed'
        assert store.get_reply_relation(key('C')).state=='unchecked'
        result=store.observe_reply(run,'later',reading('A','confirmed','C',1))
        assert result.result=='conflict'
        assert store.get_reply_relation(key('A')).current.state=='no_quote_checked'
        assert store.get_reply_relation(key('A')).conflicted
        store.finish_run(run,'succeeded')


def test_controller_commits_earlier_pair_before_later_ui_failure(ready,monkeypatch):
    from types import SimpleNamespace
    from max_logistics_collector import reply_processing as controller
    _,control,sid,base,before,_=ready
    monkeypatch.setattr(controller,'require_authenticated',lambda page:None)
    monkeypatch.setattr(controller,'assert_empty',lambda state:None)
    page=SimpleNamespace(evaluate=lambda *args:{})
    adapter=SimpleNamespace(page=page,scope=SCOPE,period=None)
    calls=[]
    def read(adapter,k,text,**kwargs):
        calls.append(k)
        if k==key('C'):raise RuntimeError('native_target_lost')
        return {'state':'confirmed','source':key('A'),'reason':None}
    monkeypatch.setattr(controller,'confirm_relation',read)
    with managed_open(sid,profile_dir=control) as store:
        with pytest.raises(RuntimeError,match='native_target_lost'):
            controller.process_set(store,adapter,[key('B'),key('C')],before['messages'],navigate=lambda *args:None,source_sha='a'*40)
        assert store.get_reply_relation(key('B')).current.source==key('A')
        assert store.get_reply_relation(key('C')).latest.reading.state=='failed'
        assert snapshot(store,[base])==before
    with managed_open(sid,profile_dir=control) as store:
        assert store.get_reply_relation(key('B')).current.source==key('A')


def test_controller_safe_unresolved_item_continues_to_next(ready,monkeypatch):
    from types import SimpleNamespace
    from max_logistics_collector import reply_processing as controller
    _,control,sid,_,before,_=ready
    monkeypatch.setattr(controller,'require_authenticated',lambda page:None)
    monkeypatch.setattr(controller,'assert_empty',lambda state:None)
    adapter=SimpleNamespace(page=SimpleNamespace(evaluate=lambda *args:{}),scope=SCOPE,period=None)
    def read(adapter,k,text,**kwargs):
        return {'state':'unresolved','source':None,'reason':'quote_fields_not_unique'} if k==key('B') else {'state':'no_quote_checked','source':None,'reason':None}
    monkeypatch.setattr(controller,'confirm_relation',read)
    with managed_open(sid,profile_dir=control) as store:
        run,outcomes=controller.process_set(store,adapter,[key('B'),key('C')],before['messages'],navigate=lambda *args:None,source_sha='a'*40)
        assert [o['state'] for o in outcomes]==['failed','no_quote_checked']
        assert store.get_run(run).status=='succeeded'


def test_outside_target_is_full_key_without_inserting_message(ready):
    _,control,sid,base_run,before,_=ready
    with managed_open(sid,profile_dir=control) as store:
        run=store.start_run(SCOPE,'browser')
        out=MessageKey('max','max_link','OTHER','OUTSIDE')
        store.observe_reply(run,'outside',ReplyReading(key('B'),T,'confirmed',out,source_sha='b'*40))
        assert store.get_message(out) is None and store.get_reply_relation(key('B')).current.source==out
        assert snapshot(store,[base_run])==before
        store.finish_run(run,'succeeded')


def test_text_edit_does_not_destroy_link_and_repeat_does_not_add_version(ready):
    _,control,sid,_,_,_=ready
    with managed_open(sid,profile_dir=control) as store:
        run=store.start_run(SCOPE,'browser')
        store.observe_reply(run,'link',reading())
        store.observe(run,'edit',MessageObservation(key('B'),T+timedelta(seconds=10),TextReading('complete','Edited own body')))
        store.observe_reply(run,'link2',reading(tick=11))
        assert store.get_reply_relation(key('B')).current.source==key('A')
        assert len(store.list_reply_versions(key('B')))==1
        store.finish_run(run,'succeeded')


def test_invalid_retry_and_stale_reading_atomic_refusal(ready):
    _,control,sid,_,_,_=ready
    with managed_open(sid,profile_dir=control) as store:
        run=store.start_run(SCOPE,'browser');store.observe_reply(run,'one',reading(tick=10))
        with pytest.raises(IdempotencyConflictError):store.observe_reply(run,'one',reading(source='C',tick=10))
        with pytest.raises(StaleObservationError):store.observe_reply(run,'old',reading(tick=9))
        assert len(store.list_reply_observations(key('B')))==1
        store.finish_run(run,'succeeded')


def test_v3_backup_failure_prevents_migration_and_v4_b5_roundtrip(ready,tmp_path):
    from max_logistics_collector.restore_candidate import restore_preparation
    from max_logistics_collector.restore_activation import activate_candidate
    _,control,sid,_,_,_=ready
    legacy=tmp_path/'v3.sqlite3';lp=tmp_path/'legacy-control';lid=bootstrap_store(legacy,profile_dir=lp).storage_id
    raw=legacy.read_bytes();taken=tmp_path/'taken';taken.write_text('occupied')
    with managed_open(lid,profile_dir=lp) as store:
        with pytest.raises(BackupError):store.enable_reply_relations(taken)
    assert legacy.read_bytes()==raw
    with managed_open(sid,profile_dir=control) as store:
        run=store.start_run(SCOPE,'browser');store.observe_reply(run,'link',reading());store.finish_run(run,'succeeded')
        expected=store.get_reply_relation(key('B')),store.list_reply_observations(key('B')),store.list_terminals()
        bid=str(uuid4());store.publish_backup(bid)
    with restore_preparation(sid,profile_dir=control) as session:
        selected=session.inspect_backup(bid);candidate=session.prepare_backup(selected,str(uuid4()),confirm_data_loss=True)
    with open_store(candidate.path) as store:
        assert (store.get_reply_relation(key('B')),store.list_reply_observations(key('B')),store.list_terminals())==expected
    activate_candidate(sid,candidate.attempt_id,str(uuid4()),candidate.report_sha256,confirm_restore=True,confirm_format_migration=True,profile_dir=control)
    with managed_open(sid,profile_dir=control) as store:
        assert (store.get_reply_relation(key('B')),store.list_reply_observations(key('B')),store.list_terminals())==expected

@pytest.mark.parametrize('damage',["UPDATE reply_observations SET result='no_change'","UPDATE reply_versions SET source_json='{\"source_system\":\"max\",\"identity_namespace\":\"max_link\",\"chat_id\":\"TEST\",\"source_message_id\":\"C\"}'"])
def test_corrupt_reply_history_is_rejected(ready,tmp_path,damage):
    _,control,sid,_,_,_=ready
    with managed_open(sid,profile_dir=control) as store:
        run=store.start_run(SCOPE,'browser');store.observe_reply(run,'one',reading());store.finish_run(run,'succeeded')
        # Synthetic corruption only. Application writes always use public API.
        store._connection.execute(damage)
        with pytest.raises(StorageError):store.backup_to(tmp_path/'invalid.sqlite3')

@pytest.mark.parametrize('state,source,reason',[('confirmed',None,None),('confirmed',key('B'),None),('no_quote_checked',key('A'),None),('failed',None,None)])
def test_invalid_readings_rejected(state,source,reason):
    with pytest.raises(ValidationError):ReplyReading(key('B'),T,state,source,reason)


def test_v4_migration_rollback_preserves_v3_and_verified_backup(ready,tmp_path,monkeypatch):
    from max_logistics_collector.storage import sqlite as implementation
    _,_,_,base,before,catalog=ready
    legacy=tmp_path/'v3.sqlite3';control=tmp_path/'rollback-control'
    sid=bootstrap_store(legacy,profile_dir=control).storage_id
    raw=legacy.read_bytes();original=implementation._check_schema
    def fail(connection,**kwargs):
        if connection.execute('PRAGMA user_version').fetchone()[0]==4:
            raise RuntimeError('synthetic v4 validation failure')
        return original(connection,**kwargs)
    backup=tmp_path/'verified-v3.sqlite3'
    with managed_open(sid,profile_dir=control) as store:
        with monkeypatch.context() as patch:
            patch.setattr(implementation,'_check_schema',fail)
            with pytest.raises(RuntimeError,match='synthetic v4'):
                store.enable_reply_relations(backup)
        assert store._connection.execute('PRAGMA user_version').fetchone()==(3,)
        assert store._connection.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'reply_%'").fetchall()==[]
        assert snapshot(store,[base])==before and store.list_terminals()==catalog
    assert legacy.read_bytes()==raw
    with open_store(backup) as store:
        assert store._connection.execute('PRAGMA user_version').fetchone()==(3,)
        assert snapshot(store,[base])==before and store.list_terminals()==catalog


def test_v4_migration_refuses_running_run_and_repeat_keeps_history(ready,tmp_path):
    from max_logistics_collector.storage import RunStateError
    _,_,_,base,before,catalog=ready
    legacy=tmp_path/'v3.sqlite3';control=tmp_path/'active-control'
    sid=bootstrap_store(legacy,profile_dir=control).storage_id
    with managed_open(sid,profile_dir=control) as store:
        run=store.start_run(SCOPE,'browser')
        with pytest.raises(RunStateError):store.enable_reply_relations(tmp_path/'active-v3.sqlite3')
        assert store._connection.execute('PRAGMA user_version').fetchone()==(3,)
        store.finish_run(run,'failed',error_code='synthetic')
        store.enable_reply_relations(tmp_path/'closed-v3.sqlite3')
        run=store.start_run(SCOPE,'browser');store.observe_reply(run,'one',reading());store.finish_run(run,'succeeded')
        prior=store.get_reply_relation(key('B')),store.list_reply_observations(key('B')),store.list_reply_versions(key('B'))
        store.enable_reply_relations(tmp_path/'repeat-v4.sqlite3')
        assert prior==(store.get_reply_relation(key('B')),store.list_reply_observations(key('B')),store.list_reply_versions(key('B')))
        assert snapshot(store,[base])==before and store.list_terminals()==catalog
