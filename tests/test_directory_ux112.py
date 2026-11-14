"""Regressions for the concrete PR112 manual-acceptance defects."""
import sys
import pytest
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.terminal_catalog import CatalogError
from tests.test_directory_editor import manage
from tests.test_terminal_structure import structure_copy
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,op

EXPECTED='Нельзя архивировать: есть активные зависимости - регион TEST-REG, дивизион TEST-DIV, терминал Z99'


def acceptance_chain(s):
    manage(s,'country','add','ZZ',dict(name='Synthetic country'))
    manage(s,'region','add','TEST-REG',dict(name='Synthetic region',country_ref='ZZ'))
    manage(s,'division','add','TEST-DIV',dict(name='Synthetic division',region_code='TEST-REG'))
    s.add_terminal(operation_key=op(),code='Z99',name='Synthetic terminal',country_ref='ZZ',
        organization_state='division',region_code='TEST-REG',division_code='TEST-DIV')


def test_archive_country_lists_all_active_dependencies(structure_copy):
    with CorrectionSession(structure_copy) as s:
        acceptance_chain(s);before=s.directory()
        with pytest.raises(CatalogError) as caught:manage(s,'country','archive','ZZ')
        assert str(caught.value)==EXPECTED
        assert s.directory()==before


def test_dependencies_direct_indirect_periods_archive_and_no_duplicates(structure_copy):
    from copy import deepcopy
    from max_logistics_collector.storage.structure import state_at,_validate_state
    from max_logistics_collector.storage.directory_editor import dependencies
    with CorrectionSession(structure_copy) as s:
        acceptance_chain(s);before=s.directory();state=state_at(s.store)[0]
        original=state['terminals']['Z99']
        for code in ('C97','D98','E98','A98'):
            state['terminals'][code]=dict(deepcopy(original),code=code)
        direct=state['terminals']['C97'];direct['country_ref']=None;direct['source']='import'
        direct['periods'][0].update(organization_state='region_direct',division_code=None)
        future=state['terminals']['D98'];future['periods'][0]['end']='2026-11-20'
        future['periods'].append(dict(deepcopy(original['periods'][0]),id=2,start='2026-11-20'))
        expired=state['terminals']['E98'];expired['periods'][0]['end']='2026-11-10'
        expired['periods'].append(dict(id=2,start='2026-11-10',end=None,country_ref='BY',organization_state='region_direct',region_code='BY1',division_code=None))
        state['terminals']['A98']['archived']=True;_validate_state(state)
        result=dependencies(state,'country','ZZ','2026-11-14')
        assert result==['регион TEST-REG','дивизион TEST-DIV','терминал C97','терминал D98','терминал Z99']
        assert dependencies(state,'region','TEST-REG','2026-11-14')==result[1:]
        assert len(result)==len(set(result))
        historic=dependencies(state,'region','TEST-REG','2026-11-14',historical=True)
        assert 'терминал A98' in historic and 'терминал E98' in historic
        assert s.directory()==before


from PySide6.QtCore import Qt,QDeadlineTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox,QTableWidget,QLineEdit,QPushButton,QLabel,QCheckBox,QScrollArea,QStyle,QStyleOptionComboBox
from PySide6.QtGui import QPalette
from tests.test_terminal_desktop import terminal_window,combo
from tests.test_offline_desktop import app
from tests.test_correction_keyboard import modal_click,type_text


def select_first_with_mouse(d):
    table=d.findChild(QTableWidget,'terminalTable');assert table.rowCount()
    QTest.mouseClick(table.viewport(),Qt.MouseButton.LeftButton,pos=table.visualItemRect(table.item(0,0)).center())
    assert table.currentRow()>=0
    return table.item(table.currentRow(),0).data(Qt.ItemDataRole.UserRole)


def test_selected_other_kind_then_terminals_has_no_slot_error(terminal_window,monkeypatch):
    w,s=terminal_window;errors=[]
    monkeypatch.setattr(sys,'excepthook',lambda kind,error,tb:errors.append((kind.__name__,str(error))))
    def catalog(d):
        for origin in ('region','division','country'):
            combo(d,'directoryKind',origin);select_first_with_mouse(d)
            combo(d,'directoryKind','terminal')
        assert not errors,errors
        QTest.keyClick(d,Qt.Key.Key_Escape)
    modal_click(w.catalog_button,catalog)


def input_text(field,value):
    QTest.mouseClick(field,Qt.MouseButton.LeftButton);QTest.keyClick(field,Qt.Key.Key_A,Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(field,Qt.Key.Key_Backspace)
    if value:QTest.keyClicks(field,value)


def test_native_all_kind_transitions_selection_search_and_archive(terminal_window,monkeypatch):
    import itertools
    w,s=terminal_window;errors=[]
    manage(s,'region','add','GOJ',dict(name='Same code region',country_ref='RU'))
    manage(s,'division','add','GOJ',dict(name='Same code division',region_code='GOJ'))
    acceptance_chain(s)
    for entity,code in [('terminal','Z99'),('division','TEST-DIV'),('region','TEST-REG'),('country','ZZ')]:manage(s,entity,'archive',code)
    w.load_projection(s.projection());before=s.directory();decisions=s.store.flight_decision_snapshot()
    monkeypatch.setattr(sys,'excepthook',lambda kind,error,tb:errors.append((kind.__name__,str(error))))
    actions=('editDirectory','terminalDetailsButton','correctMembership','transferMembership','archiveDirectory')
    kinds=('terminal','country','region','division');keys=dict(terminal='GOJ',country='RU',region='GOJ',division='GOJ')
    def catalog(d):
        search=d.findChild(QLineEdit,'terminalSearch');table=d.findChild(QTableWidget,'terminalTable');toggle=d.findChild(QCheckBox,'showArchived')
        for show in (False,True):
            if toggle.isChecked()!=show:QTest.mouseClick(toggle,Qt.MouseButton.LeftButton)
            for origin,target,selected,query in itertools.product(kinds,kinds,(False,True),('all','matching','empty')):
                input_text(search,'');combo(d,'directoryKind',origin)
                input_text(search,'' if query=='all' else keys[origin] if query=='matching' else 'NO-SUCH-UX112')
                if selected and table.rowCount():select_first_with_mouse(d)
                else:table.clearSelection();table.setCurrentCell(-1,-1)
                combo(d,'directoryKind',target)
                assert table.property('directoryKind')==target
                for i in range(table.rowCount()):assert table.item(i,0).data(Qt.ItemDataRole.UserRole+1)==target
                if target!=origin or not selected or query=='empty':
                    assert not table.selectedItems()
                    assert all(not d.findChild(QPushButton,name).isEnabled() for name in actions)
                assert not errors,errors
        input_text(search,'')
        for entity,code in [('terminal','Z99'),('country','ZZ'),('region','TEST-REG'),('division','TEST-DIV')]:
            combo(d,'directoryKind',entity);input_text(search,code);record=select_first_with_mouse(d)
            assert record['archived'] and d.findChild(QPushButton,'archiveDirectory').text()=='Восстановить'
            assert d.findChild(QPushButton,'archiveDirectory').isEnabled() and d.findChild(QPushButton,'terminalDetailsButton').isEnabled()
            assert all(not d.findChild(QPushButton,name).isEnabled() for name in ('editDirectory','correctMembership','transferMembership'))
            input_text(search,'')
        for entity in kinds:
            combo(d,'directoryKind',entity);input_text(search,keys[entity]);select_first_with_mouse(d);table.sortItems(1,Qt.SortOrder.DescendingOrder)
            def edit(a,entity=entity):
                assert a.windowTitle().endswith({'terminal':'Терминал','country':'Страна','region':'Регион','division':'Дивизион'}[entity])
                assert a.findChild(QLineEdit,'directoryCode').text()==keys[entity];QTest.keyClick(a,Qt.Key.Key_Escape)
            modal_click(d.findChild(QPushButton,'editDirectory'),edit);input_text(search,'')
        QTest.keyClick(d,Qt.Key.Key_Escape)
    modal_click(w.catalog_button,catalog)
    assert s.directory()==before and s.store.flight_decision_snapshot()==decisions


def test_native_flow_heights_arrow_and_return_to_one_row(terminal_window,tmp_path):
    w,s=terminal_window
    def catalog(d):
        box=d.findChild(__import__('PySide6.QtWidgets',fromlist=['QWidget']).QWidget,'directoryActions')
        names=('addTerminal','editDirectory','terminalDetailsButton','correctMembership','transferMembership','archiveDirectory','closeDirectory')
        buttons=[d.findChild(QPushButton,name) for name in names]
        kind=d.findChild(QComboBox,'directoryKind');search=d.findChild(QLineEdit,'terminalSearch')
        for width in (1650,560,1650):
            d.resize(width,740);QTest.qWait(60)
            geometry=[b.geometry() for b in buttons];ys=[g.y() for g in geometry]
            assert all(b.height()==search.height()==kind.height() for b in buttons)
            assert kind.width()>=max(kind.fontMetrics().horizontalAdvance(kind.itemText(i)) for i in range(kind.count()))+30
            assert all(b.width()>=b.sizeHint().width() for b in buttons)
            if width==1650:assert len(set(ys))==1
            else:assert len(set(ys))>1
            assert [(g.y(),g.x()) for g in geometry]==sorted((g.y(),g.x()) for g in geometry)
            assert all(g.right()<box.width() and g.bottom()<box.height() for g in geometry)
            assert d.grab().save(str(tmp_path/('catalog-'+str(width)+'.png')))
        option=QStyleOptionComboBox();kind.initStyleOption(option)
        arrow=kind.style().subControlRect(QStyle.ComplexControl.CC_ComboBox,option,QStyle.SubControl.SC_ComboBoxArrow,kind)
        QTest.mouseClick(kind,Qt.MouseButton.LeftButton,pos=arrow.center())
        # The installed Windows style shows QRollEffect before exposing its list.
        # A separate standard-combo probe measured this phase at about 180ms.
        deadline=QDeadlineTimer(1000)
        while not kind.view().isVisible() and not deadline.hasExpired():QTest.qWait(10)
        assert kind.view().isVisible();QTest.keyClick(kind,Qt.Key.Key_Escape)
        d.showMaximized();QTest.qWait(50);d.showNormal();QTest.keyClick(d,Qt.Key.Key_Escape)
    modal_click(w.catalog_button,catalog)


def red_error(d,name='directoryError'):
    error=d.findChild(QLabel,name);assert error.text() and error.isVisible()
    assert error.palette().color(QPalette.ColorRole.WindowText).name()=='#b42318'
    assert not any(word in error.text().split() for word in ('country','region','division','terminal'))
    assert '—' not in error.text() and '–' not in error.text()
    return error


def test_native_errors_for_every_entity_action_and_clear(terminal_window,monkeypatch):
    from max_logistics_collector.directory_editor_desktop import make_edit_dialog,make_archive_dialog,make_membership_dialog
    from max_logistics_collector.terminal_desktop import make_add_dialog,make_entity_dialog
    from max_logistics_collector.directory_widgets import local_error
    w,s=terminal_window;acceptance_chain(s);w.load_projection(s.projection())
    d=s.directory();records={'country':dict(next(c for c in d['countries'] if c['ref']=='ZZ'),code='ZZ'),
        'region':d['regions']['TEST-REG'],'division':d['divisions']['TEST-DIV'],'terminal':next(t for t in d['entries'] if t['code']=='Z99')}
    baseline=s.directory();saved=[]
    for entity,row in records.items():
        for editing in (False,True):
            if entity=='terminal' and not editing:
                a=make_add_dialog(w,s,saved.append);button='saveTerminal';field='terminalName';error_name='terminalError'
            else:
                a=make_edit_dialog(w,s,saved.append,entity,row if editing else None);button='saveDirectory';field='directoryName';error_name='directoryError'
            a.show();QTest.qWait(20)
            if editing:input_text(a.findChild(QLineEdit,field),'')
            QTest.mouseClick(a.findChild(QPushButton,button),Qt.MouseButton.LeftButton);error=red_error(a,error_name)
            input_text(a.findChild(QLineEdit,field),'Fixed name');assert not error.text() and not error.isVisible()
            a.reject()
        for restoring in (False,True):
            a=make_archive_dialog(w,s,saved.append,entity,dict(row,archived=restoring));a.show();QTest.qWait(20)
            QTest.mouseClick(a.findChild(QPushButton,'saveDirectory'),Qt.MouseButton.LeftButton);error=red_error(a)
            input_text(a.findChild(QLineEdit,'directoryReason'),'Fixed reason');assert not error.text() and not error.isVisible();a.reject()
    terminal=next(r for r in s.directory()['entries'] if r['code']=='GOJ')
    for transfer in (False,True):
        a=make_membership_dialog(w,s,saved.append,terminal,transfer=transfer);a.show();QTest.qWait(20)
        QTest.mouseClick(a.findChild(QPushButton,'saveDirectory'),Qt.MouseButton.LeftButton);error=red_error(a)
        input_text(a.findChild(QLineEdit,'directoryReason'),'Fixed reason');assert not error.text();a.reject()
    # The three nested entity dialogs have their own error container too.
    state=dict(countries={r['ref']:r for r in d['countries']},regions=d['regions'],divisions=d['divisions'])
    for entity in ('country','region','division'):
        a=make_entity_dialog(w,entity,state,lambda *_:pytest.fail('No draft should be accepted'));a.show();QTest.qWait(20)
        QTest.mouseClick(a.findChild(QPushButton,'saveEntity'),Qt.MouseButton.LeftButton);error=red_error(a,'entityError')
        input_text(a.findChild(QLineEdit,'entityName'),'Fixed draft');assert not error.text();a.reject()
    assert local_error('country region division terminal')=='страна регион дивизион терминал'
    assert not saved and s.directory()==baseline


def test_native_full_dependency_error_scrolls_and_is_red(terminal_window,tmp_path):
    from max_logistics_collector.directory_editor_desktop import make_archive_dialog
    w,s=terminal_window;acceptance_chain(s)
    drafts=[dict(code='LONG-DIVISION-'+str(i).zfill(3),name='Synthetic '+str(i),region_code='TEST-REG') for i in range(30)]
    s.add_terminal(operation_key=op(),code='Z98',name='Extra terminal',country_ref='ZZ',drafts=dict(division=drafts))
    country=dict(next(c for c in s.directory()['countries'] if c['ref']=='ZZ'),code='ZZ');before=s.directory()
    a=make_archive_dialog(w,s,lambda *_:pytest.fail('Archive must be blocked'),'country',country);a.resize(560,460);a.show();QTest.qWait(30)
    input_text(a.findChild(QLineEdit,'directoryReason'),'Checked dependencies')
    QTest.mouseClick(a.findChild(QPushButton,'saveDirectory'),Qt.MouseButton.LeftButton);QTest.qWait(60)
    error=red_error(a);scroll=a.findChild(QScrollArea,'directoryErrorScroll')
    assert 'LONG-DIVISION-029' in error.text() and 'терминал Z99' in error.text()
    assert error.text().count('дивизион LONG-DIVISION-029')==1 and '...' not in error.text()
    assert error.toolTip()==error.text() and scroll.verticalScrollBar().maximum()>0
    QTest.keyClick(scroll.verticalScrollBar(),Qt.Key.Key_End);assert scroll.verticalScrollBar().value()==scroll.verticalScrollBar().maximum()
    assert a.grab().save(str(tmp_path/'full-dependencies.png'))
    a.reject();assert s.directory()==before


def test_native_real_restore_failures_are_red_and_atomic(terminal_window):
    import sqlite3
    from max_logistics_collector.directory_editor_desktop import make_archive_dialog
    w,s=terminal_window;acceptance_chain(s)
    for entity,code in [('terminal','Z99'),('division','TEST-DIV'),('region','TEST-REG'),('country','ZZ')]:manage(s,entity,'archive',code)
    d=s.directory();records={'country':dict(next(c for c in d['countries'] if c['ref']=='ZZ'),code='ZZ'),
        'region':d['regions']['TEST-REG'],'division':d['divisions']['TEST-DIV'],'terminal':next(t for t in d['entries'] if t['code']=='Z99')}
    before=s.directory();decisions=s.store.flight_decision_snapshot()
    for entity,row in records.items():
        a=make_archive_dialog(w,s,lambda *_:pytest.fail('Restore is not confirmed'),entity,row);a.show();QTest.qWait(20)
        input_text(a.findChild(QLineEdit,'directoryReason'),'Restore checked')
        db=s.store._connection
        if entity=='country':db.set_authorizer(lambda action,name,*_:sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and name=='catalog_structure_events' else sqlite3.SQLITE_OK)
        try:QTest.mouseClick(a.findChild(QPushButton,'saveDirectory'),Qt.MouseButton.LeftButton)
        finally:db.set_authorizer(None)
        error=red_error(a)
        if entity!='country':assert 'Архив' in error.text()
        assert a.findChild(QLineEdit,'directoryReason').text()=='Restore checked'
        input_text(a.findChild(QLineEdit,'directoryReason'),'Changed reason');assert not error.text();a.reject()
    assert s.directory()==before and s.store.flight_decision_snapshot()==decisions


def test_readonly_legacy_rows_do_not_enable_membership_actions(terminal_window,monkeypatch):
    from copy import deepcopy
    from max_logistics_collector.terminal_desktop import make_directory_dialog
    w,s=terminal_window;directory=deepcopy(s.directory());directory.pop('revision')
    for row in directory['entries']:row.pop('periods')
    errors=[];monkeypatch.setattr(sys,'excepthook',lambda kind,error,tb:errors.append((kind.__name__,str(error))))
    d=make_directory_dialog(w,None,lambda *_:pytest.fail('Read-only'),directory=directory);d.show();d.activateWindow()
    assert QTest.qWaitForWindowExposed(d,5000);select_first_with_mouse(d)
    assert d.findChild(QPushButton,'terminalDetailsButton').isEnabled()
    assert not d.findChild(QPushButton,'transferMembership').isVisible() and not errors
    d.reject()
