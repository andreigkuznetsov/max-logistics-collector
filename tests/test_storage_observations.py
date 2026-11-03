"""Контракт первого наблюдения: только синтетические данные и временные БД."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
import sqlite3

import pytest

from max_logistics_collector.storage import (
    AvailabilityReading, AuthorReading, IdempotencyConflictError, MessageKey,
    MessageObservation, MessageTimeReading, RunNotFoundError, RunScope, RunStateError,
    ScopeMismatchError, SourceEditEvidence, StorageError, TextReading,
    ValidationError, open_store,
)

T = datetime(2030, 1, 2, tzinfo=UTC)
SCOPE = RunScope('max', 'max_link', 'Chat')
KEY = MessageKey('max', 'max_link', 'Chat', 'Message')


def reading(**changes):
    return MessageObservation(KEY, T, TextReading('complete', '  Текст\n🚚\x00конец  '), **changes)


def snapshot(store):
    return {name: store._connection.execute(f'SELECT * FROM {name} ORDER BY 1').fetchall()
            for name in ('runs', 'messages', 'observations', 'message_versions', 'sqlite_sequence')}


@pytest.fixture
def store(tmp_path):
    with open_store(tmp_path / 'synthetic.db', create=True, clock=lambda: T + timedelta(hours=1)) as opened:
        run_id = opened.start_run(SCOPE, 'browser')
        yield opened, run_id


def test_first_observation_links_times_and_reopen(tmp_path):
    path = tmp_path / 'first.db'
    observation = reading(author=AuthorReading('Автор', 'message_header'),
                          message_time=MessageTimeReading('вчера 12:34', '2030-01-01T12:34', 'minute'))
    with open_store(path, create=True, clock=lambda: T + timedelta(hours=1)) as opened:
        run_id = opened.start_run(SCOPE, 'browser')
        result = opened.observe(run_id, 'first', observation)
        assert (result.result, result.effective_revision, result.conflicts) == ('inserted', 1, ())
        assert opened._connection.execute('PRAGMA foreign_key_check').fetchall() == []
        row = opened._connection.execute(
            'SELECT m.first_seen_at,m.last_seen_at,m.last_present_at,o.observed_at,o.recorded_at,'
            'v.recorded_at,v.created_by_observation_id,o.id,v.text,v.author_name,v.message_time_value,'
            'v.message_time_zone,v.last_content_change_detected_at '
            'FROM messages m JOIN observations o ON o.message_id=m.id '
            'JOIN message_versions v ON v.message_id=m.id AND v.revision=o.effective_revision'
        ).fetchone()
        assert row[:4] == ('2030-01-02T00:00:00.000000Z',) * 4
        assert row[4:6] == ('2030-01-02T01:00:00.000000Z',) * 2
        assert row[6] == row[7] == result.observation_id
        assert row[8:] == (observation.text.value, 'Автор', '2030-01-01T12:34', None, None)
        before = snapshot(opened)
    with open_store(path, clock=lambda: pytest.fail('retry не должен получать recorded_at')) as reopened:
        assert reopened.observe(run_id, 'first', observation) == result
        assert snapshot(reopened) == before


@pytest.mark.parametrize('terminal', ['succeeded', 'failed', 'interrupted'])
def test_exact_retry_after_finish_and_new_key_rejected(store, terminal):
    opened, run_id = store
    result = opened.observe(run_id, 'key', reading())
    if terminal == 'interrupted':
        opened.mark_interrupted(run_id)
    else:
        opened.finish_run(run_id, terminal, error_code='synthetic' if terminal == 'failed' else None)
    before = snapshot(opened)
    assert opened.observe(run_id, 'key', reading()) == result
    with pytest.raises(RunStateError):
        opened.observe(run_id, 'new', replace(reading(), key=replace(KEY, source_message_id='new')))
    assert snapshot(opened) == before


@pytest.mark.parametrize('change', [
    {'text': TextReading('complete', 'другой текст')},
    {'text': TextReading('partial', '  Текст\n🚚\x00конец  ')},
    {'key': replace(KEY, chat_id='Other')},
    {'key': replace(KEY, source_message_id='message')},
    {'observed_at': T + timedelta(seconds=1)},
    {'author': AuthorReading('Другой', 'profile')},
    {'message_time': MessageTimeReading('вчера')},
    {'availability': AvailabilityReading('present', 'extraction_error')},
    {'source_edit': SourceEditEvidence(None, 'синтетический сигнал')},
])
def test_conflicting_retry_even_after_finish(store, change):
    opened, run_id = store
    opened.observe(run_id, 'key', reading())
    opened.finish_run(run_id, 'succeeded')
    before = snapshot(opened)
    with pytest.raises(IdempotencyConflictError):
        opened.observe(run_id, 'key', replace(reading(), **change))
    assert snapshot(opened) == before


def test_equal_instant_offset_retry(store):
    opened, run_id = store
    original = opened.observe(run_id, 'key', reading())
    before = snapshot(opened)
    assert opened.observe(run_id, 'key', replace(reading(), observed_at='2030-01-02T03:00:00+03:00')) == original
    assert snapshot(opened) == before


def test_unknown_run_scope_and_existing_message_atomic(store):
    opened, run_id = store
    before = snapshot(opened)
    with pytest.raises(RunNotFoundError):
        opened.observe(9999, 'key', reading())
    with pytest.raises(ScopeMismatchError):
        opened.observe(run_id, 'key', replace(reading(), key=replace(KEY, chat_id='Other')))
    assert snapshot(opened) == before
    opened.observe(run_id, 'key', reading())
    other_run = opened.start_run(SCOPE, 'bot')
    before = snapshot(opened)
    for target in (run_id, other_run):
        result = opened.observe(target, 'new-key', reading())
        assert result.result == 'no_change'
        assert result.effective_revision == 1
    after = snapshot(opened)
    for table in ('runs', 'messages', 'message_versions'):
        assert after[table] == before[table]
    assert len(after['observations']) == len(before['observations']) + 2


@pytest.mark.parametrize('table', ['messages', 'observations', 'message_versions'])
def test_error_between_writes_rolls_back_everything(store, table):
    opened, run_id = store
    before = snapshot(opened)
    opened._connection.execute(
        f"CREATE TRIGGER synthetic_failure AFTER INSERT ON {table} BEGIN SELECT RAISE(FAIL,'synthetic'); END"
    )
    with pytest.raises(StorageError):
        opened.observe(run_id, 'key', reading())
    assert snapshot(opened) == before
    assert not opened._connection.in_transaction
    opened._connection.execute('DROP TRIGGER synthetic_failure')
    assert opened.observe(run_id, 'key', reading()).result == 'inserted'


def test_deferred_commit_failure_rolls_back(store):
    opened, run_id = store
    before = snapshot(opened)
    opened._connection.execute(
        'CREATE TRIGGER synthetic_commit_failure AFTER INSERT ON message_versions '
        'BEGIN UPDATE observations SET effective_revision=2 WHERE id=NEW.created_by_observation_id; END'
    )
    with pytest.raises(StorageError) as caught:
        opened.observe(run_id, 'key', reading())
    assert caught.value.__cause__.sqlite_errorname == 'SQLITE_CONSTRAINT_FOREIGNKEY'
    assert snapshot(opened) == before
    assert not opened._connection.in_transaction
    opened._connection.execute('DROP TRIGGER synthetic_commit_failure')
    result = opened.observe(run_id, 'key', reading())
    assert (result.result, result.effective_revision) == ('inserted', 1)
    for table in ('messages', 'observations', 'message_versions'):
        assert opened._connection.execute(f'SELECT count(*) FROM {table}').fetchone() == (1,)
    assert opened._connection.execute('PRAGMA foreign_key_check').fetchall() == []
    committed = snapshot(opened)
    assert opened.observe(run_id, 'key', reading()) == result
    assert snapshot(opened) == committed


def test_retry_commit_failure_cannot_return_success(store):
    opened, run_id = store
    original = opened.observe(run_id, 'key', reading())
    opened.finish_run(run_id, 'succeeded')
    before = snapshot(opened)
    denied = []

    def deny_commit(action, arg1, arg2, database, trigger):
        if action == sqlite3.SQLITE_TRANSACTION and arg1 == 'COMMIT':
            denied.append(arg1)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    opened._connection.set_authorizer(deny_commit)
    try:
        with pytest.raises(StorageError) as caught:
            opened.observe(run_id, 'key', reading())
        assert caught.value.__cause__.sqlite_errorcode == sqlite3.SQLITE_AUTH
    finally:
        opened._connection.set_authorizer(None)
    assert denied == ['COMMIT']
    assert not opened._connection.in_transaction
    assert snapshot(opened) == before
    assert opened.observe(run_id, 'key', reading()) == original
    assert snapshot(opened) == before


@pytest.mark.parametrize('change', [
    {'author': AuthorReading('Автор', 'profile')},
    {'message_time': MessageTimeReading('12:34', '2030-01-01T12:34', 'minute', '+03:00', True)},
    {'message_time': MessageTimeReading('другое оформление', '2030-01-01T12:34', 'minute', '+03:00')},
    {'message_time': MessageTimeReading('12:34', '2030-01-01T12:35', 'minute', '+03:00')},
    {'message_time': MessageTimeReading('12:34', '2030-01-01T12:34:00', 'second', '+03:00')},
    {'message_time': MessageTimeReading('12:34', '2030-01-01T12:34', 'minute', '+04:00')},
    {'availability': AvailabilityReading('present', 'extraction_error', 'changed evidence')},
    {'source_edit': SourceEditEvidence('other-event', 'synthetic signal',
                                      MessageTimeReading('edit time', '2030-01-01T12:30', 'minute'))},
    {'source_edit': SourceEditEvidence('event', 'changed signal',
                                      MessageTimeReading('edit time', '2030-01-01T12:30', 'minute'))},
    {'source_edit': SourceEditEvidence('event', 'synthetic signal',
                                      MessageTimeReading('edit time', '2030-01-01T12:31', 'minute'))},
], ids=['author-origin', 'same-context', 'time-raw', 'time-value', 'time-precision',
        'time-zone', 'availability-evidence', 'edit-event-key', 'edit-raw', 'edit-time'])
def test_nested_payload_changes_conflict_on_retry(store, change):
    opened, run_id = store
    observation = reading(
        author=AuthorReading('Автор', 'message_header'),
        message_time=MessageTimeReading('12:34', '2030-01-01T12:34', 'minute', '+03:00'),
        availability=AvailabilityReading('present', 'extraction_error', 'original evidence'),
        source_edit=SourceEditEvidence('event', 'synthetic signal',
                                       MessageTimeReading('edit time', '2030-01-01T12:30', 'minute')),
    )
    original = opened.observe(run_id, 'key', observation)
    opened.finish_run(run_id, 'succeeded')
    changed = replace(observation, **change)  # Валидная модель, а не ошибка валидации.
    before = snapshot(opened)
    with pytest.raises(IdempotencyConflictError):
        opened.observe(run_id, 'key', changed)
    assert snapshot(opened) == before
    assert not opened._connection.in_transaction
    assert opened.observe(run_id, 'key', observation) == original
    assert snapshot(opened) == before


def test_case_sensitive_ids_and_keys(store):
    opened, run_id = store
    for message_id, obs_key in [('Message', 'Key'), ('message', 'key'), (' Mi🚚 ', ' Key ')]:
        opened.observe(run_id, obs_key, replace(reading(), key=replace(KEY, source_message_id=message_id)))
    assert opened._connection.execute('SELECT source_message_id FROM messages ORDER BY id').fetchall() == [
        ('Message',), ('message',), (' Mi🚚 ',)]
    assert opened._connection.execute('SELECT observation_key FROM observations ORDER BY id').fetchall() == [
        ('Key',), ('key',), (' Key ',)]


@pytest.mark.parametrize('text,expected', [
    (TextReading('absent'), None), (TextReading('partial', 'кусок'), None),
    (TextReading('partial', ''), None), (TextReading('complete', ''), ''),
    (TextReading('complete', '  \n🚚\x00 '), '  \n🚚\x00 '),
])
def test_text_presence_and_unknown_metadata(store, text, expected):
    opened, run_id = store
    opened.observe(run_id, 'key', replace(reading(), text=text))
    version = opened._connection.execute(
        'SELECT text,author_name,author_name_origin,message_time_raw,message_time_value,'
        'message_time_precision,message_time_zone FROM message_versions').fetchone()
    assert version == (expected, None, None, None, None, 'unknown', None)
    payload = json.loads(opened._connection.execute('SELECT payload_json FROM observations').fetchone()[0])
    assert payload['text'] == {'state': text.state, 'value': text.value}
    assert payload['author'] is payload['message_time'] is payload['source_edit'] is None


@pytest.mark.parametrize('state', ['unavailable', 'deleted_confirmed', 'not_in_selection'])
def test_nonpresent_new_message_unsupported(store, state):
    opened, run_id = store
    before = snapshot(opened)
    with pytest.raises(ValidationError):
        opened.observe(run_id, 'key', replace(reading(), text=TextReading('absent'),
                                            availability=AvailabilityReading(state, 'synthetic', 'synthetic')))
    assert snapshot(opened) == before


@pytest.mark.parametrize('event_key', [None, 'source-event'])
def test_source_edit_evidence_without_invented_time(store, event_key):
    opened, run_id = store
    observation = reading(source_edit=SourceEditEvidence(event_key, 'synthetic explicit signal'))
    result = opened.observe(run_id, 'key', observation)
    assert result.conflicts == (('source_edit_unkeyed',) if event_key is None else ())
    row = opened._connection.execute('SELECT source_edit_event_key,last_source_edit_detected_at,'
                                    'source_edited_at_value,last_content_change_detected_at FROM message_versions').fetchone()
    assert row == (event_key, '2030-01-02T00:00:00.000000Z' if event_key else None, None, None)
    assert opened.observe(run_id, 'key', observation) == result


@pytest.mark.parametrize('factory', [
    lambda: TextReading('absent', ''), lambda: TextReading('complete'),
    lambda: TextReading('unavailable'), lambda: AuthorReading('', 'profile'),
    lambda: AuthorReading('name', 'guessed'), lambda: MessageTimeReading('x', '2030-02-30', 'date'),
    lambda: MessageTimeReading('x', '2030-01-01', 'date', '+03:00'),
    lambda: MessageTimeReading('x', '2030-01-01T25:00', 'minute'),
    lambda: MessageTimeReading('x', '2030-01-01T12:00', 'minute', '+24:00'),
    lambda: MessageTimeReading('x', same_context_confirmed=1),
    lambda: AvailabilityReading('unavailable'), lambda: AvailabilityReading('deleted_confirmed'),
    lambda: MessageObservation(KEY, T.replace(tzinfo=None), TextReading('absent')),
    lambda: MessageKey('max', 'max_link', 'Chat', ''),
])
def test_invalid_models(factory):
    with pytest.raises(ValidationError):
        factory()


@pytest.mark.parametrize('time', [
    MessageTimeReading('вчера'),
    MessageTimeReading('1 января', '2030-01-01', 'date'),
    MessageTimeReading('12:34', '2030-01-01T12:34', 'minute', '+03:00'),
    MessageTimeReading('12:34:56', '2030-01-01T12:34:56', 'second', '-05:30'),
])
def test_time_precision_is_preserved(store, time):
    opened, run_id = store
    opened.observe(run_id, 'key', reading(message_time=time))
    assert opened._connection.execute('SELECT message_time_raw,message_time_value,'
                                     'message_time_precision,message_time_zone FROM message_versions').fetchone() == (
                                         time.raw, time.value, time.precision, time.zone)


def test_key_is_scoped_to_run_and_chat_is_case_sensitive(store):
    opened, run_id = store
    first = opened.observe(run_id, 'same-key', reading())
    other = opened.start_run(replace(SCOPE, chat_id='chat'), 'bot')
    second = opened.observe(other, 'same-key', replace(reading(), key=replace(KEY, chat_id='chat')))
    assert first.message_id != second.message_id
    assert opened._connection.execute('SELECT count(*) FROM observations').fetchone() == (2,)


def test_invalid_operation_inputs_do_not_write(store):
    opened, run_id = store
    before = snapshot(opened)
    for args in [(run_id, '', reading()), (True, 'key', reading()),
                 (run_id, 'key', {}), (run_id, 'bad\x00key', reading())]:
        with pytest.raises(ValidationError):
            opened.observe(*args)
    with pytest.raises(TypeError):
        MessageObservation(KEY, T, TextReading('absent'), unknown='value')
    with pytest.raises(ValidationError):
        reading(availability=AvailabilityReading('unavailable', 'network_error'))
    assert snapshot(opened) == before
