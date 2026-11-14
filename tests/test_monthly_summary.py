"""Independent count oracles over selected records; persisted chart source checks."""
from collections import Counter
from dataclasses import replace
from datetime import date
from uuid import uuid4
import pytest
from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from max_logistics_collector.offline_excel import prepare_export,write_export
from max_logistics_collector.monthly_summary import TERMINALS,REGIONS,UNKNOWN
from tests.test_departure_summary import dated


def check_book(snapshot,period,tmp_path):
    book=prepare_export(snapshot,period=period);m=book.monthly
    selected=[r for r in book.projection.accepted if period is None or period[0]<=r.flight_date<=period[1]]
    oracle=Counter((r.flight_date.year,r.flight_date.month) for r in selected)
    expected=tuple(oracle[d.year,d.month] for d in m.months)
    assert m.total==book.summary.total==len(book.sheets['Принятые'])-1==len(selected)
    assert sum(sum(g[2]) for g in m.terminal_groups)==sum(sum(g[1]) for g in m.region_groups)==len(selected)
    assert tuple(sum(g[2][i] for g in m.terminal_groups) for i in range(len(m.months)))==expected
    assert tuple(sum(g[1][i] for g in m.region_groups) for i in range(len(m.months)))==expected
    for name,totalrow,first in ((TERMINALS,m.terminal_total_row,m.terminal_month_column),(REGIONS,m.region_total_row,m.region_month_column)):
        rows=book.sheets[name]
        assert tuple(rows[totalrow-1][first-1:first-1+len(m.months)])==expected
        assert rows[totalrow-1][first-1+len(m.months)]==len(selected)
        for row in rows[4:totalrow-1]:assert sum(row[first-1:first-1+len(m.months)])==row[first-1+len(m.months)]
    path=tmp_path/(str(uuid4())+'.xlsx');write_export(book,path)
    wb=load_workbook(path)
    try:
        for name in (TERMINALS,REGIONS):
            ws=wb[name];assert len(ws._charts)==bool(selected)
            if not selected:continue
            chart=ws._charts[0];series=chart.series[0]
            def cells(ref):
                _,addr=ref.rsplit('!',1);a,b,c,d=range_boundaries(addr)
                return tuple(ws.cell(i,j).value for i in range(b,d+1) for j in range(a,c+1))
            if name==TERMINALS:
                assert cells(series.val.numRef.f)==expected
                assert cells(series.cat.numRef.f)==tuple(book.sheets[name][3][m.terminal_month_column-1:m.terminal_month_column-1+len(m.months)])
                assert chart.anchor._from.row>=m.terminal_total_row+1
                assert chart.series[0].smooth is False
                assert ws.page_setup.fitToHeight==1
            else:
                assert cells(series.val.numRef.f)==tuple(sorted((sum(g[1]) for g in m.region_groups),reverse=True))
                assert cells(series.cat.numRef.f)==tuple(g[0] for g in sorted(m.region_groups,key=lambda g:(-sum(g[1]),g[0])))
                assert chart.anchor._from.col>=m.period_columns+1
    finally:wb.close()
    return book


@pytest.mark.parametrize('start,end,count,months',[
    ('2026-11-07','2026-11-07',2,1),('2026-11-07','2026-11-12',3,1),
    ('2026-11-07','2027-02-02',5,4),('2026-12-01','2027-01-31',1,2),
    ('2028-04-01','2028-05-01',0,2)])
def test_days_partial_month_year_gap_empty_and_duplicate_messages(tmp_path,start,end,count,months):
    s=dated([date(2026,11,6),date(2026,11,7),date(2026,11,7),date(2026,11,12),date(2027,1,1),date(2027,2,2),date(2027,2,3)])
    b=check_book(s,(date.fromisoformat(start),date.fromisoformat(end)),tmp_path)
    assert b.monthly.total==count and len(b.monthly.months)==months
    if months==4:assert sum(g[2][1] for g in b.monthly.terminal_groups)==0
    # Message dates are +2 days; boundaries above must still use flight dates.
    assert len(b.sheets['Требуют уточнения'])==2


def test_all_set_axis_and_empty_no_invented_dates(tmp_path):
    b=check_book(dated([date(2025,12,31),date(2027,1,1)]),None,tmp_path)
    assert len(b.monthly.months)==14 and 'Весь сохранённый набор' in b.sheets[REGIONS][0][0]
    empty=check_book(dated([]),None,tmp_path)
    assert not empty.monthly.months and not empty.monthly.terminal_groups
    assert 'нет' in empty.sheets[REGIONS][1][0] and '2026' not in empty.sheets[REGIONS][0][0]


def test_historical_region_identity_equal_names_countries_and_unknown(tmp_path):
    s=dated([date(2026,11,7),date(2026,11,8),date(2026,11,8),date(2026,11,8)])
    s.directory['regions'].update(OLD=dict(code='OLD',name='Одинаковое имя',country_ref='RU'),
        NEW=dict(code='NEW',name='Одинаковое имя',country_ref='BY'))
    first=s.directory['entries'][0]
    first['periods']=[dict(id=1,start=None,end='2026-11-08',organization_state='region_direct',region_code='OLD',division_code=None),
        dict(id=2,start='2026-11-08',end=None,organization_state='region_direct',region_code='R',division_code=None)]
    for i,(code,area,country) in enumerate((('MSQ','NEW','Беларусь'),('AAA',None,'Россия')),2):
        s.directory['entries'].append(dict(first,code=code,name=code,country=country,country_ref='BY' if code=='MSQ' else 'RU',country_code='BY' if code=='MSQ' else 'RU',
            periods=[dict(id=1,start=None,end=None,organization_state='region_direct' if area else 'unknown',region_code=area,division_code=None)]))
        s.messages[i].current_version.text='0811'+code+'MOI1'
    s=replace(s,terminal_codes=s.terminal_codes|{'MSQ','AAA'})
    b=check_book(s,None,tmp_path);m=b.monthly
    assert len(m.terminal_groups)==4 and len(m.region_groups)==4
    assert {g[0] for g in m.region_groups}=={'Одинаковое имя (Россия)','Одинаковое имя (Беларусь)','Регион',UNKNOWN}
    assert len([g for g in m.terminal_groups if g[0]=='GOJ'])==2
    assert all(sum(g[1])==1 for g in m.region_groups)
    assert prepare_export(replace(s,messages=tuple(reversed(s.messages))),generated_at=b.generated_at).monthly==m


def test_all_groups_no_top_and_chart_numeric_values(tmp_path):
    s=dated([date(2026,11,7)]*25)
    for i,r in enumerate(s.messages[:-1]):
        code='A'+str(i).zfill(2);area='R'+str(i)
        r.current_version.text='0711'+code+'MOI1'
        s.directory['regions'][area]=dict(code=area,name='Регион '+str(i),country_ref='RU')
        s.directory['entries'].append(dict(s.directory['entries'][0],code=code,periods=[dict(id=1,start=None,end=None,organization_state='region_direct',region_code=area,division_code=None)]))
    s=replace(s,terminal_codes=s.terminal_codes|{'A'+str(i).zfill(2) for i in range(25)})
    b=check_book(s,None,tmp_path)
    assert len(b.monthly.region_groups)==len(b.monthly.terminal_groups)==25


def test_corrupt_new_chart_fails_before_publication(tmp_path,monkeypatch):
    import max_logistics_collector.monthly_summary as monthly
    target=tmp_path/'broken.xlsx';real=monthly.format_sheet
    def corrupt(ws,summary):
        real(ws,summary)
        if ws._charts:ws._charts[0].series[0].val.numRef.f="'Регионы отправления'!$B$1:$B$1"
    monkeypatch.setattr(monthly,'format_sheet',corrupt)
    with pytest.raises(ValueError,match='range mismatch'):write_export(prepare_export(dated([date(2026,11,7)])),target)
    assert not target.exists() and not list(tmp_path.glob('.excel-*'))


def test_frozen_legacy_region_code_is_independent_from_current_namespace(tmp_path):
    s=dated([date(2026,11,7),date(2026,11,7)])
    t=s.directory['entries'][0]
    s.directory['entries'].append(dict(t,code='Z99',source='manual',
        legacy_basis=dict(source_import_id=1,regions=dict(R=dict(name='Прежний регион',country_ref=None)),divisions={}),
        periods=[dict(id=1,start=None,end=None,organization_state='region_direct',region_code='R',division_code=None,legacy_basis=True)]))
    s.messages[1].current_version.text='0711Z99MOI1'
    s=replace(s,terminal_codes=s.terminal_codes|{'Z99'})
    b=check_book(s,None,tmp_path)
    assert {g[0] for g in b.monthly.region_groups}=={'Регион','Прежний регион'}
    assert all(sum(g[1])==1 for g in b.monthly.region_groups)


def test_long_names_literal_text_and_monthly_numeric_cells(tmp_path):
    from openpyxl.utils.escape import unescape
    s=dated([date(2026,11,7)])
    label='=Регион_x0041_ '+('Длинное название '*2300)
    s.directory['regions']['R']['name']=label
    b=prepare_export(s);p=write_export(b,tmp_path/'long.xlsx');w=load_workbook(p)
    try:
        ws=w[REGIONS];m=b.monthly
        assert ''.join(unescape(ws.cell(5,j).value or '') for j in range(1,m.region_month_column))==label
        assert ws.cell(5,m.region_month_column).value==1
        assert ws.cell(5,m.region_month_column).data_type=='n'
        assert all(c.data_type!='f' for row in ws for c in row)
        assert w[TERMINALS]._charts and ws._charts
    finally:w.close()
