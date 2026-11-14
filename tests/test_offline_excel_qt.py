"""Actual Qt mouse/keyboard export, cancellation and overwrite/error feedback."""
import time
from pathlib import Path
import pytest
from openpyxl import load_workbook
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication,QFileDialog,QDialogButtonBox,QLineEdit,QMessageBox,QPushButton
from PySide6.QtTest import QTest
from max_logistics_collector.flight_corrections import CorrectionSession,project_snapshot
from max_logistics_collector.offline_desktop import make_window
from tests.test_terminal_structure import structure_copy
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable
from tests.test_offline_desktop import app
from tests.test_offline_excel import state


def save_via_ui(w,path,*,cancel=False,overwrite=True):
    seen=[];errors=[];chosen=[];start=time.monotonic();timer=QTimer()
    def tick():
        dialog=QApplication.activeModalWidget()
        try:
            if time.monotonic()-start>15:raise AssertionError('Timed out: '+repr(seen))
            if dialog and dialog.objectName()=='exportParameters':
                QTest.mouseClick(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok),Qt.MouseButton.LeftButton)
            elif dialog and dialog.objectName()=='excelSavedNotice':
                seen.append(dialog.windowTitle());QTest.mouseClick(dialog.findChild(QPushButton,'savedExcelOk'),Qt.MouseButton.LeftButton)
            elif isinstance(dialog,QFileDialog):
                if chosen:return
                chosen.append(True)
                if cancel:QTest.keyClick(dialog,Qt.Key.Key_Escape);return
                fields=dialog.findChildren(QLineEdit,'fileNameEdit');assert len(fields)==1,[x.objectName() for x in dialog.findChildren(QLineEdit)]
                editor=fields[0];QTest.mouseClick(editor,Qt.MouseButton.LeftButton);QTest.keyClick(editor,Qt.Key.Key_A,Qt.KeyboardModifier.ControlModifier)
                QApplication.clipboard().setText(str(path));QTest.keyClick(editor,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier)
                box=dialog.findChild(QDialogButtonBox);button=box.button(QDialogButtonBox.StandardButton.Save);assert button
                QTest.mouseClick(button,Qt.MouseButton.LeftButton)
            elif isinstance(dialog,QMessageBox):
                seen.append(dialog.windowTitle())
                button=dialog.button(QMessageBox.StandardButton.Yes if overwrite else QMessageBox.StandardButton.No) if dialog.windowTitle()=='Перезаписать файл?' else dialog.button(QMessageBox.StandardButton.Ok)
                assert button;QTest.mouseClick(button,Qt.MouseButton.LeftButton)
        except BaseException as exc:
            errors.append(exc)
            if dialog:dialog.reject()
            timer.stop()
    timer.timeout.connect(tick);timer.start(80)
    QTest.mouseClick(w.export_button,Qt.MouseButton.LeftButton);timer.stop()
    assert not errors,errors
    assert chosen and w.export_button.isEnabled()
    return seen


@pytest.fixture
def excel_window(app,structure_copy,monkeypatch):
    opened=[];monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or False)
    session=CorrectionSession(structure_copy);w=make_window(session.projection(),session);w.show();w.activateWindow();assert QTest.qWaitForWindowExposed(w,5000)
    from dataclasses import replace
    from max_logistics_collector.export_parameters import last_parameters
    w._export_parameters=replace(last_parameters(w),enabled=False)  # Explicit whole-set export.
    yield w,session
    w.close();session.close();app.processEvents();assert not opened


def test_native_save_ignores_tab_and_search_and_cancel_has_no_changes(excel_window,structure_copy):
    w,s=excel_window;database=structure_copy/'messages.sqlite3';before=(database.read_bytes(),database.stat().st_mtime_ns)
    w.tabs.setCurrentIndex(2);editor=w.search;QTest.mouseClick(editor,Qt.MouseButton.LeftButton);QTest.keyClicks(editor,'no-such-message')
    assert w.tables[2].rowCount()==0
    output=structure_copy/'all-rows.xlsx'
    assert save_via_ui(w,output,cancel=True)==[] and not output.exists()
    assert save_via_ui(w,output)==['Excel сохранён']
    wb=load_workbook(output)
    try:
        assert [wb[n].max_row-1 for n in wb.sheetnames[:3]]==[len(w.rows[i]) for i in range(3)]
        assert wb['Принятые'].max_row>1 and wb['Исключённые вручную'].max_row>1
    finally:wb.close()
    assert w.tabs.currentIndex()==2 and w.search.text()=='no-such-message' and w.tables[2].rowCount()==0
    assert (database.read_bytes(),database.stat().st_mtime_ns)==before


def test_native_overwrite_requires_yes_and_error_preserves_file(excel_window,structure_copy,monkeypatch):
    import max_logistics_collector.offline_excel as export
    w,s=excel_window;path=structure_copy/'overwrite.xlsx'
    assert save_via_ui(w,path)==['Excel сохранён'];before=path.read_bytes()
    assert save_via_ui(w,path,overwrite=False)==['Перезаписать файл?'] and path.read_bytes()==before
    assert save_via_ui(w,path)==['Перезаписать файл?','Excel сохранён']
    before=path.read_bytes()
    def fail(*a,**k):raise OSError('Injected file failure')
    with monkeypatch.context() as m:
        m.setattr(export,'_save',fail)
        assert save_via_ui(w,path)==['Перезаписать файл?','Excel не сохранён']
    assert path.read_bytes()==before


def test_native_readonly_window_export_uses_detached_common_projection(app,tmp_path,monkeypatch):
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda *_:pytest.fail('No MAX'))
    snapshot=state();w=make_window(project_snapshot(snapshot),directory=snapshot.directory,snapshot_loader=lambda:snapshot,ui_offset='+03:00',export_directory=tmp_path)
    w.show();w.activateWindow();assert QTest.qWaitForWindowExposed(w,5000)
    try:
        from dataclasses import replace
        from max_logistics_collector.export_parameters import last_parameters
        w._export_parameters=replace(last_parameters(w),enabled=False)
        path=tmp_path/'read-only.xlsx';assert save_via_ui(w,path)==['Excel сохранён']
        wb=load_workbook(path)
        try:assert wb['Принятые'].max_row-1==len(w.rows[0])
        finally:wb.close()
    finally:w.close()
