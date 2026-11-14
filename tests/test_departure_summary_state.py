"""Period summary over real temporary SQLite and the existing manual journal."""
from datetime import date,timedelta
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_excel import prepare_export,write_export
from max_logistics_collector.storage import MessageObservation,TextReading
from tests.test_terminal_structure import structure_copy
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,entry,op
from tests.offline_fixture import key,SCOPE,NOW


def check(s,name):
    db=s.workspace/'messages.sqlite3';before=db.read_bytes()
    b=prepare_export(s.saved_snapshot(),period=(date(2026,11,7),date(2026,11,7)),ui_offset='+03:00')
    write_export(b,s.workspace/name)
    assert db.read_bytes()==before
    assert b.summary.total==len(b.sheets['Принятые'])-1==sum(r[2] for r in b.summary.groups)
    assert b.monthly.total==b.summary.total
    assert sum(sum(r[2]) for r in b.monthly.terminal_groups)==b.summary.total
    assert sum(sum(r[1]) for r in b.monthly.region_groups)==b.summary.total
    return b


def test_period_summary_correction_exclusion_undo_reopen_conflict_and_preservation(structure_copy):
    with CorrectionSession(structure_copy) as s:
        initial=check(s,'initial.xlsx').summary.total
        original=entry(s,'MSQ_LOWER');source=original.record.current_version.text
        s.apply(original,'0711GOJMSQ1','Подтверждено',op())
        assert check(s,'apply.xlsx').summary.total==initial+1
    with CorrectionSession(structure_copy) as s:
        assert entry(s,'MSQ_LOWER',True).record.current_version.text==source
        s.undo(entry(s,'MSQ_LOWER',True),'Отмена',op())
        assert check(s,'undo.xlsx').summary.total==initial
        original=entry(s,'MSQ_LOWER');s.exclude(original,'Не рейс',op())
        assert check(s,'exclude.xlsx').summary.total==initial
    with CorrectionSession(structure_copy) as s:
        excluded=next(r for r in s.projection().excluded if r.key[-1]=='MSQ_LOWER')
        s.undo_exclusion(excluded,'Вернуть',op());assert check(s,'undo-exclude.xlsx').summary.total==initial
        s.apply(entry(s,'MSQ_LOWER'),'0711GOJMSQ1','Подтвердить снова',op())
        run=s.store.start_run(SCOPE,'browser');s.store.observe(run,op(),MessageObservation(key('MSQ_LOWER'),NOW+timedelta(minutes=1),TextReading('complete','Изменённый исходный текст')));s.store.finish_run(run,'succeeded')
        assert check(s,'conflict.xlsx').summary.total==initial
        assert 'decision_stale' in entry(s,'MSQ_LOWER').reasons
