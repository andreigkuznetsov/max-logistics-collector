"""Presentation-only native Qt regression; no database or external application."""
from dataclasses import replace
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialog,QDialogButtonBox,QLabel,QLineEdit,QTextEdit
from max_logistics_collector.offline_desktop import make_window
from max_logistics_collector.saved_flights import classify,SavedFlights
from tests.test_saved_flights import record
from tests.test_offline_desktop import app


def detail_projection(author):
    records=[record('0711GOJMOI1',identifier='ACCEPTED'),
             record('0711gojmoi1',identifier='CLARIFICATION'),
             record('0711gojmoi2',identifier='EXCLUDED')]
    for r in records:
        r.current_version.author_name=author
    raw=classify(records,{'GOJ','MOI'})
    clarification=replace(raw.clarification[0],
        reasons=('format','multiple_flights','unknown_terminal','date_window','date_context','source_unavailable'),
        decision_note='Синтетическая проверка: <полная причина> & исходные данные сохранены.')
    snapshot=dict(decision_id=1,kind='exclude',source_revision=1)
    event=dict(id=1,kind='exclude',reason='Синтетическое ручное исключение',
        source_revision=1,before=None,after=snapshot,basis=dict(raw_fragments=['0711gojmoi2']),
        recorded_at='2026-11-13T06:00:00.000000Z',actor='synthetic-user')
    excluded=replace(raw.clarification[1],reasons=(),exclusion=snapshot,history=(event,))
    return SavedFlights(raw.accepted,(clarification,),0,{},(excluded,))


@pytest.mark.parametrize('author',['Scorpion',None,''])
def test_detail_labels_on_all_tabs_with_full_reason_and_unknown_author(app,monkeypatch,author):
    opened=[]
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or False)
    view=detail_projection(author);before=repr(view)
    window=make_window(view);window.show();window.activateWindow()
    assert QTest.qWaitForWindowExposed(window,5000)
    app.processEvents();QTest.qWait(30)
    try:
        for index,expected in enumerate((view.accepted[0],view.clarification[0],view.excluded[0])):
            window.tabs.setCurrentIndex(index)
            table=window.tables[index];table.sortItems(2,Qt.SortOrder.DescendingOrder)
            table.setCurrentCell(0,0);table.setFocus();window.activateWindow();app.processEvents()
            errors=[];finished=[]
            def inspect():
                d=QApplication.activeModalWidget()
                try:
                    assert isinstance(d,QDialog)
                    date=d.findChild(QLabel,'messageTimestamp')
                    name=d.findChild(QLabel,'messageAuthor')
                    assert date.text()=='Дата сообщения: 2026-11-07 · 10:30'
                    assert name.text()=='Автор: '+(author or 'не установлен')
                    assert name is not date and name.geometry().top()>=date.geometry().bottom()
                    assert name.textFormat()==Qt.TextFormat.PlainText and name.wordWrap()
                    status=d.findChild(QLabel,'flightStatus')
                    assert status.textFormat()==Qt.TextFormat.PlainText
                    if index==1:
                        assert status.text().split('\n',1)[1]=='Причина уточнения: '+expected.reason_text
                        assert len(expected.reason_text)>350 and '<полная причина>' in status.text()
                        assert status.wordWrap() and status.height()>=status.heightForWidth(status.width())
                    else:
                        assert 'Причина уточнения:' not in status.text()
                        if index==2:assert 'Исключено вручную: '+expected.exclusion_reason in status.text()
                        else:assert 'Строгий номер проверен' in status.text()
                    assert d.findChild(QTextEdit,'fullText').toPlainText()==expected.record.current_version.text
                    assert d.findChild(QLineEdit,'sourceLink').text()==expected.link
                    close=d.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Close)
                    assert close.text()=='Закрыть' and close.isVisible()
                    QTest.mouseClick(close,Qt.MouseButton.LeftButton)
                    assert not d.isVisible();finished.append(True)
                except BaseException as e:
                    errors.append(e)
                finally:
                    if d is not None and d.isVisible():d.reject()
            QTimer.singleShot(60,inspect)
            QTest.keyClick(table,Qt.Key.Key_Return)
            assert not errors,errors
            assert finished==[True]
        assert repr(view)==before and not opened
    finally:
        window.close();app.processEvents()
