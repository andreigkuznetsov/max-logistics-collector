from dataclasses import asdict
from pathlib import Path
from uuid import uuid4
import json
import pytest
import own_text83 as task
from max_logistics_collector.desktop_workspace import create_copy,DesktopSession
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage import MessageObservation,TextReading
from tests.offline_fixture import populate,key,NOW


@pytest.fixture
def workspace(tmp_path):
    source=populate(tmp_path/'source.sqlite3');work=tmp_path/'work';create_copy(source,work)
    with DesktopSession(work) as s:s.store.enable_flight_decisions(tmp_path/'before-v7.sqlite3')
    return work


def test_import_reopen_retry_and_preserve_original_decisions(workspace,tmp_path):
    with CorrectionSession(workspace,ui_offset='+03:00') as s:
        s.apply(next(r for r in s.projection().clarification if r.key[-1]=='LOWER'),'0311ROVMOI1','confirmed',str(uuid4()))
        before=s.saved_snapshot();m=s.store.get_message(key('EMPTY'));versions=s.store.list_versions(key('EMPTY'))
    root=tmp_path/'results';root.mkdir();(root/'records').mkdir()
    row=dict(key=asdict(key('EMPTY')),expected_revision=m.current_version.revision)
    ledger=task.Ledger(root,[row],'hash')
    ledger.commit(dict(key=row['key'],text='',identity_confirmed=True,structure=dict(confirmed=True,text_count=0),
        source='automatic_max_read',observed_at='2026-11-14T00:00:00+00:00',outcome='read',queue_sha256='hash'))
    plan=dict(work=str(workspace),protected_sources={},manual=[dict(verification_time=None)]*5)
    receipt=task.apply_readings(plan,ledger,root);assert receipt['imported']==1
    with CorrectionSession(workspace,ui_offset='+03:00') as s:
        after=s.saved_snapshot();m=s.store.get_message(key('EMPTY'))
        assert m.current_version.text==''
        assert s.store.list_versions(key('EMPTY'))[:-1]==versions
        assert after.decisions==before.decisions and after.directory==before.directory
        assert len(after.messages)==len(before.messages)
        for old,new in zip(before.messages,after.messages):
            if old.id!=m.id:assert old==new
        observations=s.store.list_run_observations(receipt['run_id']);assert len(observations)==1
        assert observations[0].payload['text']==dict(state='complete',value='')
        assert observations[0].payload['author'] is None and observations[0].payload['message_time'] is None
        assert s.store.get_run(receipt['run_id']).coverage_status=='unknown'
    assert task.apply_readings(plan,ledger,root)==receipt
    with CorrectionSession(workspace) as s:assert len(s.store.list_run_observations(receipt['run_id']))==1


def test_import_stale_basis_does_not_overwrite(workspace,tmp_path):
    with CorrectionSession(workspace) as s:
        m=s.store.get_message(key('EMPTY'));run=s.store.start_run(task_key_scope(),'browser')
        s.store.observe(run,'changed',MessageObservation(key('EMPTY'),NOW,TextReading('complete','a changed own text')));s.store.finish_run(run,'succeeded')
    (tmp_path/'records').mkdir();row=dict(key=asdict(key('EMPTY')),expected_revision=m.current_version.revision)
    ledger=task.Ledger(tmp_path,[row],'hash');v=dict(key=row['key'],text='',identity_confirmed=True,structure=dict(confirmed=True),source='automatic_max_read',observed_at='2026-11-14T00:00:00+00:00',outcome='read',queue_sha256='hash');ledger.commit(v)
    with pytest.raises(task.core.Stop,match='basis_changed'):task.apply_readings(dict(work=str(workspace),protected_sources={},manual=[]),ledger,tmp_path)
    with CorrectionSession(workspace) as s:assert s.store.get_message(key('EMPTY')).current_version.text=='a changed own text'


def task_key_scope():
    from tests.offline_fixture import SCOPE
    return SCOPE
