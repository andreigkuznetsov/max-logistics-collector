"""Real Qt Widgets/events on temporary copies, no browser or historical source."""
from dataclasses import asdict
from hashlib import sha256
import json
import sqlite3
import pytest
pytest.importorskip('PySide6',reason='Install the desktop extra for actual Qt window tests')
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QApplication,QMessageBox,QInputDialog,QLabel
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


def undo_dialog(w,reason,*,accept=True):
    def answer():
        dialog=QApplication.activeModalWidget();assert isinstance(dialog,QInputDialog)
        dialog.setTextValue(reason)
        dialog.accept() if accept else dialog.reject()
    QTimer.singleShot(100,answer);click(w.undo_button)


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
        undo_dialog(w,'Undo grouping')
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
        undo_dialog(w,'Restore separate incidents')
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


def test_undo_dialog_requires_own_reason_cancel_and_retry_keep_history(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s);select(w,['A','B']);w.reason.setText('Original grouping');click(w.link_button)
        before=s.cases()
        undo_dialog(w,'Cancelled reason',accept=False);assert s.cases()==before
        undo_dialog(w,'   ');assert s.cases()==before and 'Укажите причину отмены' in w.status.text()
        def deny(action,a,b,db,trigger):return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and a=='case_decisions' else sqlite3.SQLITE_OK
        s.store._connection.set_authorizer(deny)
        undo_dialog(w,'Restore separate reports');s.store._connection.set_authorizer(None)
        assert s.cases()==before and w.pending is not None
        operation_key=w.pending[1]
        def retry():
            dialog=QApplication.activeModalWidget();assert isinstance(dialog,QInputDialog)
            assert dialog.textValue()=='Restore separate reports';dialog.accept()
        QTimer.singleShot(100,retry);click(w.undo_button)
        snapshot=s.cases();decision=snapshot['decisions'][-1]
        assert not snapshot['groups'] and len(snapshot['decisions'])==2
        assert decision['reason']=='Restore separate reports' and decision['operation_key']==operation_key
        assert w.reason.text()=='Original grouping' and 'Restore separate reports' in w.decision_detail.toPlainText()
        w.close()


def test_technical_details_collapsed_and_time_column_clean(app,workspace):
    import re
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s);select(w,['A'])
        assert w.link_button.text()=='Связать выбранные сообщения'
        assert w.merge_button.text()=='Объединить выбранные случаи'
        assert not w.technical.isVisible() and not w.technical_toggle.isChecked()
        assert all(value not in w.detail.toPlainText() for value in ('Полный ключ','Версия сообщения','present','max_link'))
        click(w.technical_toggle)
        assert w.technical.isVisible() and 'Полный ключ' in w.technical.toPlainText()
        assert 'Версия сообщения: 1' in w.technical.toPlainText() and 'present' in w.technical.toPlainText()
        assert 'Сверка не загружена' in w.technical.toPlainText()
        assert w.table.columnCount()==6 and all(re.fullmatch(r'\d{2}:\d{2}',w.table.item(r,1).text()) for r in range(w.table.rowCount()))
        footer=w.findChild(QLabel,'footer').text()
        assert 'Время:' not in footer and '+03:00' not in footer and 'МСК' not in footer
        select(w,['A','B']);assert not w.technical.toPlainText() and not w.technical_toggle.isEnabled()
        select(w,['C']);assert '"source_message_id": "C"' in w.technical.toPlainText()
        click(w.technical_toggle);assert not w.technical.isVisible();w.close()


@pytest.mark.parametrize('value,precision,zone,offset,expected',[
    ('2026-11-12T10:05:59','second',None,'+03:00',('2026-11-12','10:05')),
    ('2026-11-12T23:05:59','second','+00:00','+03:00',('2026-11-13','02:05')),
    ('2026-11-12T00:05','minute','+03:00','-04:00',('2026-11-11','17:05')),
    ('2026-11-12T10:05','minute',None,'+03:00',('2026-11-12','10:05')),
    ('2026-11-12','date',None,'+03:00',('2026-11-12','—')),
    (None,None,None,'+03:00',('—','—')),
])
def test_time_display_only_minutes_keeps_source_and_existing_conversion(value,precision,zone,offset,expected):
    from types import SimpleNamespace
    from datetime import timezone,timedelta
    from max_logistics_collector.desktop import display_time
    source=SimpleNamespace(message_time_value=value,message_time_precision=precision,message_time_zone=zone)
    before=vars(source).copy();sign=1 if offset[0]=='+' else -1
    target=timezone(sign*timedelta(hours=int(offset[1:3]),minutes=int(offset[4:6])))
    assert display_time(source,target)==expected and vars(source)==before


@pytest.fixture
def varied_messages(monkeypatch):
    """Vary detached UI snapshots only; exercise no model writes or real data."""
    from dataclasses import replace
    original=DesktopSession.messages
    def messages(session):
        records=original(session)
        return [replace(r,current_version=replace(r.current_version,
            author_name={'A':'Zulu','B':'Alpha','C':'Middle','REPLY':'Reply author'}[r.source_message_id],
            text=('Long message line\n'*60+'UNIQUE END A' if r.source_message_id=='A'
                  else 'Message '+r.source_message_id))) for r in records]
    monkeypatch.setattr(DesktopSession,'messages',messages)


def test_table_fills_normal_maximized_and_restored_window_without_tall_rows(app,workspace,varied_messages):
    _,target=workspace
    with DesktopSession(target) as s:
        w=show(app,s)
        try:
            assert [w.table.horizontalHeaderItem(c).text() for c in range(w.table.columnCount())]==[
                'Дата','Время','Автор','Текст сообщения','Номер рейса / кандидат','Случай']
            widths={c:w.table.columnWidth(c) for c in (0,1,2,4,5)}
            heights=[w.table.rowHeight(r) for r in range(w.table.rowCount())]
            text_widths=[]
            for state in ('normal','maximized','restored'):
                if state=='maximized':w.showMaximized()
                else:w.showNormal();w.resize(1200 if state=='normal' else 1400,800)
                QTest.qWait(150);app.processEvents()
                assert w.isMaximized()==(state=='maximized')
                assert {c:w.table.columnWidth(c) for c in widths}==widths
                assert sum(w.table.columnWidth(c) for c in range(w.table.columnCount()))==w.table.viewport().width()
                assert not w.table.horizontalScrollBar().isVisible()
                assert [w.table.rowHeight(r) for r in range(w.table.rowCount())]==heights
                assert max(heights)<60 and not w.table.wordWrap()
                select(w,['A'])
                assert 'Long message line\n'*60+'UNIQUE END A' in w.detail.toPlainText()
                assert len(w.table.item(w.table.selectedItems()[0].row(),3).text())<=220
                text_widths.append(w.table.columnWidth(3))
            assert text_widths[0]!=text_widths[2]
        finally:w.close()


def test_selected_link_and_full_text_follow_search_sort_and_selection(app,workspace,varied_messages,monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QDesktopServices
    opened=[]
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or True)
    _,target=workspace
    with DesktopSession(target) as s:
        w=show(app,s)
        try:
            assert not w.open_button.isEnabled()
            for column in (2,3,5):
                w.search.clear();select(w,['B'])
                header=w.table.horizontalHeader()
                QTest.mouseClick(header.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
                    header.viewport().rect().topLeft()+QPoint(
                        header.sectionViewportPosition(column)+header.sectionSize(column)//2,header.height()//2))
                assert [k.source_message_id for k in w.selected_keys()]==['B']
                click(w.open_button);assert opened[-1]=='https://max.ru/c/TEST/B'
                w.search.setText('https://max.ru/c/TEST/B');app.processEvents()
                assert w.table.rowCount()==1 and [k.source_message_id for k in w.selected_keys()]==['B']
                assert 'Message B' in w.detail.toPlainText() and 'Alpha' in w.detail.toPlainText()
                assert w.table.item(0,0).data(Qt.ItemDataRole.UserRole+1)==opened[-1]
                click(w.open_button);assert opened[-1]=='https://max.ru/c/TEST/B'
                w.search.setText('UNIQUE END A');assert w.table.rowCount()==1 and not w.open_button.isEnabled()
                select(w,['A']);click(w.open_button)
                assert opened[-1]=='https://max.ru/c/TEST/A' and 'UNIQUE END A' in w.detail.toPlainText()
            w.search.clear();select(w,['A','C']);before=len(opened)
            assert not w.open_button.isEnabled();click(w.open_button);assert len(opened)==before
            select(w,['C']);row=w.table.selectedItems()[0].row()
            QTest.mouseDClick(w.table.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
                w.table.visualItemRect(w.table.item(row,5)).center())
            assert len(opened)==before
            click(w.open_button);assert opened[-1]=='https://max.ru/c/TEST/C'
            w.search.setText('no matching message');assert w.table.rowCount()==0 and not w.open_button.isEnabled()
            assert 'Message C' not in w.detail.toPlainText()
        finally:w.close()
