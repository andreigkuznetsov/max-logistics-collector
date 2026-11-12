"""Split/unlink on fresh synthetic managed copies, never MAX or user databases."""
from uuid import uuid4
import json,sqlite3
import pytest
from max_logistics_collector.managed import managed_open
from max_logistics_collector.storage import open_store,StorageError,RunScope
from max_logistics_collector.storage.cases import CaseError,CaseConflict
from max_logistics_collector.storage.health import validate_history
from max_logistics_collector.backup import _data_digest,_Deadline
from tests.test_cases import v4,KEYS,link,undo,sources


@pytest.fixture
def adjusted(v4,tmp_path):
    path,control,sid=v4
    with managed_open(sid,profile_dir=control) as s:
        s.enable_cases(tmp_path/'before-v5.sqlite3')
        s.enable_case_adjustments(tmp_path/'before-v6.sqlite3')
        yield s


def action(s,kind,keys=KEYS[:2],op='adjust',**kw):
    method=s.split_case_messages if kind=='split' else s.unlink_case_messages
    return method(keys,reason='Separate reports' if kind=='split' else 'Needs clarification',operation_key=op,**kw)


@pytest.mark.parametrize('kind',['split','unlink'])
def test_adjust_reopen_undo_and_durable_exact_retry(adjusted,v4,kind):
    s=adjusted;original=sources(s);link(s,KEYS);before=s.case_snapshot();cid=next(iter(before['groups']))
    result=action(s,kind);snap=s.case_snapshot()
    assert snap['groups'][cid]==tuple(KEYS[2:]) and len(snap['groups'])==(2 if kind=='split' else 1)
    assert action(s,kind,expected_revision=0)['replayed'] and s.case_snapshot()==snap
    with pytest.raises(CaseConflict):action(s,kind,KEYS[1:3])
    assert snap['decisions'][-1]['kind']==kind and len(snap['decisions'])==2
    assert set(snap['decisions'][-1]['source_versions'].values())=={1}
    assert sources(s)==original
    validate_history(s._connection)
    path,_,_=v4
    backup=s.backup_to(path.parent/'adjusted.sqlite3')
    with open_store(backup.path,create=False) as reopened:
        assert reopened.case_snapshot()==snap and sources(reopened)==original
        undo(reopened,result['decision_id'])
        assert reopened.case_snapshot()['groups']==before['groups']
        assert action(reopened,kind)['replayed'] and reopened.case_snapshot()['groups']==before['groups']
        assert sources(reopened)==original


def test_unlink_all_leaves_no_active_empty_case_and_undo_restores(adjusted):
    s=adjusted;link(s,KEYS);before=s.case_snapshot();result=action(s,'unlink',KEYS)
    assert not s.case_snapshot()['groups'] and not s.case_snapshot()['eligible_cases']
    assert s._connection.execute('SELECT COUNT(*) FROM violation_cases').fetchone()[0]==1
    undo(s,result['decision_id']);assert s.case_snapshot()['groups']==before['groups']


@pytest.mark.parametrize('kind',['split','unlink'])
@pytest.mark.parametrize('fault',['decision_insert','member_insert','commit'])
def test_adjust_write_failure_rolls_back_all_history_and_retry(adjusted,kind,fault):
    s=adjusted;link(s,KEYS);before=s.case_snapshot();original=sources(s)
    def deny(what,a,b,db,trigger):
        if fault=='decision_insert' and what==sqlite3.SQLITE_INSERT and a=='case_decisions':return sqlite3.SQLITE_DENY
        if fault=='member_insert' and what==sqlite3.SQLITE_INSERT and a=='case_members':return sqlite3.SQLITE_DENY
        if fault=='commit' and what==sqlite3.SQLITE_TRANSACTION and a=='COMMIT':return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    s._connection.set_authorizer(deny)
    try:
        with pytest.raises(StorageError):action(s,kind)
    finally:s._connection.set_authorizer(None)
    assert s.case_snapshot()==before and sources(s)==original
    assert action(s,kind)['decision_id']==2 and action(s,kind)['replayed']


def test_invalid_selection_stale_revision_and_dependent_undo(adjusted):
    s=adjusted;link(s,KEYS);before=s.case_snapshot()
    with pytest.raises(CaseError,match='весь состав'):action(s,'split',KEYS)
    with pytest.raises(CaseError,match='Ответы'):action(s,'split',KEYS[-1:])
    with pytest.raises(CaseError):action(s,'split',[])
    with pytest.raises(CaseConflict,match='Состав изменился'):action(s,'unlink',expected_revision=0)
    assert s.case_snapshot()==before
    result=action(s,'split');two=s.case_snapshot()
    with pytest.raises(CaseError,match='разные случаи'):action(s,'split',KEYS[1:3],op='invalid')
    with pytest.raises(CaseError,match='разные случаи'):action(s,'unlink',KEYS[1:3],op='invalid')
    with pytest.raises(CaseConflict):undo(s,1)
    removed=action(s,'unlink',KEYS[:1],op='remove')
    with pytest.raises(CaseError,match='несвязанные'):action(s,'split',KEYS[:1],op='invalid')
    with pytest.raises(CaseConflict):undo(s,result['decision_id'])
    undo(s,removed['decision_id'],'undo-remove');undo(s,result['decision_id'],'undo-split');assert s.case_snapshot()['groups']==before['groups']


def test_v5_explicit_migration_preserves_receipts_history_and_failure_rollback(v4,tmp_path,monkeypatch):
    from max_logistics_collector.storage import sqlite as impl
    path,control,sid=v4
    with managed_open(sid,profile_dir=control) as s:
        s.enable_cases(tmp_path/'v4.sqlite3');link(s,KEYS);link(s,KEYS,'noop');before=s.case_snapshot();original=sources(s)
        with pytest.raises(CaseError,match='v6'):action(s,'split')
    bytes_before=path.read_bytes()
    with managed_open(sid,profile_dir=control) as s:
        assert s._connection.execute('PRAGMA user_version').fetchone()[0]==5
        occupied=tmp_path/'occupied';occupied.write_text('preserve')
        with pytest.raises(Exception):s.enable_case_adjustments(occupied)
        checked=impl._check_schema
        def fail(c,**kw):
            if c.execute('PRAGMA user_version').fetchone()[0]==6:raise RuntimeError('migration fault')
            return checked(c,**kw)
        with monkeypatch.context() as patch:
            patch.setattr(impl,'_check_schema',fail)
            with pytest.raises(RuntimeError):s.enable_case_adjustments(tmp_path/'v5-failed.sqlite3')
        assert s._connection.execute('PRAGMA user_version').fetchone()[0]==5
        assert s._connection.execute('PRAGMA foreign_keys').fetchone()[0]==1 and s.case_snapshot()==before
    assert path.read_bytes()==bytes_before
    with managed_open(sid,profile_dir=control) as s:
        verified=s.enable_case_adjustments(tmp_path/'v5-ok.sqlite3')
        assert verified.schema_version==5 and s._connection.execute('PRAGMA user_version').fetchone()[0]==6
        assert s.case_snapshot()==before and sources(s)==original
        assert link(s,KEYS,'noop')['replayed']
        action(s,'split');assert s.case_snapshot()['revision']==2


@pytest.mark.parametrize('kind',['split','unlink'])
def test_v6_digest_and_verified_backup_include_adjustment(adjusted,v4,kind):
    s=adjusted;link(s,KEYS);digest=_data_digest(s._connection,_Deadline(5));action(s,kind)
    expected=s.case_snapshot();original=sources(s)
    assert _data_digest(s._connection,_Deadline(5))!=digest
    path,_,_=v4;backup=s.backup_to(path.parent/'v6-backup.sqlite3')
    assert backup.schema_version==6
    with open_store(backup.path,create=False) as saved:
        assert saved.case_snapshot()==expected and sources(saved)==original


def test_v6_public_restore_after_split_and_unlink(v4,tmp_path):
    from max_logistics_collector.restore_candidate import restore_preparation
    from max_logistics_collector.restore_activation import activate_candidate
    path,control,sid=v4
    with managed_open(sid,profile_dir=control) as s:
        s.enable_cases(tmp_path/'v4.sqlite3');s.enable_case_adjustments(tmp_path/'v5.sqlite3')
        link(s,KEYS);split=action(s,'split');action(s,'unlink',KEYS[:1],op='unlink')
        expected=s.case_snapshot();original=sources(s);bid=str(uuid4());s.publish_backup(bid)
    with restore_preparation(sid,profile_dir=control) as prep:
        candidate=prep.prepare_backup(prep.inspect_backup(bid),str(uuid4()),confirm_data_loss=True)
    with open_store(candidate.path,create=False) as saved:
        assert saved.case_snapshot()==expected and sources(saved)==original
    activate_candidate(sid,candidate.attempt_id,str(uuid4()),candidate.report_sha256,confirm_restore=True,confirm_format_migration=True,profile_dir=control)
    with managed_open(sid,profile_dir=control) as s:
        assert s.case_snapshot()==expected and action(s,'split')['replayed']
        undo(s,expected['revision'],'undo-unlink');undo(s,split['decision_id'],'undo-split');assert len(s.case_snapshot()['groups'])==1


@pytest.mark.parametrize('kind',['split','unlink'])
def test_adjust_history_health_rejects_changed_membership_request(adjusted,kind):
    s=adjusted;link(s,KEYS);action(s,kind)
    request=s.case_snapshot()['decisions'][-1]['request'];request['keys']=[list(vars(KEYS[2]).values())]
    s._connection.execute('UPDATE case_decisions SET request_json=? WHERE id=2',(json.dumps(request),))
    with pytest.raises(StorageError):validate_history(s._connection)
