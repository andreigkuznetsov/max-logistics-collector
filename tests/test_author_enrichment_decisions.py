"""Confirmed author metadata keeps decisions; real source changes remain stale."""
from dataclasses import replace
from datetime import timedelta
import pytest

from tests.test_statistics_exclusions import statistics_copy, find, op
from tests.offline_fixture import key, SCOPE, NOW
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage import MessageObservation, TextReading, MessageTimeReading, AuthorReading
from max_logistics_collector.storage.flight_decisions import DecisionError


def seed(session):
    o=MessageObservation(key('AUTHOR-ENRICH'), NOW, TextReading('complete','0311rovmoi1'),
                         message_time=MessageTimeReading('09:10','2026-11-03T09:10','minute','+03:00'))
    run=session.store.start_run(SCOPE,'browser')
    session.store.observe(run,op(),o)
    session.store.finish_run(run,'succeeded')
    return o


def observe(session,o):
    run=session.store.start_run(SCOPE,'browser')
    result=session.store.observe(run,op(),o)
    session.store.finish_run(run,'succeeded')
    return result


@pytest.mark.parametrize('mode',['correction','exclusion','corrected_exclusion'])
def test_enrichment_repeat_unknown_reopen_and_undo_keep_manual_history(statistics_copy,mode):
    with CorrectionSession(statistics_copy) as s:
        original=seed(s)
        if mode!='exclusion':s.apply(find(s,'AUTHOR-ENRICH'),'0311ROVMOI1','Проверен номер',op())
        if mode!='correction':s.exclude(find(s,'AUTHOR-ENRICH'),'Служебный запрос',op())
        before=s.store.flight_decision_snapshot()['history'];old=find(s,'AUTHOR-ENRICH')
        enriched=replace(original,observed_at=NOW+timedelta(seconds=1),author=AuthorReading('SYNTHETIC-A','reply_panel'))
        assert observe(s,enriched).result=='updated'
        row=find(s,'AUTHOR-ENRICH')
        assert row.record.current_version.revision==2
        assert row.reasons==() and row.correction==old.correction and row.exclusion==old.exclusion
        assert row.number_text==old.number_text and row.record.current_version.last_content_change_detected_at is None
        assert s.store.flight_decision_snapshot()['history']==before
        assert observe(s,enriched).result=='no_change'
        assert observe(s,replace(enriched,author=None)).result=='no_change'
        assert find(s,'AUTHOR-ENRICH').record.current_version.author_name=='SYNTHETIC-A'
    with CorrectionSession(statistics_copy) as s:
        row=find(s,'AUTHOR-ENRICH');assert row.reasons==()
        if mode!='correction':
            with pytest.raises(DecisionError,match='уже исключено'):s.exclude(row,'Повтор',op())
            s.undo_exclusion(row,'Вернуть после проверки',op())
            row=find(s,'AUTHOR-ENRICH')
            if mode=='corrected_exclusion':assert row.accepted and row.number_text=='0311ROVMOI1'
        else:
            with pytest.raises(DecisionError,match='отмените'):s.apply(row,'0311ROVMOI2','Другое исправление',op())
        if mode!='exclusion':
            s.undo(row,'Снять исправление',op())
            assert find(s,'AUTHOR-ENRICH').correction is None
        assert s.store.flight_decision_snapshot()['history'][:len(before)]==before


@pytest.mark.parametrize('change',['text','time','availability','text_revert'])
def test_real_source_change_is_stale_even_after_author_fill(statistics_copy,change):
    from max_logistics_collector.storage import AvailabilityReading
    with CorrectionSession(statistics_copy) as s:
        o=seed(s);s.apply(find(s,'AUTHOR-ENRICH'),'0311ROVMOI1','Проверен номер',op())
        observe(s,replace(o,author=AuthorReading('SYNTHETIC-A','reply_panel')))
        changed=replace(o,text=TextReading('complete','0311ROVMOI2')) if change in ('text','text_revert') else replace(o,
            message_time=MessageTimeReading('09:10:01','2026-11-03T09:10:01','second','+03:00')) if change=='time' else replace(o,
            text=TextReading('absent'), message_time=None,
            availability=AvailabilityReading('deleted_confirmed',evidence='Synthetic deletion'))
        observe(s,changed)
        if change=='text_revert':observe(s,o)
        assert 'decision_stale' in find(s,'AUTHOR-ENRICH').reasons
