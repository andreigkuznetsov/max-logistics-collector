"""Native Qt regression of acceptance A5 and focused-button Enter. Synthetic only."""
from dataclasses import replace
import pytest
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QApplication,QPushButton,QLineEdit,QLabel,QDialogButtonBox
from PySide6.QtTest import QTest
from tests.test_offline_desktop import app
from tests.test_author_suggestions import dialog
from max_logistics_collector.manual_author_dialog import make_author_dialog
from max_logistics_collector.author_suggestions import UNKNOWN_AUTHOR_NAMES,unique_author_names
from max_logistics_collector.flight_corrections import CorrectionSession,project_snapshot
from max_logistics_collector.offline_desktop import make_window


@pytest.mark.parametrize('which',['apply','cancel'])
@pytest.mark.parametrize('key',[Qt.Key.Key_Return,Qt.Key.Key_Enter])
def test_enter_activates_focused_button_only_after_popup_closed(app,which,key):
    d,field,saved=dialog(app,name='Existing')
    try:
        QTest.keyClick(field,Qt.Key.Key_Return)
        assert d.isVisible() and not saved
        box=d.findChild(QDialogButtonBox)
        button=box.button(QDialogButtonBox.StandardButton.Apply if which=='apply' else QDialogButtonBox.StandardButton.Cancel)
        button.setFocus(Qt.FocusReason.TabFocusReason);QTest.qWait(30)
        assert app.focusWidget() is button
        QTest.keyClick(button,key);app.processEvents()
        assert not d.isVisible()
        assert saved==(['Existing'] if which=='apply' else [])
    finally:d.reject()


@pytest.mark.parametrize('focus',['field','apply','cancel','popup'])
def test_escape_cancels_form_without_save(app,focus):
    d,field,saved=dialog(app,name='Existing')
    try:
        target=field
        if focus=='popup':
            field.selectAll();QTest.keyClicks(field,'al');QTest.qWait(40)
            target=field.completer().popup();assert target.isVisible()
        elif focus!='field':
            target=d.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply if focus=='apply' else QDialogButtonBox.StandardButton.Cancel)
            target.setFocus()
        QTest.keyClick(target,Qt.Key.Key_Escape);app.processEvents()
        assert not d.isVisible() and not saved
    finally:d.reject()


@pytest.fixture(scope='module')
def workspace(tmp_path_factory):
    from max_logistics_collector.synthetic_demo import prepare_workspace,chat_fixture
    root=tmp_path_factory.mktemp('author-absence')
    config=chat_fixture()
    for m in config['messages']:
        if m['id']=='A5':m['author']='Автор неизвестен'
    ws=prepare_workspace(root/'data',config=config)
    with CorrectionSession(ws,ui_offset='+03:00') as session:session.store.enable_manual_authors(root/'before-v11.sqlite3')
    return ws


def show_a5(app,session,snapshot,inspect):
    w=make_window(project_snapshot(snapshot,ui_offset='+03:00'),session);w.show();app.processEvents()
    found=next((i,r) for i,t in enumerate(w.tables) for r in range(t.rowCount()) if t.item(r,0).data(Qt.ItemDataRole.UserRole).key[-1]=='A5')
    errors=[]
    def check():
        detail=app.activeModalWidget()
        try:inspect(detail)
        except BaseException as e:errors.append(e)
        finally:detail.reject()
    QTimer.singleShot(0,check)
    try:w.open_detail(*found)
    finally:w.close();app.processEvents()
    assert not errors,errors


def test_actual_a5_legacy_placeholder_has_manual_action(app,workspace):
    with CorrectionSession(workspace,ui_offset='+03:00') as session:
        snapshot=session.saved_snapshot()
        a5=next(r for r in snapshot.messages if r.source_message_id=='A5')
        assert a5.current_version.author_name=='Автор неизвестен'
        def inspect(d):
            assert d.findChild(QLabel,'messageTimestamp').text()=='Дата сообщения: 07.11.2026 09:20'
            button=d.findChild(QPushButton,'editManualAuthor')
            assert button is not None and button.text()=='Указать автора'
        show_a5(app,session,snapshot,inspect)


@pytest.mark.parametrize('value',[None,'','   ',*sorted(UNKNOWN_AUTHOR_NAMES)])
@pytest.mark.parametrize('manual',[False,True])
def test_all_missing_representations_keep_manual_access(app,workspace,value,manual):
    with CorrectionSession(workspace,ui_offset='+03:00') as session:
        original=session.saved_snapshot()
        def changed(record):
            if record.source_message_id!='A5':return record
            version=replace(record.current_version,author_name=None if manual else value)
            return replace(record,current_version=version,manual_author_history=((99,value,'2026-11-21T00:00:00Z'),) if manual else ())
        snapshot=replace(original,messages=tuple(changed(r) for r in original.messages))
        a5=next(r for r in snapshot.messages if r.source_message_id=='A5')
        assert a5.effective_author_name is None
        assert unique_author_names((value,))==()
        def inspect(d):
            button=d.findChild(QPushButton,'editManualAuthor')
            assert button is not None and button.text()=='Указать автора'
        show_a5(app,session,snapshot,inspect)


def test_valid_source_name_not_absent_and_raw_history_preserved(app,workspace):
    with CorrectionSession(workspace,ui_offset='+03:00') as session:
        a5=next(r for r in session.saved_snapshot().messages if r.source_message_id=='A5')
        record=replace(a5,current_version=replace(a5.current_version,author_name='Неизвестный Иван'))
        assert record.effective_author_name=='Неизвестный Иван'
        assert unique_author_names(('Неизвестный Иван',))==('Неизвестный Иван',)
        legacy=replace(record,manual_author_history=((99,'Автор неизвестен','2026-11-21T00:00:00Z'),))
        assert legacy.effective_author_name=='Неизвестный Иван'
        assert legacy.manual_author_history[0][1]=='Автор неизвестен'


def test_a5_add_change_cancel_undo_history_with_keyboard(app,workspace):
    assert app.platformName()=='windows'
    with CorrectionSession(workspace,ui_offset='+03:00') as session:
        w=make_window(session.projection(),session);w.show();app.processEvents()
        errors=[]
        def open_editor(text,action):
            found=next((i,r) for i,t in enumerate(w.tables) for r in range(t.rowCount()) if t.item(r,0).data(Qt.ItemDataRole.UserRole).key[-1]=='A5')
            def detail():
                d=app.activeModalWidget()
                try:
                    def edit():
                        form=app.activeModalWidget()
                        try:
                            field=form.findChild(QLineEdit,'manualAuthorName');field.selectAll();QTest.keyClicks(field,text)
                            if action=='escape':QTest.keyClick(field,Qt.Key.Key_Escape)
                            else:
                                role=QDialogButtonBox.StandardButton.Apply if action=='save' else QDialogButtonBox.StandardButton.Cancel
                                button=form.findChild(QDialogButtonBox).button(role);button.setFocus();QTest.qWait(20)
                                QTest.keyClick(button,Qt.Key.Key_Return)
                            assert not form.isVisible()
                        except BaseException as e:errors.append(e)
                        finally:
                            if form.isVisible():form.reject()
                    QTimer.singleShot(0,edit);d.findChild(QPushButton,'editManualAuthor').click()
                except BaseException as e:errors.append(e)
                finally:
                    if d.isVisible():d.reject()
            QTimer.singleShot(0,detail);w.open_detail(*found);assert not errors,errors
        def a5():return next(r for r in session.saved_snapshot().messages if r.source_message_id=='A5')
        try:
            original=a5();assert original.manual_author_history==()
            open_editor('First Author','save');assert a5().manual_author_name=='First Author'
            open_editor('Second Author','save');assert a5().manual_author_name=='Second Author'
            history=a5().manual_author_history
            open_editor('Not Saved','cancel');assert a5().manual_author_history==history
            open_editor('Not Saved Either','escape');assert a5().manual_author_history==history
            found=next((i,r) for i,t in enumerate(w.tables) for r in range(t.rowCount()) if t.item(r,0).data(Qt.ItemDataRole.UserRole).key[-1]=='A5')
            def undo():
                d=app.activeModalWidget()
                try:
                    button=d.findChild(QPushButton,'cancelManualAuthor')
                    assert button.text()=='Отменить указание';button.click()
                except BaseException as e:errors.append(e)
                finally:
                    if d.isVisible():d.reject()
            QTimer.singleShot(0,undo);w.open_detail(*found);assert not errors,errors
            result=a5()
            assert result.manual_author_name is None and result.effective_author_name is None
            assert [e[1] for e in result.manual_author_history]==['First Author','Second Author',None]
            assert result.current_version==original.current_version
            def inspect(d):assert d.findChild(QPushButton,'editManualAuthor').text()=='Указать автора'
            show_a5(app,session,session.saved_snapshot(),inspect)
        finally:w.close();app.processEvents()
