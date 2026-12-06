"""Synthetic network envelopes, persisted history and message-scoped decisions."""
from datetime import date, datetime
from uuid import uuid4

import pytest

from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.message_refresh import execute
from max_logistics_collector.network_read import observer
from max_logistics_collector.network_read.source import PassiveSource
from max_logistics_collector.saved_flights import classify
from max_logistics_collector.storage import MessageKey, RequestedPeriod
from tests.statistics_exclusion_fixture import prepare_workspace


CHAT = '42'
STAMP = int(datetime(2026, 12, 5, 18, 56, tzinfo=observer.ZONE).timestamp() * 1000)
PERIOD = RequestedPeriod(datetime(2026, 12, 5, tzinfo=observer.ZONE),
                         datetime(2026, 12, 6, tzinfo=observer.ZONE))
NUMBER = '0412MOIROV1'
CAPTION = 'Загрузка ' + NUMBER


def card(mid, text='', *, relation=None, caption=CAPTION):
    envelope = dict(id=mid, time=STAMP, sender=7, text=text, attaches=[])
    if relation:
        envelope['link'] = {'type': relation, 'message': {'id': 11, 'text': caption}}
    return observer.parse(envelope)


def key(mid):
    return MessageKey('max', 'max_link', CHAT, observer.token(mid))


def read(workspace, *cards):
    source = PassiveSource(workspace, CHAT, lambda *_: ([cards], None, 0), selectable=True)
    result = execute(workspace, source, PERIOD)
    assert result.stop_reason == 'coverage_not_confirmed'
    return result.message_counts


def by_key(rows):
    return {row.key[-1]: row for row in rows}


@pytest.mark.parametrize('legacy', [False, True])
def test_forwarded_caption_uses_own_card_and_survives_reread_and_exclusion(tmp_path, legacy):
    workspace = prepare_workspace(tmp_path / 'history')
    if legacy:
        # The old observer preserved the envelope relation but discarded the nested text.
        assert read(workspace, card(22, relation='FORWARD', caption=None)) == {'inserted': 1}
        with CorrectionSession(workspace) as session:
            old = session.store.get_message(key(22))
            assert classify([old], {'MOI', 'ROV'}).not_included_reasons == {'no_candidate': 1}
            assert old.current_version.text == '' and old.current_version.forwarded_text is None

    forward = card(22, relation='FORWARD')
    assert read(workspace, forward) == ({'no_change': 1} if legacy else {'inserted': 1})
    assert read(workspace, card(11, CAPTION), card(33, relation='QUOTE'),
                card(44, relation='REPLY')) == {'inserted': 3}

    with CorrectionSession(workspace) as session:
        view = session.projection()
        rows = by_key(view.accepted)
        original, forwarded = rows[key(11).source_message_id], rows[key(22).source_message_id]
        assert original.number_text == forwarded.number_text == NUMBER
        assert original.number_source is None and forwarded.number_source == 'из пересылки'
        assert forwarded.flight_date == date(2026, 12, 4)
        assert forwarded.record.id != original.record.id
        assert forwarded.record.current_version.text == ''
        assert forwarded.record.current_version.forwarded_text == CAPTION
        if legacy:
            assert forwarded.record.id == old.id
            assert forwarded.record.current_version.revision == old.current_version.revision
        assert len(session.store.list_versions(key(22))) == 1
        retained = [session.store.get_message(key(mid)) for mid in (33, 44)]
        assert classify(retained, {'MOI', 'ROV'}).not_included_reasons == {'no_candidate': 2}
        assert all(record.current_version.forwarded_text is None for record in retained)

        excluded_view, _ = session.exclude(forwarded, 'Синтетическое исключение', str(uuid4()))
        assert len(excluded_view.accepted) == len(view.accepted) - 1
        assert key(11).source_message_id in by_key(excluded_view.accepted)
        excluded = by_key(excluded_view.excluded)[key(22).source_message_id]
        decision = excluded.exclusion
        assert excluded.number_text == NUMBER and excluded.number_source == 'из пересылки'

    assert read(workspace, forward) == {'no_change': 1}
    assert read(workspace, card(22, relation='FORWARD', caption=None)) == {'no_change': 1}
    with CorrectionSession(workspace) as session:
        view = session.projection()
        assert by_key(view.accepted)[key(11).source_message_id].number_text == NUMBER
        excluded = by_key(view.excluded)[key(22).source_message_id]
        assert excluded.exclusion == decision
        assert excluded.record.id == forwarded.record.id
        assert excluded.record.current_version == forwarded.record.current_version
        assert len(session.store.list_versions(key(22))) == 1


@pytest.mark.parametrize('relation,text,caption,expected', [
    ('FORWARD', '', CAPTION, CAPTION),
    ('FORWARD', ' ', CAPTION, None),
    ('FORWARD', 'Собственная подпись', CAPTION, None),
    ('FORWARD', '', {'text': CAPTION}, None),
    ('FORWARD', '', ' ', None),
    ('QUOTE', '', CAPTION, None),
    ('REPLY', '', CAPTION, None),
])
def test_forwarded_caption_only_for_confirmed_empty_own_text(relation, text, caption, expected):
    parsed = card(22, text, relation=relation, caption=caption)
    assert parsed.text == text
    assert parsed.forwarded_text == expected


@pytest.mark.parametrize('caption,expected', [
    ('Загрузка 0412moirov1', 'format'),
    ('Загрузка 3212MOIROV1', 'date_invalid'),
    ('Загрузка 0412XYZROV1', 'unknown_terminal'),
])
def test_forwarded_number_uses_normal_validation(tmp_path, caption, expected):
    workspace = prepare_workspace(tmp_path / 'history')
    assert read(workspace, card(22, relation='FORWARD', caption=caption)) == {'inserted': 1}
    with CorrectionSession(workspace) as session:
        row = by_key(session.projection().clarification)[key(22).source_message_id]
        assert expected in row.reasons
        assert row.number_source == 'из пересылки'


def test_late_caption_preserves_historical_undo_and_appears_in_backup_comparison(tmp_path):
    from contextlib import closing
    import sqlite3

    from max_logistics_collector.backup_comparison import differences
    from max_logistics_collector.storage import MessageObservation, MessageTimeReading, RunScope, TextReading
    from max_logistics_collector.storage.health import validate_history

    workspace = prepare_workspace(tmp_path / 'history')
    assert read(workspace, card(22, CAPTION)) == {'inserted': 1}
    with closing(sqlite3.connect(':memory:')) as earlier:
        with CorrectionSession(workspace) as session:
            original = by_key(session.projection().accepted)[key(22).source_message_id]
            session.exclude(original, 'Синтетическое исключение', str(uuid4()))

            # A legacy collector could save a new empty own-text revision.
            # Undo on that revision was legal even though there was no candidate.
            run = session.store.start_run(RunScope('max', 'max_link', CHAT), 'browser')
            session.store.observe(run, 'old-empty', MessageObservation(
                key(22), datetime.now(observer.ZONE), TextReading('complete', ''),
                message_time=MessageTimeReading('18:56', '2026-12-05T18:56', 'minute', '+03:00'),
            ))
            session.store.finish_run(run, 'succeeded')
            stale = by_key(session.projection().clarification)[key(22).source_message_id]
            assert 'decision_stale' in stale.reasons
            session.undo_exclusion(stale, 'Синтетическая отмена', str(uuid4()))
            before = session.store.flight_decision_snapshot()
            assert before['history'][-1]['basis']['raw_fragments'] == []
            assert 'forwarded_text_sha256' not in before['history'][-1]['basis']
            session.store._connection.backup(earlier)

        with CorrectionSession(workspace) as session:
            run = session.store.start_run(RunScope('max', 'max_link', CHAT), 'browser')
            enriched = session.store.observe(run, 'reread-with-caption', MessageObservation(
                key(22), datetime.now(observer.ZONE), TextReading('complete', ''), forwarded_text=CAPTION,
            ))
            session.store.finish_run(run, 'succeeded')
            assert enriched.result == 'no_change'
            validate_history(session.store._connection)
            accepted = by_key(session.projection().accepted)[key(22).source_message_id]
            assert accepted.number_text == NUMBER and accepted.number_source == 'из пересылки'
            assert accepted.record.current_version.revision == stale.record.current_version.revision
            assert session.store.flight_decision_snapshot() == before
            change = differences(session.store._connection, earlier)
            assert change.counts == (0, 0, 1, 0, 0)
            assert f'Номер из пересылки: {NUMBER}' in change.details
            assert '05.12.2026' in change.date_summary
