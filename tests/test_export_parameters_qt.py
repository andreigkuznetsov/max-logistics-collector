"""Actual Qt parameter/notice workflow; no real browser or Explorer."""
from datetime import date
from dataclasses import replace
import time
import pytest
from PySide6.QtCore import Qt,QDate,QTimer
from PySide6.QtWidgets import QApplication,QDialog,QDialogButtonBox,QFileDialog,QLineEdit,QMessageBox,QPushButton,QPlainTextEdit,QCheckBox,QDateEdit
from PySide6.QtTest import QTest
from PySide6.QtGui import QDesktopServices
from openpyxl import load_workbook
from max_logistics_collector.offline_desktop import make_window
from max_logistics_collector.flight_corrections import project_snapshot
from max_logistics_collector.export_parameters import make_parameters_dialog,last_parameters,ExportParameters
from max_logistics_collector.excel_dialog import make_saved_notice
from tests.test_offline_desktop import app
from tests.test_offline_excel import state

PERIOD='В выгруженном отчёте принятые нарушения и сводка по нарушениям будут показаны за выбранный период. Нарушения, требующие уточнения, и исключённые вручную нарушения будут показаны в полном объёме, без привязки к датам в фильтре'
ALL='В выгруженном отчёте принятые нарушения, сводка по нарушениям, нарушения, требующие уточнения, и исключённые вручную нарушения будут показаны в полном объёме, без привязки к датам в фильтре'

@pytest.fixture
def window(app,tmp_path,monkeypatch):
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda *_:pytest.fail('No browser/MAX'))
    s=state();loads=[]
    def loader():loads.append(True);return s
    w=make_window(project_snapshot(s),directory=s.directory,snapshot_loader=loader,export_directory=tmp_path)
    w.show();assert QTest.qWaitForWindowExposed(w,5000)
    yield w,s,loads
    w.close();app.processEvents()


def test_exact_explanations_activity_persistence_cancel_close_and_validation(window,app):
    w,s,loads=window
    assert w.findChild(QDateEdit) is None and w.findChild(QCheckBox,'reportPeriodEnabled') is None
    d=make_parameters_dialog(w);d.show();app.processEvents()
    try:
        today=QDate.currentDate();assert d.start.date()==today.addDays(-3) and d.end.date()==today
        assert d.enabled.isChecked() and d.explanation.text()==PERIOD and d.start.isEnabled() and d.end.isEnabled()
        d.resize(460,280);app.processEvents()
        assert d.explanation.height()>=d.explanation.heightForWidth(d.explanation.width())
        QTest.mouseClick(d.enabled,Qt.MouseButton.LeftButton)
        assert d.explanation.text()==ALL and not d.start.isEnabled() and not d.end.isEnabled()
        app.processEvents();assert d.explanation.height()>=d.explanation.heightForWidth(d.explanation.width())
        QTest.mouseClick(d.enabled,Qt.MouseButton.LeftButton)
        d.start.setDate(QDate(2026,11,7));d.end.setDate(QDate(2026,11,7))
        d.end.setCurrentSection(QDateEdit.Section.DaySection);QTest.keyClick(d.end,Qt.Key.Key_Up)
        QTest.mouseClick(d.buttons.button(QDialogButtonBox.StandardButton.Cancel),Qt.MouseButton.LeftButton)
        again=make_parameters_dialog(w);again.show();app.processEvents()
        assert again.start.date()==QDate(2026,11,7) and again.end.date()==QDate(2026,11,8)
        again.start.setDate(QDate(2026,11,9))
        QTest.mouseClick(again.buttons.button(QDialogButtonBox.StandardButton.Ok),Qt.MouseButton.LeftButton)
        assert again.isVisible() and 'позже' in again.error.text() and not loads
        assert again.start.date()==QDate(2026,11,9)
        QTest.mouseClick(again.enabled,Qt.MouseButton.LeftButton);again.close()
        third=make_parameters_dialog(w);third.show();app.processEvents()
        assert not third.enabled.isChecked() and third.start.date()==QDate(2026,11,9)
        QTest.mouseClick(third.buttons.button(QDialogButtonBox.StandardButton.Ok),Qt.MouseButton.LeftButton)
        assert third.result()==QDialog.DialogCode.Accepted and third.result_period is None
        third.close();again.close()
    finally:d.close()


def export_ui(w,path,*,cancel_parameters=False,cancel_save=False,notice_action='ok',notice_callback=None):
    events=[];errors=[];handled=set();timer=QTimer();started=time.monotonic()
    def tick():
        dialog=QApplication.activeModalWidget()
        try:
            if time.monotonic()-started>15:raise AssertionError(events)
            if dialog is None:return
            name=dialog.objectName()
            if name=='exportParameters':
                if name in handled:return
                handled.add(name);events.append(name)
                button=dialog.buttons.button(QDialogButtonBox.StandardButton.Cancel if cancel_parameters else QDialogButtonBox.StandardButton.Ok)
                QTest.mouseClick(button,Qt.MouseButton.LeftButton)
            elif isinstance(dialog,QFileDialog):
                if name in handled:return
                handled.add(name);events.append('file')
                if cancel_save:dialog.reject();return
                field=dialog.findChild(QLineEdit,'fileNameEdit');field.setFocus();QTest.keyClick(field,Qt.Key.Key_A,Qt.KeyboardModifier.ControlModifier)
                QApplication.clipboard().setText(str(path));QTest.keyClick(field,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier)
                QTest.mouseClick(dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save),Qt.MouseButton.LeftButton)
            elif name=='excelSavedNotice':
                if name in handled:return
                handled.add(name);events.append(dialog.findChild(QPlainTextEdit,'savedExcelText').toPlainText())
                if notice_callback:notice_callback(dialog)
                QTest.mouseClick(dialog.findChild(QPushButton,'revealSavedExcel' if notice_action=='reveal' else 'savedExcelOk'),Qt.MouseButton.LeftButton)
            elif isinstance(dialog,QMessageBox):
                events.append(dialog.windowTitle());dialog.button(QMessageBox.StandardButton.No if dialog.windowTitle()=='Перезаписать файл?' else QMessageBox.StandardButton.Ok).click()
        except BaseException as error:
            errors.append(error);timer.stop()
            if dialog:dialog.reject()
    timer.timeout.connect(tick);timer.start(50)
    QTest.mouseClick(w.export_button,Qt.MouseButton.LeftButton);timer.stop()
    assert not errors,errors
    assert w.export_button.isEnabled()
    return events


def test_real_cancel_both_stages_overwrite_and_completed_parameters(window,tmp_path):
    w,s,loads=window;p=tmp_path/'book.xlsx'
    w._export_parameters=ExportParameters(True,date(2026,11,7),date(2026,11,7))
    assert export_ui(w,p,cancel_parameters=True)==['exportParameters'] and not loads and not p.exists()
    assert export_ui(w,p,cancel_save=True)==['exportParameters','file'] and not loads and not p.exists()
    def change_preferences_after_save(dialog):
        w._export_parameters=ExportParameters(False,date(2001,1,1),date(2001,1,2))
    events=export_ui(w,p,notice_callback=change_preferences_after_save)
    expected='Книга сохранена:\n'+str(p)+'\n\nДанные по выгрузке:\nДаты рейса: с 07.11.2026 по 07.11.2026 включительно\nПринятые нарушения и общая сводка - по датам рейса\nНарушения на уточнении и исключенные нарушения - в полном объеме без привязки к датам рейса'
    assert events==['exportParameters','file',expected]
    before=(p.read_bytes(),p.stat().st_mtime_ns);count=len(loads)
    assert export_ui(w,p)==['exportParameters','file','Перезаписать файл?']
    assert before==(p.read_bytes(),p.stat().st_mtime_ns) and len(loads)==count
    allpath=tmp_path/'all.xlsx';events=export_ui(w,allpath)
    assert events[-1]=='Книга сохранена:\n'+str(allpath)+'\n\nДанные по выгрузке:\nДаты рейса: без ограничения\nВсе нарушения и общая сводка - в полном объеме'
    assert last_parameters(w).enabled is False

@pytest.mark.parametrize('period',[None,(date(2026,11,7),date(2026,11,7))])
def test_notice_long_path_compact_readability_and_exact_plain_text(window,app,period):
    w,_,_=window;path='C:/'+('Папка с пробелами/'*12)+'Книга.xlsx'
    d=make_saved_notice(w,path,period=period);d.resize(500,420);d.show();app.processEvents()
    try:
        text=d.findChild(QPlainTextEdit,'savedExcelText');raw=text.toPlainText()
        assert raw.startswith('Книга сохранена:\n'+path+'\n\nДанные по выгрузке:\n')
        assert '—' not in raw and '–' not in raw
        assert text.horizontalScrollBar().maximum()==0
        assert text.verticalScrollBar().maximum()==0
        assert text.isReadOnly() and d.findChild(QPushButton,'savedExcelOk').isDefault()
        QTest.keyClick(d,Qt.Key.Key_Escape);assert not d.isVisible() and not d.reveal_requested
    finally:d.close()
