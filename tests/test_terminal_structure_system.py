"""v10 migration and whole-system persistence boundaries, independent of UI."""
from contextlib import closing
import sqlite3
import pytest
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage import open_store
from max_logistics_collector.managed import managed_open,_ManagedStore
from max_logistics_collector.restore_candidate import restore_preparation
from max_logistics_collector.restore_activation import activate_candidate
from max_logistics_collector.backup import _data_digest,_Deadline
from max_logistics_collector.catalog_baseline import approved_structure
from tests.test_terminal_structure import structure_copy,add,row
from tests.test_terminal_directory import directory_copy,add as add_v9
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,entry,op,legacy
from tests.offline_fixture import SCOPE


@pytest.mark.parametrize('fault',['DDL','COMMIT','backup','running'])
def test_v10_migration_failure_preserves_v9(directory_copy,monkeypatch,fault):
    path=directory_copy/'messages.sqlite3'
    with CorrectionSession(directory_copy) as s:
        add_v9(s,'A99');before=legacy(path);decisions=s.store.flight_decision_snapshot()
        if fault=='running':run=s.store.start_run(SCOPE,'browser');before=legacy(path)
        db=s.store._connection
        def deny(action,a,*_):
            if fault=='DDL' and action==sqlite3.SQLITE_CREATE_TABLE and a=='catalog_structure_events':return sqlite3.SQLITE_DENY
            if fault=='COMMIT' and action==sqlite3.SQLITE_TRANSACTION and a=='COMMIT':return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        if fault=='backup':monkeypatch.setattr(_ManagedStore,'backup_to',lambda *a,**k:(_ for _ in ()).throw(OSError('injected backup failure')))
        db.set_authorizer(deny)
        try:
            with pytest.raises(Exception):s.store.enable_catalog_structure(directory_copy/'fault-before-v10.sqlite3')
        finally:db.set_authorizer(None)
        assert db.execute('PRAGMA user_version').fetchone()[0]==9
        assert legacy(path)==before and s.store.flight_decision_snapshot()==decisions
        if fault=='running':s.store.finish_run(run,'succeeded')


@pytest.mark.parametrize('deny_rollback',[False,True])
def test_event_commit_failure_has_no_partial_drafts(structure_copy,deny_rollback):
    with CorrectionSession(structure_copy) as s:
        before=s.directory();db=s.store._connection
        db.set_authorizer(lambda action,a,*_:sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_TRANSACTION and (a=='COMMIT' or (deny_rollback and a=='ROLLBACK')) else sqlite3.SQLITE_OK)
        try:
            with pytest.raises(Exception):add(s,country_ref='ZZ',drafts=dict(country=[dict(code='ZZ',name='Synthetic')]))
            if deny_rollback:
                with pytest.raises(Exception):s.directory()
            else:
                db.set_authorizer(None);assert s.directory()==before
        finally:db.set_authorizer(None)
    with CorrectionSession(structure_copy) as s:assert s.directory()==before


def test_v9_decision_prefixes_and_all_history_metadata_migrate_unchanged(directory_copy):
    with CorrectionSession(directory_copy) as s:
        add_v9(s,'MSQ',organization_state='region_direct',region_code='R',effective_from='2030-01-01')
        s.apply(entry(s,'MSQ_LOWER'),'0711GOJMSQ1','v9 basis',op())
        before=legacy(directory_copy/'messages.sqlite3');decisions=s.store.flight_decision_snapshot()
        s.store.enable_catalog_structure(directory_copy/'v9-full-backup.sqlite3')
        assert s.store.flight_decision_snapshot()==decisions
        after=legacy(directory_copy/'messages.sqlite3');assert all(after[k]==v for k,v in before.items())
        assert row(s,'MSQ')['legacy_effective_from']=='2030-01-01'
        assert row(s,'MSQ')['periods'][0]['start'] is None
        from max_logistics_collector.directory_history_text import history_lines, terminal_events
        history = '\n'.join(history_lines(terminal_events(row(s,'MSQ'))))
        assert 'Добавление' in history
        assert 'Было: Записи ещё не было' in history
        assert '01.01.2030' in history
    with CorrectionSession(directory_copy) as s:assert s.store.flight_decision_snapshot()==decisions


def test_native_backup_digest_catalog_restore_v10(structure_copy,tmp_path):
    with CorrectionSession(structure_copy) as s:
        add(s);s.apply(entry(s,'MSQ_LOWER'),'0711GOJMSQ1','New basis',op())
        expected=s.directory();decisions=s.store.flight_decision_snapshot()
        direct=s.store.backup_to(tmp_path/'v10-native.sqlite3');assert direct.schema_version==10
        digest=_data_digest(s.store._connection,_Deadline(10))
        s.store._connection.execute('SAVEPOINT probe');s.store._connection.execute("UPDATE catalog_structure_events SET actor='Changed' WHERE id=1")
        assert _data_digest(s.store._connection,_Deadline(10))!=digest
        s.store._connection.execute('ROLLBACK TO probe');s.store._connection.execute('RELEASE probe')
        sid=s.store.storage_identity()['storage_id'];bid=op();s.store.publish_backup(bid)
    with open_store(direct.path) as store:assert store.terminal_directory_snapshot()==expected and store.flight_decision_snapshot()==decisions
    with restore_preparation(sid,profile_dir=structure_copy/'control') as r:candidate=r.prepare_backup(r.inspect_backup(bid),op(),confirm_data_loss=True)
    result=activate_candidate(sid,candidate.attempt_id,op(),candidate.report_sha256,confirm_restore=True,confirm_format_migration=True,profile_dir=structure_copy/'control')
    assert result.state=='active'
    with managed_open(sid,profile_dir=structure_copy/'control') as store:assert store.terminal_directory_snapshot()==expected and store.flight_decision_snapshot()==decisions


@pytest.mark.parametrize('tamper',[
    "UPDATE catalog_structure_events SET actor='' WHERE id=1",
    "UPDATE catalog_structure_events SET after_json=json_set(after_json,'$.terminals.MSQ.name','Changed') WHERE id=2",
    "UPDATE catalog_structure_events SET receipt_json=json('{}') WHERE id=2",
    "UPDATE catalog_structure_events SET request_json=json_set(request_json,'$.import_id',99999) WHERE id=1"
])
def test_public_health_rejects_structure_corruption(structure_copy,tamper):
    with closing(sqlite3.connect(structure_copy/'messages.sqlite3')) as db:db.execute(tamper);db.commit()
    with pytest.raises(Exception):CorrectionSession(structure_copy)


def test_readonly_v10_snapshot_is_detached_without_writes(structure_copy):
    from max_logistics_collector.offline_snapshot import read_saved
    from max_logistics_collector.flight_corrections import project
    path=structure_copy/'messages.sqlite3';before=(path.read_bytes(),path.stat().st_mtime_ns)
    first=read_saved(structure_copy);second=read_saved(structure_copy);assert first==second
    result=project(first.messages,first.terminal_codes,first.decisions,directory=first.directory)
    assert next(r for r in result.accepted if r.key[-1]=='MSQ').organization_confirmed
    assert any(r.exclusion for r in result.excluded)
    assert (path.read_bytes(),path.stat().st_mtime_ns)==before
