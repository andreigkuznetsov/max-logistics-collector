"""Temporary managed stores only; no historical files or MAX."""
from datetime import UTC,datetime
from uuid import uuid4
import sqlite3
import pytest
from max_logistics_collector.storage import (open_store,RunScope,MessageKey,MessageObservation,TextReading,
    AuthorReading,MessageTimeReading,ReplyReading,StorageError)
from max_logistics_collector.managed import bootstrap_store,managed_open
from max_logistics_collector.storage.cases import CaseError,CaseConflict
from max_logistics_collector.backup import _data_digest,_Deadline

KEYS=[MessageKey('max','max_link','TEST',v) for v in ['A','B','C','REPLY']]


def populate(path):
    with open_store(path,create=True) as s:pass
    control=path.parent/(path.stem+'-control');sid=bootstrap_store(path,profile_dir=control).storage_id
    with managed_open(sid,profile_dir=control) as s:
        s.enable_reply_authors(path.parent/(path.stem+'-v1.sqlite3'))
        s.enable_terminal_catalog(path.parent/(path.stem+'-v2.sqlite3'))
        s.enable_reply_relations(path.parent/(path.stem+'-v3.sqlite3'))
        run=s.start_run(RunScope('max','max_link','TEST'),'browser')
        for key in KEYS:
            s.observe(run,key.source_message_id,MessageObservation(key,datetime.now(UTC),TextReading('complete','Repeated source text 1211WAM01' if key!=KEYS[-1] else 'Reply text'),
                AuthorReading('Saved author','message_header'),MessageTimeReading('own clock','2026-11-12T10:00','minute','+03:00')))
        s.observe_reply(run,'reply',ReplyReading(KEYS[-1],datetime.now(UTC),'confirmed',KEYS[0]))
        s.finish_run(run,'succeeded')
    return control,sid


@pytest.fixture
def v4(tmp_path):
    path=tmp_path/'source.sqlite3';control,sid=populate(path);return path,control,sid


@pytest.fixture
def cases(v4,tmp_path):
    path,control,sid=v4
    with managed_open(sid,profile_dir=control) as s:
        s.enable_cases(tmp_path/'before-v5.sqlite3');yield s


def link(s,keys,key='link',**kwargs):return s.link_case_messages(keys,reason='One incident',operation_key=key,**kwargs)
def merge(s,cids,key='merge',**kwargs):return s.merge_cases(cids,reason='Duplicate reports',operation_key=key,**kwargs)
def undo(s,did,key='undo',**kwargs):return s.undo_case_decision(did,reason='Restore prior composition',operation_key=key,**kwargs)


def sources(s):
    return [(s.get_message(k),s.list_versions(k),s.get_reply_relation(k),s.list_reply_observations(k),s.list_reply_versions(k)) for k in KEYS]


def test_create_group_exact_retry_noop_and_undo_preserve_sources(cases):
    s=cases;before=sources(s);first=link(s,KEYS[:2]);snap=s.case_snapshot()
    assert len(snap['groups'])==1 and len(snap['eligible_cases'])==1
    assert link(s,KEYS[:2])['replayed'] and len(s.case_snapshot()['decisions'])==1
    assert link(s,KEYS[:2],'same-new-key')['no_change'] and len(s.case_snapshot()['decisions'])==1
    undo(s,first['decision_id']);assert s.case_snapshot()['groups']=={}
    assert link(s,KEYS[:2])['replayed'] and s.case_snapshot()['groups']=={}
    assert link(s,KEYS[:2],'same-new-key')['replayed'] and s.case_snapshot()['groups']=={}
    with pytest.raises(CaseConflict):link(s,KEYS[2:3],'same-new-key')
    assert sources(s)==before


def test_merge_whole_cases_undo_after_reopen(v4,tmp_path):
    path,control,sid=v4
    with managed_open(sid,profile_dir=control) as s:
        s.enable_cases(tmp_path/'before-v5.sqlite3');before=sources(s)
        a=link(s,KEYS[:1],'a');b=link(s,KEYS[1:3],'b');ids=list(s.case_snapshot()['groups'])
        assert len(ids)==2;combined=merge(s,ids)
        assert len(s.case_snapshot()['groups'])==1
        assert merge(s,ids)['replayed']
    with managed_open(sid,profile_dir=control) as s:
        assert len(s.case_snapshot()['groups'])==1
        undo(s,combined['decision_id']);assert len(s.case_snapshot()['groups'])==2
        assert sources(s)==before


def test_attach_to_one_case_and_dependency_safe_undo(cases):
    s=cases;a=link(s,KEYS[:1],'a');b=link(s,KEYS[2:3],'b')
    # Independent later case does not prohibit undo of A.
    undo(s,a['decision_id'],'undo-a');assert len(s.case_snapshot()['groups'])==1
    a=link(s,KEYS[:1],'a-new');joined=link(s,KEYS[:2],'attach')
    with pytest.raises(CaseConflict):undo(s,a['decision_id'],'stale-undo')
    undo(s,joined['decision_id'],'undo-attach');undo(s,a['decision_id'],'undo-new-a')
    assert list(s.case_snapshot()['groups'].values())==[(KEYS[2],)]


def test_reply_does_not_create_case_but_can_remain_context(cases):
    s=cases
    with pytest.raises(CaseError,match='Ответы'):link(s,KEYS[-1:])
    link(s,[KEYS[0],KEYS[-1]])
    assert len(s.case_snapshot()['eligible_cases'])==1 and s.get_reply_relation(KEYS[-1]).current.source==KEYS[0]


def test_bad_keys_empty_selection_and_stale_revision_leave_state(cases):
    s=cases
    with pytest.raises(CaseError):link(s,[])
    with pytest.raises(CaseError):link(s,[MessageKey('max','max_link','TEST','MISSING')])
    with pytest.raises(CaseError):link(s,KEYS[:1],actor='')
    with pytest.raises(CaseConflict):link(s,KEYS[:1],expected_revision=999)
    assert s.case_snapshot()['revision']==0
    link(s,KEYS[:1])
    with pytest.raises(CaseConflict):link(s,KEYS[1:2])
    assert len(s.case_snapshot()['groups'])==1


@pytest.mark.parametrize('fault',['decision_insert','commit'])
def test_write_failure_rolls_back_members_cases_and_history(cases,fault):
    s=cases;a=link(s,KEYS[:1],'a');link(s,KEYS[1:2],'b');before=s.case_snapshot();original=sources(s)
    def authorize(action,a,b,db,trigger):
        if fault=='decision_insert' and action==sqlite3.SQLITE_INSERT and a=='case_decisions':return sqlite3.SQLITE_DENY
        if fault=='commit' and action==sqlite3.SQLITE_TRANSACTION and a=='COMMIT':return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    s._connection.set_authorizer(authorize)
    try:
        with pytest.raises(StorageError):merge(s,list(before['groups']))
    finally:s._connection.set_authorizer(None)
    assert s.case_snapshot()==before and sources(s)==original
    merge(s,list(before['groups']));assert len(s.case_snapshot()['groups'])==1


def test_failed_backup_and_failed_migration_leave_v4(v4,tmp_path,monkeypatch):
    from max_logistics_collector.storage import sqlite as impl
    path,control,sid=v4;before=path.read_bytes();occupied=tmp_path/'occupied';occupied.write_text('preserve')
    with managed_open(sid,profile_dir=control) as s:
        with pytest.raises(Exception):s.enable_cases(occupied)
        assert s._connection.execute('PRAGMA user_version').fetchone()[0]==4
        original=impl._check_schema
        def fail(c,**kw):
            if c.execute('PRAGMA user_version').fetchone()[0]==5:raise RuntimeError('injected')
            return original(c,**kw)
        with monkeypatch.context() as patch:
            patch.setattr(impl,'_check_schema',fail)
            with pytest.raises(RuntimeError):s.enable_cases(tmp_path/'before-v5.sqlite3')
        assert s._connection.execute('PRAGMA user_version').fetchone()[0]==4
    assert path.read_bytes()==before


def test_v5_backup_digest_restore_and_public_reopen(v4,tmp_path):
    from max_logistics_collector.restore_candidate import restore_preparation
    from max_logistics_collector.restore_activation import activate_candidate
    path,control,sid=v4
    with managed_open(sid,profile_dir=control) as s:
        s.enable_cases(tmp_path/'before-v5.sqlite3');before_digest=_data_digest(s._connection,_Deadline(5))
        created=link(s,KEYS[:2]);link(s,KEYS[:2],'noop');expected=s.case_snapshot();original=sources(s)
        assert _data_digest(s._connection,_Deadline(5))!=before_digest
        bid=str(uuid4());s.publish_backup(bid)
    with restore_preparation(sid,profile_dir=control) as preparation:
        selected=preparation.inspect_backup(bid)
        candidate=preparation.prepare_backup(selected,str(uuid4()),confirm_data_loss=True)
    with open_store(candidate.path,create=False) as s:assert s.case_snapshot()==expected and sources(s)==original
    activate_candidate(sid,candidate.attempt_id,str(uuid4()),candidate.report_sha256,confirm_restore=True,confirm_format_migration=True,profile_dir=control)
    with managed_open(sid,profile_dir=control) as s:
        assert s.case_snapshot()==expected
        undo(s,created['decision_id'])
        assert link(s,KEYS[:2],'noop')['replayed'] and not s.case_snapshot()['groups']
        with pytest.raises(CaseConflict):link(s,KEYS[2:3],'noop')


@pytest.mark.parametrize('fault',['receipt_insert','commit'])
def test_noop_receipt_failure_is_atomic_and_retryable(cases,fault):
    s=cases;link(s,KEYS[:2]);before=s.case_snapshot()
    def authorize(action,a,b,db,trigger):
        if fault=='receipt_insert' and action==sqlite3.SQLITE_INSERT and a=='case_noop_receipts':return sqlite3.SQLITE_DENY
        if fault=='commit' and action==sqlite3.SQLITE_TRANSACTION and a=='COMMIT':return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    s._connection.set_authorizer(authorize)
    try:
        with pytest.raises(StorageError):link(s,KEYS[:2],'noop')
    finally:s._connection.set_authorizer(None)
    assert s.case_snapshot()==before and not s._connection.execute('SELECT 1 FROM case_noop_receipts').fetchone()
    assert link(s,KEYS[:2],'noop')['no_change']
    assert link(s,KEYS[:2],'noop')['replayed']


@pytest.mark.parametrize('corruption',['wrong_revision','wrong_composition','duplicate_key'])
def test_noop_receipt_health_rejects_corruption(cases,corruption):
    from max_logistics_collector.storage.health import validate_history
    s=cases;created=link(s,KEYS[:2]);link(s,KEYS[:2],'noop');undo(s,created['decision_id'])
    if corruption=='wrong_revision':s._connection.execute('UPDATE case_noop_receipts SET case_revision=2')
    elif corruption=='wrong_composition':s._connection.execute("UPDATE case_noop_receipts SET after_json='{}'")
    else:s._connection.execute("UPDATE case_noop_receipts SET operation_key='link'")
    with pytest.raises(StorageError):validate_history(s._connection)


def test_corrupt_projection_rejected_by_history_validation(cases):
    from max_logistics_collector.storage.health import validate_history
    s=cases;link(s,KEYS[:2]);s._connection.execute('DELETE FROM case_members WHERE message_id=(SELECT MAX(message_id) FROM case_members)')
    with pytest.raises(StorageError):validate_history(s._connection)


def test_decision_pins_source_revisions_and_retry_after_source_edit(cases):
    s=cases;result=link(s,KEYS[:2]);before=s.case_snapshot()['decisions'][0]['source_versions']
    assert set(before.values())=={1}
    run=s.start_run(RunScope('max','max_link','TEST'),'browser')
    s.observe(run,'source-edit',MessageObservation(KEYS[0],datetime.now(UTC),TextReading('complete','Edited source text')))
    s.finish_run(run,'succeeded')
    assert s.get_message(KEYS[0]).current_version.revision==2
    assert link(s,KEYS[:2])['replayed']
    assert s.case_snapshot()['decisions'][0]['source_versions']==before


def test_confirmed_deletion_changes_projection_not_case_history(cases):
    from max_logistics_collector.storage import AvailabilityReading
    s=cases;link(s,KEYS[:2]);history=s.case_snapshot()['decisions']
    run=s.start_run(RunScope('max','max_link','TEST'),'browser')
    s.observe(run,'absent',MessageObservation(KEYS[0],datetime.now(UTC),TextReading('absent'),availability=AvailabilityReading('not_in_selection')))
    assert len(s.case_snapshot()['eligible_cases'])==1
    for key in KEYS[:2]:
        s.observe(run,'deleted-'+key.source_message_id,MessageObservation(key,datetime.now(UTC),TextReading('absent'),availability=AvailabilityReading('deleted_confirmed',evidence='synthetic-source-proof')))
    s.finish_run(run,'succeeded')
    assert s.case_snapshot()['eligible_cases']==() and len(s.case_snapshot()['groups'])==1
    assert s.case_snapshot()['decisions']==history


def test_existing_foreign_chat_key_cannot_join(cases):
    s=cases;foreign=MessageKey('max','max_link','OTHER','A');run=s.start_run(RunScope('max','max_link','OTHER'),'browser')
    s.observe(run,'other',MessageObservation(foreign,datetime.now(UTC),TextReading('complete','Same content')))
    s.finish_run(run,'succeeded')
    with pytest.raises(CaseError,match='разных чатов'):link(s,[KEYS[0],foreign])
    assert not s.case_snapshot()['groups']
