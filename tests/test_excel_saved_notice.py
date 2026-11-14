"""Native Qt actions for dynamic names and post-save Explorer notification."""
from datetime import datetime
from pathlib import Path
import hashlib,re,time
import pytest
from openpyxl import load_workbook
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication,QFileDialog,QDialogButtonBox,QLineEdit,QMessageBox,QPushButton,QPlainTextEdit
from PySide6.QtTest import QTest
from max_logistics_collector.offline_desktop import make_window
from max_logistics_collector.flight_corrections import project_snapshot
from tests.test_offline_excel import state
from tests.test_offline_desktop import app


def run_export(window,*,path=None,action='ok',overwrite=False,cancel=False):
    result=dict(titles=[],finished=False);errors=[];selected=False;start=time.monotonic()
    timer=QTimer()
    def tick():
        nonlocal selected
        dialog=QApplication.activeModalWidget()
        try:
            if time.monotonic()-start>15:raise AssertionError('Qt timeout: '+repr(result['titles']))
            if dialog and dialog.objectName()=='exportParameters':
                QTest.mouseClick(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok),Qt.MouseButton.LeftButton)
            elif isinstance(dialog,QFileDialog):
                if selected:return
                selected=True
                fields=dialog.findChildren(QLineEdit,'fileNameEdit');assert len(fields)==1
                editor=fields[0];result['proposed']=editor.text();result['observed_at']=datetime.now().astimezone()
                if cancel:QTest.keyClick(dialog,Qt.Key.Key_Escape);return
                if path is not None:
                    QTest.mouseClick(editor,Qt.MouseButton.LeftButton);QTest.keyClick(editor,Qt.Key.Key_A,Qt.KeyboardModifier.ControlModifier)
                    QApplication.clipboard().setText(str(path));QTest.keyClick(editor,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier)
                result['path']=Path(dialog.directory().absolutePath())/editor.text()
                QTest.mouseClick(dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save),Qt.MouseButton.LeftButton)
            elif dialog and dialog.objectName()=='excelSavedNotice':
                result['titles'].append(dialog.windowTitle())
                saved=result['path'];result['saved_before_action']=(saved.read_bytes(),saved.stat().st_mtime_ns)
                dialog.finished.connect(lambda *_:result.update(finished=True))
                ok=dialog.findChild(QPushButton,'savedExcelOk');reveal=dialog.findChild(QPushButton,'revealSavedExcel')
                assert ok.text()=='ОК' and ok.isDefault() and reveal.text()=='Показать в папке'
                result['success_text']=dialog.findChild(QPlainTextEdit,'savedExcelText').toPlainText()
                QTest.mouseClick(reveal if action=='reveal' else ok,Qt.MouseButton.LeftButton)
            elif isinstance(dialog,QMessageBox):
                result['titles'].append(dialog.windowTitle())
                if dialog.windowTitle()=='Перезаписать файл?':
                    button=dialog.button(QMessageBox.StandardButton.Yes if overwrite else QMessageBox.StandardButton.No)
                else:
                    result['error_text']=dialog.text();button=dialog.button(QMessageBox.StandardButton.Ok)
                QTest.mouseClick(button,Qt.MouseButton.LeftButton)
        except BaseException as exc:
            errors.append(exc)
            if dialog:dialog.reject()
            timer.stop()
    timer.timeout.connect(tick);timer.start(60)
    QTest.mouseClick(window.export_button,Qt.MouseButton.LeftButton);timer.stop()
    assert not errors,errors
    assert selected and window.export_button.isEnabled()
    return result


@pytest.fixture
def notice_window(app,tmp_path,monkeypatch):
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda *_:pytest.fail('No MAX/browser/document'))
    s=state();w=make_window(project_snapshot(s),directory=s.directory,snapshot_loader=lambda:s,export_directory=tmp_path)
    w.show();w.activateWindow();assert QTest.qWaitForWindowExposed(w,5000)
    from dataclasses import replace
    from max_logistics_collector.export_parameters import last_parameters
    w._export_parameters=replace(last_parameters(w),enabled=False)
    yield w
    w.close();app.processEvents()


def assert_unchanged(result):
    path=result['path'];assert (path.read_bytes(),path.stat().st_mtime_ns)==result['saved_before_action']


def test_fresh_local_name_seconds_and_ok_only_closes(notice_window,monkeypatch):
    import max_logistics_collector.excel_dialog as ui
    calls=[];monkeypatch.setattr(ui,'reveal_file',lambda p:calls.append(p))
    before=datetime.now().astimezone().replace(tzinfo=None,microsecond=0)
    first=run_export(notice_window);QTest.qWait(1100);second=run_export(notice_window)
    assert first['proposed']!=second['proposed']
    for result in (first,second):
        assert re.fullmatch(r'\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_Статистика_некачественная_загрузка\.xlsx',result['proposed'])
        stamp=datetime.strptime(result['proposed'][:19],'%Y-%m-%d_%H-%M-%S')
        assert before<=stamp<=result['observed_at'].replace(tzinfo=None)
        assert not re.search(r'[<>:"/\\|?*]',result['proposed'])
        assert result['titles']==['Excel сохранён'] and result['finished']
        assert_unchanged(result)
    assert not calls


def test_colliding_suggestion_requires_confirmation_and_cancel_preserves_file(notice_window,monkeypatch):
    import max_logistics_collector.excel_dialog as ui
    first=run_export(notice_window);monkeypatch.setattr(ui,'suggested_name',lambda:first['proposed'])
    assert run_export(notice_window,cancel=True)['titles']==[]
    refused=run_export(notice_window);assert refused['titles']==['Перезаписать файл?']
    assert_unchanged(first)
    confirmed=run_export(notice_window,overwrite=True);assert confirmed['titles']==['Перезаписать файл?','Excel сохранён']


def test_reveal_closes_notice_and_uses_exact_cyrillic_path(notice_window,tmp_path,monkeypatch):
    import max_logistics_collector.excel_dialog as ui
    folder=tmp_path/'Папка с пробелами';folder.mkdir();path=folder/'Именно эта книга.xlsx';calls=[]
    # finished is observed independently on the UI thread, not by reading Qt from worker.
    finished=[]
    def tick():
        d=QApplication.activeModalWidget()
        if d and d.objectName()=='excelSavedNotice' and not d.property('observed'):
            d.setProperty('observed',True);d.finished.connect(lambda *_:finished.append(True))
    observer=QTimer();observer.timeout.connect(tick);observer.start(5)
    def reveal(p):
        assert finished
        calls.append(p)
    monkeypatch.setattr(ui,'reveal_file',reveal)
    try:result=run_export(notice_window,path=path,action='reveal')
    finally:observer.stop()
    assert result['titles']==['Excel сохранён'] and result['finished'] and calls==[path]
    assert_unchanged(result)


def test_reveal_error_is_separate_from_success_and_keeps_book(notice_window,tmp_path,monkeypatch):
    import max_logistics_collector.excel_dialog as ui
    path=tmp_path/'Книга с пробелами.xlsx'
    def fail(p):raise OSError('Injected Explorer failure')
    monkeypatch.setattr(ui,'reveal_file',fail)
    result=run_export(notice_window,path=path,action='reveal')
    assert result['titles']==['Excel сохранён','Не удалось открыть Проводник']
    assert 'Книга сохранена' in result['error_text'] and str(path) in result['error_text']
    assert_unchanged(result)
    wb=load_workbook(path)
    try:assert wb['Принятые'].max_row==3
    finally:wb.close()


def test_refresh_failure_still_offers_saved_file(notice_window,monkeypatch):
    def fail(*a,**kw):raise RuntimeError('Injected UI refresh failure')
    monkeypatch.setattr(notice_window,'load_projection',fail)
    result=run_export(notice_window)
    assert result['titles']==['Excel сохранён'] and 'Список не удалось обновить' in result['success_text']
    assert_unchanged(result)


def test_shell_work_runs_off_ui_thread_without_blocking_qt(notice_window,monkeypatch):
    import threading
    import max_logistics_collector.excel_dialog as ui
    main_thread=threading.get_ident();progress=dict(running=False,ticks=0)
    def reveal(p):
        assert threading.get_ident()!=main_thread
        progress['running']=True
        time.sleep(0.2)
        progress['running']=False
    monkeypatch.setattr(ui,'reveal_file',reveal)
    def tick():
        if progress['running']:progress['ticks']+=1
    timer=QTimer();timer.timeout.connect(tick);timer.start(10)
    try:result=run_export(notice_window,action='reveal')
    finally:timer.stop()
    assert result['titles']==['Excel сохранён'] and progress['ticks']>0
    assert_unchanged(result)
