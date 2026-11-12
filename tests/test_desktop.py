"""Real Qt Widgets/events on temporary copies, no browser or historical source."""
from dataclasses import asdict
from hashlib import sha256
import json
import sqlite3
import pytest
pytest.importorskip('PySide6',reason='Install the desktop extra for actual Qt window tests')
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtTest import QTest
from max_logistics_collector.desktop import make_window
from max_logistics_collector.desktop_workspace import DesktopSession,create_copy
from tests.test_cases import populate,KEYS


@pytest.fixture(scope='session')
def app():
    value=QApplication.instance() or QApplication([]);value.setQuitOnLastWindowClosed(False);return value


@pytest.fixture
def workspace(tmp_path):
    source=tmp_path/'original.sqlite3';populate(source);before=source.read_bytes();target=tmp_path/'desktop'
    create_copy(source,target);yield source,target
    assert source.read_bytes()==before


def show(app,session):
    w=make_window(session);w.show();assert QTest.qWaitForWindowExposed(w,5000);app.processEvents();return w


def select(w,ids):
    w.table.clearSelection()
    for number,value in enumerate(ids):
        row=next(r for r in range(w.table.rowCount()) if tuple(w.table.item(r,0).data(Qt.ItemDataRole.UserRole))[3]==value)
        rect=w.table.visualItemRect(w.table.item(row,0))
        QTest.mouseClick(w.table.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier if number else Qt.KeyboardModifier.NoModifier,rect.center())
    assert {k.source_message_id for k in w.selected_keys()}==set(ids)


def click(button):QTest.mouseClick(button,Qt.MouseButton.LeftButton)


def test_actual_window_two_messages_create_close_reopen_and_undo(app,workspace):
    source,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s);assert w.table.rowCount()==4
        select(w,['A']);assert 'Repeated source text' in w.detail.toPlainText() and 'Reply text' in w.detail.toPlainText()
        select(w,['A','B']);w.reason.setText('One incident');click(w.link_button)
        assert 'Решение сохранено' in w.status.text() and len(s.cases()['groups'])==1
        assert 'Связанных случаев набора: 1' in w.counts.text()
        click(w.link_button);assert len(s.cases()['decisions'])==1
        w.close()
    with DesktopSession(target) as s:
        w=show(app,s);assert 'Связанных случаев набора: 1' in w.counts.text()
        w.reason.setText('Undo grouping');click(w.undo_button)
        assert not s.cases()['groups'] and 'Связанных случаев набора: 0' in w.counts.text()
        select(w,['A']);assert 'Reply text' in w.detail.toPlainText();w.close()


def test_empty_selection_and_reason_errors_visible_without_writes(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s);click(w.link_button);assert 'Выберите' in w.status.text()
        select(w,['A','B']);click(w.link_button);assert 'Укажите причину' in w.status.text()
        assert s.cases()['revision']==0
        select(w,['REPLY']);w.reason.setText('Not a new incident');click(w.link_button)
        assert 'Ответы' in w.status.text() and not s.cases()['groups'];w.close()


def test_real_merge_confirmation_and_undo_restore_two_cases(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s)
        for value in ('A','B'):
            select(w,[value]);w.reason.setText('Independent report '+value);click(w.link_button)
        assert len(s.cases()['groups'])==2
        select(w,['A','B']);w.reason.setText('Same incident confirmed by user')
        def confirm():
            dialog=QApplication.activeModalWidget();assert isinstance(dialog,QMessageBox)
            click(dialog.button(QMessageBox.StandardButton.Yes))
        QTimer.singleShot(100,confirm);click(w.merge_button)
        assert len(s.cases()['groups'])==1
        w.reason.setText('Restore separate incidents');click(w.undo_button)
        assert len(s.cases()['groups'])==2;w.close()


def test_storage_error_no_partial_ui_state_retry_same_operation(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s);select(w,['A','B']);w.reason.setText('One incident')
        def deny(action,a,b,db,trigger):return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and a=='case_decisions' else sqlite3.SQLITE_OK
        s.store._connection.set_authorizer(deny)
        click(w.link_button);s.store._connection.set_authorizer(None)
        assert 'Запись не подтверждена' in w.status.text() and not s.cases()['groups']
        old_key=w.pending[1];select(w,['A','B']);click(w.link_button)
        snap=s.cases();assert len(snap['groups'])==1 and len(snap['decisions'])==1 and snap['decisions'][0]['operation_key']==old_key
        w.close()


def test_v4_is_not_implicitly_migrated_by_window(app,workspace):
    _,target=workspace;before=(target/'messages.sqlite3').read_bytes()
    with DesktopSession(target) as s:
        w=show(app,s);assert not w.link_button.isEnabled() and w.table.rowCount()==4
        assert s.schema_version==4;w.close()
    assert (target/'messages.sqlite3').read_bytes()==before


def test_verification_requires_exact_version_payload_and_hash(app,workspace,tmp_path):
    _,target=workspace
    with DesktopSession(target) as s:
        records=s.messages();r=records[0];v=r.current_version
        proof=dict(key={k:getattr(r,k) for k in ('source_system','identity_namespace','chat_id','source_message_id')},
            baseline_revision=v.revision,saved_text=v.text,saved_author=v.author_name,
            combined_id_status='confirmed',combined_text_status='matches',combined_author_status='confirmed_matches')
    path=tmp_path/'verification.json';path.write_text(json.dumps([proof]),encoding='utf8');h=sha256(path.read_bytes()).hexdigest()
    with pytest.raises(Exception):DesktopSession(target,verification=path,verification_sha256='0'*64)
    with DesktopSession(target,verification=path,verification_sha256=h) as s:
        assert 'ID: подтверждено' in s.verification_text(records[0])
        assert 'Нет сопоставления' in s.verification_text(records[1])
    proof['saved_text']='Wrong version';path.write_text(json.dumps([proof]),encoding='utf8')
    with DesktopSession(target,verification=path,verification_sha256=sha256(path.read_bytes()).hexdigest()) as s:
        assert 'не соответствует' in s.verification_text(records[0])


def test_cli_entrypoint_runs_actual_event_loop_and_window(app,workspace):
    from max_logistics_collector.desktop import main
    _,target=workspace;seen=[]
    with DesktopSession(target,enable_cases=True):pass
    def close_window():
        windows=[w for w in app.topLevelWidgets() if w.objectName()=='caseDesktop' and w.isVisible()]
        seen.extend(w.table.rowCount() for w in windows)
        for w in windows:w.close()
        app.quit()
    QTimer.singleShot(700,close_window)
    assert main(['--workspace',str(target)])==0 and seen==[4]


def test_registration_cannot_redirect_workspace_to_original(workspace):
    import shutil
    source,target=workspace;origin_control=source.parent/(source.stem+'-control')
    meta=json.loads((target/'workspace.json').read_text(encoding='utf8'))
    descriptor=json.loads((origin_control/'store.json').read_text(encoding='utf8'))
    meta['storage_id']=descriptor['storage_id']
    (target/'workspace.json').write_text(json.dumps(meta),encoding='utf8')
    shutil.copyfile(origin_control/'store.json',target/'control/store.json')
    with pytest.raises(Exception,match='не на рабочую копию'):DesktopSession(target,enable_cases=True)


def test_failed_write_and_failed_refresh_do_not_claim_verified_composition(app,workspace,monkeypatch):
    from max_logistics_collector.storage import StorageError
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s);select(w,['A','B']);w.reason.setText('One incident')
        monkeypatch.setattr(s.store,'link_case_messages',lambda *a,**kw:(_ for _ in ()).throw(StorageError('write fault')))
        monkeypatch.setattr(s,'cases',lambda:(_ for _ in ()).throw(StorageError('read fault')))
        click(w.link_button)
        assert 'перечитать БД не удалось' in w.status.text() and 'Состав перечитан' not in w.status.text()
        assert not w.link_button.isEnabled() and not w.merge_button.isEnabled();w.close()
