"""Native Qt correction flow over an isolated synthetic writable copy."""
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication,QDialog,QPushButton,QLineEdit,QComboBox,QLabel,QTextEdit)
from PySide6.QtTest import QTest
from max_logistics_collector.offline_desktop import make_window
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.correction_dialog import make_dialog
from tests.test_flight_corrections import editable, entry
from tests.test_offline_desktop import app, entries


@pytest.fixture
def window(app,editable):
    session=CorrectionSession(editable)
    value=make_window(session.projection(),session)
    value.show(); value.activateWindow()
    assert QTest.qWaitForWindowExposed(value,5000)
    app.processEvents(); QTest.qWait(30)
    yield value,session
    value.close(); session.close(); app.processEvents()


def select(w,name,tab=1):
    w.tabs.setCurrentIndex(tab); w.search.setText(name)
    table=w.tables[tab]
    assert table.rowCount()==1
    table.sortItems(2,Qt.SortOrder.DescendingOrder); table.selectRow(0)
    assert w.selected_entry().key[-1]==name
    return w.selected_entry()


def test_dialog_cancel_validation_boundary_links_and_apply(window,app,monkeypatch):
    w,session=window; original=select(w,'LOWER')
    opened=[]; monkeypatch.setattr(QDesktopServices,'openUrl',lambda url: opened.append(url.toString()) or True)
    outcomes=[]; failures=[]
    def answer():
        d=QApplication.activeModalWidget()
        try:
            assert isinstance(d,QDialog)
            assert d.findChild(QTextEdit,'originalText').toPlainText()==original.record.current_version.text
            assert d.findChild(QLineEdit,'sourceLink').text()==original.link
            QTest.mouseClick(d.findChild(QPushButton,'openMax'),Qt.MouseButton.LeftButton)
            QTest.mouseClick(d.findChild(QPushButton,'copyLink'),Qt.MouseButton.LeftButton)
            assert opened==[original.link] and QApplication.clipboard().text()==original.link
            reason=d.findChild(QLineEdit,'decisionReason'); button=d.findChild(QPushButton,'confirmDecision')
            for value in ('',' ','x'*256):
                reason.setText(value); assert not button.isEnabled()
            assert d.findChild(QLabel,'reasonCounter').text()=='256 / 255'
            reason.setText('x'*255); assert button.isEnabled()
            QTest.mouseClick(button,Qt.MouseButton.LeftButton)
            assert d.isVisible() and 'формата' in d.findChild(QLabel,'decisionError').text()
            assert reason.text()=='x'*255
            d.findChild(QComboBox,'flightNumber').setEditText('0311ROVMOI1')
            QTest.mouseClick(button,Qt.MouseButton.LeftButton)
            assert not d.isVisible()
            outcomes.append(True)
        except BaseException as error: failures.append(error); d.reject()
    QTimer.singleShot(60,answer)
    QTest.mouseClick(w.correct_button,Qt.MouseButton.LeftButton)
    assert not failures and outcomes==[True]
    assert w.tables[1].rowCount()==0 and w.tabs.tabText(0)=='Принятые (6)'
    row=select(w,'LOWER',0)
    assert row.number_text=='0311ROVMOI1' and w.undo_button.isEnabled() and not w.correct_button.isEnabled()
    d=make_dialog(w,row,session,w.load_projection,undo=True)
    d.findChild(QLineEdit,'decisionReason').setText('Отмена диалога')
    d.reject()
    assert len(entry(session,'LOWER',True).history)==1


def test_search_sort_selection_details_undo_reopen_and_window_sizes(window,app,editable,monkeypatch):
    w,session=window
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda url: True)
    original=select(w,'MULTI')
    d=make_dialog(w,original,session,w.load_projection)
    combo=d.findChild(QComboBox,'flightNumber')
    assert combo.count()==2 and combo.currentText()==''
    combo.setCurrentIndex(1)
    d.findChild(QLineEdit,'decisionReason').setText('Выбран второй')
    d.show(); QTest.mouseClick(d.findChild(QPushButton,'confirmDecision'),Qt.MouseButton.LeftButton)
    assert w.tabs.tabText(0)=='Принятые (6)'
    row=select(w,'MULTI',0)
    assert row.number_text=='0711GOJMOI2'
    results=[]; failures=[]
    def details():
        detail=QApplication.activeModalWidget()
        try:
            assert detail.findChild(QLineEdit,'sourceLink').text()==original.link
            text=detail.findChild(QTextEdit,'decisionHistory').toPlainText()
            assert 'Выбран второй' in text and '0711GOJMOI2' in text
            assert detail.findChild(QTextEdit,'fullText').toPlainText()==original.record.current_version.text
            results.append(True)
        except BaseException as error: failures.append(error)
        finally: detail.reject()
    QTimer.singleShot(60,details)
    table=w.tables[0]; table.setCurrentCell(0,3); table.setFocus(); w.activateWindow(); app.processEvents()
    QTest.keyClick(table,Qt.Key.Key_Return)
    assert not failures and results==[True]
    # Actual close/open, not just rebuilding rows in the same session.
    w.close(); session.close()
    with CorrectionSession(editable) as reopened:
        row=entry(reopened,'MULTI',True)
        reopened_window=make_window(reopened.projection(),reopened); reopened_window.show()
        assert QTest.qWaitForWindowExposed(reopened_window,5000)
        select(reopened_window,'MULTI',0)
        d=make_dialog(reopened_window,row,reopened,reopened_window.load_projection,undo=True)
        reason=d.findChild(QLineEdit,'decisionReason'); reason.setText('Проверить снова')
        d.show(); QTest.mouseClick(d.findChild(QPushButton,'confirmDecision'),Qt.MouseButton.LeftButton)
        assert not d.isVisible() and reopened_window.tabs.tabText(1)=='Требуют уточнения (10)'
        restored=select(reopened_window,'MULTI',1)
        assert restored.correction is None and len(restored.history)==2 and restored.reasons==('multiple_flights',)
        for tab in (0,1):
            reopened_window.tabs.setCurrentIndex(tab)
            for size in ((1280,820),(780,600)):
                reopened_window.showNormal(); reopened_window.resize(*size); app.processEvents(); QTest.qWait(30)
                assert reopened_window.windowHandle().isExposed()
                assert reopened_window.tables[tab].height()>reopened_window.centralWidget().height()/2
                assert (reopened_window.correct_button if tab==1 else reopened_window.undo_button).isVisible()
            reopened_window.showMaximized(); app.processEvents(); QTest.qWait(30)
            assert reopened_window.isMaximized()
        reopened_window.close()
    with CorrectionSession(editable) as reopened:
        assert entry(reopened,'MULTI').correction is None


def test_failure_keeps_values_and_cancel_does_not_write(window,app,monkeypatch):
    from max_logistics_collector.storage.flight_decisions import DecisionError
    w,session=window; row=select(w,'LOWER')
    d=make_dialog(w,row,session,w.load_projection)
    number=d.findChild(QComboBox,'flightNumber'); number.setEditText('0311ROVMOI1')
    reason=d.findChild(QLineEdit,'decisionReason'); reason.setText('Моя причина')
    def fail(*args): raise DecisionError('Сбой записи')
    monkeypatch.setattr(session,'apply',fail)
    d.show(); QTest.mouseClick(d.findChild(QPushButton,'confirmDecision'),Qt.MouseButton.LeftButton)
    assert d.isVisible() and d.findChild(QLabel,'decisionError').text()=='Сбой записи'
    assert number.currentText()=='0311ROVMOI1' and reason.text()=='Моя причина'
    assert w.tabs.tabText(0)=='Принятые (5)'
    d.reject()
    assert not session.store.flight_decision_snapshot()['history']


@pytest.mark.parametrize(('tail', 'visible'), [
    (' 2', True),
    (' 2.', True),
    (' 2.11', False),
    (' https://example.invalid?q=0811GOJ.MOI 3', False),
])
def test_spaced_suffix_visible_during_correction_and_exclusion(window, tail, visible):
    from tests.test_flight_corrections import reread

    w, session = window
    source = '0711GOJMOI1 0811GOJ.MOI' + tail
    reread(session, 'MULTI', source)
    w.load_projection(session.projection())
    row = select(w, 'MULTI')
    assert row.number_text == '0711GOJMOI1; 0811GOJ.MOI'
    assert row.fragments == ('0711GOJMOI1', '0811GOJ.MOI')
    assert 'multiple_flights' in row.reasons

    for exclude in (False, True):
        dialog = make_dialog(w, row, session, w.load_projection, exclude=exclude)
        dialog.show()
        quote = dialog.findChild(QLabel, 'candidateSourceQuote')
        if visible:
            assert quote.isVisible() and quote.text().endswith('0811GOJ.MOI 2')
        else:
            assert quote is None
        assert dialog.findChild(QTextEdit, 'originalText').toPlainText() == source
        if exclude:
            assert dialog.findChild(QLineEdit, 'candidateNumber').text() == row.number_text
        else:
            combo = dialog.findChild(QComboBox, 'flightNumber')
            assert [combo.itemData(i) for i in range(combo.count())] == ['0711GOJMOI1']
            assert combo.currentText() == ''
        dialog.reject()
    assert not entry(session, 'MULTI').history
    assert entry(session, 'MULTI').record.current_version.text == source
