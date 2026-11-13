"""Real Qt catalog/add events on isolated v9 copies; URLs mocked."""
import sqlite3
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt,QTimer
from PySide6.QtTest import QTest
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication,QDialog,QLineEdit,QComboBox,QPushButton,QLabel,QTableWidget
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_desktop import make_window
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,entry
from tests.test_offline_desktop import app
from tests.test_correction_keyboard import modal_click,type_text


@pytest.fixture
def terminal_window(app,directory_copy,monkeypatch):
    opened=[];monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or False)
    session=CorrectionSession(directory_copy);w=make_window(session.projection(),session);w.show();w.activateWindow()
    assert QTest.qWaitForWindowExposed(w,5000);app.processEvents();QTest.qWait(30)
    yield w,session,opened
    w.close();session.close();app.processEvents();assert not opened


def select(w,name):
    w.tabs.setCurrentIndex(1);w.search.setText(name)
    table=w.tables[1];table.sortItems(2,Qt.SortOrder.DescendingOrder)
    for row in range(table.rowCount()):
        if table.item(row,0).data(Qt.ItemDataRole.UserRole).key[-1]==name:
            table.setCurrentCell(row,0);table.selectRow(row)
            assert w.selected_entry().key[-1]==name
            return w.selected_entry()
    raise AssertionError(name)


def fill(d,*,code=None,name='Minsk',country='Belarus'):
    if code is not None:type_text(d.findChild(QComboBox,'terminalCode').lineEdit(),code)
    type_text(d.findChild(QLineEdit,'terminalName'),name)
    type_text(d.findChild(QComboBox,'terminalCountry').lineEdit(),country)


def test_source_unknown_add_country_reclassify_and_reopen(terminal_window,app,directory_copy):
    w,s,_=terminal_window;original=select(w,'MSQ')
    assert original.key[-1]=='MSQ' and w.add_terminal_button.isVisible()
    before=s.store.flight_decision_snapshot();baseline=[len(w.rows[i]) for i in range(3)]
    def cancel(d):
        assert d.findChild(QComboBox,'terminalCode').currentText()=='MSQ'
        fill(d);QTest.keyClick(d,Qt.Key.Key_Escape)
    modal_click(w.add_terminal_button,cancel)
    assert not s.directory()['operations'] and not s.directory()['countries']
    def save(d):
        assert d.findChild(QComboBox,'terminalCode').currentText()=='MSQ'
        assert d.findChild(QLineEdit,'terminalEffectiveFrom').text()==''
        fill(d);assert d.findChild(QLabel,'newCountryNote').isVisible()
        QTest.mouseClick(d.findChild(QPushButton,'saveTerminal'),Qt.MouseButton.LeftButton)
        assert not d.isVisible()
    modal_click(w.add_terminal_button,save)
    assert [len(w.rows[i]) for i in range(3)]==[baseline[0]+1,baseline[1]-1,baseline[2]]
    assert entry(s,'MSQ',True).organization_note.startswith('Историческая принадлежность не подтверждена')
    assert s.store.flight_decision_snapshot()==before
    def directory(d):
        query=d.findChild(QLineEdit,'terminalSearch');type_text(query,'msq')
        table=d.findChild(QTableWidget,'terminalTable');assert table.rowCount()==1
        assert table.item(0,0).text()=='MSQ' and table.item(0,2).text()=='Belarus'
        assert table.item(0,3).text()=='Неизвестна'
        type_text(query,'Minsk');assert table.rowCount()==1
        table.sortItems(1,Qt.SortOrder.DescendingOrder)
        for size in ((1150,720),(760,520)):
            d.showNormal();d.resize(*size);app.processEvents();QTest.qWait(30)
            assert table.isVisible() and d.findChild(QPushButton,'addTerminal').isVisible()
            assert table.horizontalScrollBar().isVisible()
        d.showMaximized();app.processEvents();assert d.isMaximized();d.reject()
    modal_click(w.catalog_button,directory)
    w.close();s.close()
    with CorrectionSession(directory_copy) as reopened:
        assert entry(reopened,'MSQ',True) and reopened.store.flight_decision_snapshot()==before
        row=next(r for r in reopened.directory()['entries'] if r['code']=='MSQ')
        assert row['country']=='Belarus' and row['region_code'] is row['effective_from'] is None


def test_catalog_add_invalid_duplicate_and_write_error_keep_input(terminal_window,app):
    w,s,_=terminal_window
    def catalog(d):
        def add(a):
            button=a.findChild(QPushButton,'saveTerminal');error=a.findChild(QLabel,'terminalError')
            QTest.mouseClick(button,Qt.MouseButton.LeftButton);assert error.text() and a.isVisible()
            fill(a,code='MSQQ');QTest.mouseClick(button,Qt.MouseButton.LeftButton);assert 'Код:' in error.text()
            fill(a,code='goj');QTest.mouseClick(button,Qt.MouseButton.LeftButton);assert 'уже существует' in error.text()
            fill(a,code='MSQ');db=s.store._connection
            def deny(action,arg,*_):return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and arg=='directory_terminals' else sqlite3.SQLITE_OK
            db.set_authorizer(deny)
            try:QTest.mouseClick(button,Qt.MouseButton.LeftButton)
            finally:db.set_authorizer(None)
            assert a.isVisible() and 'Не удалось' in error.text()
            assert a.findChild(QLineEdit,'terminalName').text()=='Minsk'
            assert a.findChild(QComboBox,'terminalCountry').currentText()=='Belarus'
            assert not s.directory()['countries'] and not s.directory()['operations']
            QTest.mouseClick(button,Qt.MouseButton.LeftButton);assert not a.isVisible()
        modal_click(d.findChild(QPushButton,'addTerminal'),add)
        assert any(r['code']=='MSQ' for r in s.directory()['entries']);d.reject()
    modal_click(w.catalog_button,catalog)


def test_two_unknown_explicit_choice_and_region_division(terminal_window,app):
    w,s,_=terminal_window;row=select(w,'BOTH_UNKNOWN')
    def add(d):
        code=d.findChild(QComboBox,'terminalCode')
        assert [code.itemText(i) for i in range(code.count())]==['MSQ','XYZ'] and code.currentText()==''
        code.setFocus();QTest.keyClick(code,Qt.Key.Key_Down);QTest.keyClick(code,Qt.Key.Key_Down)
        # The field remains editable: choose exactly one of the saved candidates.
        type_text(code.lineEdit(),'XYZ');fill(d,name='Example',country='Example country')
        mode=d.findChild(QComboBox,'terminalOrganization');mode.setCurrentIndex(mode.findData('division'))
        region=d.findChild(QComboBox,'terminalRegion');region.setCurrentIndex(region.findData('R'))
        division=d.findChild(QComboBox,'terminalDivision')
        assert division.findData('D1')>=0 and division.findData('D2')<0
        division.setCurrentIndex(division.findData('D1'))
        type_text(d.findChild(QLineEdit,'terminalEffectiveFrom'),'2026-11-08')
        QTest.mouseClick(d.findChild(QPushButton,'saveTerminal'),Qt.MouseButton.LeftButton)
        assert not d.isVisible()
    modal_click(w.add_terminal_button,add)
    assert entry(s,'BOTH_UNKNOWN').key==row.key and 'unknown_terminal' in entry(s,'BOTH_UNKNOWN').reasons
    item=next(r for r in s.directory()['entries'] if r['code']=='XYZ')
    assert item['division_code']=='D1' and item['effective_from']=='2026-11-08'


def test_direct_region_without_division_and_russian_country_paste(terminal_window,app):
    w,s,_=terminal_window;select(w,'MSQ')
    def paste(widget,value):
        QTest.mouseClick(widget,Qt.MouseButton.LeftButton)
        QTest.keyClick(widget,Qt.Key.Key_A,Qt.KeyboardModifier.ControlModifier)
        QApplication.clipboard().setText(value)
        QTest.keyClick(widget,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier)
    def add(d):
        paste(d.findChild(QLineEdit,'terminalName'),'Минск')
        paste(d.findChild(QComboBox,'terminalCountry').lineEdit(),'Беларусь')
        mode=d.findChild(QComboBox,'terminalOrganization');mode.setFocus();QTest.keyClick(mode,Qt.Key.Key_Down)
        assert mode.currentData()=='region_direct'
        region=d.findChild(QComboBox,'terminalRegion');region.setFocus();QTest.keyClick(region,Qt.Key.Key_Down)
        assert region.currentData()=='R'
        assert not d.findChild(QComboBox,'terminalDivision').isEnabled()
        assert d.findChild(QLineEdit,'terminalEffectiveFrom').text()==''
        QTest.mouseClick(d.findChild(QPushButton,'saveTerminal'),Qt.MouseButton.LeftButton)
        assert not d.isVisible()
    modal_click(w.add_terminal_button,add)
    row=next(r for r in s.directory()['entries'] if r['code']=='MSQ')
    assert row['name']=='Минск' and row['country']=='Беларусь'
    assert row['organization_state']=='region_direct' and row['division_code'] is row['effective_from'] is None
