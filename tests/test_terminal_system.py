"""v9 migration/history/faults and native backup/catalog/restore interactions."""
from contextlib import closing
import sqlite3
import json
import pytest
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage import open_store,MessageObservation,TextReading,MessageTimeReading
from max_logistics_collector.managed import managed_open,bootstrap_store,_ManagedStore
from max_logistics_collector.restore_candidate import restore_preparation
from max_logistics_collector.restore_activation import activate_candidate
from max_logistics_collector.backup import _data_digest,_Deadline
from tests.test_terminal_directory import directory_copy,add,partition,old_tables
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,entry,op
from tests.offline_fixture import key,SCOPE,NOW


@pytest.mark.parametrize('fault',['DDL','COMMIT','backup','running'])
def test_v9_migration_rolls_back_without_touching_v8(exclusion_copy,monkeypatch,fault):
    path=exclusion_copy/'messages.sqlite3'
    with CorrectionSession(exclusion_copy) as s:
        s.apply(entry(s,'LOWER'),'0311ROVMOI1','Old correction',op())
        s.exclude(entry(s,'YEAR'),'Old exclusion',op())
        history=s.store.flight_decision_snapshot()
        if fault=='running':run=s.store.start_run(SCOPE,'browser')
        before=path.read_bytes();db=s.store._connection
        def deny(action,a,*_):
            if fault=='DDL' and action==sqlite3.SQLITE_CREATE_TABLE and a=='directory_terminals':return sqlite3.SQLITE_DENY
            if fault=='COMMIT' and action==sqlite3.SQLITE_TRANSACTION and a=='COMMIT':return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        if fault=='backup':
            def fail(*a,**k):raise OSError('injected backup failure')
            monkeypatch.setattr(_ManagedStore,'backup_to',fail)
        db.set_authorizer(deny)
        with pytest.raises(Exception):s.store.enable_terminal_directory(exclusion_copy/'failed-before-v9.sqlite3')
        db.set_authorizer(None)
        assert db.execute('PRAGMA user_version').fetchone()[0]==8
        assert not db.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'directory_%'").fetchall()
        assert s.store.flight_decision_snapshot()==history and path.read_bytes()==before
        if fault=='running':s.store.finish_run(run,'succeeded')


@pytest.mark.parametrize('rollback_denied',[False,True])
def test_country_and_terminal_commit_failure_no_partial_success(directory_copy,rollback_denied):
    with CorrectionSession(directory_copy) as s:
        before=s.directory();db=s.store._connection;denied=[]
        def deny(action,a,*_):
            if action==sqlite3.SQLITE_TRANSACTION and (a=='COMMIT' or (rollback_denied and a=='ROLLBACK')):
                denied.append(a);return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(deny)
        with pytest.raises(Exception):add(s)
        assert 'COMMIT' in denied
        if rollback_denied:
            with pytest.raises(Exception):s.directory()
        db.set_authorizer(None)
        if not rollback_denied:assert s.directory()==before
    with CorrectionSession(directory_copy) as s:
        assert not s.directory()['operations'] and not s.directory()['countries']
        add(s);assert entry(s,'MSQ',True)


def test_native_digest_catalog_restore_retains_all_new_and_old_history(directory_copy,tmp_path):
    with CorrectionSession(directory_copy) as s:
        add(s)
        expected=s.directory();decisions=s.store.flight_decision_snapshot();old=old_tables(directory_copy/'messages.sqlite3')
        before=s.store._connection.execute('SELECT * FROM directory_operations').fetchall()
        direct=s.store.backup_to(tmp_path/'native-v9.sqlite3');assert direct.schema_version==9
        sid=s.store.storage_identity()['storage_id'];bid=op();s.store.publish_backup(bid)
        assert s.store.backup_catalog()['latest']['backup_id']==bid
        actual_digest=_data_digest(s.store._connection,_Deadline(10))
        for table,sql in [('country',"UPDATE directory_countries SET name='Changed'"),('terminal',"UPDATE directory_terminals SET name='Changed'"),('operation',"UPDATE directory_operations SET actor='Changed'")]:
            s.store._connection.execute('SAVEPOINT digest_probe')
            s.store._connection.execute(sql)
            assert _data_digest(s.store._connection,_Deadline(10))!=actual_digest,table
            s.store._connection.execute('ROLLBACK TO digest_probe');s.store._connection.execute('RELEASE digest_probe')
        assert s.store._connection.execute('SELECT * FROM directory_operations').fetchall()==before
    with open_store(direct.path) as copied:
        assert copied.terminal_directory_snapshot()==expected and copied.flight_decision_snapshot()==decisions
    with restore_preparation(sid,profile_dir=directory_copy/'control') as r:
        candidate=r.prepare_backup(r.inspect_backup(bid),op(),confirm_data_loss=True)
    assert activate_candidate(sid,candidate.attempt_id,op(),candidate.report_sha256,confirm_restore=True,
        confirm_format_migration=True,profile_dir=directory_copy/'control').state=='active'
    with managed_open(sid,profile_dir=directory_copy/'control') as store:
        assert store.terminal_directory_snapshot()==expected and store.flight_decision_snapshot()==decisions
        assert old_tables(candidate.path)==old
        original=store.get_message(key('MSQ_EXCLUDED'))
        active=next(e for e in decisions['history'] if e['kind']=='exclude')
        store.undo_flight_exclusion(key('MSQ_EXCLUDED'),reason='After restore',operation_key=op(),
            source_revision=original.current_version.revision,expected_decision=active['id'])
        assert store.known_terminal_codes()>={'MSQ','GOJ'}


@pytest.mark.parametrize('tamper',[
    "UPDATE directory_countries SET name_key='invalid'",
    "UPDATE directory_terminals SET organization_state='region_direct',region_code='UNKNOWN'",
    "UPDATE directory_operations SET result_json=json_set(result_json,'$.country_id',json('true'))",
    "UPDATE directory_operations SET source_import_id=999"
])
def test_public_health_rejects_corrupt_directory(directory_copy,tamper):
    with CorrectionSession(directory_copy) as s:add(s)
    with closing(sqlite3.connect(directory_copy/'messages.sqlite3')) as db:db.execute(tamper);db.commit()
    with pytest.raises(Exception):CorrectionSession(directory_copy)


def test_manual_catalog_without_legacy_import_and_historical_empty_prefix(tmp_path):
    path=tmp_path/'empty.sqlite3';profile=tmp_path/'control'
    with open_store(path,create=True):pass
    sid=bootstrap_store(path,profile_dir=profile).storage_id
    with managed_open(sid,profile_dir=profile) as store:
        for method,version in [('enable_reply_authors',1),('enable_terminal_catalog',2),('enable_reply_relations',3),('enable_cases',4),('enable_flight_decisions',5),('enable_flight_exclusions',7),('enable_terminal_directory',8)]:
            getattr(store,method)(tmp_path/f'before-{version}.sqlite3')
        run=store.start_run(SCOPE,'browser')
        store.observe(run,op(),MessageObservation(key('ONLY_MANUAL'),NOW,TextReading('complete','0711gojmsq1'),message_time=MessageTimeReading('Synthetic','2026-11-07T09:10','minute','+03:00')))
        store.finish_run(run,'succeeded')
        source=store.get_message(key('ONLY_MANUAL'));rev=source.current_version.revision
        excluded=store.exclude_flight(key('ONLY_MANUAL'),reason='Old missing catalog',operation_key=op(),source_revision=rev,expected_decision=None)
        for code in ('GOJ','MSQ'):store.add_directory_terminal(operation_key=op(),code=code,name=code,country='Synthetic country')
        assert store.flight_decision_snapshot()['history'][0]['basis']['catalog_addition_id'] is None
        store.undo_flight_exclusion(key('ONLY_MANUAL'),reason='Now check',operation_key=op(),source_revision=rev,expected_decision=excluded['decision_id'])
        corrected=store.correct_flight(key('ONLY_MANUAL'),'0711GOJMSQ1',reason='Explicit strict input',operation_key=op(),source_revision=rev,expected_decision=None)
        basis=store.flight_decision_snapshot()['history'][-1]['basis']
        assert basis['catalog_import_id'] is None and basis['catalog_addition_id']==2
    with managed_open(sid,profile_dir=profile) as store:
        assert store.flight_decision_snapshot()['states'][source.id]['active_id']==corrected['decision_id']
