"""Business categories of current unique reads, independent of saved DB totals."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, UTC
from threading import Event
from uuid import uuid4

import pytest

from max_logistics_collector.synthetic_demo import prepare_workspace, chat_fixture
from max_logistics_collector.refresh_sources import load_source
from max_logistics_collector.refresh_state import selected_period
from max_logistics_collector.message_refresh import execute, Batch
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage import TextReading
from max_logistics_collector.refresh_presentation import result_lines
from tests.test_message_refresh_qt import app, wait

NOW = datetime(2026, 11, 15, 18, tzinfo=UTC)


def period(first=6, last=15):
    return selected_period(date(2026, 11, first), date(2026, 11, last), NOW)


def assert_split(result, expected):
    assert result.categories == dict(zip(('accepted', 'clarification', 'excluded', 'not_included'), expected))
    assert result.messages_read == sum(expected) == sum(result.categories.values())
    text = '\n'.join(result_lines(result))
    for label, value in zip(('Принятые', 'Требуют уточнения', 'Исключённые вручную', 'Не включённые автоматически'), expected):
        assert '- '+label+': '+str(value) in text
    assert text.count('Из них:') == 1
    if result.message_counts:
        assert text.index('Не включённые автоматически:') < text.index('Сравнение с базой:')


@pytest.mark.parametrize('first,last,expected', [(1,15,(10,8,1,5)), (6,15,(7,4,1,2)), (2,2,(0,0,0,0))])
def test_full_narrow_empty_repeat_current_ids(tmp_path, first, last, expected):
    saved = prepare_workspace(tmp_path/'chat')
    source = load_source(saved)
    if first == 6:
        with source.open(period(), Event(), lambda e: None) as batches:
            ids = {o.key.source_message_id for b in batches for o in b.observations}
        assert ids == {'A4','A5','A6','A7','A8','A9','CORRECTED','C4','C5','C6','C8','EXCLUDED','N4','N5'}
        fixture = {m['id']: m for m in chat_fixture()['messages']}
        assert fixture['N4']['text'] == '' and fixture['N5']['text'] == 'Служебное сообщение без номера рейса.'
        with CorrectionSession(saved, ui_offset='+03:00') as session:
            view = session.projection()
            included = {r.record.source_message_id for r in (*view.accepted,*view.clarification,*view.excluded)}
            assert ids - included == {'N4','N5'}
    for _ in range(2):
        result = execute(saved, source, period(first,last))
        assert result.status == 'success'
        assert_split(result, expected)
        assert result.message_counts == ({'no_change':sum(expected)} if sum(expected) else {})
    with CorrectionSession(saved, ui_offset='+03:00') as session:
        p = session.projection()
        assert (len(p.accepted),len(p.clarification),len(p.excluded),p.not_included) == (10,8,1,5)


def test_manual_exclusion_after_correction_uses_effective_current_decision(tmp_path):
    saved = prepare_workspace(tmp_path/'manual')
    with CorrectionSession(saved, ui_offset='+03:00') as session:
        row = next(r for r in session.projection().accepted if r.record.source_message_id == 'CORRECTED')
        before = row.record.current_version
        session.exclude(row, 'Служебный запрос, не относится к качеству загрузки', str(uuid4()))
        decisions = session.saved_snapshot().decisions
    result = execute(saved, load_source(saved), period())
    assert_split(result, (6,4,2,2))
    assert result.message_counts == {'no_change':14}
    with CorrectionSession(saved, ui_offset='+03:00') as session:
        row = next(r for r in session.projection().excluded if r.record.source_message_id == 'CORRECTED')
        assert row.record.current_version == before and session.saved_snapshot().decisions == decisions


def test_partial_read_duplicates_and_unreadable_not_whole_database(tmp_path):
    saved = prepare_workspace(tmp_path/'partial')
    source = load_source(saved)
    fixture = {m['id']: m for m in chat_fixture()['messages']}
    class Partial:
        scope = source.scope
        @contextmanager
        def open(self, requested, cancel, progress):
            values = tuple(source.observation(fixture[key], datetime.now(UTC)) for key in ('A4','C4','EXCLUDED','N4','N5'))
            bad = replace(values[-1], text=TextReading('absent'))
            yield iter([Batch((*values[:-1],values[0],bad,bad))])
    result = execute(saved, Partial(), period())
    assert result.status == 'incomplete' and not result.checked
    assert_split(result, (1,1,1,1))
    assert result.message_counts == {'no_change':4} and result.read_errors == 1
    text = '\n'.join(result_lines(result))
    assert text.index('Не удалось прочитать сообщений: 1') > text.index('Сравнение с базой:')
    assert sum(result.counts.values()) == 7


def test_native_qt_breakdown_zeros_and_reopen(app, tmp_path):
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QDateEdit, QPushButton, QPlainTextEdit, QLabel
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.refresh_dialog import request_dialog
    from max_logistics_collector.desktop_workspace import DesktopSession
    from max_logistics_collector.collection_workflow import CollectionSession
    saved = prepare_workspace(tmp_path/'qt')
    with DesktopSession(saved) as session:
        CollectionSession(session.store).retry_backup(timeout=60)
    source = load_source(saved)
    with CorrectionSession(saved, ui_offset='+03:00') as controller:
        window = make_window(controller.projection(), controller, refresh_source=source)
        window.show()
        def start(d):
            requested = d.period
            window.launch_refresh(lambda cancel,progress:execute(saved,source,requested,cancel=cancel,progress=progress),dialog=d)
        snapshot = controller.saved_snapshot()
        dialog = request_dialog(window,snapshot.collection_runs,source,clock=lambda:NOW,backup_state=snapshot.collection_backup,on_start=start)
        dialog.show()
        for first,last,expected in ((6,15,(7,4,1,2)), (2,2,(0,0,0,0))):
            dialog.findChild(QDateEdit,'messageDateFrom').setDate(QDate(2026,11,first))
            dialog.findChild(QDateEdit,'messageDateTo').setDate(QDate(2026,11,last))
            start_button = dialog.findChild(QPushButton,'startMessageRefresh')
            assert start_button.isEnabled(), 'test history must be ready for refresh'
            start_button.click()
            wait(app,lambda:not window.refresh_busy)
            assert_split(window.last_refresh_result,expected)
            text = dialog.findChild(QPlainTextEdit,'refreshResult').toPlainText()
            assert 'Из них:' in text and '- Не включённые автоматически: '+str(expected[-1]) in text
        dialog.reject()
        snapshot = window.refresh_snapshot()
        again = request_dialog(window,snapshot.collection_runs,source,clock=lambda:NOW,backup_state=snapshot.collection_backup)
        again.show(); app.processEvents()
        assert not again.findChild(QPlainTextEdit,'refreshResult').isVisible()
        assert not again.findChild(QLabel,'refreshCurrentCounts').text()
        again.reject(); window.close(); app.processEvents()
