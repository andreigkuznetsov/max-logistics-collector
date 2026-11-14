"""Flight-period report and exact table/chart/detail parity, saved inputs only."""
from dataclasses import replace
from datetime import date,timedelta
from collections import Counter
import pytest
from openpyxl import load_workbook
from max_logistics_collector.offline_excel import prepare_export,write_export,ExportError
from max_logistics_collector.departure_summary import NAME,UNKNOWN
from tests.test_offline_excel import state


def dated(days):
    s=state(tuple(d.strftime('%d%m')+'GOJMOI1' for d in days)+('0711gojmoi1',))
    for i,(r,d) in enumerate(zip(s.messages,days)):
        r.current_version.message_time_value=(d+timedelta(days=2)).isoformat()+'T10:00'
        r.current_version.author_name=str(i)
    return s

@pytest.mark.parametrize('start,end,expected',[
    ('2026-10-31','2026-11-01',2),('2026-11-01','2026-11-01',1),
    ('2026-12-31','2027-01-01',2),('2026-01-01','2026-01-02',0)])
def test_inclusive_boundaries_flight_not_message_date_month_year_and_empty(tmp_path,start,end,expected):
    days=[date(2026,10,30),date(2026,10,31),date(2026,11,1),date(2026,11,2),date(2026,12,31),date(2027,1,1),date(2027,1,2)]
    s=dated(days);allbook=prepare_export(s)
    b=prepare_export(s,period=(date.fromisoformat(start),date.fromisoformat(end)))
    assert len(b.sheets['Принятые'])-1==b.summary.total==sum(g[2] for g in b.summary.groups)==expected
    assert b.projection==allbook.projection
    assert b.sheets['Требуют уточнения']==allbook.sheets['Требуют уточнения']
    assert dict(b.sheets['О выгрузке'])['Принятые']==7
    assert dict(b.sheets['О выгрузке'])['Принятые за период']==expected
    assert 'включительно' in dict(b.sheets['О выгрузке'])['Период по дате рейса']
    wb=load_workbook(write_export(b,tmp_path/'range.xlsx'))
    try:
        ws=wb[NAME];assert ws.cell(5+len(b.summary.groups),b.summary.count_column).value==expected
        assert ws.max_row-b.summary.detail_header==expected
        assert len(ws._charts)==bool(expected)
        if expected:
            chart=ws._charts[0];assert chart.anchor._from.row==3
            # Extents are EMU, row heights are points: chart ends above details.
            assert 3+chart.anchor.ext.cy/12700/24 < b.summary.detail_header-1
        else:assert 'Итого: 0' in ws.cell(2,1).value
    finally:wb.close()

@pytest.mark.parametrize('period',[(),(date(2026,11,2),date(2026,11,1)),('2026-11-01','2026-11-02'),(date(2026,11,1),None)])
def test_invalid_range_fails_before_build(period):
    with pytest.raises(ExportError):prepare_export(state(),period=period)


def test_duplicate_messages_groups_count_sort_unknown_stable_details_and_repeat(tmp_path):
    s=state(('0711GOJMOI1','0711GOJMOI1','0811MOIGOJ1','0711MOIGOJ2','0711gojmoi1'),unknown=True)
    s.messages[2].current_version.message_time_value='2026-11-09T08:00'
    s.messages[0].current_version.message_time_value='2026-11-07T11:00'
    s.messages[1].current_version.message_time_value='2026-11-07T10:00'
    p=(date(2026,11,7),date(2026,11,8));b=prepare_export(s,period=p)
    assert b.summary.groups==(('GOJ',UNKNOWN,2),('MOI','Регион',2))
    details=b.summary.rows[b.summary.detail_header:]
    assert [r[5] for r in details]==['Автор 3','Автор 2','Автор 4','Автор 1']
    assert len(details)==4 and [r[4] for r in details].count('0711GOJMOI1')==2
    again=prepare_export(replace(s,messages=tuple(reversed(s.messages))),period=p)
    assert again.summary==b.summary
    wb=load_workbook(write_export(b,tmp_path/'groups.xlsx'))
    try:
        ws=wb[NAME];series=ws._charts[0].series[0]
        assert series.val.numRef.f.endswith('$C$5:$C$6')
        assert series.cat.multiLvlStrRef.f.endswith('$A$5:$B$6')
        for n,r in enumerate(details,b.summary.detail_header+1):assert ws.cell(n,8).hyperlink.target==r[7]
    finally:wb.close()


def test_no_arbitrary_top_limit_and_historical_region_groups(tmp_path):
    s=dated([date(2026,11,7)]*35)
    for i,r in enumerate(s.messages[:-1]):
        code='A'+str(i).zfill(2);r.current_version.text='0711'+code+'MOI1'
        s.directory['entries'].append({**s.directory['entries'][0],'code':code})
    s=replace(s,terminal_codes=frozenset(['GOJ','MOI']+['A'+str(i).zfill(2) for i in range(35)]))
    b=prepare_export(s);assert len(b.summary.groups)==35 and b.summary.total==35
    wb=load_workbook(write_export(b,tmp_path/'allgroups.xlsx'))
    try:assert wb[NAME]._charts[0].series[0].val.numRef.f.endswith('$C$5:$C$39')
    finally:wb.close()


def test_same_code_in_distinct_historical_regions_is_not_misallocated(tmp_path):
    s=dated([date(2026,11,7),date(2026,11,8)])
    s.directory['regions']['OLD']=dict(code='OLD',name='Старый регион',country_ref='RU')
    s.directory['entries'][0]['periods']=[dict(id=1,start=None,end='2026-11-08',organization_state='region_direct',region_code='OLD',division_code=None),dict(id=2,start='2026-11-08',end=None,organization_state='region_direct',region_code='R',division_code=None)]
    b=prepare_export(s)
    assert b.summary.groups==(('GOJ','Регион',1),('GOJ','Старый регион',1))
    assert b.summary.total==2
    write_export(b,tmp_path/'transfer.xlsx')
