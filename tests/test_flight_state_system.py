"""Cross-module v7 checks: migration, backup/catalog/restore, health and old history."""
from contextlib import closing
import json
import sqlite3
import pytest
from max_logistics_collector.desktop_workspace import create_copy, DesktopSession
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.managed import managed_open
from max_logistics_collector.storage import open_store
from max_logistics_collector.restore_candidate import restore_preparation
from max_logistics_collector.restore_activation import activate_candidate
from tests.offline_fixture import populate, key, SCOPE
from tests.test_flight_corrections import editable, entry, op, legacy


def test_backup_catalog_candidate_activation_retains_decisions_and_undo(editable,tmp_path):
    with CorrectionSession(editable) as session:
        before=legacy(editable/'messages.sqlite3')
        session.apply(entry(session,'LOWER'),'0311ROVMOI1','Для резервирования',op())
        expected=session.store.flight_decision_snapshot()
        sid=session.store.storage_identity()['storage_id']
        direct=session.store.backup_to(tmp_path/'native.sqlite3')
        assert direct.schema_version==7
        bid=op(); session.store.publish_backup(bid)
        assert session.store.backup_catalog()['latest']['backup_id']==bid
    with open_store(direct.path) as copied:
        assert copied.flight_decision_snapshot()==expected
        assert legacy(direct.path)==before
    profile=editable/'control'
    with restore_preparation(sid,profile_dir=profile) as restore:
        selection=restore.inspect_backup(bid)
        candidate=restore.prepare_backup(selection,op(),confirm_data_loss=True)
    activated=activate_candidate(sid,candidate.attempt_id,op(),candidate.report_sha256,
        confirm_restore=True,confirm_format_migration=True,profile_dir=profile)
    assert activated.state=='active'
    with managed_open(sid,profile_dir=profile) as restored:
        assert restored.flight_decision_snapshot()==expected
        original=restored.get_message(key('LOWER'))
        restored.undo_flight_correction(key('LOWER'),reason='После восстановления',operation_key=op(),
            source_revision=original.current_version.revision,expected_decision=expected['history'][0]['id'])
        assert len(restored.flight_decision_snapshot()['history'])==2
        assert not next(iter(restored.flight_decision_snapshot()['states'].values()))['active_id']
    assert legacy(candidate.path)==before


def test_failed_backup_prevents_migration_and_schema_is_transactional(tmp_path,monkeypatch):
    from max_logistics_collector.managed import _ManagedStore
    from max_logistics_collector.storage import sqlite as sql
    source=populate(tmp_path/'source.sqlite3'); workspace=tmp_path/'copy';create_copy(source,workspace)
    database=workspace/'messages.sqlite3'; before=database.read_bytes(); old=_ManagedStore.backup_to
    def fail(*a,**kw): raise OSError('injected backup failure')
    with DesktopSession(workspace) as session:
        monkeypatch.setattr(_ManagedStore,'backup_to',fail)
        with pytest.raises(OSError,match='backup'): session.store.enable_flight_decisions(workspace/'backup.sqlite3')
        assert database.read_bytes()==before
        monkeypatch.setattr(_ManagedStore,'backup_to',old)
        ddl=sql.FLIGHT_DDL
        monkeypatch.setattr(sql,'FLIGHT_DDL',(*ddl,'INVALID SQL'))
        with pytest.raises(Exception): session.store.enable_flight_decisions(workspace/'before.sqlite3')
        assert session.store._connection.execute('PRAGMA user_version').fetchone()[0]==5
        assert not session.store._connection.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'flight_%'").fetchall()
        monkeypatch.setattr(sql,'FLIGHT_DDL',ddl)
    assert database.read_bytes()==before


def test_active_run_blocks_migration_and_decision(tmp_path,editable):
    source=populate(tmp_path/'other.sqlite3'); workspace=tmp_path/'other';create_copy(source,workspace)
    with DesktopSession(workspace) as session:
        run=session.store.start_run(SCOPE,'browser')
        with pytest.raises(Exception,match='active|running|актив'): session.store.enable_flight_decisions(workspace/'before.sqlite3')
        assert session.store._connection.execute('PRAGMA user_version').fetchone()[0]==5
        session.store.finish_run(run,'succeeded')
    with CorrectionSession(editable) as session:
        row=entry(session,'LOWER'); run=session.store.start_run(SCOPE,'browser')
        with pytest.raises(Exception,match='актив'): session.apply(row,'0311ROVMOI1','Проверка',op())
        assert not session.store.flight_decision_snapshot()['history']
        session.store.finish_run(run,'succeeded')


@pytest.mark.parametrize('tamper',["UPDATE flight_decisions SET reason=' '",
    "UPDATE flight_decisions SET number='0311ROVMOI2'",
    "UPDATE flight_decisions SET basis_json=json_set(basis_json,'$.catalog_import_id',999)"])
def test_forged_history_refused_by_public_health(editable,tamper):
    with CorrectionSession(editable) as session:
        session.apply(entry(session,'LOWER'),'0311ROVMOI1','Подтверждено',op())
    with closing(sqlite3.connect(editable/'messages.sqlite3')) as db:
        db.execute(tamper);db.commit()
    with pytest.raises(Exception):
        CorrectionSession(editable)


def test_version6_is_not_interpreted_as_flight_decisions(tmp_path):
    source=populate(tmp_path/'source.sqlite3')
    with closing(sqlite3.connect(source)) as db:
        db.execute('PRAGMA user_version=6')
    with pytest.raises(Exception):
        with open_store(source):pass
