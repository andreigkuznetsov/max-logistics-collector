"""Seven persisted sheets and chart references over the new exclusion/undo paths."""
from collections import Counter
from datetime import date
from hashlib import sha256
from uuid import uuid4
import pytest
from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_excel import prepare_export,write_export
from max_logistics_collector.monthly_summary import TERMINALS,REGIONS
from max_logistics_collector.departure_summary import NAME as DEPARTURES
from tests.test_statistics_exclusions import statistics_copy,find,initial
from tests.test_flight_corrections import op


def export_checked(session,directory,expected_links,*,period=None):
    book=prepare_export(session.saved_snapshot(),period=period)
    path=write_export(book,directory/(str(uuid4())+'.xlsx'))
    wb=load_workbook(path)
    try:
        assert set(wb.sheetnames)=={'Принятые','Требуют уточнения','Исключённые вручную','О выгрузке',DEPARTURES,TERMINALS,REGIONS}
        assert {row[-1] for row in list(wb['Принятые'].values)[1:]}==expected_links
        n=len(expected_links);monthly=book.monthly;summary=book.summary
        assert n==summary.total==monthly.total
        assert sum(group[2] for group in summary.groups)==n
        metadata=dict(wb['О выгрузке'].values)
        assert metadata['Принятые за период']==n
        assert metadata['Принятые']==len(book.projection.accepted)
        assert metadata['Исключены вручную']==len(book.projection.excluded)
        assert len(list(wb['Требуют уточнения'].values))-1==len(book.projection.clarification)
        excluded={row[-1]:row for row in list(wb['Исключённые вручную'].values)[1:]}
        assert set(excluded)=={r.link for r in book.projection.excluded}
        for row in book.projection.excluded:
            assert excluded[row.link][3:6]==(row.record.current_version.text,row.number_text,row.exclusion_reason)
        selected=[r for r in book.projection.accepted if r.link in expected_links]
        months=Counter((r.flight_date.year,r.flight_date.month) for r in selected)
        totals=tuple(months[m.year,m.month] for m in monthly.months)
        assert tuple(sum(g[2][i] for g in monthly.terminal_groups) for i in range(len(monthly.months)))==totals
        assert tuple(sum(g[1][i] for g in monthly.region_groups) for i in range(len(monthly.months)))==totals
        details=list(wb[DEPARTURES].values)[summary.detail_header:]
        assert {row[-1] for row in details}==expected_links
        def cells(ws,reference):
            a,b,c,d=range_boundaries(reference.rsplit('!',1)[1])
            return tuple(ws.cell(i,j).value for i in range(b,d+1) for j in range(a,c+1))
        for name in (DEPARTURES,TERMINALS,REGIONS):
            ws=wb[name];assert len(ws._charts)==bool(n)
            if not n:continue
            values=cells(ws,ws._charts[0].series[0].val.numRef.f)
            if name==TERMINALS:assert values==totals
            elif name==REGIONS:assert values==tuple(sorted((sum(g[1]) for g in monthly.region_groups),reverse=True))
            else:assert values==tuple(group[2] for group in summary.groups)
        assert sum(sum(g[2]) for g in monthly.terminal_groups)==sum(sum(g[1]) for g in monthly.region_groups)==n
    finally:wb.close()
    return path,book


@pytest.mark.parametrize('case',['accepted','clarification','corrected'])
def test_new_workbooks_exclude_and_restore_without_mutating_earlier_books(statistics_copy,tmp_path,case):
    with CorrectionSession(statistics_copy) as session:
        original=initial(session,case)
        links={r.link for r in session.projection().accepted}
        old,_=export_checked(session,tmp_path,links);old_bytes=sha256(old.read_bytes()).hexdigest()
        session.exclude(original,'Сообщение не относится к некачественной загрузке',op())
        excluded,_=export_checked(session,tmp_path,links-{original.link})
        excluded_bytes=sha256(excluded.read_bytes()).hexdigest()
        session.undo_exclusion(find(session,original.key[-1]),'Возврат после проверки',op())
        export_checked(session,tmp_path,links)
        assert sha256(old.read_bytes()).hexdigest()==old_bytes
        assert sha256(excluded.read_bytes()).hexdigest()==excluded_bytes


def test_period_limits_only_accepted_and_summaries_not_exclusions_or_clarifications(statistics_copy,tmp_path):
    period=(date(2026,11,7),date(2026,11,7))
    with CorrectionSession(statistics_copy) as session:
        corrected=initial(session,'corrected');service=find(session,'SERVICE')
        expected={r.link for r in session.projection().accepted if period[0]<=r.flight_date<=period[1]}
        session.exclude(corrected,'Вне периода, но исключение выгружается полностью',op())
        session.exclude(service,'Служебный запрос внутри периода',op())
        _,book=export_checked(session,tmp_path,expected-{service.link},period=period)
        assert corrected.link in {row[-1] for row in book.sheets['Исключённые вручную'][1:]}
        assert find(session,'SPACE').link in {row[-1] for row in book.sheets['Требуют уточнения'][1:]}
        session.undo_exclusion(find(session,'LOWER'),'Вернуть исправленный номер',op())
        session.undo_exclusion(find(session,'SERVICE'),'Вернуть служебную запись',op())
        export_checked(session,tmp_path,expected,period=period)
        export_checked(session,tmp_path,set(),period=(date(2030,1,1),date(2030,1,2)))
