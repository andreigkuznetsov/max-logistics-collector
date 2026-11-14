"""Period still reaches the unchanged shared exporter through the parameter dialog."""
from datetime import date
from openpyxl import load_workbook
from max_logistics_collector.export_parameters import ExportParameters
from tests.test_export_parameters_qt import window,export_ui
from tests.test_offline_desktop import app

def test_dialog_period_export_ignores_search_and_keeps_full_ui(window,tmp_path):
    w,s,loads=window;w._export_parameters=ExportParameters(True,date(2026,11,7),date(2026,11,7))
    w.tabs.setCurrentIndex(1);w.search.setText('no-result')
    path=tmp_path/'period.xlsx';events=export_ui(w,path)
    assert len(events)==3
    wb=load_workbook(path)
    try:
        assert wb['Принятые'].max_row==3 and wb['Требуют уточнения'].max_row==2
        assert dict(wb['О выгрузке'].values)['Принятые за период']==2
    finally:wb.close()
    assert len(w.rows[0])==2 and w.search.text()=='no-result'
