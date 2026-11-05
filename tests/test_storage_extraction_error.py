"""Issue #34: synthetic extraction failures never become accepted text."""

from datetime import UTC, datetime, timedelta

import pytest

from max_logistics_collector.storage import (
    AvailabilityReading, IdempotencyConflictError, MessageKey, MessageObservation,
    RunScope, StorageError, TextReading, open_store,
)


T = datetime(2030, 1, 2, tzinfo=UTC)
SCOPE = RunScope('max', 'max_link', 'Synthetic')
KEY = MessageKey('max', 'max_link', 'Synthetic', 'Message')


def failure(text, seconds=0):
    return MessageObservation(
        KEY, T + timedelta(seconds=seconds), text,
        availability=AvailabilityReading('present', 'extraction_error'),
    )


def saved_state(store, run):
    return (store.get_run(run), store.get_message(KEY), store.list_versions(KEY),
            store.list_run_observations(run))


@pytest.mark.parametrize('failed_text', [
    TextReading('complete', 'failed reading'), TextReading('complete', ''),
    TextReading('partial', 'fragment'), TextReading('absent'),
])
@pytest.mark.parametrize('recovered_text', ['recovered text', ''])
def test_extraction_failure_recovery_history_and_retry(tmp_path, failed_text, recovered_text):
    path = tmp_path / 'synthetic.sqlite3'
    first = failure(failed_text)
    with open_store(path, create=True, clock=lambda: T + timedelta(hours=1)) as store:
        run = store.start_run(SCOPE, 'browser')
        inserted = store.observe(run, 'first-error', first)
        initial = store.get_message(KEY)
        assert (inserted.result, inserted.effective_revision) == ('inserted', 1)
        assert initial.current_version.text is None
        assert initial.current_version.availability == 'present'
        assert initial.current_version.last_content_change_detected_at is None
        assert initial.last_present_at == T
        record = store.list_run_observations(run)[0]
        assert record.payload['text'] == {'state': failed_text.state, 'value': failed_text.value}
        assert record.payload['availability'] == {
            'state': 'present', 'reason_code': 'extraction_error', 'evidence': None,
        }

        # A different failed read preserves the unknown text and the original version.
        repeated = store.observe(run, 'another-error', failure(TextReading('complete', 'other error'), 1))
        assert (repeated.result, repeated.effective_revision) == ('no_change', 1)
        assert store.list_versions(KEY) == [initial.current_version]

        recovered = MessageObservation(KEY, T + timedelta(seconds=2),
                                       TextReading('complete', recovered_text))
        updated = store.observe(run, 'success', recovered)
        accepted = store.get_message(KEY).current_version
        assert (updated.result, updated.effective_revision) == ('updated', 2)
        assert accepted.text == recovered_text
        assert accepted.last_content_change_detected_at is None  # first known text, not an edit

        # Even complete('') with an error cannot erase a known nonempty text;
        # a nonempty failed read also cannot replace a successfully read empty text.
        later_error = failure(TextReading('complete', '' if recovered_text else 'bad replacement'), 3)
        unchanged = store.observe(run, 'late-error', later_error)
        assert (unchanged.result, unchanged.effective_revision) == ('no_change', 2)
        assert store.get_message(KEY).current_version == accepted
        assert store.list_versions(KEY) == [initial.current_version, accepted]
        assert store.get_message(KEY).last_present_at == later_error.observed_at
        records = store.list_run_observations(run)
        assert [r.effective_revision for r in records] == [1, 1, 2, 2]
        assert records[-1].payload['text']['value'] == later_error.text.value
        assert records[-1].payload['availability']['reason_code'] == 'extraction_error'
        store.finish_run(run, 'succeeded')
        before = saved_state(store, run)

    with open_store(path, clock=lambda: pytest.fail('exact retry must not read service clock')) as store:
        assert saved_state(store, run) == before
        assert store.observe(run, 'first-error', first) == inserted
        assert store.observe(run, 'success', recovered) == updated
        assert store.observe(run, 'late-error', later_error) == unchanged
        # Diagnostics remain part of the retry identity, even with the same input text.
        without_error = MessageObservation(KEY, T, failed_text)
        with pytest.raises(IdempotencyConflictError):
            store.observe(run, 'first-error', without_error)
        assert saved_state(store, run) == before


def test_first_extraction_error_rolls_back_as_one_observation(tmp_path):
    with open_store(tmp_path / 'synthetic.sqlite3', create=True, clock=lambda: T) as store:
        run = store.start_run(SCOPE, 'browser')
        store._connection.execute(
            "CREATE TRIGGER synthetic_failure AFTER INSERT ON message_versions "
            "BEGIN SELECT RAISE(FAIL, 'synthetic fault'); END"
        )
        first = failure(TextReading('complete', 'failed reading'))
        with pytest.raises(StorageError):
            store.observe(run, 'first-error', first)
        assert not store._connection.in_transaction
        assert store.get_message(KEY) is None
        assert store.list_versions(KEY) == []
        assert store.list_run_observations(run) == []
        store._connection.execute('DROP TRIGGER synthetic_failure')
        result = store.observe(run, 'first-error', first)
        assert result.result == 'inserted'
        assert store.get_message(KEY).current_version.text is None
        assert len(store.list_run_observations(run)) == 1
