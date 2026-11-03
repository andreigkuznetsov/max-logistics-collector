"""Принятые правила объединения: временные файловые БД, синтетические данные."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
import sqlite3

import pytest

from max_logistics_collector.storage import (
    AuthorReading, AvailabilityReading, IdempotencyConflictError, MessageKey,
    MessageObservation, MessageTimeReading, RunScope, SourceEditEvidence,
    StaleObservationError, StorageError, TextReading, open_store,
)

T = datetime(2030, 2, 1, tzinfo=UTC)
KEY = MessageKey('max', 'max_link', 'synthetic-chat', 'synthetic-message')


def observation(text='original', **fields):
    return MessageObservation(KEY, T, TextReading('complete', text), **fields)


def versions(store):
    cursor = store._connection.execute('SELECT * FROM message_versions ORDER BY message_id,revision')
    return [dict(zip((c[0] for c in cursor.description), row)) for row in cursor.fetchall()]


def snapshot(store):
    return {table: store._connection.execute(f'SELECT * FROM {table} ORDER BY 1,2').fetchall()
            for table in ('runs', 'messages', 'observations', 'message_versions', 'sqlite_sequence')}


@pytest.fixture
def store(tmp_path):
    with open_store(tmp_path / 'synthetic.db', create=True, clock=lambda: T + timedelta(days=1)) as opened:
        run = opened.start_run(RunScope('max', 'max_link', KEY.chat_id), 'browser')
        yield opened, run


def test_no_change_seen_and_history(store):
    opened, run = store
    first = opened.observe(run, 'first', observation())
    old_versions = versions(opened)
    later = replace(observation(), observed_at=T + timedelta(hours=1))
    result = opened.observe(run, 'later', later)
    assert (result.result, result.effective_revision, result.message_id) == ('no_change', 1, first.message_id)
    assert versions(opened) == old_versions
    assert opened._connection.execute('SELECT first_seen_at,last_seen_at,last_present_at FROM messages').fetchone() == (
        '2030-02-01T00:00:00.000000Z', '2030-02-01T01:00:00.000000Z', '2030-02-01T01:00:00.000000Z')
    assert opened._connection.execute('SELECT result,effective_revision FROM observations ORDER BY id').fetchall() == [
        ('inserted', 1), ('no_change', 1)]


def test_changed_text_versions_and_reopen(store, tmp_path):
    opened, run = store
    first = opened.observe(run, 'first', observation())
    original = versions(opened)[0]
    newer = replace(observation('  new\n🚚\x00 '), observed_at=T + timedelta(seconds=1))
    changed = opened.observe(run, 'change', newer)
    assert (changed.result, changed.effective_revision) == ('updated', 2)
    history = versions(opened)
    assert history[0] == original
    assert history[1]['text'] == newer.text.value
    assert history[1]['last_content_change_detected_at'] == '2030-02-01T00:00:01.000000Z'
    assert history[1]['last_source_edit_detected_at'] is None
    assert history[1]['created_by_observation_id'] == changed.observation_id
    assert history[1]['message_id'] == first.message_id
    assert opened._connection.execute('PRAGMA foreign_key_check').fetchall() == []
    before = snapshot(opened)
    opened.close()
    with open_store(tmp_path / 'synthetic.db') as reopened:
        assert snapshot(reopened) == before
        assert reopened.observe(run, 'change', newer) == changed
        assert snapshot(reopened) == before


def test_fill_unknown_fields_is_not_detected_edit(store):
    opened, run = store
    opened.observe(run, 'first', replace(observation(), text=TextReading('absent')))
    result = opened.observe(run, 'fill', observation('', author=AuthorReading('Автор', 'profile'),
        message_time=MessageTimeReading('январь', '2030-01-01', 'date')))
    current = versions(opened)[-1]
    assert (result.result, result.effective_revision) == ('updated', 2)
    assert (current['text'], current['author_name'], current['author_name_origin']) == ('', 'Автор', 'profile')
    assert current['message_time_precision'] == 'date' and current['message_time_zone'] is None
    assert current['last_content_change_detected_at'] is current['last_source_edit_detected_at'] is None


@pytest.mark.parametrize('text,reason', [(TextReading('absent'), None), (TextReading('partial', 'fragment'), None),
                                      (TextReading('complete', 'failed reading'), 'extraction_error')])
def test_incomplete_does_not_erase(store, text, reason):
    opened, run = store
    opened.observe(run, 'first', observation(author=AuthorReading('Автор', 'profile'),
                                          message_time=MessageTimeReading('12:00', '2030-01-01T12:00', 'minute')))
    before = versions(opened)
    result = opened.observe(run, 'partial', replace(observation(), text=text,
                                availability=AvailabilityReading('present', reason)))
    assert result.result == 'no_change'
    assert versions(opened) == before
    payload = json.loads(opened._connection.execute('SELECT payload_json FROM observations ORDER BY id DESC LIMIT 1').fetchone()[0])
    assert payload['text'] == {'state': text.state, 'value': text.value}


def test_full_empty_text_and_conflicting_author(store):
    opened, run = store
    opened.observe(run, 'first', observation(author=AuthorReading('Принятый', 'group_continuation')))
    result = opened.observe(run, 'new', observation('', author=AuthorReading('Другой', 'profile')))
    current = versions(opened)[-1]
    assert result.result == 'updated' and result.conflicts == ('author_name_conflict',)
    assert (current['text'], current['author_name'], current['author_name_origin']) == ('', 'Принятый', 'group_continuation')
    assert current['last_content_change_detected_at'] is not None
    payload = json.loads(opened._connection.execute('SELECT payload_json FROM observations WHERE id=?', (result.observation_id,)).fetchone()[0])
    assert payload['author'] == {'name': 'Другой', 'origin': 'profile'}


def test_same_author_new_origin_no_version(store):
    opened, run = store
    opened.observe(run, 'first', observation(author=AuthorReading('Автор', 'message_header')))
    before = versions(opened)
    result = opened.observe(run, 'same', observation(author=AuthorReading('Автор', 'profile')))
    assert result.result == 'no_change' and not result.conflicts
    assert versions(opened) == before


TIME = {'unknown': MessageTimeReading('вчера'),
        'date': MessageTimeReading('дата', '2030-01-01', 'date'),
        'minute': MessageTimeReading('минута', '2030-01-01T12:34', 'minute'),
        'second': MessageTimeReading('секунда', '2030-01-01T12:34:56', 'second')}


# Литеральная таблица 1 и строка ?→?, C=false таблицы 3 из database.md.
@pytest.mark.parametrize('old,new,accepted,diagnostic', [
    ('unknown','unknown',False,None), ('unknown','date',True,None),
    ('unknown','minute',True,None), ('unknown','second',True,None),
    ('date','unknown',False,None), ('date','date',False,'message_time_ambiguous'),
    ('date','minute',False,'message_time_ambiguous'), ('date','second',False,'message_time_ambiguous'),
    ('minute','unknown',False,None), ('minute','date',False,None),
    ('minute','minute',False,'message_time_ambiguous'), ('minute','second',False,'message_time_ambiguous'),
    ('second','unknown',False,None), ('second','date',False,None),
    ('second','minute',False,None), ('second','second',False,'message_time_ambiguous'),
])
def test_all_precision_pairs_default_context(store, old, new, accepted, diagnostic):
    opened, run = store
    opened.observe(run, 'first', observation(message_time=TIME[old]))
    result = opened.observe(run, 'next', observation(message_time=TIME[new]))
    assert result.result == ('updated' if accepted else 'no_change')
    assert result.conflicts == ((diagnostic,) if diagnostic else ())
    current = versions(opened)[-1]
    expected = TIME[new if accepted else old]
    assert (current['message_time_raw'],current['message_time_value'],current['message_time_precision']) == (
        expected.raw, expected.value, expected.precision)


@pytest.mark.parametrize('old_zone,new_zone,relation,context,accepted,diagnostic', [
    ('+03:00','+03:00','L',False,False,None), ('+03:00','+03:00','E',False,False,None),
    ('+03:00','+03:00','H',False,True,None), ('+03:00',None,'L',False,False,None),
    ('+03:00',None,'E',True,False,'message_time_ambiguous'),
    ('+03:00',None,'H',True,False,'message_time_ambiguous'),
    (None,'+03:00','L',True,False,None), (None,'+03:00','E',True,True,None),
    (None,'+03:00','H',True,True,None), (None,'+03:00','E',False,False,'message_time_ambiguous'),
    (None,'+03:00','H',False,False,'message_time_ambiguous'), (None,None,'L',True,False,None),
    (None,None,'E',True,False,None), (None,None,'H',True,True,None),
    ('+03:00','+04:00','H',True,False,'message_time_conflict'),
])
def test_zone_context_table(store, old_zone,new_zone,relation,context,accepted,diagnostic):
    opened, run = store
    old = replace(TIME['minute'], zone=old_zone)
    new = replace(TIME[{'L':'date','E':'minute','H':'second'}[relation]],
                  zone=None if relation=='L' else new_zone, same_context_confirmed=context)
    # Для L с новым известным поясом нужна minute против second, не date+offset.
    if relation == 'L':
        old = replace(TIME['second'], zone=old_zone)
        new = replace(TIME['minute'], zone=new_zone, same_context_confirmed=context)
    opened.observe(run, 'first', observation(message_time=old))
    result = opened.observe(run, 'new', observation(message_time=new))
    assert result.result == ('updated' if accepted else 'no_change')
    assert result.conflicts == ((diagnostic,) if diagnostic else ())
    expected = new if accepted else old
    current=versions(opened)[-1]
    assert tuple(current['message_time_'+field] for field in ('raw','value','precision','zone')) == (
        expected.raw,expected.value,expected.precision,expected.zone)


@pytest.mark.parametrize('new_time,conflict', [
    (MessageTimeReading('неоднозначно', '2030-01-01T12:34:56', 'second'), 'message_time_ambiguous'),
    (MessageTimeReading('другая дата', '2030-01-02T12:34', 'minute', '+03:00'), 'message_time_conflict'),
])
def test_time_conflict_does_not_cancel_text_or_replace_raw(store, new_time, conflict):
    opened, run = store
    old = MessageTimeReading('принято', '2030-01-01T12:34', 'minute', '+03:00')
    opened.observe(run,'first',observation(message_time=old))
    result = opened.observe(run,'new',observation('changed',message_time=new_time))
    assert result.result == 'updated' and result.conflicts == (conflict,)
    assert versions(opened)[-1]['text'] == 'changed'
    assert versions(opened)[-1]['message_time_raw'] == 'принято'


def test_stale_equal_times_per_message_and_old_publication(store):
    opened, run = store
    first = observation(message_time=MessageTimeReading('месяц назад','2029-12-01','date'))
    inserted = opened.observe(run,'first',first)
    later = replace(observation('new'), observed_at=T+timedelta(hours=1))
    opened.observe(run,'later',later)
    before=snapshot(opened)
    with pytest.raises(StaleObservationError):
        opened.observe(run,'stale',first)
    assert snapshot(opened)==before
    assert opened.observe(run,'first',first)==inserted
    assert snapshot(opened)==before
    equal=opened.observe(run,'equal',replace(later,text=TextReading('complete','equal-time edit')))
    assert equal.effective_revision==3
    another=replace(first,key=replace(KEY,source_message_id='another'),observed_at=T-timedelta(days=1))
    assert opened.observe(run,'another',another).result=='inserted'


@pytest.mark.parametrize('change', [False,True])
def test_retry_updated_and_no_change_after_newer_and_finish(store, change):
    opened,run=store
    opened.observe(run,'first',observation())
    next_observation=observation('changed' if change else 'original')
    result=opened.observe(run,'next',next_observation)
    assert result.result==('updated' if change else 'no_change')
    opened.observe(run,'newest',replace(observation('newest'),observed_at=T+timedelta(hours=1)))
    opened.finish_run(run,'succeeded')
    before=snapshot(opened)
    assert opened.observe(run,'next',next_observation)==result
    with pytest.raises(IdempotencyConflictError):
        opened.observe(run,'next',replace(next_observation,text=TextReading('complete','conflict')))
    assert snapshot(opened)==before


@pytest.mark.parametrize('phase,changed', [
    ('observation',False),('seen',False),('commit',False),
    ('observation',True),('version',True),('seen',True),('commit',True),
])
def test_update_error_rollback_and_reuse(store, phase, changed):
    opened,run=store
    opened.observe(run,'first',observation())
    before=snapshot(opened)
    event,table={'observation':('INSERT','observations'),'version':('INSERT','message_versions'),
                 'seen':('UPDATE','messages'),'commit':('INSERT','observations')}[phase]
    action=('UPDATE observations SET effective_revision=999 WHERE id=NEW.id;'
            if phase=='commit' else "SELECT RAISE(FAIL,'synthetic');")
    opened._connection.execute(f'CREATE TRIGGER synthetic_failure AFTER {event} ON {table} BEGIN {action} END')
    new=replace(observation('changed' if changed else 'original'),observed_at=T+timedelta(seconds=1))
    with pytest.raises(StorageError) as caught:
        opened.observe(run,'new',new)
    if phase=='commit':
        assert caught.value.__cause__.sqlite_errorcode==sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY
    assert snapshot(opened)==before
    assert not opened._connection.in_transaction
    opened._connection.execute('DROP TRIGGER synthetic_failure')
    result=opened.observe(run,'new',new)
    assert result.result==('updated' if changed else 'no_change')
    assert opened._connection.execute('PRAGMA foreign_key_check').fetchall()==[]


def test_raw_only_changes_stay_in_observation_even_when_text_changes(store):
    opened,run=store
    time=MessageTimeReading('old format','2030-01-01T12:34','minute','+03:00')
    opened.observe(run,'first',observation(message_time=time))
    different=replace(time,raw='new format')
    assert opened.observe(run,'same',observation(message_time=different)).result=='no_change'
    assert opened.observe(run,'changed',observation('changed',message_time=different)).result=='updated'
    assert versions(opened)[-1]['message_time_raw']=='old format'
    payload=json.loads(opened._connection.execute('SELECT payload_json FROM observations ORDER BY id DESC LIMIT 1').fetchone()[0])
    assert payload['message_time']['raw']=='new format'


def test_availability_not_deletion_and_reappearance(store):
    opened,run=store
    opened.observe(run,'first',observation())
    first=versions(opened)[0]
    def check(key,state,expected_result,expected_availability,hours):
        reading=replace(observation(),observed_at=T+timedelta(hours=hours),text=TextReading('absent'),
                        availability=AvailabilityReading(state,'synthetic reason','synthetic explicit evidence'))
        result=opened.observe(run,key,reading)
        assert result.result==expected_result
        assert versions(opened)[-1]['availability']==expected_availability
        assert versions(opened)[-1]['text']=='original'
    check('missing','not_in_selection','no_change','present',1)
    check('cannot-open','unavailable','updated','unavailable',2)
    check('still-unavailable','unavailable','no_change','unavailable',3)
    check('explicit-delete','deleted_confirmed','updated','deleted_confirmed',4)
    check('network-error','unavailable','no_change','deleted_confirmed',5)
    assert opened._connection.execute('SELECT last_present_at,last_seen_at FROM messages').fetchone()==(
        '2030-02-01T00:00:00.000000Z','2030-02-01T05:00:00.000000Z')
    reappeared=opened.observe(run,'reappeared',replace(observation(),observed_at=T+timedelta(hours=6)))
    assert reappeared.result=='updated' and reappeared.message_id==first['message_id']
    assert versions(opened)[0]==first
    assert [v['availability'] for v in versions(opened)]==['present','unavailable','deleted_confirmed','present']


def test_source_edit_events_history_scope_and_unknown_edit_time(store):
    opened,run=store
    edit_time=MessageTimeReading('known edit time','2030-01-01T12:00','minute')
    edit_a=SourceEditEvidence('a','synthetic explicit edit A',edit_time)
    opened.observe(run,'first',observation())
    detected=opened.observe(run,'edit-a',observation(source_edit=edit_a))
    assert detected.result=='updated'
    a_version=versions(opened)[-1]
    assert a_version['last_content_change_detected_at'] is None
    other_run=opened.start_run(RunScope('max','max_link',KEY.chat_id),'bot')
    same=opened.observe(other_run,'same-event',replace(observation(source_edit=edit_a),observed_at=T+timedelta(hours=1)))
    assert same.result=='no_change' and not same.conflicts
    assert versions(opened)[-1]==a_version
    event_b=replace(observation(source_edit=SourceEditEvidence('b','synthetic B')),observed_at=T+timedelta(hours=2))
    assert opened.observe(run,'edit-b',event_b).result=='updated'
    latest=versions(opened)[-1]
    assert latest['source_edit_event_key']=='b'
    assert latest['source_edited_at_value']==edit_time.value
    # Старый ключ ищется по истории, а не только по последней версии.
    old_event=replace(observation(source_edit=edit_a),observed_at=T+timedelta(hours=3))
    assert opened.observe(run,'old-event',old_event).result=='no_change'
    assert versions(opened)[-1]==latest
    conflicting=replace(old_event,text=TextReading('complete','new text'),
                        source_edit=replace(edit_a,raw='contradiction'))
    result=opened.observe(run,'conflicting-event',conflicting)
    assert result.result=='updated' and result.conflicts==('source_edit_evidence_conflict',)
    assert versions(opened)[-1]['text']=='new text'
    assert versions(opened)[-1]['source_edit_event_key']=='b'
    unkeyed=replace(conflicting,source_edit=SourceEditEvidence(None,'synthetic unkeyed'))
    result=opened.observe(run,'unkeyed',unkeyed)
    assert result.result=='no_change' and result.conflicts==('source_edit_unkeyed',)
    # Ключ события другого сообщения не участвует в дедупликации.
    other=replace(observation(source_edit=edit_a),key=replace(KEY,source_message_id='other'))
    assert opened.observe(run,'other-message',other).result=='inserted'


@pytest.mark.parametrize('changed_text', [False, True])
@pytest.mark.parametrize('next_time', [None, MessageTimeReading('synthetic unknown time'),
    MessageTimeReading('synthetic new known time', '2030-01-31T13:00', 'minute', '+04:00')],
    ids=['absent', 'unknown', 'known'])
def test_new_edit_preserves_last_known_time_and_original_payload(store, changed_text, next_time):
    opened, run = store
    known = MessageTimeReading('synthetic original time', '2030-01-30T12:34:56', 'second', '+03:00')
    first = observation(source_edit=SourceEditEvidence('event-a', 'synthetic A', known))
    initial = opened.observe(run, 'first', first)
    previous = snapshot(opened)
    later = replace(observation('changed' if changed_text else 'original'),
                    observed_at=T + timedelta(hours=1),
                    source_edit=SourceEditEvidence('event-b', 'synthetic B', next_time))
    result = opened.observe(run, 'next', later)
    assert (result.result, result.effective_revision, result.message_id, result.conflicts) == (
        'updated', 2, initial.message_id, ())
    history = versions(opened)
    assert len(history) == 2
    assert history[0]['source_edit_event_key'] == 'event-a'
    current = history[-1]
    expected_time = next_time if next_time is not None and next_time.precision != 'unknown' else known
    assert tuple(current['source_edited_at_' + field] for field in ('raw', 'value', 'precision', 'zone')) == (
        expected_time.raw, expected_time.value, expected_time.precision, expected_time.zone)
    assert current['source_edit_event_key'] == 'event-b'
    assert current['source_edit_evidence_raw'] == 'synthetic B'
    assert current['last_source_edit_detected_at'] == '2030-02-01T01:00:00.000000Z'
    assert current['text'] == ('changed' if changed_text else 'original')
    assert current['last_content_change_detected_at'] == (
        '2030-02-01T01:00:00.000000Z' if changed_text else None)
    assert current['created_by_observation_id'] == result.observation_id
    after = snapshot(opened)
    assert after['observations'][0] == previous['observations'][0]
    assert after['message_versions'][0] == previous['message_versions'][0]
    assert opened._connection.execute('SELECT effective_revision FROM observations ORDER BY id').fetchall() == [(1,), (2,)]
    payload = json.loads(opened._connection.execute('SELECT payload_json FROM observations WHERE id=?',
                                                   (result.observation_id,)).fetchone()[0])
    expected_payload = json.loads(later.payload())['source_edit']
    assert payload['source_edit'] == expected_payload
    # Прежнее известное время не приписывается новому событию в его свидетельстве.
    if next_time is not None and next_time.precision == 'unknown':
        assert payload['source_edit']['edited_time']['value'] is None
        assert payload['source_edit']['edited_time']['raw'] == 'synthetic unknown time'
    opened.finish_run(run, 'succeeded')
    before_retry = snapshot(opened)
    assert opened.observe(run, 'next', later) == result
    assert snapshot(opened) == before_retry
    assert opened._connection.execute('PRAGMA foreign_key_check').fetchall() == []


def test_new_event_unknown_time_does_not_invent_initial_time(store):
    opened, run = store
    opened.observe(run, 'first', observation())
    later = observation(source_edit=SourceEditEvidence('event-b', 'synthetic B',
                                                       MessageTimeReading('synthetic unknown time')))
    result = opened.observe(run, 'next', later)
    assert result.result == 'updated'
    current = versions(opened)[-1]
    assert tuple(current['source_edited_at_' + field] for field in ('raw', 'value', 'precision', 'zone')) == (
        None, None, 'unknown', None)
    assert current['source_edit_event_key'] == 'event-b'
    payload = json.loads(opened._connection.execute('SELECT payload_json FROM observations WHERE id=?',
                                                   (result.observation_id,)).fetchone()[0])
    assert payload['source_edit']['edited_time']['raw'] == 'synthetic unknown time'
    before = snapshot(opened)
    assert opened.observe(run, 'next', later) == result
    assert snapshot(opened) == before


def test_stale_observation_from_other_run_is_atomic_and_retry_is_historical(store):
    opened, first_run = store
    other_run = opened.start_run(RunScope('max', 'max_link', KEY.chat_id), 'bot')
    first = observation()
    initial = opened.observe(first_run, 'first', first)
    newer = replace(observation('newer'), observed_at=T + timedelta(hours=1))
    updated = opened.observe(other_run, 'newer', newer)
    before = snapshot(opened)
    with pytest.raises(StaleObservationError):
        opened.observe(first_run, 'stale-new-key', first)
    assert snapshot(opened) == before
    assert not opened._connection.in_transaction
    opened.finish_run(first_run, 'succeeded')
    before_retry = snapshot(opened)
    assert opened.observe(first_run, 'first', first) == initial
    assert snapshot(opened) == before_retry
    # Равное время допустимо и в другом запуске; после отказа соединение работает.
    result = opened.observe(other_run, 'equal', newer)
    assert (result.result, result.effective_revision) == ('no_change', updated.effective_revision)
    assert len(versions(opened)) == 2
