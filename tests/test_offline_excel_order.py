"""Accepted XLSX order is independent of input/UI order, with no row changes."""
from collections import Counter
from dataclasses import replace
import random
import pytest
from openpyxl import load_workbook
from max_logistics_collector.offline_excel import prepare_export,write_export
from tests.test_offline_excel import state,STAMP


# Deliberately unordered; tie records differ first by chat, not by DB id/source id.
CASES=(
    ('old-late','0711GOJMOI1','2026-11-09T00:01','TEST','old-late'),
    ('tie-b','0811GOJMOI1','2026-11-08T11:00','B','A'),
    ('newest','1011GOJMOI1','2026-11-10T07:00','TEST','newest'),
    ('old-middle','0711GOJMOI1','2026-11-08T08:00','TEST','old-middle'),
    ('new-time','0811GOJMOI1','2026-11-08T10:00','TEST','new-time'),
    ('tie-a','0811GOJMOI1','2026-11-08T11:00','A','Z'),
    ('old-early','0711GOJMOI1','2026-11-07T23:59','TEST','old-early'),
    ('new-day','0811GOJMOI1','2026-11-07T23:59','TEST','new-day'),
    ('date-only','0811GOJMOI1','2026-11-08','TEST','date-only'),
)
EXPECTED=['newest','new-day','new-time','tie-a','tie-b','date-only','old-early','old-middle','old-late']


def snapshot():
    s=state(tuple(number+' Описание' for _,number,*_ in CASES)+('0711gojmoi1',None))
    for record,(marker,_,clock,chat,identifier) in zip(s.messages,CASES):
        record.chat_id=chat;record.source_message_id=identifier
        record.current_version.message_time_value=clock
        record.current_version.message_time_precision='date' if marker=='date-only' else 'minute'
        record.current_version.author_name=marker
    return s


@pytest.mark.parametrize('mode',['original','reverse','rotate','shuffle'])
def test_accepted_order_and_repeat_are_independent_of_snapshot_order(tmp_path,mode):
    s=snapshot();items=list(s.messages)
    if mode=='reverse':items.reverse()
    elif mode=='rotate':items=items[4:]+items[:4]
    elif mode=='shuffle':random.Random(106).shuffle(items)
    s=replace(s,messages=tuple(items))
    b=prepare_export(s,ui_offset='+03:00',generated_at=STAMP)
    ui_order=[r.record.current_version.author_name for r in b.projection.accepted]
    assert ui_order==[r.current_version.author_name for r in items if r.current_version.author_name in EXPECTED]
    assert [row[14] for row in b.sheets['Принятые'][1:]]==EXPECTED
    assert (len(b.projection.accepted),len(b.projection.clarification),len(b.projection.excluded),b.projection.not_included)==(9,1,0,1)
    for suffix in ('first','repeat'):
        wb=load_workbook(write_export(b,tmp_path/(suffix+'.xlsx')))
        try:
            rows=list(wb['Принятые'].values)
            assert [r[14] for r in rows[1:]]==EXPECTED
            assert len(rows[0])==17 and len(rows)==10
            for row in rows[1:]:
                marker=row[14];case=next(c for c in CASES if c[0]==marker)
                assert row[1]==case[1] and row[15]==case[1]+' Описание'
                expected=next(r.link for r in b.projection.accepted if r.record.current_version.author_name==marker)
                assert wb['Принятые'].cell(rows.index(row)+1,17).hyperlink.target==expected
            if suffix=='first':first=rows
            else:assert rows==first
        finally:wb.close()
    repeated=prepare_export(s,ui_offset='+03:00',generated_at=STAMP)
    assert repeated.sheets==b.sheets


def test_only_accepted_rows_are_reordered_even_with_reversed_projection(tmp_path,monkeypatch):
    import max_logistics_collector.offline_excel as export
    s=snapshot();before=prepare_export(s,ui_offset='+03:00',generated_at=STAMP)
    reversed_projection=replace(before.projection,accepted=tuple(reversed(before.projection.accepted)))
    monkeypatch.setattr(export,'project_snapshot',lambda *a,**kw:reversed_projection)
    after=prepare_export(s,ui_offset='+03:00',generated_at=STAMP)
    assert after.projection is reversed_projection
    assert after.sheets==before.sheets
    assert Counter(after.sheets['Принятые'][1:])==Counter(before.sheets['Принятые'][1:])
