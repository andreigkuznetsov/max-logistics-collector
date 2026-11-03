"""Публичное чтение: синтетические данные и временные файловые БД."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta

import pytest

from max_logistics_collector.storage import (
    AuthorReading, MessageKey, MessageObservation, MessageRecord, MessageTimeReading,
    MessageVersionRecord, ObservationRecord, RunNotFoundError, RunScope,
    SourceEditEvidence, StorageBusyError, StorageError, TextReading, ValidationError, open_store,
)

T = datetime(2030, 2, 1, tzinfo=UTC)
KEY = MessageKey('max', 'max_link', 'SyntheticChat', 'SyntheticMessage')


def observation(text='original', **fields):
    return MessageObservation(KEY, T, TextReading('complete', text), **fields)


def snapshot(store):
    return {table: store._connection.execute(f'SELECT * FROM {table} ORDER BY 1,2').fetchall()
            for table in ('runs', 'messages', 'observations', 'message_versions', 'sqlite_sequence')}


@pytest.fixture
def store(tmp_path):
    with open_store(tmp_path / 'synthetic.db', create=True, clock=lambda: T + timedelta(days=1)) as opened:
        run = opened.start_run(RunScope('max', 'max_link', KEY.chat_id), 'browser')
        yield opened, run


def test_first_message_and_unknown_empty_results(store):
    opened, run = store
    assert opened.get_message(KEY) is None
    assert opened.list_versions(KEY) == []
    assert opened.list_run_observations(run) == []
    before = snapshot(opened)
    with pytest.raises(RunNotFoundError):
        opened.list_run_observations(9999)
    assert snapshot(opened) == before
    saved = opened.observe(run, 'first', observation())
    message = opened.get_message(KEY)
    assert isinstance(message, MessageRecord)
    assert message.id == saved.message_id
    assert (message.source_system, message.identity_namespace, message.chat_id, message.source_message_id) == (
        'max', 'max_link', KEY.chat_id, KEY.source_message_id)
    assert message.first_seen_at == message.last_seen_at == message.last_present_at == T
    version = message.current_version
    assert isinstance(version, MessageVersionRecord)
    assert (version.revision, version.text, version.created_by_observation_id) == (1, 'original', saved.observation_id)
    assert opened.list_versions(KEY) == [version]
    record, = opened.list_run_observations(run)
    assert isinstance(record, ObservationRecord)
    assert record.message_id == saved.message_id and record.id == saved.observation_id
    assert record.source_message_id == KEY.source_message_id
    assert (record.result, record.effective_revision, record.conflicts) == ('inserted', 1, ())
    assert record.observed_at == T and record.recorded_at == T + timedelta(days=1)
    assert record.payload['text'] == {'state': 'complete', 'value': 'original'}


def test_history_effective_revision_order_and_run_separation(store):
    opened, run = store
    first = opened.observe(run, 'z-first', observation(author=AuthorReading('Принятый', 'message_header')))
    original_message = opened.get_message(KEY)
    original_version = opened.list_versions(KEY)[0]
    other_run = opened.start_run(RunScope('max', 'max_link', KEY.chat_id), 'bot')
    changed = observation('changed', author=AuthorReading('Другой', 'profile'))
    updated = opened.observe(run, 'y-updated', changed)
    unchanged = opened.observe(other_run, 'x-no-change', observation('changed'))
    latest = opened.observe(run, 'a-updated', observation('latest'))
    versions = opened.list_versions(KEY)
    assert [v.revision for v in versions] == [1, 2, 3]
    assert [v.text for v in versions] == ['original', 'changed', 'latest']
    assert [v.created_by_observation_id for v in versions] == [first.observation_id, updated.observation_id, latest.observation_id]
    assert versions[0] == original_version
    assert original_message.current_version == original_version  # Старый объект не стал текущей версией.
    current = opened.get_message(KEY)
    assert current.current_version == versions[2]
    assert current.first_seen_at == T
    run_observations = opened.list_run_observations(run)
    assert [o.id for o in run_observations] == [first.observation_id, updated.observation_id, latest.observation_id]
    assert [o.observation_key for o in run_observations] == ['z-first', 'y-updated', 'a-updated']
    assert [o.effective_revision for o in run_observations] == [1, 2, 3]
    assert run_observations[1].payload['author'] == {'name': 'Другой', 'origin': 'profile'}
    assert run_observations[1].conflicts == ('author_name_conflict',)
    other, = opened.list_run_observations(other_run)
    assert (other.id, other.result, other.effective_revision) == (unchanged.observation_id, 'no_change', 2)
    assert versions[other.effective_revision - 1].text == 'changed'  # Не latest.
    historical_key = MessageKey(other.source_system, other.identity_namespace, other.chat_id, other.source_message_id)
    assert opened.list_versions(historical_key)[other.effective_revision - 1].text == 'changed'
    assert [v.author_name_origin for v in versions] == ['message_header'] * 3
    assert [o.recorded_at for o in run_observations] == [T + timedelta(days=1)] * 3


@pytest.mark.parametrize('text', [TextReading('absent'), TextReading('partial', 'кусок'),
                                  TextReading('complete', ''), TextReading('complete', ' \n🚚\x00текст ' )])
def test_null_empty_unicode_and_unknown_time(store, text):
    opened, run = store
    opened.observe(run, 'read', replace(observation(), text=text))
    version = opened.get_message(KEY).current_version
    assert version.text == (text.value if text.state == 'complete' else None)
    assert version.author_name is version.author_name_origin is None
    assert (version.message_time_raw, version.message_time_value, version.message_time_precision, version.message_time_zone) == (
        None, None, 'unknown', None)
    record, = opened.list_run_observations(run)
    assert record.payload['text'] == {'state': text.state, 'value': text.value}


@pytest.mark.parametrize('time', [
    MessageTimeReading('вчера'), MessageTimeReading('дата', '2030-01-01', 'date'),
    MessageTimeReading('12:34', '2030-01-01T12:34', 'minute'),
    MessageTimeReading('12:34:56', '2030-01-01T12:34:56', 'second', '+03:00'),
])
def test_message_time_not_converted_to_invented_utc(store, time):
    opened, run = store
    opened.observe(run, 'first', observation(message_time=time,
                   source_edit=SourceEditEvidence('event', 'synthetic evidence', time)))
    version = opened.get_message(KEY).current_version
    for prefix in ('message_time', 'source_edited_at'):
        assert tuple(getattr(version, prefix + '_' + field) for field in ('raw', 'value', 'precision', 'zone')) == (
            time.raw, time.value, time.precision, time.zone)
    assert version.last_source_edit_detected_at == T


def test_full_key_and_case_sensitive_identity(store):
    opened, run = store
    keys = [KEY, replace(KEY, source_message_id='syntheticmessage'),
            replace(KEY, chat_id='syntheticchat'), replace(KEY, source_message_id=' 🚚 Message ')]
    for index, key in enumerate(keys):
        target_run = run if key.chat_id == KEY.chat_id else opened.start_run(
            RunScope(key.source_system, key.identity_namespace, key.chat_id), 'browser')
        opened.observe(target_run, str(index), replace(observation(str(index)), key=key))
    ids = []
    for index, key in enumerate(keys):
        record = opened.get_message(key)
        ids.append(record.id)
        assert record.current_version.text == str(index)
        assert opened.list_versions(key) == [record.current_version]
    assert len(set(ids)) == len(keys)
    assert opened.get_message(replace(KEY, source_message_id='SYNTHETICMESSAGE')) is None
    # В схеме v1 только max/max_link; другие части ключа нельзя легализовать чтением.
    with pytest.raises(ValidationError):
        MessageKey('other', 'max_link', KEY.chat_id, KEY.source_message_id)
    with pytest.raises(ValidationError):
        MessageKey('max', 'other', KEY.chat_id, KEY.source_message_id)


def test_detached_models_payload_and_reads_have_no_side_effects(store, tmp_path):
    opened, run = store
    opened.observe(run, 'first', observation())
    opened.observe(run, 'changed', replace(observation(''), observed_at=T + timedelta(hours=1)))
    opened.finish_run(run, 'succeeded')
    before = snapshot(opened)
    changes = opened._connection.total_changes
    main_bytes = (tmp_path / 'synthetic.db').read_bytes()
    files = sorted(p.name for p in tmp_path.iterdir())
    opened._clock = lambda: pytest.fail('Чтение не должно вызывать часы')
    message = opened.get_message(KEY)
    history = opened.list_versions(KEY)
    records = opened.list_run_observations(run)
    assert message.last_seen_at == T + timedelta(hours=1)
    with pytest.raises(FrozenInstanceError):
        message.current_version.text = 'mutated'
    records[0].payload['text']['value'] = 'mutated'
    records[0].payload['extra'] = ['mutated']
    history.clear()
    records.clear()
    assert opened.list_run_observations(run)[0].payload['text']['value'] == 'original'
    assert 'extra' not in opened.list_run_observations(run)[0].payload
    assert len(opened.list_versions(KEY)) == 2
    assert opened._connection.total_changes == changes
    assert snapshot(opened) == before
    assert (tmp_path / 'synthetic.db').read_bytes() == main_bytes
    assert sorted(p.name for p in tmp_path.iterdir()) == files
    assert not opened._connection.in_transaction


def test_read_models_survive_close_and_reopen(store, tmp_path):
    opened, run = store
    opened.observe(run, 'first', observation())
    expected = (opened.get_message(KEY), opened.list_versions(KEY), opened.list_run_observations(run))
    opened.close()
    assert expected[0].current_version.text == 'original'
    with open_store(tmp_path / 'synthetic.db', clock=lambda: pytest.fail('no clock')) as reopened:
        assert (reopened.get_message(KEY), reopened.list_versions(KEY), reopened.list_run_observations(run)) == expected


@pytest.mark.parametrize('method,arg', [('get_message', {}), ('list_versions', {}),
                                        ('list_run_observations', True), ('list_run_observations', 0)])
def test_invalid_read_inputs_do_not_change_database(store, method, arg):
    opened, _ = store
    before = snapshot(opened)
    with pytest.raises(ValidationError):
        getattr(opened, method)(arg)
    assert snapshot(opened) == before


def test_lists_have_no_hidden_limit(store):
    opened, run = store
    for i in range(105):
        opened.observe(run, str(i), observation(str(i)))
    assert len(opened.list_versions(KEY)) == 105
    records = opened.list_run_observations(run)
    assert len(records) == 105
    assert [o.effective_revision for o in records] == list(range(1, 106))


def test_message_multi_query_read_holds_consistent_snapshot(store, tmp_path):
    reader, run = store
    reader.observe(run, 'first', observation())
    with open_store(tmp_path / 'synthetic.db', clock=lambda: T + timedelta(days=1)) as writer:
        writer._connection.execute('PRAGMA busy_timeout=0')
        connection = reader._connection
        protected = []

        class FirstCursor:
            def __init__(self, cursor):
                self.cursor = cursor
                self.description = cursor.description

            def fetchone(self):
                row = self.cursor.fetchone()
                self.cursor.close()  # Не полагаемся на случайно открытый курсор.
                with pytest.raises(StorageBusyError):
                    writer.observe(run, 'concurrent', observation('changed'))
                protected.append(True)
                return row

        class ConnectionProxy:
            def execute(self, sql, *args):
                cursor = connection.execute(sql, *args)
                return FirstCursor(cursor) if sql.startswith('SELECT * FROM messages WHERE') else cursor

            @property
            def in_transaction(self):
                return connection.in_transaction

        reader._connection = ConnectionProxy()
        try:
            result = reader.get_message(KEY)
        finally:
            reader._connection = connection
        assert protected == [True]
        assert result.current_version.text == 'original'
        assert result.first_seen_at == result.last_seen_at == T
        assert not connection.in_transaction
        assert not writer._connection.in_transaction
        assert writer.observe(run, 'concurrent', observation('changed')).result == 'updated'
        assert reader.get_message(KEY).current_version.text == 'changed'
