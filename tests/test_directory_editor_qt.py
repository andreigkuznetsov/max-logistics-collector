"""Native Qt controls: actual keyboard input, mouse clicks and modal navigation."""
import sqlite3
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox,QLineEdit,QPushButton,QLabel,QCheckBox,QDateEdit
from tests.test_terminal_desktop import terminal_window,combo
from tests.test_terminal_structure import structure_copy,row
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,op
from tests.test_offline_desktop import app
from tests.test_correction_keyboard import type_text,modal_click
from tests.test_directory_editor import manage


def test_native_unknown_first_membership_and_compact_dialogs(terminal_window,tmp_path):
    w,s=terminal_window
    s.add_terminal(operation_key=op(),code='Z98',name='Unknown terminal',country_ref='BY')
    w.load_projection(s.projection())
    def directory(d):
        choose(d,'terminal','Z98');d.resize(820,520);QTest.qWait(50)
        assert d.grab().save(str(tmp_path/'directory-editor.png'))
        def first(a):
            assert a.findChild(QDateEdit,'membershipDate') is None
            combo(a,'membershipOrganization','region_direct');combo(a,'membershipRegion','BY1')
            type_text(a.findChild(QLineEdit,'directoryReason'),'First confirmed membership')
            a.resize(680,550);QTest.qWait(50)
            for name in ('membershipBefore','membershipAfter'):
                label=a.findChild(QLabel,name);assert label.height()>=label.heightForWidth(label.width())
            assert a.grab().save(str(tmp_path/'membership-editor.png'))
            click(a,'saveDirectory');assert not a.isVisible(),a.findChild(QLabel,'directoryError').text()
        modal_click(d.findChild(QPushButton,'correctMembership'),first)
        assert row(s,'Z98')['periods'][0]['start'] is None
        assert row(s,'Z98')['region_code']=='BY1';QTest.keyClick(d,Qt.Key.Key_Escape)
    modal_click(w.catalog_button,directory)


def click(d,name):QTest.mouseClick(d.findChild(QPushButton,name),Qt.MouseButton.LeftButton)


def choose(d,kind,code):
    combo(d,'directoryKind',kind);type_text(d.findChild(QLineEdit,'terminalSearch'),code)
    table=d.findChild(__import__('PySide6.QtWidgets',fromlist=['QTableWidget']).QTableWidget,'terminalTable')
    table.sortItems(1,Qt.SortOrder.DescendingOrder)
    for i in range(table.rowCount()):
        if table.item(i,0).data(Qt.ItemDataRole.UserRole)['code']==code:
            table.setCurrentCell(i,0);table.selectRow(i);return table.item(i,0).data(Qt.ItemDataRole.UserRole)
    raise AssertionError((kind,code,table.rowCount()))


def edit(d,name,parent=None,*,cancel=False):
    type_text(d.findChild(QLineEdit,'directoryName'),name)
    if parent:combo(d,'directoryParent',parent)
    type_text(d.findChild(QLineEdit,'directoryReason'),'Checked')
    if cancel:QTest.keyClick(d,Qt.Key.Key_Escape)
    else:
        click(d,'saveDirectory');assert not d.isVisible(),d.findChild(QLabel,'directoryError').text()


def test_native_add_edit_all_types_archive_restore_and_cancel(terminal_window):
    w,s=terminal_window;original=s.store.flight_decision_snapshot()
    def directory(d):
        for kind,code,parent in [('country','ZZ',None),('region','ZREG','ZZ'),('division','ZDIV','ZREG')]:
            combo(d,'directoryKind',kind)
            def add(a,code=code,parent=parent):
                type_text(a.findChild(QLineEdit,'directoryCode'),code);edit(a,'Name '+code,parent)
            modal_click(d.findChild(QPushButton,'addTerminal'),add)
            choose(d,kind,code)
            modal_click(d.findChild(QPushButton,'editDirectory'),lambda a,code=code:edit(a,'Edited '+code))
            before=s.directory()
            modal_click(d.findChild(QPushButton,'editDirectory'),lambda a:edit(a,'Cancelled',cancel=True))
            assert s.directory()==before
        combo(d,'directoryKind','terminal')
        def terminal(a):
            type_text(a.findChild(QComboBox,'terminalCode').lineEdit(),'Z99');type_text(a.findChild(QLineEdit,'terminalName'),'Native terminal')
            combo(a,'terminalCountry','ZZ');combo(a,'terminalOrganization','division');combo(a,'terminalRegion','ZREG');combo(a,'terminalDivision','ZDIV')
            click(a,'saveTerminal');assert not a.isVisible(),a.findChild(QLabel,'terminalError').text()
        modal_click(d.findChild(QPushButton,'addTerminal'),terminal)
        choose(d,'terminal','Z99');modal_click(d.findChild(QPushButton,'editDirectory'),lambda a:edit(a,'Edited Z99'))
        choose(d,'region','ZREG')
        def blocked(a):
            type_text(a.findChild(QLineEdit,'directoryReason'),'Checked');click(a,'saveDirectory')
            assert a.isVisible() and 'зависимости' in a.findChild(QLabel,'directoryError').text()
            QTest.keyClick(a,Qt.Key.Key_Escape)
        modal_click(d.findChild(QPushButton,'archiveDirectory'),blocked)
        choose(d,'terminal','Z99')
        def confirm(a):
            type_text(a.findChild(QLineEdit,'directoryReason'),'Checked');click(a,'saveDirectory');assert not a.isVisible()
        modal_click(d.findChild(QPushButton,'archiveDirectory'),confirm)
        table=d.findChild(__import__('PySide6.QtWidgets',fromlist=['QTableWidget']).QTableWidget,'terminalTable');assert table.rowCount()==0
        QTest.mouseClick(d.findChild(QCheckBox,'showArchived'),Qt.MouseButton.LeftButton)
        assert choose(d,'terminal','Z99')['archived'];assert not d.findChild(QPushButton,'editDirectory').isEnabled()
        modal_click(d.findChild(QPushButton,'archiveDirectory'),confirm);assert not choose(d,'terminal','Z99')['archived']
        d.resize(760,470);QTest.qWait(50);assert table.horizontalScrollBar().maximum()>0
        d.showMaximized();QTest.qWait(50);d.showNormal();QTest.keyClick(d,Qt.Key.Key_Escape)
    modal_click(w.catalog_button,directory)
    assert row(s,'Z99')['name']=='Edited Z99' and s.store.flight_decision_snapshot()==original


def test_native_transfer_correction_preview_and_history(terminal_window):
    w,s=terminal_window
    manage(s,'region','add','R-CORRECT',dict(name='Old corrected',country_ref='RU'))
    w.load_projection(s.projection())
    def directory(d):
        choose(d,'terminal','GOJ')
        def transfer(a):
            combo(a,'membershipCountry','BY');combo(a,'membershipOrganization','region_direct');combo(a,'membershipRegion','BY1')
            date=a.findChild(QDateEdit,'membershipDate');date.setFocus();date.setSelectedSection(QDateEdit.Section.DaySection);QTest.keyClicks(date,'07');QTest.keyClick(date,Qt.Key.Key_Tab)
            assert date.date().toString('yyyy-MM-dd')=='2026-11-07'
            assert 'BY1' in a.findChild(QLabel,'membershipAfter').text() and '07.11.2026' in a.findChild(QLabel,'membershipAfter').text()
            type_text(a.findChild(QLineEdit,'directoryReason'),'Transfer confirmed');click(a,'saveDirectory');assert not a.isVisible(),a.findChild(QLabel,'directoryError').text()
        modal_click(d.findChild(QPushButton,'transferMembership'),transfer)
        choose(d,'terminal','GOJ')
        def correct(a):
            assert a.findChild(QDateEdit,'membershipDate') is None
            combo(a,'membershipPeriod',1);combo(a,'membershipCountry','RU');combo(a,'membershipOrganization','region_direct');combo(a,'membershipRegion','R-CORRECT')
            type_text(a.findChild(QLineEdit,'directoryReason'),'Old error');click(a,'saveDirectory');assert not a.isVisible(),a.findChild(QLabel,'directoryError').text()
        modal_click(d.findChild(QPushButton,'correctMembership'),correct)
        choose(d,'terminal','GOJ')
        def history(h):
            from PySide6.QtWidgets import QTextEdit
            text=h.findChild(QTextEdit).toPlainText();assert 'Transfer confirmed' in text and 'Old error' in text
            assert 'R-CORRECT' in text and 'BY1' in text;QTest.keyClick(h,Qt.Key.Key_Escape)
        modal_click(d.findChild(QPushButton,'terminalDetailsButton'),history);QTest.keyClick(d,Qt.Key.Key_Escape)
    modal_click(w.catalog_button,directory)
    assert len(row(s,'GOJ')['periods'])==2


def test_native_validation_failure_retains_input_and_retry(terminal_window):
    w,s=terminal_window
    def directory(d):
        combo(d,'directoryKind','country')
        def add(a):
            type_text(a.findChild(QLineEdit,'directoryCode'),'ZZ');type_text(a.findChild(QLineEdit,'directoryName'),'Native failure')
            click(a,'saveDirectory');assert a.isVisible() and 'причин' in a.findChild(QLabel,'directoryError').text().lower()
            reason=a.findChild(QLineEdit,'directoryReason');type_text(reason,'x'*256);click(a,'saveDirectory');assert a.isVisible()
            assert a.findChild(QLabel,'directoryReasonCount').text()=='256 / 255'
            type_text(reason,'x'*255);db=s.store._connection
            db.set_authorizer(lambda action,name,*_:sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and name=='catalog_structure_events' else sqlite3.SQLITE_OK)
            try:click(a,'saveDirectory');assert a.isVisible()
            finally:db.set_authorizer(None)
            assert reason.text()=='x'*255 and a.findChild(QLineEdit,'directoryName').text()=='Native failure'
            assert all(c['code']!='ZZ' for c in s.directory()['countries'])
            click(a,'saveDirectory');assert not a.isVisible(),a.findChild(QLabel,'directoryError').text()
        modal_click(d.findChild(QPushButton,'addTerminal'),add);QTest.keyClick(d,Qt.Key.Key_Escape)
    modal_click(w.catalog_button,directory)
