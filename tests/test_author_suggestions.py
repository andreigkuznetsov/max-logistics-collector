"""Synthetic author hints; no MAX, real data or file cleanup."""
from types import SimpleNamespace
from datetime import UTC,datetime
import pytest
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtWidgets import QApplication,QLineEdit,QPushButton
from PySide6.QtTest import QTest
from tests.test_offline_desktop import app
from max_logistics_collector.author_suggestions import unique_author_names
from max_logistics_collector.manual_author_dialog import make_author_dialog


def test_names_deduplicate_whitespace_case_and_exact_unknown_values():
    values=[None,'','  ','Автор неизвестен',' НеИзВеСтНыЙ АвТоР ','Автор: не установлен','unknown',
        ' Иван  Иванов ','иван иванов','Анна Петрова','Неизвестный Иван']
    assert unique_author_names(values)==('Анна Петрова','Иван Иванов','Неизвестный Иван')
    assert unique_author_names(reversed(values))==unique_author_names(values)


def dialog(app,name=None):
    saved=[]
    d=make_author_dialog(None,name,lambda value:saved.append(value) or True,
        suggestions=('Alice Alpha','Malice Beta','Bob Gamma','Иван Иванов','Ирина Иволгина'))
    d.show();assert QTest.qWaitForWindowExposed(d,5000)
    field=d.findChild(QLineEdit,'manualAuthorName');field.setFocus();QTest.qWait(30)
    return d,field,saved


def commit(app,field,text):
    event=QInputMethodEvent();event.setCommitString(text)
    app.sendEvent(field,event);app.processEvents();QTest.qWait(40)


def candidates(field):
    model=field.completer().completionModel()
    return [model.index(i,0).data() for i in range(model.rowCount())]


def test_threshold_contains_case_and_unicode_input(app):
    d,field,saved=dialog(app)
    try:
        QTest.keyClicks(field,'a');QTest.qWait(30)
        assert not field.completer().popup().isVisible()
        QTest.keyClicks(field,'L');QTest.qWait(40)
        assert candidates(field)==['Alice Alpha','Malice Beta']
        assert field.completer().popup().isVisible() and not saved
        field.clear();commit(app,field,' и')
        assert not field.completer().popup().isVisible()
        commit(app,field,'В')
        assert candidates(field)==['Иван Иванов','Ирина Иволгина']
        assert field.completer().popup().isVisible()
    finally:d.reject()


@pytest.mark.parametrize('keyboard',['mouse','return','enter','field-return'])
def test_selection_fills_only_then_explicit_apply(app,keyboard):
    d,field,saved=dialog(app,name='Original Manual Name')
    try:
        field.selectAll();QTest.keyClicks(field,'gAm');QTest.qWait(60)
        completer=field.completer();popup=completer.popup()
        assert candidates(field)==['Bob Gamma'] and popup.isVisible()
        if keyboard!='mouse':
            QTest.keyClick(popup,Qt.Key.Key_Down)
            QTest.keyClick(field if keyboard=='field-return' else popup,Qt.Key.Key_Enter if keyboard=='enter' else Qt.Key.Key_Return)
        else:
            index=completer.completionModel().index(0,0)
            QTest.mouseClick(popup.viewport(),Qt.MouseButton.LeftButton,pos=popup.visualRect(index).center())
        QTest.qWait(40)
        assert field.text()=='Bob Gamma' and saved==[] and d.isVisible()
        QTest.keyClick(field,Qt.Key.Key_Return);QTest.keyClick(field,Qt.Key.Key_Enter)
        assert saved==[] and d.isVisible()
        QTest.mouseClick(d.findChild(QPushButton,'applyManualAuthor'),Qt.MouseButton.LeftButton)
        assert saved==['Bob Gamma'] and not d.isVisible()
    finally:d.reject()


def test_free_input_and_cancel_no_autosave(app):
    d,field,saved=dialog(app)
    field.selectAll();QTest.keyClicks(field,'A completely new author')
    assert candidates(field)==[]
    QTest.keyClick(field,Qt.Key.Key_Return)
    assert saved==[] and d.isVisible()
    QTest.mouseClick(d.findChild(QPushButton,'applyManualAuthor'),Qt.MouseButton.LeftButton)
    assert saved==['A completely new author']
    d,field,saved=dialog(app,name='Existing')
    field.selectAll();QTest.keyClicks(field,'gam');QTest.qWait(40)
    d.reject();assert not saved


def test_store_history_isolation_read_only_and_refresh(tmp_path):
    from max_logistics_collector.synthetic_demo import prepare_workspace,chat_fixture
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.desktop_workspace import digest
    from max_logistics_collector.refresh_sources import SyntheticSource
    from max_logistics_collector.storage import MessageKey
    config=chat_fixture()
    for m in config['messages']:
        if m['id']=='A1':m.pop('author',None)
        else:m['author']='Old Read Author'
    ws=prepare_workspace(tmp_path/'one',config=config)
    with CorrectionSession(ws,ui_offset='+03:00') as session:
        session.store.enable_manual_authors(tmp_path/'before-v11.sqlite3')
    with CorrectionSession(ws,ui_offset='+03:00') as session:
        entry=next(e for e in session.projection().accepted if e.key[-1]=='A1')
        source=SyntheticSource(config);run=session.store.start_run(source.scope,'browser')
        message=next(m for m in config['messages'] if m['id']==entry.key[-1])
        session.store.observe(run,'new-author',source.observation(dict(message,author='Current Read Author'),datetime.now(UTC)))
        session.store.finish_run(run,'succeeded')
        entry=next(e for e in session.projection().accepted if e.key[-1]=='A1')
        session.set_manual_author(entry,'Historical Manual Author')
        entry=next(e for e in session.projection().accepted if e.key[-1]=='A1');session.set_manual_author(entry,'Current Manual Author')
        before=digest(ws/'messages.sqlite3')
        names=session.author_suggestions()
        assert {'Old Read Author','Current Read Author','Historical Manual Author','Current Manual Author'}<=set(names)
        assert digest(ws/'messages.sqlite3')==before
        entry=next(e for e in session.projection().accepted if e.key[-1]=='A1');session.set_manual_author(entry,'New Manual Author')
        assert 'New Manual Author' in session.author_suggestions()
    other=chat_fixture()
    for m in other['messages']:m['author']='Other Store Author'
    ws2=prepare_workspace(tmp_path/'two',config=other)
    with CorrectionSession(ws2,ui_offset='+03:00') as session:
        assert session.author_suggestions()==('Other Store Author',)
    with CorrectionSession(ws,ui_offset='+03:00') as session:
        assert 'New Manual Author' in session.author_suggestions()
        assert 'Other Store Author' not in session.author_suggestions()
