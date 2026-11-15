"""Native visual checks for the shared button presentation; no business writes."""
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog,QVBoxLayout,QPushButton,QMessageBox
from tests.test_terminal_desktop import terminal_window
from tests.test_terminal_structure import structure_copy
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable
from tests.test_offline_desktop import app


def exposed(dialog):
    # Explicit primary-screen placement makes pointer-based hover observable on
    # the Windows multi-monitor test desktop; exposure alone is insufficient.
    dialog.move(100,100);dialog.show();dialog.raise_();dialog.activateWindow()
    assert QTest.qWaitForWindowExposed(dialog,5000)
    QTest.qWait(30)


def background(button):
    return button.grab().toImage().pixelColor(button.width()//2,5).name()


def test_native_button_states_and_keyboard_focus(terminal_window,tmp_path):
    w,s=terminal_window
    d=QDialog(w);d.setWindowTitle('Synthetic button states');layout=QVBoxLayout(d)
    first=QPushButton('Первая кнопка');second=QPushButton('Проверка состояния')
    layout.addWidget(first);layout.addWidget(second);exposed(d)
    first.setFocus();QTest.mouseMove(d,QPoint(1,1));QTest.qWait(30)
    assert background(second)=='#f4f4f4'
    QTest.mouseMove(second,second.rect().center());QTest.qWait(30)
    assert second.underMouse()
    assert background(second)=='#e6eef7'
    QTest.mousePress(second,Qt.MouseButton.LeftButton);QTest.qWait(20)
    assert background(second)=='#d6e4f3'
    assert d.grab().save(str(tmp_path/'buttons-pressed.png'))
    QTest.mouseRelease(second,Qt.MouseButton.LeftButton)
    second.setEnabled(False);QTest.qWait(20)
    assert background(second)=='#eeeeee'
    assert d.grab().save(str(tmp_path/'buttons-disabled.png'))
    second.setEnabled(True);QTest.mouseMove(d,QPoint(1,1));first.setFocus()
    QTest.keyClick(first,Qt.Key.Key_Tab);QTest.qWait(20)
    assert second.hasFocus()
    image=second.grab().toImage()
    assert image.pixelColor(1,second.height()//2).name()=='#2563eb'
    assert second.size()==second.sizeHint() or second.width()>=second.sizeHint().width()
    assert d.grab().save(str(tmp_path/'buttons-keyboard-focus.png'))
    # A rounded corner leaves the underlying window visible instead of painting
    # the rectangular border colour into the extreme corner.
    assert image.pixelColor(0,0).name() not in ('#a7acb3','#2563eb')
    d.reject()


def test_native_shared_style_in_existing_dialogs(terminal_window,tmp_path):
    from tests.test_about_qt import assert_native_window_icon
    from tests.test_control_sizes112 import check_controls
    from max_logistics_collector.terminal_desktop import make_directory_dialog,make_add_dialog,make_entity_dialog,make_terminal_details
    from max_logistics_collector.directory_editor_desktop import make_edit_dialog,make_archive_dialog,make_membership_dialog,make_entity_details
    from max_logistics_collector.export_parameters import make_parameters_dialog
    from max_logistics_collector.excel_dialog import make_saved_notice
    from max_logistics_collector.correction_dialog import make_dialog
    w,s=terminal_window;before=s.directory();decisions=s.store.flight_decision_snapshot()
    saved=lambda *_:pytest.fail('Visual checks must not save')
    row=next(r for r in before['entries'] if r['code']=='GOJ')
    records={'terminal':row,'country':before['countries'][0],
             'region':next(iter(before['regions'].values())),'division':next(iter(before['divisions'].values()))}
    state={'countries':{r['ref']:r for r in before['countries']},'regions':before['regions'],'divisions':before['divisions']}
    factories=[('directory',lambda:make_directory_dialog(w,s,saved)),
        ('add-terminal',lambda:make_add_dialog(w,s,saved)),
        ('terminal-details',lambda:make_terminal_details(w,row)),
        ('membership',lambda:make_membership_dialog(w,s,saved,row)),
        ('transfer',lambda:make_membership_dialog(w,s,saved,row,transfer=True)),
        ('parameters',lambda:make_parameters_dialog(w)),
        ('saved-notice',lambda:make_saved_notice(w,tmp_path/'Synthetic book.xlsx'))]
    for kind,record in records.items():
        factories.append(('edit-'+kind,lambda kind=kind,record=record:make_edit_dialog(w,s,saved,kind,record)))
        factories.append(('archive-'+kind,lambda kind=kind,record=record:make_archive_dialog(w,s,saved,kind,record)))
        factories.append(('restore-'+kind,lambda kind=kind,record=record:make_archive_dialog(w,s,saved,kind,dict(record,archived=True))))
        if kind!='terminal':
            factories.append(('add-'+kind,lambda kind=kind:make_edit_dialog(w,s,saved,kind)))
            factories.append(('nested-'+kind,lambda kind=kind:make_entity_dialog(w,kind,state,saved)))
            factories.append(('details-'+kind,lambda kind=kind,record=record:make_entity_details(w,before,kind,record)))
    entry=s.projection().clarification[0]
    factories.extend([('correction',lambda:make_dialog(w,entry,s,saved)),
        ('exclusion',lambda:make_dialog(w,entry,s,saved,exclude=True)),
        ('warning',lambda:QMessageBox(QMessageBox.Icon.Warning,'Проверка','Только визуальная проверка',QMessageBox.StandardButton.Ok,w))])
    for name,factory in factories:
        d=factory();exposed(d)
        assert d.windowIcon().cacheKey()==w.windowIcon().cacheKey()
        assert_native_window_icon(d)
        for width in (d.width(),560):
            d.resize(width,d.height());QTest.qWait(10)
            check_controls(d,36)
        buttons=[b for b in d.findChildren(QPushButton) if b.isVisible()]
        assert buttons,name
        QTest.mouseMove(d,QPoint(1,1));QTest.qWait(10)
        for button in buttons:
            # The inherited stylesheet must reach QDialogButtonBox buttons and
            # nested forms, without copying styles into each factory.
            assert background(button) in ('#f4f4f4','#eeeeee'),(name,button.text(),background(button))
            assert button.width()>=button.sizeHint().width(),(name,button.text())
        if name in ('directory','parameters','saved-notice','correction','warning'):
            assert d.grab().save(str(tmp_path/(name+'.png')))
        d.reject();d.deleteLater();QTest.qWait(5)
    for button in w.findChildren(QPushButton):
        if button.isVisible():assert background(button) in ('#f4f4f4','#eeeeee')
    assert s.directory()==before and s.store.flight_decision_snapshot()==decisions
