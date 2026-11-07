"""Explicit author-source extension preserves v1, backups and B5 candidates."""
from datetime import UTC, datetime
from uuid import uuid4
import sqlite3
import pytest
from max_logistics_collector.managed import bootstrap_store, managed_open
from max_logistics_collector.storage import open_store,RunScope,MessageKey,MessageObservation,TextReading,AuthorReading
from max_logistics_collector.restore_candidate import restore_preparation
from max_logistics_collector.backup import BackupError

SCOPE=RunScope('max','max_link','TEST')
KEY=MessageKey('max','max_link','TEST','ID')

@pytest.fixture
def saved(tmp_path):
    db=tmp_path/'source.sqlite3';control=tmp_path/'control'
    with open_store(db,create=True) as store:
        run=store.start_run(SCOPE,'browser')
        store.observe(run,'old',MessageObservation(KEY,datetime.now(UTC),TextReading('complete','ORIGINAL')))
        store.finish_run(run,'succeeded')
    return db,control,bootstrap_store(db,profile_dir=control).storage_id

def test_failed_backup_prevents_schema_write(saved,tmp_path):
    db,control,sid=saved;before=db.read_bytes();taken=tmp_path/'taken';taken.write_text('occupied')
    with managed_open(sid,profile_dir=control) as store:
        with pytest.raises(BackupError):store.enable_reply_authors(taken)
    assert db.read_bytes()==before and taken.read_text()=='occupied'

def test_v1_rejects_reply_payload_even_if_name_would_not_change(saved):
    from max_logistics_collector.storage import ValidationError
    db,control,sid=saved
    with managed_open(sid,profile_dir=control) as store:
        run=store.start_run(SCOPE,'browser')
        store.observe(run,'header',MessageObservation(KEY,datetime.now(UTC),TextReading('absent'),AuthorReading('SAME','message_header')))
        with pytest.raises(ValidationError,match='explicit'):
            store.observe(run,'reply',MessageObservation(KEY,datetime.now(UTC),TextReading('absent'),AuthorReading('SAME','reply_panel')))
        assert len(store.list_run_observations(run))==1
        store.finish_run(run,'succeeded')

def test_migration_rollback_and_active_run_rejected(saved,tmp_path,monkeypatch):
    from max_logistics_collector.storage import sqlite as implementation
    db,control,sid=saved;before=db.read_bytes()
    original=implementation._check_schema
    def fail(connection,**kw):
        if connection.execute('PRAGMA user_version').fetchone()[0]==2:raise RuntimeError('injected migration failure')
        return original(connection,**kw)
    with managed_open(sid,profile_dir=control) as store:
        with monkeypatch.context() as patch:
            patch.setattr(implementation,'_check_schema',fail)
            with pytest.raises(RuntimeError,match='injected'):store.enable_reply_authors(tmp_path/'backup.sqlite3')
        assert store.get_message(KEY).current_version.author_name is None
    assert db.read_bytes()==before

def test_v2_backup_catalog_candidate_and_reopen(saved,tmp_path):
    db,control,sid=saved
    with managed_open(sid,profile_dir=control) as store:
        store.enable_reply_authors(tmp_path/'before.sqlite3')
        run=store.start_run(SCOPE,'browser')
        store.observe(run,'author',MessageObservation(KEY,datetime.now(UTC),TextReading('absent'),AuthorReading('TEST AUTHOR','reply_panel')))
        store.finish_run(run,'succeeded')
        bid=str(uuid4());store.publish_backup(bid)
        expected=store.get_message(KEY)
    with restore_preparation(sid,profile_dir=control) as session:
        selection=session.inspect_backup(bid)
        candidate=session.prepare_backup(selection,str(uuid4()),confirm_data_loss=True)
    with open_store(candidate.path,create=False) as store:
        assert store.get_message(KEY)==expected
        assert len(store.list_versions(KEY))==2
    from max_logistics_collector.restore_activation import activate_candidate
    activate_candidate(sid,candidate.attempt_id,str(uuid4()),candidate.report_sha256,
        confirm_restore=True,confirm_format_migration=True,profile_dir=control)
    with managed_open(sid,profile_dir=control) as store:
        assert store.get_message(KEY)==expected
    with open_store(tmp_path/'before.sqlite3',create=False) as store:
        assert store.get_message(KEY).current_version.author_name is None
