"""Normal network refresh integration and safe current-chat witness."""
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from max_logistics_collector.network_read import observer
from max_logistics_collector.support_details import exception_record
from max_logistics_collector.message_refresh import RefreshResult
from max_logistics_collector.support_export import _result_record


def pack(value):
    if isinstance(value,dict):
        return bytes([0x80+len(value)])+b''.join(pack(k)+pack(v) for k,v in value.items())
    if isinstance(value,list):
        return bytes([0x90+len(value)])+b''.join(map(pack,value))
    if isinstance(value,str):
        return bytes([0xa0+len(value)])+value.encode()
    if value < 0:
        return b'\xd3'+value.to_bytes(8,'big',signed=True)
    return b'\xcf'+value.to_bytes(8,'big')


def packet(code,seq,body):
    value=pack(body)
    return bytes([1,0,0,seq,0,code])+len(value).to_bytes(4,'big')+value


@pytest.mark.parametrize(('variant','accepted'), [
    ('matching',True), ('no_reply',False), ('old_request',False), ('other_chat',False),
    ('other_socket',False), ('not_paired',False), ('different_message',False),
    ('push',False), ('disconnected',False), ('conflicting_replies',False), ('removed',False),
    ('delayed',False), ('missing_last',False), ('duplicate_reply',False), ('later_pending',False), ('overflow',False),
])
def test_current_end_uses_only_fresh_paired_evidence(variant,accepted):
    end=1_795_800_000_000
    low=end-3600000
    row=dict(id=12,time=end-500000,sender=7,text='example',attaches=[])
    old=dict(row,id=10,time=low-10000)
    net=observer.PassiveFrames(42,start_ms=low,end_ms=end)
    net.active=True
    net.receive(1,'out',packet(19,1,{}))
    login=dict(profile=dict(contact=dict(id=5)),
               chats=[dict(id=42,lastMessage=row)],time=end-200000)
    net.receive(1,'in',packet(19,1,login))
    socket=2 if variant=='other_socket' else 1
    elapsed=(end-1 if variant=='old_request' else end+1)/1000
    with patch.object(observer.time,'time',return_value=elapsed):
        net.receive(socket,'out',packet(48,2,{'chatIds':[41 if variant=='other_chat' else 42]}))
        if variant!='no_reply':
            last=dict(row,id=13) if variant=='different_message' else row
            net.receive(socket,'in',packet(48,3 if variant=='not_paired' else 2,
                                          {'chats':[{'id':42,'lastMessage':last}]}))
        if variant in ('conflicting_replies','removed','delayed','missing_last','later_pending'):
            net.receive(1,'out',packet(48,4,{'chatIds':[42]}))
            target={'id':42}
            if variant in ('removed','delayed'):
                target['lastMessage']=dict(row,status=variant.upper())
            if variant=='conflicting_replies':
                target['lastMessage']=dict(row,id=15)
            if variant!='later_pending':
                net.receive(1,'in',packet(48,4,{'chat':target}))
        if variant=='overflow':
            for seq in range(3,130):
                net.receive(2,'out',packet(48,seq,{'chatIds':[99]}))
            net.receive(1,'out',packet(48,131,{'chatIds':[42]}))
            net.receive(1,'in',packet(48,131,{'chat':{'id':42,'lastMessage':dict(row,status='REMOVED')}}))
        if variant=='duplicate_reply':
            net.receive(1,'in',packet(48,2,{'chat':{'id':42,'lastMessage':row}}))
    net.receive(1,'out',packet(49,5,{'chatId':42,'from':row['time']}))
    net.receive(1,'in',packet(49,5,{'messages':[old,row]}))
    if variant=='push':net.receive(1,'in',packet(128,6,{'chatId':42}))
    if variant=='disconnected':net.closed.add(1)
    assert observer.live_end(net) is accepted
    assert (observer.finish_observation(net) is None) is accepted
    diagnostics=observer.network_details(net)
    assert diagnostics['upper_live_witness']==int(accepted)
    assert diagnostics['upper_login_end_delta_ms']==-200000
    record=_result_record(RefreshResult('error',None,source_details=diagnostics))
    assert record['source_details']==diagnostics


@pytest.mark.parametrize(('request_chat', 'response_chat', 'reason'), [
    (41, 41, 'network_no_history_pages'),
    (42, 41, 'network_response_chat_mismatch'),
])
def test_network_history_needs_configured_chat_id(request_chat, response_chat, reason):
    net = observer.PassiveFrames(42, start_ms=1000, end_ms=2000)
    net.active = True  # The visible heading and history area matched.
    row = dict(id=12, time=1500, sender=7, text='fixture', attaches=[])
    net.receive(1, 'out', packet(49, 5, {'chatId': request_chat, 'from': 2001}))
    net.receive(1, 'in', packet(49, 5, {'chatId': response_chat, 'messages': [row]}))
    assert not net.pages
    assert observer.finish_observation(net) == reason


def test_browser_primary_error_survives_cleanup_exception():
    class Context:
        def close(self):
            raise OSError('private closure details')
    def run(_):
        raise TimeoutError('private original details')
    _,reason,_,issues,_=observer.close_context(observer.PassiveFrames(42),Context(),run)
    assert reason=='network_browser_interrupted'
    from max_logistics_collector.network_read.source import network_failure
    error=network_failure(reason,issues.primary,issues.cleanup)
    data=exception_record(error)
    assert data['type']=='TimeoutError'
    assert data['secondary_diagnostic_errors'][0]['type']=='OSError'
    assert 'private' not in str(data)


def test_regular_refresh_footer_and_diagnostic_period():
    from threading import Event

    from PySide6.QtCore import QDate, QPoint, QRect
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication, QDateEdit, QPlainTextEdit, QPushButton, QScrollArea

    from max_logistics_collector.refresh_dialog import request_dialog
    from max_logistics_collector.network_read.source import NetworkSource
    from max_logistics_collector.storage import RequestedPeriod

    app = QApplication.instance() or QApplication([])
    source = object.__new__(NetworkSource)
    source.scope = 'fixture'
    cutoff = datetime(2026,11,27,12,15,25,tzinfo=timezone.utc)
    start = datetime(2026,11,26,21,tzinfo=timezone.utc)
    picked, reports = [], []
    dialog = request_dialog(None, (), source, clock=lambda: cutoff, backup_state={'state':'ready'},
                            on_start=lambda value: picked.append(value.period), on_report=reports.append)
    try:
        dialog.show()
        app.processEvents()
        assert dialog.findChild(QPushButton, 'repeatNetworkPeriod') is None
        report, update, cancel = (dialog.findChild(QPushButton, name) for name in
                                  ('reportRefreshProblem', 'startMessageRefresh', 'cancelMessageRefresh'))
        scroll = dialog.findChild(QScrollArea)
        font = QFont(dialog.font())
        font.setPointSize(18)
        dialog.setFont(font)
        group = update.parentWidget()
        assert report.parentWidget() is dialog and group.parentWidget() is dialog
        assert cancel.parentWidget() is group

        def geometry(widget):
            return QRect(widget.mapTo(dialog, QPoint()), widget.size())

        def check_footer(*, wrapped):
            left, first, last = map(geometry, (report, update, cancel))
            assert first.top() == last.top()
            assert left.x() == scroll.x() and last.right() == scroll.geometry().right()
            assert first.right() < last.x()
            if wrapped:
                assert left.bottom() < first.top()
            else:
                assert left.top() == first.top() and left.right() < first.x()
            assert all(dialog.rect().contains(rect) for rect in (left, first, last))

        dialog.resize(report.sizeHint().width() + group.sizeHint().width() + 60, 300)
        app.processEvents()
        check_footer(wrapped=False)
        dialog.resize(max(report.sizeHint().width(), group.sizeHint().width()) + 60, 300)
        app.processEvents()
        check_footer(wrapped=True)
        assert not report.isEnabled()

        dialog.findChild(QDateEdit, 'messageDateFrom').setDate(QDate(2026,11,27))
        update.click()
        assert picked == [RequestedPeriod(start, cutoff)]
        period = picked[0]
        for status, reason, available in (
            ('error', 'network_request_unanswered', True),
            ('incomplete', 'coverage_not_confirmed', False),
            ('incomplete', 'network_upper_boundary_not_observed', False),
            ('cancelled', None, True),
        ):
            dialog.begin(Event())
            app.processEvents()
            check_footer(wrapped=True)
            assert not report.isEnabled()
            value = RefreshResult(status, period, stop_reason=reason, read_errors=0)
            dialog.finish(value, (), {'state':'ready'})
            assert report.isEnabled() == available
            assert report.isVisible() == (reason != 'network_upper_boundary_not_observed')
            assert bool(dialog.findChild(QPlainTextEdit, 'refreshResult').styleSheet()) == (status == 'error')
            report.click()
            assert _result_record(value)['requested_period'] == ['2026-11-27T00:00:00+03:00', '2026-11-27T15:15:25+03:00']
            assert dialog.findChild(QPlainTextEdit, 'refreshResult').toPlainText().startswith({
                'error':'Чтение остановлено', 'incomplete':'Чтение завершено', 'cancelled':'Чтение отменено'
            }[status])
        assert reports == [dialog, dialog]
    finally:
        dialog.close()
        app.processEvents()


def test_manual_close_during_login_is_distinguished_from_driver_failure(monkeypatch, tmp_path):
    from contextlib import contextmanager
    from threading import Event
    from max_logistics_collector import desktop_login, max_browser

    class TargetClosedError(Exception):
        pass
    class Page:
        closed=False
        def is_closed(self):
            return self.closed
        def wait_for_timeout(self,_):
            self.closed=True
            raise TargetClosedError()
    @contextmanager
    def browser(*_):
        yield Page()
    class Channel:
        reports=[]
        def send(self,value):
            self.reports.append(value)
        def close(self):
            pass
    monkeypatch.setattr(max_browser,'browser_session',browser)
    go=Event()
    go.set()
    channel=Channel()
    desktop_login._worker(tmp_path,{'chat_url':'local'},None,go,Event(),Event(),channel)
    assert channel.reports==['opened','window_closed']

def test_load_network_source_validates_paths_before_browser_start(monkeypatch,tmp_path):
    import json
    from max_logistics_collector import history_probe
    from max_logistics_collector.refresh_sources import load_source
    from max_logistics_collector.network_read.source import NetworkSource
    monkeypatch.setattr(history_probe,'workspace_path',lambda path:path)
    (tmp_path/'refresh-source.json').write_text(json.dumps({'format':1,'kind':'max_network','chat_id':'42',
        'browser_workspace':str(tmp_path),'runtime':str(tmp_path)}),encoding='utf8')
    assert isinstance(load_source(tmp_path),NetworkSource)
    original = tmp_path/'refresh-source.json'
    value = json.loads(original.read_bytes())
    value['runtime'] = str(tmp_path/'absent-old-installation')
    original.write_text(json.dumps(value), encoding='utf8')
    before = original.read_bytes()
    assert load_source(tmp_path, program_runtime=tmp_path).runtime == tmp_path
    assert original.read_bytes() == before


def test_network_identity_is_compared_before_filter_and_against_current_history(tmp_path):
    from datetime import timedelta
    from threading import Event
    from types import SimpleNamespace
    from max_logistics_collector.network_read.observer import Message, token
    from max_logistics_collector.network_read.source import PassiveSource, PERIOD

    timestamp = int((PERIOD.requested_from + timedelta(minutes=1)).timestamp() * 1000)
    boundary = int(PERIOD.requested_from.timestamp() * 1000)
    def message(mid, time, text):
        return Message(mid, time, text, 11, 'none', None, (), 'not_reviewed')

    pages = [[message(1, timestamp, 'Старый текст'), message(2, boundary - 1, 'Спорная дата')],
             [message(2, boundary, 'Спорная дата'), message(3, timestamp, 'Новый текст')]]
    source = PassiveSource(tmp_path, '1', lambda *_: (pages, None, 1), selectable=True)
    def lookup(key):
        if key.source_message_id == token(1):
            return SimpleNamespace(current_version=SimpleNamespace(
                availability='present', text='Действующий текст', message_time_value=None))

    with source.open_with_history(PERIOD, Event(), lambda _: None, lookup) as batches:
        only = next(batches).observations[0]
        assert only.key.source_message_id == token(3)
        with pytest.raises(RuntimeError, match='network_version_conflict'):
            next(batches)
    assert source.details['quarantined'] == 2


def test_network_cutoff_uses_milliseconds_before_truncating_store_time(tmp_path):
    from threading import Event
    from max_logistics_collector.network_read.observer import Message, token
    from max_logistics_collector.network_read.source import PassiveSource, PERIOD
    from max_logistics_collector.storage import RequestedPeriod

    end = PERIOD.requested_from.replace(second=25, microsecond=500000)
    period = RequestedPeriod(PERIOD.requested_from, end)
    boundary = int(end.timestamp() * 1000)
    messages = [Message(i, boundary + delta, str(i), 11, 'none', None, (), 'not_reviewed')
                for i, delta in enumerate((-1, 0, 1, 22500), 1)]
    source = PassiveSource(tmp_path, '1', lambda *_: ([messages], None, 1), selectable=True)
    with source.open_with_history(period, Event(), lambda _: None, lambda _: None) as stream:
        batch, = list(stream)
    saved, = batch.observations
    assert saved.key.source_message_id == token(1)
    assert saved.message_time.precision == 'minute'
    assert not batch.checked


def test_network_metadata_for_message_absent_after_restore_cannot_block_it(tmp_path):
    import hashlib
    import json
    from threading import Event
    from max_logistics_collector.network_read.observer import Message, token
    from max_logistics_collector.network_read.source import PassiveSource, PERIOD

    timestamp = int(PERIOD.requested_from.timestamp() * 1000)
    key = token(1)
    meta = tmp_path/'passive-network-private.json'
    active = {'volume_serial': 'synthetic-volume', 'file_id': 'synthetic-file'}
    identity = {'storage_id': 'synthetic-store', 'active': active}
    previous = {'text_sha256': hashlib.sha256(b'old').hexdigest(), 'time_ms': timestamp, 'sender': 11}
    meta.write_text(json.dumps({'database': {'storage_id': identity['storage_id'], **active},
                                'messages': {key: previous}}), encoding='utf8')
    message = Message(1, timestamp, 'new', 11, 'none', None, (), 'not_reviewed')
    source = PassiveSource(tmp_path, '1', lambda *_: ([[message]], None, 1), selectable=True)
    with source.open_with_history(PERIOD, Event(), lambda _: None, lambda _: None,
                                  storage_identity=identity) as batches:
        batch, = batches
    assert batch.observations[0].text.value == 'new'
    assert source.details['quarantined'] == 0
    assert json.loads(meta.read_bytes())['messages'][key]['text_sha256'] == hashlib.sha256(b'new').hexdigest()


@pytest.mark.parametrize('status', ['REMOVED', 'DELAYED'])
def test_network_unavailable_rows_are_never_present(status):
    from max_logistics_collector.network_read.observer import parse
    with pytest.raises(ValueError, match='network_record_unavailable'):
        parse(dict(id=1, time=1700000000000, sender=11, text='old', attaches=[], status=status))


def test_network_record_conflicting_with_saved_second_is_quarantined(tmp_path):
    from threading import Event
    from types import SimpleNamespace
    from max_logistics_collector.network_read.observer import Message
    from max_logistics_collector.network_read.source import PassiveSource, PERIOD

    old = PERIOD.requested_from.replace(second=45)
    stamp = int(old.replace(second=20).timestamp() * 1000)
    row = Message(1, stamp, 'same', 11, 'none', None, (), 'not_reviewed')
    current = SimpleNamespace(availability='present', text='same', message_time_zone='+03:00',
                              message_time_value=old.isoformat(timespec='seconds')[:19])
    source = PassiveSource(tmp_path, '1', lambda *_: ([[row]], None, 0), selectable=True)
    with source.open_with_history(PERIOD, Event(), lambda _: None,
                                  lambda _: SimpleNamespace(current_version=current)) as batches:
        with pytest.raises(RuntimeError, match='network_version_conflict'):
            next(batches)


@pytest.mark.parametrize('existing', [False, True], ids=['new-id', 'existing-id'])
def test_paired_overlap_conflict_excludes_disputed_message_before_sqlite(tmp_path, existing):
    from max_logistics_collector.desktop_workspace import DesktopSession
    from max_logistics_collector.message_refresh import execute
    from max_logistics_collector.network_read.source import PassiveSource, PERIOD
    from max_logistics_collector.storage import MessageKey
    from max_logistics_collector.synthetic_demo import prepare_workspace

    left = int(PERIOD.requested_from.timestamp() * 1000)
    right = int(PERIOD.requested_to.timestamp() * 1000)
    net = observer.PassiveFrames(42, start_ms=left, end_ms=right)
    net.active = True
    disputed = dict(id=73, time=left+1000, sender=11, text='first version', attaches=[])
    independent = dict(disputed, id=74, time=left+2000, text='independent')
    old = dict(disputed, id=72, time=left-1000)
    net.receive(1, 'out', packet(49, 1, {'chatId': 42, 'from': right}))
    net.receive(1, 'in', packet(49, 1, {'messages': [disputed, independent]}))
    net.receive(1, 'out', packet(49, 2, {'chatId': 42, 'from': disputed['time']}))
    net.receive(1, 'in', packet(49, 2, {'messages': [old, dict(disputed, text='second version')]}))
    assert net.fault == 'network_overlap_conflict'

    class Context:
        def close(self):
            pass

    outcome = observer.close_context(net, Context(), lambda _: None)
    workspace = prepare_workspace(tmp_path/'workspace')
    disputed_key = MessageKey('max', 'max_link', '42', observer.token(73))
    before = None
    if existing:
        saved = observer.parse(dict(disputed, text='existing version', sender=21))
        seed = PassiveSource(workspace, '42', lambda *_: ([[saved]], None, 0), selectable=True)
        assert execute(workspace, seed, PERIOD).message_counts == {'inserted': 1}
        with DesktopSession(workspace) as session:
            before = session.store.get_message(disputed_key)

    source = PassiveSource(workspace, '42', lambda *_: outcome, selectable=True)
    result = execute(workspace, source, PERIOD)
    assert result.stop_reason == 'network_overlap_conflict' and not result.checked
    assert result.message_counts == {'inserted': 1} and result.source_details['quarantined'] == 1
    with DesktopSession(workspace) as session:
        kept_key = MessageKey('max', 'max_link', '42', observer.token(74))
        assert session.store.get_message(disputed_key) == before
        assert session.store.get_message(kept_key).current_version.text == 'independent'


def test_network_missing_witness_after_sqlite_commit_does_not_assign_a_new_sender(tmp_path, monkeypatch):
    from dataclasses import replace
    import os

    from max_logistics_collector.desktop_workspace import DesktopSession
    from max_logistics_collector.message_refresh import execute
    from max_logistics_collector.network_read.source import PassiveSource, PERIOD
    from max_logistics_collector.storage import MessageKey
    from max_logistics_collector.synthetic_demo import prepare_workspace

    workspace = prepare_workspace(tmp_path/'workspace')
    stamp = int(PERIOD.requested_from.timestamp() * 1000) + 1000
    first = observer.parse(dict(id=73, time=stamp, sender=11, text='same text', attaches=[]))
    alternative = replace(first, sender=99, name='Different synthetic author',
                          name_source='max_contact_browser_cache')
    key = MessageKey('max', 'max_link', '42', observer.token(73))
    sidecar = workspace/'passive-network-private.json'

    def collect(row):
        return execute(workspace, PassiveSource(workspace, '42', lambda *_: ([[row]], None, 0),
                                                selectable=True), PERIOD)

    atomic_replace = os.replace
    def fail_only_witness(path_from, path_to):
        if path_to == sidecar:
            raise PermissionError('synthetic witness publication failure')
        return atomic_replace(path_from, path_to)

    with monkeypatch.context() as fault:
        fault.setattr(os, 'replace', fail_only_witness)
        first_result = collect(first)
    assert first_result.stop_reason == 'network_metadata_save_failed'
    assert first_result.message_counts == {'inserted': 1}
    assert not sidecar.exists()
    for _ in range(2):
        result = collect(alternative)
        assert result.stop_reason == 'coverage_not_confirmed' and result.message_counts == {'no_change': 1}
        assert result.source_details['sender_unverified'] == 1
        assert _result_record(result)['source_details']['sender_unverified'] == 1
        assert not sidecar.exists()
    with DesktopSession(workspace) as session:
        record = session.store.get_message(key)
        assert record.current_version.text == 'same text' and record.effective_author_name is None


def test_network_existing_verified_sender_allows_name_but_quarantines_changed_sender(tmp_path):
    from dataclasses import replace
    from max_logistics_collector.desktop_workspace import DesktopSession
    from max_logistics_collector.message_refresh import execute
    from max_logistics_collector.network_read.source import PassiveSource, PERIOD
    from max_logistics_collector.storage import MessageKey
    from max_logistics_collector.synthetic_demo import prepare_workspace

    workspace = prepare_workspace(tmp_path/'workspace')
    stamp = int(PERIOD.requested_from.timestamp() * 1000) + 1000
    first = observer.parse(dict(id=74, time=stamp, sender=11, text='same text', attaches=[]))
    verified = replace(first, name='Same synthetic author', name_source='max_contact_browser_cache')
    alternative = replace(verified, sender=99, name='Different synthetic author')
    key = MessageKey('max', 'max_link', '42', observer.token(74))

    def collect(row):
        return execute(workspace, PassiveSource(workspace, '42', lambda *_: ([[row]], None, 0),
                                                selectable=True), PERIOD)

    assert collect(first).message_counts == {'inserted': 1}
    with DesktopSession(workspace) as reopened:
        identity = reopened.store.storage_identity()
    matching = collect(verified)
    assert matching.message_counts == {'updated': 1}
    assert matching.source_details['sender_unverified'] == 0
    with DesktopSession(workspace) as reopened:
        assert reopened.store.storage_identity() == identity
    result = collect(alternative)
    assert result.stop_reason == 'network_version_conflict' and result.source_details['quarantined'] == 1
    with DesktopSession(workspace) as session:
        assert session.store.get_message(key).effective_author_name == 'Same synthetic author'


@pytest.mark.parametrize('fault', ['upper', 'read', 'lower_missing', 'cleanup', 'write', 'backup', 'final_backup'])
def test_network_upper_boundary_with_saved_messages(tmp_path, monkeypatch, fault):
    from max_logistics_collector.collection_workflow import CollectionSession
    from max_logistics_collector.desktop_workspace import DesktopSession
    from max_logistics_collector.managed import _ManagedStore
    from max_logistics_collector.message_refresh import UPPER_BOUNDARY_UNCONFIRMED, execute
    from max_logistics_collector.network_read.presentation import show_result
    from max_logistics_collector.network_read.source import PERIOD, PassiveSource
    from max_logistics_collector.refresh_presentation import history
    from max_logistics_collector.storage import StorageError
    from max_logistics_collector.support_export import read
    from max_logistics_collector.synthetic_demo import prepare_workspace

    workspace = prepare_workspace(tmp_path / 'workspace')
    lower = int(PERIOD.requested_from.timestamp() * 1000)
    rows = [observer.parse(dict(id=100+i, time=lower+i*1000, sender=11,
                                text=f'synthetic message {i}', attaches=[])) for i in range(11)]

    def source(outcome):
        return PassiveSource(workspace, '42', lambda *_: outcome, selectable=True)

    if fault == 'upper':
        assert execute(workspace, source(([[rows[1]]], None, 0)), PERIOD).message_counts == {'inserted': 1}
    reason = 'network_request_unanswered' if fault == 'read' else UPPER_BOUNDARY_UNCONFIRMED
    issues = observer.BrowserFailures(cleanup=(OSError('synthetic browser close failure'),)) if fault == 'cleanup' else ()
    page = rows[1:] if fault == 'lower_missing' else rows
    if fault != 'lower_missing':
        from dataclasses import replace
        page = [replace(rows[0], stamp=lower-1000), *rows[1:]]

    def fail(*args, **kwargs):
        error = StorageError('synthetic storage failure')
        error.winerror = 5
        raise error

    if fault == 'write':
        monkeypatch.setattr(CollectionSession, 'observe', fail)
    if fault == 'backup':
        monkeypatch.setattr(_ManagedStore, 'backup_to', fail)
    if fault == 'final_backup':
        publish = _ManagedStore.publish_backup

        def fail_final(store, *args, **kwargs):
            if kwargs.get('trigger') == 'run':
                fail()
            return publish(store, *args, **kwargs)

        monkeypatch.setattr(_ManagedStore, 'publish_backup', fail_final)

    adapter = source(([page], reason, 0, issues))
    result = execute(workspace, adapter, PERIOD)
    text, attention, share = show_result(result)
    assert not result.checked and result.technical_journal_saved
    journal, missing = read(workspace)
    assert not missing
    row = max(journal, key=lambda record: record['time'])
    assert row['confirmed_bounds'] == [] and row['stop_reason'] == result.stop_reason
    assert row['status'] == result.status

    if fault in ('backup', 'final_backup'):
        diagnostic = row['backup_diagnostic']
        assert diagnostic['stage'] == ('prepare' if fault == 'backup' else 'publish')
        assert diagnostic['elapsed_s'] >= 0 and diagnostic['winerror'] == 5
        assert result.backup_diagnostic['stage'] == diagnostic['stage']
        assert result.backup_diagnostic['elapsed_s'] == diagnostic['elapsed_s']

    if result.run_id is not None:
        with DesktopSession(workspace) as session:
            run = session.store._fetch_run(result.run_id)
        unbacked = {'unbacked_run_ids': [run.id]} if fault == 'final_backup' else None
        shown = history((run,), adapter.scope, backup_state=unbacked, limited=True)
        assert not shown['checked'] and shown['status_error'] == (fault != 'upper')
        assert shown['status'] == ('Чтение завершено' if fault == 'upper' else 'Чтение остановлено')

    if fault == 'upper':
        assert result.status == 'incomplete' and result.stop_reason == UPPER_BOUNDARY_UNCONFIRMED
        assert result.stop_stage == 'period_reading' and result.exception is None
        assert result.read_errors == 0 and result.messages_read == 10
        assert result.message_counts == {'inserted': 9, 'no_change': 1}
        assert text.startswith('Чтение завершено') and not attention and not share
        for line in ('Прочитано сообщений: 10', 'Новых сообщений: 9', 'Сообщений без изменений: 1'):
            assert line in text
        assert run.status == 'succeeded' and run.coverage_status == 'unknown'
        return

    assert text.startswith('Чтение остановлено') and attention and share
    if fault == 'final_backup':
        assert result.stop_reason == 'final_backup_failed' and result.stop_stage == 'backup'
    else:
        assert result.status == 'error'
        if fault == 'backup':
            assert result.backup_failure == 'creation' and result.stop_stage == 'backup'
        elif fault == 'write':
            assert result.stop_stage == 'save_messages'
