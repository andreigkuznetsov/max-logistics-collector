"""Native Qt exclusion dialog/tab, typed reasons and stable sorted identity."""
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QDesktopServices,QTextDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialog,QLineEdit,QPushButton,QTextEdit,QLabel,QComboBox
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_desktop import make_window
from tests.test_flight_exclusions import exclusion_copy,partition
from tests.test_flight_corrections import editable,entry,op
from tests.test_offline_desktop import app
from tests.test_correction_dialog import select
from tests.test_correction_keyboard import type_text,modal_click


@pytest.fixture
def exclusion_window(app,exclusion_copy,monkeypatch):
    opened=[]
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or True)
    session=CorrectionSession(exclusion_copy)
    window=make_window(session.projection(),session);window.show();window.activateWindow()
    assert QTest.qWaitForWindowExposed(window,5000)
    app.processEvents();QTest.qWait(30)
    yield window,session,opened
    window.close();session.close();app.processEvents()


def test_exclude_typed_reason_cancel_reopen_undo_reopen(exclusion_window,app,exclusion_copy):
    w,session,opened=exclusion_window;original=select(w,'LOWER')
    assert w.exclude_button.isVisible() and w.exclude_button.isEnabled()
    assert w.tabs.tabText(2)=='Исключённые вручную (0)'
    def cancel(d):
        type_text(d.findChild(QLineEdit,'decisionReason'),'Cancel only')
        QTest.keyClick(d,Qt.Key.Key_Escape)
        assert not d.isVisible()
    modal_click(w.exclude_button,cancel)
    assert not session.store.flight_decision_snapshot()['history']
    def exclude(d):
        candidate=d.findChild(QLineEdit,'candidateNumber')
        assert candidate.isReadOnly() and candidate.text()=='0311rovmoi1'
        assert d.findChild(QTextEdit,'originalText').toPlainText()==original.record.current_version.text
        assert d.findChild(QLineEdit,'sourceLink').text()==original.link
        reason=d.findChild(QLineEdit,'decisionReason');button=d.findChild(QPushButton,'confirmDecision')
        assert not button.isEnabled()
        for value in (' ','x'*256):
            type_text(reason,value);assert not button.isEnabled()
        assert d.findChild(QLabel,'reasonCounter').text()=='256 / 255'
        type_text(reason,'x'*255);assert button.isEnabled()
        QTest.mouseClick(button,Qt.MouseButton.LeftButton)
        assert not d.isVisible()
    modal_click(w.exclude_button,exclude)
    assert w.tables[1].rowCount()==0 and w.tabs.tabText(2)=='Исключённые вручную (1)'
    assert 'Не включены автоматически: 4' in w.summary.text()
    row=select(w,'LOWER',2)
    assert row.key==original.key and not row.accepted
    assert w.undo_exclusion_button.isVisible() and w.undo_exclusion_button.isEnabled()
    assert not w.correct_button.isVisible() and not w.exclude_button.isVisible()
    assert row.record.current_version==original.record.current_version
    w.close();session.close()
    with CorrectionSession(exclusion_copy) as reopened:
        other=make_window(reopened.projection(),reopened);other.show();other.activateWindow()
        assert QTest.qWaitForWindowExposed(other,5000)
        row=select(other,'LOWER',2);assert row.exclusion_reason=='x'*255
        def undo(d):
            reason=d.findChild(QLineEdit,'decisionReason');type_text(reason,'Undo exclusion')
            QTest.keyClick(reason,Qt.Key.Key_Return)
            assert d.isVisible()
            button=d.findChild(QPushButton,'confirmDecision')
            assert button.isEnabled()
            QTest.mouseClick(button,Qt.MouseButton.LeftButton)
            assert not d.isVisible()
        modal_click(other.undo_exclusion_button,undo)
        restored=select(other,'LOWER',1)
        assert restored.exclusion is None and len(restored.history)==2
        assert other.tabs.tabText(2)=='Исключённые вручную (0)'
        assert 'Принятые: 5' in other.summary.text() and 'Требуют уточнения: 10' in other.summary.text()
        other.close()
    with CorrectionSession(exclusion_copy) as reopened:
        assert not reopened.projection().excluded and len(entry(reopened,'LOWER').history)==2
        partition(reopened)
    assert not opened


def test_manual_tab_sort_search_details_links_and_window_sizes(exclusion_window,app):
    w,session,opened=exclusion_window
    for name in ('LOWER','YEAR','SPACE'):
        session.exclude(entry(session,name),'Exclude '+name,op())
    w.load_projection(session.projection());w.tabs.setCurrentIndex(2);w.search.clear()
    table=w.tables[2]
    expected_by_author={r.record.current_version.author_name:r for r in session.projection().excluded}
    def details(expected):
        def action(d):
            assert d.findChild(QLineEdit,'sourceLink').text()==expected.link
            assert d.findChild(QTextEdit,'fullText').toPlainText()==expected.record.current_version.text
            assert expected.exclusion_reason in d.findChild(QLabel,'flightStatus').text()
            history=d.findChild(QTextEdit,'decisionHistory').toPlainText()
            assert 'Сообщение исключено из статистики' in history and expected.exclusion_reason in history
            QTest.mouseClick(d.findChild(QPushButton,'copyLink'),Qt.MouseButton.LeftButton)
            assert QApplication.clipboard().text()==expected.link
            QTest.mouseClick(d.findChild(QPushButton,'openMax'),Qt.MouseButton.LeftButton)
            assert opened[-1]==expected.link
            d.reject()
        failures=[];results=[]
        def answer():
            d=QApplication.activeModalWidget()
            try:action(d);results.append(True)
            except BaseException as error:failures.append(error);d.reject()
        QTimer.singleShot(60,answer)
        QTest.keyClick(table,Qt.Key.Key_Return)
        assert not failures and results==[True]
    for col in range(table.columnCount()):
        table.sortItems(col,Qt.SortOrder.DescendingOrder)
        for row in (0,table.rowCount()-1):
            expected=expected_by_author[table.item(row,2).text()]
            table.setCurrentCell(row,0);table.setFocus();w.activateWindow();app.processEvents()
            assert w.selected_entry().key==expected.key
            details(expected)
    w.search.setText('Exclude YEAR');assert table.rowCount()==1
    assert w.selected_entry() is None or w.selected_entry().key[-1]=='YEAR'
    table.selectRow(0);assert w.selected_entry().key[-1]=='YEAR'
    for tab in (0,1,2):
        w.tabs.setCurrentIndex(tab)
        if tab!=2:assert w.search.text()==''
    assert w.search.text()=='Exclude YEAR'
    w.search.clear()
    for width,height in ((1280,820),(780,540)):
        w.showNormal();w.resize(width,height);app.processEvents();QTest.qWait(50)
        assert w.windowHandle().isExposed()
        assert table.height()>w.centralWidget().height()/2
        title=w.findChild(QLabel,'title')
        assert title.isVisible() == (width==1280)
        for action in (w.refresh_button,w.catalog_button,w.export_button,w.help_button,w.about_button):
            assert action.isVisible() and not action.visibleRegion().isEmpty()
        assert table.viewport().height()>=sum(table.rowHeight(i) for i in range(table.rowCount()))
        assert w.undo_exclusion_button.isVisible() and not w.exclude_button.isVisible()
        assert table.horizontalHeader().sectionResizeMode(5)==table.horizontalHeader().ResizeMode.Interactive
        bar=table.horizontalScrollBar()
        if width==780:assert bar.isVisible() and bar.maximum()>0
        bar.setValue(bar.maximum());app.processEvents()
        assert table.horizontalHeader().sectionViewportPosition(5)+table.columnWidth(5)<=table.viewport().width()+2
        tip=QTextDocument();tip.setHtml(table.item(0,5).toolTip())
        assert tip.toPlainText()==table.item(0,5).text()
    w.showMaximized();app.processEvents();QTest.qWait(50)
    assert w.isMaximized() and table.height()>w.centralWidget().height()/2


def test_ui_write_failure_retains_reason_and_no_partial_success(exclusion_window,monkeypatch):
    import sqlite3
    from max_logistics_collector.storage import flight_decisions as domain
    w,session,opened=exclusion_window;select(w,'LOWER')
    original=domain.validate
    def fail(store):
        original(store)
        if store._connection.execute('SELECT count(*) FROM flight_decisions').fetchone()[0]:
            raise sqlite3.OperationalError('injected save failure')
    def check(d):
        reason=d.findChild(QLineEdit,'decisionReason');type_text(reason,'Keep this reason')
        monkeypatch.setattr(domain,'validate',fail)
        QTest.mouseClick(d.findChild(QPushButton,'confirmDecision'),Qt.MouseButton.LeftButton)
        monkeypatch.setattr(domain,'validate',original)
        assert d.isVisible() and d.findChild(QLabel,'decisionError').text()
        assert reason.text()=='Keep this reason' and d.findChild(QLineEdit,'candidateNumber').text()=='0311rovmoi1'
        assert not session.store.flight_decision_snapshot()['history']
        assert w.tabs.tabText(2)=='Исключённые вручную (0)' and w.tables[1].rowCount()==1
        d.reject()
    modal_click(w.exclude_button,check)
    assert not opened


def test_correction101_and_exclusion_do_not_replace_each_other(exclusion_window,app):
    w,session,opened=exclusion_window;select(w,'LOWER')
    def correct(d):
        editor=d.findChild(QComboBox,'flightNumber').lineEdit()
        type_text(editor,'0311ROVMOI1');QTest.keyClick(editor,Qt.Key.Key_Tab)
        reason=d.findChild(QLineEdit,'decisionReason');QTest.keyClicks(reason,'Typed correction')
        QTest.mouseClick(d.findChild(QPushButton,'confirmDecision'),Qt.MouseButton.LeftButton)
        assert not d.isVisible()
    modal_click(w.correct_button,correct)
    accepted=select(w,'LOWER',0)
    assert accepted.number_text=='0311ROVMOI1'
    assert w.exclude_button.isEnabled() and w.exclude_button.isVisible()
    select(w,'YEAR',1)
    def exclude(d):
        reason=d.findChild(QLineEdit,'decisionReason');type_text(reason,'Not a flight')
        QTest.keyClick(reason,Qt.Key.Key_Enter)
        assert d.isVisible()
        button=d.findChild(QPushButton,'confirmDecision')
        assert button.isEnabled()
        QTest.mouseClick(button,Qt.MouseButton.LeftButton)
        assert not d.isVisible()
    modal_click(w.exclude_button,exclude)
    assert w.tabs.tabText(0)=='Принятые (6)' and w.tabs.tabText(2)=='Исключённые вручную (1)'
    assert entry(session,'LOWER',True).correction
    assert session.projection().excluded[0].key[-1]=='YEAR'
    partition(session)
    assert not opened
