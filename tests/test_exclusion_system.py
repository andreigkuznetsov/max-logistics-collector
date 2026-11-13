"""New v8 state across verified migration, backup/restore and SQLite failure paths."""
from contextlib import closing
from pathlib import Path
import sqlite3
import pytest
from max_logistics_collector.desktop_workspace import DesktopSession,create_copy
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage import open_store,MessageObservation,TextReading,MessageTimeReading
from max_logistics_collector.managed import managed_open,bootstrap_store,_ManagedStore
from max_logistics_collector.restore_candidate import restore_preparation
from max_logistics_collector.restore_activation import activate_candidate
from max_logistics_collector.terminal_catalog import Terminal,CatalogSource
from tests.test_flight_corrections import editable,entry,op,legacy
from tests.test_flight_exclusions import exclusion_copy,partition
from tests.offline_fixture import key,SCOPE,NOW


def test_migration_preserves_old_ledger_ids_json_and_source_rows(editable):
    with CorrectionSession(editable) as session:
        session.apply(entry(session,'LOWER'),'0311ROVMOI1','Original correction',op())
        session.undo(entry(session,'LOWER',True),'Original undo',op())
        session.apply(entry(session,'YEAR'),'0311LEDMOI1','Still active',op())
        old=session.store.flight_decision_snapshot()
        rows=session.store._connection.execute('SELECT * FROM flight_decisions ORDER BY id').fetchall()
        legacy_before=legacy(editable/'messages.sqlite3')
        backup=session.store.enable_flight_exclusions(editable/'verified-v7.sqlite3')
        assert session.store.flight_decision_snapshot()==old
        assert session.store._connection.execute('SELECT * FROM flight_decisions ORDER BY id').fetchall()==rows
        assert not session.store._connection.execute('PRAGMA foreign_key_check').fetchall()
    with open_store(backup.path) as copied:
        assert copied._connection.execute('PRAGMA user_version').fetchone()[0]==7
        assert copied.flight_decision_snapshot()==old
    assert legacy(editable/'messages.sqlite3')==legacy_before
    with CorrectionSession(editable) as session:
        assert entry(session,'YEAR',True).number_text=='0311LEDMOI1'
        session.exclude(entry(session,'LOWER'),'Not a flight',op())
        assert len(session.store.flight_decision_snapshot()['history'])==4
        assert session.projection().excluded[0].history[0]['reason']=='Original correction'


def test_real_ddl_failure_rolls_back_renames_and_copy(editable):
    path=editable/'messages.sqlite3';before=path.read_bytes();denied=[]
    with CorrectionSession(editable) as session:
        def authorizer(action,a,b,database,origin):
            if action==sqlite3.SQLITE_CREATE_TABLE and a=='flight_decision_state':
                denied.append(a);return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        session.store._connection.set_authorizer(authorizer)
        with pytest.raises(Exception):session.store.enable_flight_exclusions(editable/'before-ddl.sqlite3')
        session.store._connection.set_authorizer(None)
        assert denied==['flight_decision_state']
        assert session.store._connection.execute('PRAGMA user_version').fetchone()[0]==7
        assert not session.store._connection.in_transaction
        assert not session.store._connection.execute("SELECT name FROM sqlite_schema WHERE name LIKE '%_v7'").fetchall()
    assert path.read_bytes()==before
    with CorrectionSession(editable) as session:
        assert not session.can_exclude
        session.apply(entry(session,'LOWER'),'0311ROVMOI1','v7 still works',op())


def test_backup_failure_prevents_first_schema_write(editable,monkeypatch):
    path=editable/'messages.sqlite3';before=path.read_bytes()
    with CorrectionSession(editable) as session:
        def fail(*args,**kwargs):raise OSError('injected backup failure')
        monkeypatch.setattr(_ManagedStore,'backup_to',fail)
        with pytest.raises(OSError):session.store.enable_flight_exclusions(editable/'none.sqlite3')
        assert session.store._connection.execute('PRAGMA user_version').fetchone()[0]==7
    assert path.read_bytes()==before


def test_backup_catalog_restore_keeps_exclusion_and_correction(exclusion_copy,tmp_path):
    with CorrectionSession(exclusion_copy) as session:
        old=legacy(exclusion_copy/'messages.sqlite3')
        session.apply(entry(session,'YEAR'),'0311LEDMOI1','Corrected year',op())
        session.exclude(entry(session,'LOWER'),'Not a flight',op())
        expected=session.store.flight_decision_snapshot()
        sid=session.store.storage_identity()['storage_id']
        copied=session.store.backup_to(tmp_path/'native-v8.sqlite3')
        assert copied.schema_version==8
        bid=op();session.store.publish_backup(bid)
        assert session.store.backup_catalog()['latest']['backup_id']==bid
    with open_store(copied.path) as store:assert store.flight_decision_snapshot()==expected
    profile=exclusion_copy/'control'
    with restore_preparation(sid,profile_dir=profile) as restore:
        candidate=restore.prepare_backup(restore.inspect_backup(bid),op(),confirm_data_loss=True)
    result=activate_candidate(sid,candidate.attempt_id,op(),candidate.report_sha256,
        confirm_restore=True,confirm_format_migration=True,profile_dir=profile)
    assert result.state=='active'
    with managed_open(sid,profile_dir=profile) as store:
        assert store.flight_decision_snapshot()==expected
        active=next(event for event in expected['history'] if event['kind']=='exclude')
        source=store.get_message(key('LOWER'))
        store.undo_flight_exclusion(key('LOWER'),reason='Undo after restore',operation_key=op(),
            source_revision=source.current_version.revision,expected_decision=active['id'])
        state=store.flight_decision_snapshot()
        assert len(state['history'])==3
        assert state['states'][active['message_id']]['active_id'] is None
    assert legacy(candidate.path)==old


@pytest.mark.parametrize('deny_rollback',[False,True])
def test_real_commit_failure_no_false_success_or_partial_decision(exclusion_copy,deny_rollback):
    with CorrectionSession(exclusion_copy) as session:
        row=entry(session,'LOWER');denied=[];connection=session.store._connection
        def authorizer(action,a,b,database,origin):
            if action==sqlite3.SQLITE_TRANSACTION and (a=='COMMIT' or (deny_rollback and a=='ROLLBACK')):
                denied.append(a);return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        connection.set_authorizer(authorizer)
        with pytest.raises(Exception):session.exclude(row,'Fail at commit',op())
        assert 'COMMIT' in denied
        if deny_rollback:
            assert connection.in_transaction
            with pytest.raises(Exception):session.projection()
        else:
            assert not connection.in_transaction
            connection.set_authorizer(None)
            assert session.store.flight_decision_snapshot()==dict(history=[],states={})
        connection.set_authorizer(None)
    with CorrectionSession(exclusion_copy) as session:
        assert session.store.flight_decision_snapshot()==dict(history=[],states={})
        session.exclude(entry(session,'LOWER'),'Retry in fresh session',op())
        assert len(partition(session)[0].excluded)==1


def test_catalog_update_does_not_erase_exclusion_and_undo_rechecks(exclusion_copy):
    with CorrectionSession(exclusion_copy) as session:
        session.exclude(entry(session,'UNKNOWN'),'Not a flight',op())
        rows=tuple((i+2,t) for i,t in enumerate((*session.store.list_terminals(),
            Terminal('XYZ','Synthetic XYZ',None,None,'R','Демонстрационный регион'))))
        plan=session.store.preview_terminal_import(CatalogSource('next.xlsx','b'*64),rows)
        session.store.apply_terminal_import(plan,confirmation=plan.digest)
        assert len(session.projection().excluded)==1
    with CorrectionSession(exclusion_copy) as session:
        excluded=session.projection().excluded[0]
        session.undo_exclusion(excluded,'Recheck against new catalog',op())
        assert entry(session,'UNKNOWN',True).record.current_version==excluded.record.current_version
        partition(session)


def test_exclusion_without_catalog_retains_historic_empty_basis(tmp_path):
    path=tmp_path/'empty-catalog.sqlite3';profile=tmp_path/'control'
    with open_store(path,create=True):pass
    sid=bootstrap_store(path,profile_dir=profile).storage_id
    with managed_open(sid,profile_dir=profile) as store:
        for method,version in [('enable_reply_authors',1),('enable_terminal_catalog',2),('enable_reply_relations',3),('enable_cases',4),('enable_flight_decisions',5),('enable_flight_exclusions',7)]:
            getattr(store,method)(tmp_path/f'before-{version}.sqlite3')
        run=store.start_run(SCOPE,'browser')
        store.observe(run,op(),MessageObservation(key('LOWER'),NOW,TextReading('complete','0711GOJMOI1'),
            message_time=MessageTimeReading('clock','2026-11-07T09:10','minute','+03:00')))
        store.finish_run(run,'succeeded')
        version=store.get_message(key('LOWER')).current_version.revision
        first=store.exclude_flight(key('LOWER'),reason='Explicit false match',operation_key=op(),source_revision=version,expected_decision=None)
        state=store.flight_decision_snapshot();assert state['history'][0]['basis']['catalog_import_id'] is None
        rows=tuple((i+2,Terminal(code,code,None,None,'R','Region')) for i,code in enumerate(('GOJ','MOI')))
        plan=store.preview_terminal_import(CatalogSource('new.xlsx','c'*64),rows)
        store.apply_terminal_import(plan,confirmation=plan.digest)
    with managed_open(sid,profile_dir=profile) as store:
        state=store.flight_decision_snapshot();assert state['history'][0]['basis']['catalog_import_id'] is None
        store.undo_flight_exclusion(key('LOWER'),reason='Use confirmed catalog',operation_key=op(),source_revision=version,expected_decision=first['decision_id'])
        assert next(iter(store.flight_decision_snapshot()['states'].values()))['active_id'] is None


@pytest.mark.parametrize('tamper',["UPDATE flight_decision_state SET active_id=NULL", "UPDATE flight_decisions SET after_json=json_set(after_json,'$.kind','apply')", "UPDATE flight_decisions SET basis_json=json_set(basis_json,'$.catalog_import_id',999)"])
def test_public_health_refuses_corrupt_exclusion(exclusion_copy,tamper):
    with CorrectionSession(exclusion_copy) as session:session.exclude(entry(session,'LOWER'),'Recorded',op())
    with closing(sqlite3.connect(exclusion_copy/'messages.sqlite3')) as db:db.execute(tamper);db.commit()
    with pytest.raises(Exception):CorrectionSession(exclusion_copy)
