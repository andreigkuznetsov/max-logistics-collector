"""Native Qt commands over synthetic messages; external opening is intercepted."""
import sqlite3
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QLabel,QLineEdit,QTextEdit,QPushButton,QDialogButtonBox,QAbstractItemView
from max_logistics_collector.offline_desktop import make_window
from max_logistics_collector.flight_corrections import CorrectionSession
from tests.test_statistics_exclusions import statistics_copy,find,initial
from tests.test_correction_dialog import select
from tests.test_correction_keyboard import modal_click
from tests.test_offline_desktop import app
from tests.test_about_qt import assert_native_window_icon

EXPLANATION='Сообщение будет исключено из статистики. Исходный текст и история сохранятся. Исключение можно отменить'


@pytest.fixture
def statistics_window(app,statistics_copy,monkeypatch):
    opened=[];clipboard=QApplication.clipboard().text()
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or True)
    session=CorrectionSession(statistics_copy)
    w=make_window(session.projection(),session);w.show();w.activateWindow()
    assert QTest.qWaitForWindowExposed(w,5000)
    app.processEvents()
    yield w,session,opened
    w.close();session.close();app.processEvents();QApplication.clipboard().setText(clipboard)


def paste(field,text):
    field.setFocus();QTest.keyClick(field,Qt.Key.Key_A,Qt.KeyboardModifier.ControlModifier)
    QApplication.clipboard().setText(text)
    QTest.keyClick(field,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier)


def test_without_selected_row_current_cell_does_not_enable_action(statistics_window):
    w,s,_=statistics_window
    for tab in (0,1):
        w.tabs.setCurrentIndex(tab);w.search.clear();table=w.tables[tab]
        assert w.exclude_button.text()=='Исключить из статистики' and w.exclude_button.isVisible()
        assert table.selectionMode()==QAbstractItemView.SelectionMode.SingleSelection
        table.selectRow(0);assert w.exclude_button.isEnabled()
        table.clearSelection();assert table.currentRow()>=0
        assert w.selected_entry() is None and not w.exclude_button.isEnabled()
        before=s.store.flight_decision_snapshot();w.open_exclusion(False)
        assert s.store.flight_decision_snapshot()==before and QApplication.activeModalWidget() is None


@pytest.mark.parametrize('case',['accepted','clarification','corrected'])
def test_dialog_fields_reason_cancel_exclude_and_undo(statistics_window,case):
    w,s,opened=statistics_window
    original=initial(s,case);w.load_projection(s.projection())
    select(w,original.key[-1],0 if original.accepted else 1)
    assert w.exclude_button.isEnabled() and w.exclude_button.isVisible()
    before=s.store.flight_decision_snapshot()
    if case=='accepted':
        def cancel(d):
            paste(d.findChild(QLineEdit,'decisionReason'),'Отмена без записи')
            box=d.findChild(QDialogButtonBox)
            QTest.mouseClick(box.button(QDialogButtonBox.StandardButton.Cancel),Qt.MouseButton.LeftButton)
        modal_click(w.exclude_button,cancel)
        assert s.store.flight_decision_snapshot()==before
    def exclude(d):
        assert d.windowTitle()=='Исключить из статистики'
        assert original.message_date in d.findChild(QLabel,'messageDate').text()
        assert original.record.current_version.author_name in d.findChild(QLabel,'messageAuthor').text()
        assert d.findChild(QTextEdit,'originalText').toPlainText()==original.record.current_version.text
        assert d.findChild(QLineEdit,'candidateNumber').text()==original.number_text
        assert d.findChild(QLabel,'decisionExplanation').text()==EXPLANATION
        assert d.windowIcon().cacheKey()==w.windowIcon().cacheKey()
        assert_native_window_icon(d)
        reason=d.findChild(QLineEdit,'decisionReason');button=d.findChild(QPushButton,'confirmDecision')
        assert not reason.text() and not button.isEnabled()
        assert button.text()=='Исключить' and reason.height()==button.height()==36
        for value in ('','  ','я'*256):
            paste(reason,value);assert not button.isEnabled()
        assert d.findChild(QLabel,'reasonCounter').text()=='256 / 255'
        assert d.findChild(QLineEdit,'sourceLink').text()==original.link
        QTest.mouseClick(d.findChild(QPushButton,'copyLink'),Qt.MouseButton.LeftButton)
        assert QApplication.clipboard().text()==original.link
        QTest.mouseClick(d.findChild(QPushButton,'openMax'),Qt.MouseButton.LeftButton)
        assert opened[-1]==original.link
        paste(reason,'я'*255);assert button.isEnabled()
        QTest.mouseClick(button,Qt.MouseButton.LeftButton)
        assert not d.isVisible()
    modal_click(w.exclude_button,exclude)
    excluded=select(w,original.key[-1],2)
    assert excluded.exclusion_reason=='я'*255 and excluded.number_text==original.number_text
    assert not w.exclude_button.isVisible() and w.undo_exclusion_button.isEnabled()
    assert len(s.store.flight_decision_snapshot()['history'])==len(before['history'])+1
    def undo(d):
        reason=d.findChild(QLineEdit,'decisionReason');button=d.findChild(QPushButton,'confirmDecision')
        assert not button.isEnabled()
        paste(reason,'Возвращено после проверки содержания')
        QTest.keyClick(reason,Qt.Key.Key_Return)
        assert not d.isVisible()
    modal_click(w.undo_exclusion_button,undo)
    restored=select(w,original.key[-1],0 if original.accepted else 1)
    assert restored.correction==original.correction and restored.number_text==original.number_text
    assert len(restored.history)==len(original.history)+2


def test_sql_write_error_keeps_reason_and_allows_one_retry(statistics_window):
    w,s,_=statistics_window;select(w,'SERVICE',0)
    before=s.store.flight_decision_snapshot();connection=s.store._connection
    def fail(action,table,*_):
        return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and table=='flight_decision_state' else sqlite3.SQLITE_OK
    def action(d):
        reason=d.findChild(QLineEdit,'decisionReason');button=d.findChild(QPushButton,'confirmDecision')
        paste(reason,'Служебный запрос - не нарушение')
        connection.set_authorizer(fail)
        try:QTest.mouseClick(button,Qt.MouseButton.LeftButton)
        finally:connection.set_authorizer(None)
        assert d.isVisible() and button.isEnabled()
        assert reason.text()=='Служебный запрос - не нарушение'
        error=d.findChild(QLabel,'decisionError')
        assert error.text() and '#a82b26' in error.styleSheet()
        assert s.store.flight_decision_snapshot()==before and find(s,'SERVICE').accepted
        assert not connection.in_transaction
        QTest.mouseClick(button,Qt.MouseButton.LeftButton);assert not d.isVisible()
    modal_click(w.exclude_button,action)
    assert len(s.store.flight_decision_snapshot()['history'])==len(before['history'])+1
    assert find(s,'SERVICE').exclusion_reason=='Служебный запрос - не нарушение'


def test_new_explanation_and_author_fit_normal_narrow_dialog(statistics_window):
    from max_logistics_collector.correction_dialog import make_dialog
    w,s,_=statistics_window
    d=make_dialog(w,find(s,'SERVICE'),s,w.load_projection,exclude=True)
    d.show();assert QTest.qWaitForWindowExposed(d,5000)
    try:
        for width in (780,640,780):
            d.resize(width,680);QApplication.processEvents()
            for name in ('messageAuthor','decisionExplanation'):
                label=d.findChild(QLabel,name)
                assert label.height()>=label.heightForWidth(label.width())
            assert d.findChild(QLineEdit,'decisionReason').height()==36
    finally:d.reject()
