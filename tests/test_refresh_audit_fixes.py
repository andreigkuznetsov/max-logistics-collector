"""R1/R2: durable backup outcome and conservative typed proof, exact public paths."""
from pathlib import Path
from datetime import timedelta
from hashlib import sha256
import json
import pytest

from max_logistics_collector.message_refresh import execute,Batch,retry_backup
from max_logistics_collector.refresh_state import MARKER,ZONE_NAME,receipt,confirmed,summarize,freshness_rows
from max_logistics_collector.offline_snapshot import read_saved
from max_logistics_collector.offline_excel import prepare_export,write_export
from max_logistics_collector.desktop_workspace import DesktopSession,digest
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.collection_workflow import CollectionSession
from max_logistics_collector.storage import StorageError,RunScope
from tests.test_message_refresh import saved,Script,P,obs,contents
from tests.test_message_refresh_qt import app
from tests.offline_fixture import SCOPE


def fault_after_success(saved,monkeypatch):
    from max_logistics_collector.managed import _ManagedStore
    first=execute(saved,Script([Batch(checked=((P.requested_from,P.requested_to),))]),P)
    assert first.status=='success'
    original=_ManagedStore.publish_backup
    def fail(store,*args,**kw):
        if kw.get('trigger')=='run':raise StorageError('synthetic postbackup denied')
        return original(store,*args,**kw)
    monkeypatch.setattr(_ManagedStore,'publish_backup',fail)
    second=execute(saved,Script([Batch((obs('AFTER-BACKUP-FAIL'),),((P.requested_from,P.requested_to),))]),P)
    assert second.status=='incomplete'
    monkeypatch.setattr(_ManagedStore,'publish_backup',original)
    return first,second


def test_r1_reopen_excel_old_success_then_retry_without_recollection(saved,monkeypatch,tmp_path):
    first,second=fault_after_success(saved,monkeypatch)
    snapshot=read_saved(saved)
    assert snapshot.collection_backup['state']=='backup_required'
    assert second.run_id in snapshot.collection_backup['unbacked_run_ids']
    state=summarize(snapshot.collection_runs,SCOPE,backup_state=snapshot.collection_backup)
    assert state['last_success'].id==first.run_id and state['frontier']==P.requested_to
    assert state['last_attempt'].id==second.run_id
    metadata=dict(prepare_export(snapshot,ui_offset='+03:00').sheets['О выгрузке'])
    assert 'неполное' in metadata['Последняя попытка обновления']
    assert 'не подтверждена' in metadata['Состояние итоговой резервной копии'].lower()
    book=tmp_path/'incomplete.xlsx';write_export(prepare_export(snapshot),book)
    from openpyxl import load_workbook
    wb=load_workbook(book)
    assert 'Последняя попытка обновления' in dict(wb['О выгрузке'].values)
    wb.close();oldbook=digest(book);database=contents(saved/'messages.sqlite3')
    assert retry_backup(saved).status=='success'
    after=read_saved(saved)
    assert after.collection_backup['state']=='ready' and not after.collection_backup['unbacked_run_ids']
    assert after.collection_runs==snapshot.collection_runs and after.messages==snapshot.messages
    assert after.decisions==snapshot.decisions and contents(saved/'messages.sqlite3')==database
    assert summarize(after.collection_runs,SCOPE,backup_state=after.collection_backup)['last_success'].id==second.run_id
    fixed=dict(prepare_export(after).sheets['О выгрузке'])
    assert 'Последняя попытка обновления' not in fixed and 'Состояние итоговой резервной копии' not in fixed
    assert digest(book)==oldbook


def file_tree(root):
    return {str(p.relative_to(root)):None if p.is_dir() else (p.stat().st_size,p.stat().st_mtime_ns,digest(p)) for p in root.rglob('*')}


def reason(result='success',**changes):
    value=dict(format=MARKER,mode='selected',zone=ZONE_NAME,result=result,
        checked=[[P.requested_from.isoformat(),P.requested_to.isoformat()]],counts={},errors=[])
    value.update(changes);return json.dumps(value)


def test_r1_readonly_snapshot_never_creates_backup_or_baseline_files(saved):
    with DesktopSession(saved) as session:
        session.store.start_run(SCOPE,'browser',P,context_reason=reason('running',checked=[]))
    before=file_tree(saved/'control');database=digest(saved/'messages.sqlite3')
    snapshot=read_saved(saved)
    assert snapshot.collection_backup['state']=='initial_required'
    with CorrectionSession(saved) as session:
        other=session.saved_snapshot()
        assert other.collection_backup['state']=='initial_required'
    assert file_tree(saved/'control')==before and digest(saved/'messages.sqlite3')==database
    metadata=dict(prepare_export(snapshot).sheets['О выгрузке'])
    assert 'Не определены' in metadata['Подтверждённые счётчики последней попытки']


def test_r2_public_reopen_and_b5_reject_all_incompatible_typed_outcomes(saved):
    bad=[
        ('succeeded','complete',reason('error',errors=['source failed'])),
        ('succeeded','complete',reason('incomplete',errors=['partial'])),
        ('succeeded','complete',reason('success',errors=['not completed'])),
        ('succeeded','complete',reason('running')),
        ('succeeded','complete','{"format":"message-refresh\\u002f1",'),
        ('succeeded','complete','{"format":"message\\u002drefresh/1",'),
        ('succeeded','complete','{"format":"\\u006dessage-refresh/1",'),
        ('succeeded','complete','{"format":["message\\u002drefresh/2"]}'),
        ('succeeded','complete','[{"format":"message\\u002drefresh/1"}]'),
        ('succeeded','complete','{"checked":'),
        ('succeeded','complete',reason('success',format='message-refresh/2').replace('message-refresh/2','message-refresh\\u002f2')),
        ('succeeded','partial',reason('success')),
        ('failed','partial',reason('incomplete',errors=['failed']))]
    missing=json.loads(reason());del missing['format']
    bad.append(('succeeded','complete',json.dumps(missing)))
    ids=[]
    with DesktopSession(saved) as session:
        for status,coverage,value in bad:
            run=session.store.start_run(SCOPE,'browser',P)
            session.store.finish_run(run,status,coverage,value,'synthetic_failure' if status=='failed' else None);ids.append(run)
    snapshot=read_saved(saved)
    invalid=[r for r in snapshot.collection_runs if r.id in ids]
    assert len(invalid)==len(bad) and all(receipt(r) is None and not confirmed(r) for r in invalid)
    assert summarize(invalid,SCOPE)['frontier'] is None
    with DesktopSession(saved) as session:
        plan=CollectionSession(session.store).plan_recollection(SCOPE,'browser',P,timedelta(days=10))
        assert plan.gaps==(P,)
        legacy=RunScope('max','max_link','LEGACY-COMPLETE')
        for explanation in ('legacy positive evidence',json.dumps(dict(basis='free-form legacy reason',bounds=['lower','upper'])),json.dumps(dict(format='legacy-evidence/1',basis='untyped evidence')),json.dumps(['legacy','positive evidence'])):
            run=session.store.start_run(legacy,'browser',P);session.store.finish_run(run,'succeeded','complete',explanation)
            assert confirmed(session.store.get_run(run))==((P.requested_from,P.requested_to),)
        partial=RunScope('max','max_link','EXACT-PARTIAL')
        half=P.requested_from+(P.requested_to-P.requested_from)/2
        for result,pair in [('error',(P.requested_from,half)),('cancelled',(half,P.requested_to))]:
            run=session.store.start_run(partial,'browser',P)
            value=reason(result,checked=[[a.isoformat() for a in pair]],errors=['synthetic stop'])
            session.store.finish_run(run,'failed','partial',value,'synthetic_stop')
            assert confirmed(session.store.get_run(run))==(pair,)
        assert not CollectionSession(session.store).plan_recollection(partial,'browser',P,timedelta(days=10)).gaps


def test_cleanup_direct_and_nested_groups_propagate_instead_of_snapshot_unknown(saved,monkeypatch):
    from max_logistics_collector.collection_workflow import CollectionError
    from max_logistics_collector.managed import ManagedCleanupError
    assert execute(saved,Script([Batch(checked=((P.requested_from,P.requested_to),))]),P).status=='success'
    with CorrectionSession(saved) as session:
        original=CollectionSession.snapshot_backup_status
        def fail(error):
            def status(*a,**kw):raise error
            return status
        monkeypatch.setattr(CollectionSession,'snapshot_backup_status',fail(CollectionError('safe catalog inspection error')))
        unknown=session.saved_snapshot()
        assert unknown.collection_backup['state']=='unknown'
        assert 'Состояние итоговой резервной копии' in dict(prepare_export(unknown).sheets['О выгрузке'])
        cleanup=ManagedCleanupError([OSError('synthetic uncertain close')])
        grouped=ExceptionGroup('operation and nested cleanup',[StorageError('synthetic validation'),ExceptionGroup('nested',[cleanup])])
        for error in (cleanup,grouped):
            monkeypatch.setattr(CollectionSession,'snapshot_backup_status',fail(error))
            with pytest.raises(type(error)) as raised:session.saved_snapshot()
            assert raised.value is error
        monkeypatch.setattr(CollectionSession,'snapshot_backup_status',original)
        assert session.saved_snapshot().collection_backup['state']=='ready'


def test_r1_native_reopened_ui_warns_and_blocks_new_update_until_backup_retry(app,saved,monkeypatch):
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.refresh_dialog import request_dialog
    from PySide6.QtWidgets import QLabel,QPushButton
    first,second=fault_after_success(saved,monkeypatch)
    with CorrectionSession(saved,ui_offset='+03:00') as controller:
        window=make_window(controller.projection(),controller,refresh_source=Script([]));window.show();app.processEvents()
        assert window.last_refresh_result is None # Actual reopened UI, no in-memory failure hint.
        assert 'создание резервной копии' in window.freshness_label.text()
        assert '#b42318' in window.freshness_label.styleSheet()
        snapshot=controller.saved_snapshot()
        request=request_dialog(window,snapshot.collection_runs,Script([]),backup_state=snapshot.collection_backup)
        assert not request.findChild(QPushButton,'startMessageRefresh').isEnabled()
        assert 'создание резервной копии' in request.findChild(QLabel,'refreshRequestError').text()
        window.refresh_maintenance(request)
        assert any(b.text()=='Повторить резервное копирование' for b in request.findChildren(QPushButton))
        assert not request.findChild(QLabel,'refreshLastAttempt').text()
        request.reject();window.close();app.processEvents()
