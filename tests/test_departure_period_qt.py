"""Real Qt export period controls; browser/Explorer launches are replaced."""
from datetime import date
import pytest
from openpyxl import load_workbook
from PySide6.QtCore import Qt,QDate,QTimer
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtTest import QTest
from PySide6.QtGui import QDesktopServices
from max_logistics_collector.offline_desktop import make_window
from max_logistics_collector.flight_corrections import project_snapshot
from tests.test_offline_desktop import app
from tests.test_offline_excel_qt import save_via_ui
from tests.test_departure_summary import dated


def test_real_period_controls_validation_before_file_picker_and_filter_independence(app,tmp_path,monkeypatch):
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda *_:pytest.fail('No external browser'))
    s=dated([date(2026,11,7),date(2026,11,8),date(2026,11,9)])
    loads=[]
    def loader():loads.append(True);return s
    w=make_window(project_snapshot(s),directory=s.directory,snapshot_loader=loader,export_directory=tmp_path)
    w.show();assert QTest.qWaitForWindowExposed(w,5000)
    try:
        today=QDate.currentDate()
        assert w.report_period()==(today.addDays(-3).toPython(),today.toPython())
        QTest.mouseClick(w.period_enabled,Qt.MouseButton.LeftButton)
        assert w.report_period() is None and not w.period_from.isEnabled()
        QTest.mouseClick(w.period_enabled,Qt.MouseButton.LeftButton)
        w.period_from.setDate(QDate(2026,11,7));w.period_to.setDate(QDate(2026,11,7))
        # Native keyboard changes the day section, not an export-only argument.
        w.period_to.setCurrentSection(w.period_to.Section.DaySection)
        QTest.keyClick(w.period_to,Qt.Key.Key_Up)
        assert w.report_period()==(date(2026,11,7),date(2026,11,8))
        w.tabs.setCurrentIndex(1);QTest.keyClicks(w.search,'no-result')
        w.tables[1].sortItems(2,Qt.SortOrder.DescendingOrder)
        path=tmp_path/'range.xlsx';assert save_via_ui(w,path)==['Excel сохранён']
        wb=load_workbook(path)
        try:
            assert wb['Принятые'].max_row==3
            assert wb['Требуют уточнения'].max_row==2
            assert dict(wb['О выгрузке'].values)['Принятые за период']==2
        finally:wb.close()
        assert len(w.rows[0])==3 and w.search.text()=='no-result'
        QTest.mouseClick(w.period_enabled,Qt.MouseButton.LeftButton)
        assert save_via_ui(w,tmp_path/'all.xlsx')==['Excel сохранён']
        wb=load_workbook(tmp_path/'all.xlsx');assert wb['Принятые'].max_row==4;wb.close()
        QTest.mouseClick(w.period_enabled,Qt.MouseButton.LeftButton)
        w.period_from.setDate(QDate(2026,11,9));w.period_to.setDate(QDate(2026,11,7))
        before=len(loads);seen=[];timer=QTimer()
        def close_error():
            d=QApplication.activeModalWidget()
            if isinstance(d,QMessageBox):seen.append((d.windowTitle(),d.text()));d.accept()
        timer.timeout.connect(close_error);timer.start(50)
        QTest.mouseClick(w.export_button,Qt.MouseButton.LeftButton);timer.stop()
        assert len(loads)==before and seen and seen[0][0]=='Некорректный период рейсов'
        assert 'позже' in seen[0][1] and w.period_from.date()==QDate(2026,11,9)
        assert w.export_button.isEnabled()
        for size in ((1280,820),(850,620)):
            w.resize(*size);app.processEvents();assert w.export_button.isVisible() and w.period_scope.isVisible()
        w.showMaximized();app.processEvents();assert w.period_to.isVisible()
    finally:w.close()
