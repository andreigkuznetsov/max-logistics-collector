"""Summary navigation is independent of group count and viewport dimensions."""
from dataclasses import replace
from datetime import date
from openpyxl import load_workbook
import pytest
from max_logistics_collector.offline_excel import prepare_export,write_export
from max_logistics_collector.departure_summary import NAME
from max_logistics_collector.monthly_summary import TERMINALS,REGIONS
from tests.test_departure_summary import dated


@pytest.mark.parametrize('groups',[0,1,40])
def test_renamed_summary_and_only_first_row_frozen_on_all_report_sheets(tmp_path,groups):
    s=dated([date(2026,9,15)]*groups)
    for i,r in enumerate(s.messages[:groups]):
        code='A'+str(i).zfill(2);r.current_version.text='1509'+code+'MOI1'
        s.directory['entries'].append(dict(s.directory['entries'][0],code=code))
    s=replace(s,terminal_codes=s.terminal_codes|{'A'+str(i).zfill(2) for i in range(groups)})
    book=prepare_export(s,period=(date(2026,9,1),date(2026,11,14)))
    p=write_export(book,tmp_path/'view.xlsx');w=load_workbook(p)
    try:
        assert NAME=='Сводка по отправлениям' and 'Сводка отправления' not in w.sheetnames
        assert dict(w['О выгрузке'].values)['Лист «Сводка по отправлениям»'].startswith('Сводка и детализация')
        assert w[NAME].cell(1,1).value.startswith('Нарушения по терминалам отправления:')
        for name in (NAME,TERMINALS,REGIONS):
            ws=w[name];pane=ws.sheet_view.pane
            assert ws.freeze_panes=='A2'
            assert pane.ySplit==1 and not pane.xSplit and pane.state=='frozen'
            assert pane.topLeftCell=='A2' and pane.activePane=='bottomLeft'
            assert ws.row_dimensions[1].height>=38
            assert ws.cell(1,1).font.sz==16
        assert w[NAME].max_row-book.summary.detail_header==groups
        assert w[NAME].cell(5+groups,book.summary.count_column).value==groups
        if groups:
            chart=w[NAME]._charts[0]
            assert chart.series[0].val.numRef.f.startswith("'Сводка по отправлениям'!")
            assert chart.series[0].cat.multiLvlStrRef.f.startswith("'Сводка по отправлениям'!")
            assert w[NAME].cell(book.summary.detail_header+1,1).font.sz==11
    finally:w.close()
    # Reopen the persisted book: the source pane stays small without UI workarounds.
    again=load_workbook(p)
    try:assert all(again[n].freeze_panes=='A2' for n in (NAME,TERMINALS,REGIONS))
    finally:again.close()
