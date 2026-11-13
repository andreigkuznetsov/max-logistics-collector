"""Native Qt nested drafts, cancellation, identity and reclassification; no external app."""
import sqlite3
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt,QTimer
from PySide6.QtTest import QTest
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication,QLineEdit,QComboBox,QPushButton,QLabel,QTableWidget,QTextEdit
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_desktop import make_window
from tests.test_terminal_structure import structure_copy,row
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,entry
from tests.test_offline_desktop import app
from tests.test_correction_keyboard import modal_click,type_text


@pytest.fixture
def terminal_window(app,structure_copy,monkeypatch):
    opened=[];monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or False)
    s=CorrectionSession(structure_copy);w=make_window(s.projection(),s);w.show();w.activateWindow()
    assert QTest.qWaitForWindowExposed(w,5000);app.processEvents()
    yield w,s
    w.close();s.close();app.processEvents();assert not opened


def select(w,name,tab=1):
    w.tabs.setCurrentIndex(tab);w.search.setText(name);table=w.tables[tab];table.sortItems(2,Qt.SortOrder.DescendingOrder)
    for i in range(table.rowCount()):
        if table.item(i,0).data(Qt.ItemDataRole.UserRole).key[-1]==name:
            table.setCurrentCell(i,0);table.selectRow(i);return w.selected_entry()
    raise AssertionError(name)


def combo(d,name,value):
    c=d.findChild(QComboBox,name);index=c.findData(value);assert index>=0,(name,value)
    c.setFocus();QTest.keyClick(c,Qt.Key.Key_Home)
    for _ in range(index):QTest.keyClick(c,Qt.Key.Key_Down)
    assert c.currentData()==value


def nested(d,kind,code,name,parent=None,*,cancel=False):
    def answer(child):
        type_text(child.findChild(QLineEdit,'entityCode'),code);type_text(child.findChild(QLineEdit,'entityName'),name)
        if parent is not None:combo(child,'entityParent',parent)
        if cancel:QTest.keyClick(child,Qt.Key.Key_Escape)
        else:
            QTest.mouseClick(child.findChild(QPushButton,'saveEntity'),Qt.MouseButton.LeftButton)
            assert not child.isVisible(),child.findChild(QLabel,'entityError').text()
    modal_click(d.findChild(QPushButton,'add'+kind.title()),answer)


def test_native_nested_entities_cancel_then_atomic_save_reopen(terminal_window,structure_copy):
    w,s=terminal_window;before=s.directory();decisions=s.store.flight_decision_snapshot()
    def catalog(d):
        def cancelled(a):
            type_text(a.findChild(QComboBox,'terminalCode').lineEdit(),'Z99');type_text(a.findChild(QLineEdit,'terminalName'),'Nested terminal')
            nested(a,'country','ZZ','Synthetic country',cancel=True)
            assert a.findChild(QComboBox,'terminalCountry').findData('ZZ')<0
            nested(a,'country','ZZ','Synthetic country');assert a.findChild(QComboBox,'terminalCountry').currentData()=='ZZ'
            combo(a,'terminalOrganization','division')
            nested(a,'region','REGION-123','Synthetic region','ZZ',cancel=True)
            assert a.findChild(QComboBox,'terminalRegion').findData('REGION-123')<0
            nested(a,'region','REGION-123','Synthetic region','ZZ')
            nested(a,'division','DIV/456','Synthetic division','REGION-123',cancel=True)
            assert a.findChild(QComboBox,'terminalDivision').findData('DIV/456')<0
            nested(a,'division','DIV/456','Synthetic division','REGION-123')
            assert a.findChild(QLineEdit,'terminalName').text()=='Nested terminal'
            assert a.findChild(QComboBox,'terminalDivision').currentData()=='DIV/456'
            assert s.directory()==before  # all accepted children are still drafts
            QTest.keyClick(a,Qt.Key.Key_Escape)
        modal_click(d.findChild(QPushButton,'addTerminal'),cancelled);assert s.directory()==before
        def saved(a):
            type_text(a.findChild(QComboBox,'terminalCode').lineEdit(),'Z99');type_text(a.findChild(QLineEdit,'terminalName'),'Nested terminal')
            nested(a,'country','ZZ','Synthetic country');combo(a,'terminalOrganization','division')
            nested(a,'region','REGION-123','Synthetic region','ZZ');nested(a,'division','DIV/456','Synthetic division','REGION-123')
            assert a.findChild(QLineEdit,'terminalEffectiveFrom') is None
            QTest.mouseClick(a.findChild(QPushButton,'saveTerminal'),Qt.MouseButton.LeftButton);assert not a.isVisible(),a.findChild(QLabel,'terminalError').text()
        modal_click(d.findChild(QPushButton,'addTerminal'),saved);d.reject()
    modal_click(w.catalog_button,catalog)
    assert row(s,'Z99')['division_code']=='DIV/456' and s.store.flight_decision_snapshot()==decisions
    w.close();s.close()
    with CorrectionSession(structure_copy) as reopened:assert row(reopened,'Z99')['country_code']=='ZZ'


def test_source_unknown_validation_write_error_and_reclassification(terminal_window):
    w,s=terminal_window;selected=select(w,'BOTH_UNKNOWN');assert selected.key[-1]=='BOTH_UNKNOWN'
    old=s.store.flight_decision_snapshot();counts=[len(w.rows[i]) for i in range(3)]
    affected=[r.key for r in s.projection().clarification if 'XYZ' in r.number_text and r.reasons==('unknown_terminal',)]
    assert selected.key in affected
    def add(a):
        code=a.findChild(QComboBox,'terminalCode');assert code.currentText()=='XYZ'  # MSQ already known
        assert a.findChild(QTextEdit,'terminalSourceText').toPlainText()==selected.record.current_version.text
        button=a.findChild(QPushButton,'saveTerminal');error=a.findChild(QLabel,'terminalError')
        QTest.mouseClick(button,Qt.MouseButton.LeftButton);assert error.text() and a.isVisible()
        type_text(code.lineEdit(),'BADCODE');type_text(a.findChild(QLineEdit,'terminalName'),'Example');combo(a,'terminalCountry','BY')
        QTest.mouseClick(button,Qt.MouseButton.LeftButton);assert 'Код' in error.text()
        type_text(code.lineEdit(),'MSQ');QTest.mouseClick(button,Qt.MouseButton.LeftButton);assert 'уже существует' in error.text()
        type_text(code.lineEdit(),'XYZ');db=s.store._connection
        db.set_authorizer(lambda action,arg,*_:sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and arg=='catalog_structure_events' else sqlite3.SQLITE_OK)
        try:QTest.mouseClick(button,Qt.MouseButton.LeftButton)
        finally:db.set_authorizer(None)
        assert a.isVisible() and 'Не удалось' in error.text()
        assert code.lineEdit().text()=='XYZ' and a.findChild(QLineEdit,'terminalName').text()=='Example'
        assert 'XYZ' not in s.store.known_terminal_codes()
        QTest.mouseClick(button,Qt.MouseButton.LeftButton);assert not a.isVisible()
    modal_click(w.add_terminal_button,add)
    assert [len(w.rows[i]) for i in range(3)]==[counts[0]+len(affected),counts[1]-len(affected),counts[2]]
    assert entry(s,'BOTH_UNKNOWN',True).organization_note.startswith('Принадлежность не определена')
    assert s.store.flight_decision_snapshot()==old


def test_catalog_country_columns_search_sort_details_and_sizes(terminal_window,app):
    w,s=terminal_window
    def catalog(d):
        table=d.findChild(QTableWidget,'terminalTable');search=d.findChild(QLineEdit,'terminalSearch')
        assert table.columnCount()==6
        for query in ('msq','Минск'):
            # Clipboard paste represents the user's Unicode input on Windows.
            QTest.mouseClick(search,Qt.MouseButton.LeftButton);QTest.keyClick(search,Qt.Key.Key_A,Qt.KeyboardModifier.ControlModifier)
            QApplication.clipboard().setText(query);QTest.keyClick(search,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier)
            assert table.rowCount()==1 and table.item(0,0).text()=='MSQ'
        assert table.item(0,2).text()=='Беларусь (BY)' and table.item(0,3).text()=='Напрямую в регион'
        search.clear();table.sortItems(1,Qt.SortOrder.DescendingOrder)
        for i in range(table.rowCount()):
            if table.item(i,0).text()=='MSQ':table.setCurrentCell(i,0);table.selectRow(i);break
        def details(x):
            text=x.findChild(QTextEdit,'terminalDetailsText').toPlainText()
            assert text.startswith('MSQ — Минск') and 'Вся история' in text and 'BY1' in text
            x.reject()
        modal_click(d.findChild(QPushButton,'terminalDetailsButton'),details)
        for size in ((1150,720),(760,520)):
            d.showNormal();d.resize(*size);app.processEvents();QTest.qWait(30)
            assert d.findChild(QPushButton,'addTerminal').isVisible()
            if sum(table.columnWidth(i) for i in range(table.columnCount()))>table.viewport().width():assert table.horizontalScrollBar().isVisible()
            table.setColumnWidth(1,300);assert table.columnWidth(1)==300
        d.showMaximized();app.processEvents();assert d.isMaximized();d.reject()
    modal_click(w.catalog_button,catalog)


def test_directory_double_click_and_enter_open_one_correct_detail(terminal_window,app):
    w,s=terminal_window
    def catalog(d):
        query=d.findChild(QLineEdit,'terminalSearch');type_text(query,'msq');table=d.findChild(QTableWidget,'terminalTable')
        assert table.rowCount()==1;table.setCurrentCell(0,0);table.selectRow(0);table.setFocus()
        for action in ('double','enter'):
            errors=[];seen=[]
            def answer():
                detail=QApplication.activeModalWidget()
                try:
                    assert detail.objectName()=='terminalDetails'
                    assert detail.findChild(QTextEdit,'terminalDetailsText').toPlainText().startswith('MSQ — Минск');seen.append(True)
                except BaseException as exc:errors.append(exc)
                finally:detail.reject()
            timer=QTimer();timer.timeout.connect(answer);timer.start(100)
            if action=='double':
                position=table.visualItemRect(table.item(0,0)).center();QTest.mouseClick(table.viewport(),Qt.MouseButton.LeftButton,pos=position);QTest.mouseDClick(table.viewport(),Qt.MouseButton.LeftButton,pos=position)
            else:QTest.keyClick(table,Qt.Key.Key_Return)
            timer.stop();assert not errors and seen==[True]
        d.reject()
    modal_click(w.catalog_button,catalog)


def test_v10_typed_correction_reopen_undo(terminal_window,structure_copy,app):
    select_tab=select
    w,s=terminal_window
    # The fixture carries an old correction; undo it before exercising the unchanged editor on v10.
    from tests.test_flight_corrections import op
    s.undo(entry(s,'LOWER',True),'Prepare native v10 check',op());w.load_projection(s.projection())
    original=select_tab(w,'LOWER',1)
    def confirm(d):
        type_text(d.findChild(QComboBox,'flightNumber').lineEdit(),'0311ROVMOI1');type_text(d.findChild(QLineEdit,'decisionReason'),'Native v10 correction')
        QTest.mouseClick(d.findChild(QPushButton,'confirmDecision'),Qt.MouseButton.LeftButton);assert not d.isVisible()
    modal_click(w.correct_button,confirm)
    accepted=entry(s,'LOWER',True);assert accepted.number_text=='0311ROVMOI1' and accepted.record.current_version==original.record.current_version
    w.close();s.close()
    with CorrectionSession(structure_copy) as reopened:
        accepted=entry(reopened,'LOWER',True);assert accepted.correction
        other=make_window(reopened.projection(),reopened);other.show();other.activateWindow();assert QTest.qWaitForWindowExposed(other,5000)
        select_tab(other,'LOWER',0)
        def undo(d):
            type_text(d.findChild(QLineEdit,'decisionReason'),'Undo native v10 correction');QTest.mouseClick(d.findChild(QPushButton,'confirmDecision'),Qt.MouseButton.LeftButton);assert not d.isVisible()
        modal_click(other.undo_button,undo);assert entry(reopened,'LOWER').reasons==original.reasons;other.close()
    with CorrectionSession(structure_copy) as reopened:assert entry(reopened,'LOWER').history[-1]['kind']=='undo'


def test_two_unknown_codes_require_explicit_single_choice(terminal_window):
    from tests.offline_fixture import key,SCOPE,NOW
    from tests.test_flight_corrections import op
    from max_logistics_collector.storage import MessageObservation,TextReading,MessageTimeReading
    w,s=terminal_window;run=s.store.start_run(SCOPE,'browser')
    s.store.observe(run,op(),MessageObservation(key('TWO_CODES'),NOW,TextReading('complete','0711XYZUVW1'),message_time=MessageTimeReading('Synthetic','2026-11-07T10:00','minute','+03:00')));s.store.finish_run(run,'succeeded');w.load_projection(s.projection())
    select(w,'TWO_CODES')
    def add(a):
        code=a.findChild(QComboBox,'terminalCode');assert code.currentText()=='' and [code.itemText(i) for i in range(code.count())]==['XYZ','UVW']
        type_text(code.lineEdit(),'XYZ');type_text(a.findChild(QLineEdit,'terminalName'),'One of two');combo(a,'terminalCountry','BY')
        QTest.mouseClick(a.findChild(QPushButton,'saveTerminal'),Qt.MouseButton.LeftButton);assert not a.isVisible()
    modal_click(w.add_terminal_button,add)
    assert entry(s,'TWO_CODES').reasons==('unknown_terminal',) and 'UVW' not in s.store.known_terminal_codes()
