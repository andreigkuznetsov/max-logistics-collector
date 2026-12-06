"""Read-only history checks on a private, schema-validated memory or backup copy."""

from dataclasses import asdict
from datetime import timedelta
import json

from .errors import ManualAuthorTimestampError, StorageError, ValidationError
from .models import RunScope, RequestedPeriod, _nonempty, _utc
from .observations import (
    MessageKey, MessageObservation, TextReading, AuthorReading, MessageTimeReading,
    AvailabilityReading, SourceEditEvidence,
)


def _require(condition):
    if not condition:
        raise StorageError('Stored application history is inconsistent')


def _payload(record, key):
    data = record.payload
    _require(isinstance(data, dict) and type(data.get('contract_version')) is int
             and data['contract_version'] == 1)
    edit = data.get('source_edit')
    if edit is not None:
        edit = dict(edit)
        if edit.get('edited_time') is not None:
            edit['edited_time'] = MessageTimeReading(**edit['edited_time'])
        edit = SourceEditEvidence(**edit)
    observation = MessageObservation(
        key, record.observed_at, TextReading(**data['text']),
        AuthorReading(**data['author']) if data['author'] is not None else None,
        MessageTimeReading(**data['message_time']) if data['message_time'] is not None else None,
        AvailabilityReading(**data['availability']), edit, forwarded_text=data.get('forwarded_text'),
    )
    _require(json.loads(observation.payload()) == data)
    _require(all(isinstance(value, str) for value in record.conflicts))
    return observation


def _accepted(version):
    values = asdict(version)
    for name in ('message_id', 'revision', 'created_by_observation_id', 'recorded_at',
                 'message_time_raw', 'source_edited_at_raw', 'forwarded_text'):
        values.pop(name)
    return values


def validate_history(connection):
    """Validate existing invariants, not replay merge or prove historical completeness.

    Caller owns a private database (memory snapshot or B1 copy), v1/integrity/FK checked.
    Public readers provide canonical time parsing and detached records.
    """
    from .sqlite import Store  # avoid module cycle; no source file opened
    store = Store(connection)
    schema_version = connection.execute('PRAGMA user_version').fetchone()[0]
    try:
        observations = {}
        for (run_id,) in connection.execute('SELECT id FROM runs'):
            run = store.get_run(run_id)
            RunScope(run.source_system, run.identity_namespace, run.chat_id)
            if run.requested_from is not None:
                RequestedPeriod(run.requested_from, run.requested_to)
            _require(run.finished_at is None or run.finished_at >= run.started_at)
            _require(run.coverage_status == 'unknown' or run.requested_from is not None)
            for value in (run.coverage_reason, run.error_code):
                if value is not None:
                    _nonempty(value, meaningful=True)
            for record in store.list_run_observations(run_id):
                observations.setdefault(record.message_id, []).append(record)
        for row in connection.execute(
            'SELECT source_system,identity_namespace,chat_id,source_message_id FROM messages'
        ):
            key = MessageKey(*row)
            message = store.get_message(key)
            versions = store.list_versions(key)
            records = sorted(observations.pop(message.id, []), key=lambda record: record.id)
            _require(bool(records) and bool(versions))
            _require([v.revision for v in versions] == list(range(1, len(versions) + 1)))
            revision, last_seen, last_present = 0, None, None
            for record in records:
                observation = _payload(record, key)
                _require(schema_version >= 2 or observation.author is None or observation.author.origin != 'reply_panel')
                _nonempty(record.observation_key)
                if revision == 0:
                    _require(observation.availability.state == 'present')
                _require(last_seen is None or record.observed_at >= last_seen)
                last_seen = record.observed_at
                if observation.availability.state == 'present':
                    last_present = record.observed_at
                if record.result == 'no_change':
                    _require(revision > 0 and record.effective_revision == revision)
                    _require(not any(v.created_by_observation_id == record.id for v in versions))
                else:
                    _require(record.result == ('inserted' if revision == 0 else 'updated'))
                    revision += 1
                    _require(record.effective_revision == revision and revision <= len(versions))
                    version = versions[revision - 1]
                    _require(version.created_by_observation_id == record.id
                             and version.recorded_at == record.recorded_at)
                    if revision > 1:
                        _require(_accepted(version) != _accepted(versions[revision - 2]))
            _require(revision == len(versions))
            _require(message.first_seen_at == records[0].observed_at
                     and message.last_seen_at == last_seen and message.last_present_at == last_present)
            for version in versions:
                for prefix in ('message_time', 'source_edited_at'):
                    precision = getattr(version, prefix + '_precision')
                    raw = getattr(version, prefix + '_raw')
                    if raw is None:
                        _require(precision == 'unknown'
                                 and getattr(version, prefix + '_value') is None
                                 and getattr(version, prefix + '_zone') is None)
                    else:
                        MessageTimeReading(raw, getattr(version, prefix + '_value'), precision,
                                           getattr(version, prefix + '_zone'))
                if version.author_name is not None:
                    AuthorReading(version.author_name, version.author_name_origin)
        _require(not observations)
        if schema_version >= 3:
            from .catalog import validate
            validate(store)
        if schema_version >= 4:
            from .replies import validate as validate_replies
            validate_replies(store)
        if schema_version >= 5:
            from .cases import validate as validate_cases
            validate_cases(store)
        if schema_version in (9,10,11):
            from .directory import validate as validate_directory
            validate_directory(store)
        if schema_version in (10,11):
            from .structure import state_at
            state_at(store)
        if schema_version in (7,8,9,10,11):
            from .flight_decisions import validate as validate_flights
            validate_flights(store)
        if schema_version == 11:
            for (recorded_at,) in connection.execute('SELECT recorded_at FROM manual_author_events'):
                try:
                    # Moscow display adds three hours to the normalized UTC instant.
                    _utc(recorded_at) + timedelta(hours=3)
                except (ValidationError, OverflowError):
                    raise ManualAuthorTimestampError() from None
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        raise StorageError('Invalid stored application representation') from exc
