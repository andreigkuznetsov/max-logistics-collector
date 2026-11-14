"""The existing native Qt export route must publish the new forms too."""
from datetime import date
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from openpyxl import load_workbook
from max_logistics_collector.export_parameters import ExportParameters
from tests.test_export_parameters_qt import window,export_ui
from tests.test_offline_desktop import app


def test_real_qt_exports_monthly_forms_for_period_and_all_with_search(window,tmp_path,app,monkeypatch):
    w,s,loads=window
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda *_: (_ for _ in ()).throw(AssertionError('No MAX')))
    for enabled,leaf in ((True,'period.xlsx'),(False,'all.xlsx')):
        w._export_parameters=ExportParameters(enabled,date(2026,11,7),date(2026,11,7))
        w.tabs.setCurrentIndex(1);w.search.setText('nothing visible')
        for size in ((1180,740),(760,500)):
            w.resize(*size);app.processEvents();assert w.export_button.isVisible() and w.export_button.isEnabled()
        w.showMaximized();app.processEvents();w.showNormal();app.processEvents()
        path=tmp_path/leaf;events=export_ui(w,path)
        assert len(events)==3 and not any('Ошибка' in e for e in events)
        wb=load_workbook(path)
        try:
            assert wb['Принятые'].max_row==3 and wb['Требуют уточнения'].max_row==2
            assert wb['Терминалы по месяцам'].cell(5,3).value==2
            assert wb['Регионы отправления'].cell(5,2).value==2
            assert len(wb['Терминалы по месяцам']._charts)==len(wb['Регионы отправления']._charts)==1
            assert ('Весь сохранённый набор' in wb['Терминалы по месяцам'].cell(1,1).value)==(not enabled)
        finally:wb.close()
    assert len(loads)==2 and w.search.text()=='nothing visible'
