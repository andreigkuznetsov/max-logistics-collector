from pathlib import Path
from types import SimpleNamespace
from threading import Event
from time import sleep

import pytest

from max_logistics_collector.message_refresh import execute
from max_logistics_collector.network_read import observer
from max_logistics_collector.network_read.source import NetworkSource, PassiveSource, PERIOD
from max_logistics_collector.synthetic_demo import prepare_workspace
from tests.test_network_refresh import packet


class Events:
    def __init__(self):
        self.callbacks = {}

    def on(self, name, callback):
        self.callbacks[name] = callback

    def emit(self, name, value):
        if name in self.callbacks:
            self.callbacks[name](value)


class Page(Events):
    def __init__(self, url):
        super().__init__()
        self.main_frame = SimpleNamespace(url=url)

    @property
    def url(self):
        return self.main_frame.url

    def navigate(self, url):
        self.main_frame.url = url
        self.emit('framenavigated', self.main_frame)


class Context:
    def close(self):
        pass


CLIENT = ('client.invalid', 443)
TRANSPORT = frozenset({('history.invalid', 9443)})
CLIENT_URL = 'https://client.invalid/42'
SOCKET_URL = 'wss://history.invalid:9443/ws'


def history(socket):
    timestamp = observer.START_MS + 1000
    socket.emit('framesent', packet(49, 1, {'chatId': 42, 'from': timestamp+1000}))
    socket.emit('framereceived', packet(49, 1, {'chatId': 42, 'messages': [
        dict(id=23, time=timestamp, sender=11, text='synthetic', attaches=[]),
    ]}))


@pytest.mark.parametrize('url', [
    'wss://history.invalid/ws',
    'wss://elsewhere.invalid:9443/ws',
    'wss://history.invalid.elsewhere.invalid:9443/ws',
    'ws://history.invalid:9443/ws',
    'wss://name@history.invalid:9443/ws',
])
def test_rejected_transport_does_not_register_frame_handlers(url):
    page = Page(CLIENT_URL)
    net = observer.PassiveFrames(42)
    net.active = True
    net.attach(page, CLIENT, TRANSPORT)
    socket = Events()
    socket.url = url
    page.emit('websocket', socket)
    history(socket)
    assert not socket.callbacks
    assert net.origin_fault == 'network_wss_origin_unconfirmed'
    assert not net.pending and not net.pages and net.target_socket is None


def test_verified_origin_and_late_redirect():
    page = Page(CLIENT_URL)
    net = observer.PassiveFrames(42)
    net.active = True
    net.attach(page, CLIENT, TRANSPORT)
    # A redirect within the same origin may change the path and use explicit port 443.
    page.navigate('https://client.invalid:443/history')
    socket = Events()
    socket.url = SOCKET_URL
    page.emit('websocket', socket)
    history(socket)
    assert len(net.pages) == 1 and net.target_socket == 1

    page.navigate('https://redirect.invalid/history')
    page.navigate(CLIENT_URL)
    assert not net.confirm_page(page.url, CLIENT)
    pages, fault, _, _, details = observer.close_context(net, Context(), lambda _: None)
    assert fault == 'network_page_origin_unconfirmed'
    assert not pages and not details


@pytest.mark.parametrize('fault', sorted(observer.ORIGIN_REFUSALS))
def test_network_origin_refusal_leaves_store_and_sidecar_untouched(tmp_path, fault):
    workspace = prepare_workspace(tmp_path / 'workspace')
    database = workspace / 'messages.sqlite3'
    sidecar = workspace / 'passive-network-private.json'
    sidecar.write_bytes(b'{}')
    before = database.read_bytes()

    def collect(*_):
        # Refusal wins even if a reader accumulated a valid-looking row earlier.
        row = observer.parse(dict(id=23, time=observer.START_MS+1000, sender=11,
                                  text='synthetic', attaches=[]))
        return [[row]], fault, 0

    source = object.__new__(NetworkSource)
    PassiveSource.__init__(source, workspace, '42', collect, selectable=True)
    result = execute(workspace, source, PERIOD)
    assert result.status == 'error' and result.stop_reason == fault
    assert not result.checked and not result.message_counts
    assert result.run_id is None and result.backup is None
    assert not list(workspace.glob('before-refresh-*.sqlite3'))
    assert database.read_bytes() == before
    assert sidecar.read_bytes() == b'{}'


def test_empty_transport_policy_stops_without_browser(monkeypatch):
    from playwright import sync_api

    def unexpected():
        pytest.fail('An unconfirmed production transport must not launch a browser.')

    monkeypatch.setattr(sync_api, 'sync_playwright', unexpected)
    assert observer.watch(Path('runtime'), Path('profile'), '42', 'Synthetic', Event(), lambda _: None,
                          trusted_wss=frozenset()) == ((), 'network_wss_origin_unconfigured', 0)


@pytest.mark.parametrize('action', ['heading', 'wheel'])
def test_late_redirect_prevents_browser_input(monkeypatch, action):
    from contextlib import nullcontext
    from playwright import sync_api

    inputs = []
    page = Page(CLIENT_URL)
    def goto(url, **kwargs):
        page.navigate(url)
        socket = Events()
        socket.url = SOCKET_URL
        page.emit('websocket', socket)
        history(socket)

    page.goto = goto
    page.set_default_timeout = lambda _: None
    page.wait_for_timeout = lambda _: None
    page.evaluate = lambda _expression: False

    def navigate_away():
        page.navigate('https://redirect.invalid/')
        return True

    def titles():
        if action == 'heading':
            navigate_away()
        return ['Synthetic']

    headings = SimpleNamespace(all_inner_texts=titles)
    timeline = SimpleNamespace(count=lambda: 1, bounding_box=lambda: dict(x=0, y=0, width=30, height=30))

    def locator(query):
        if query == observer.TIMELINE:
            return timeline
        assert 'h3.title' not in query
        return headings

    page.locator = locator
    page.mouse = SimpleNamespace(move=lambda *_: navigate_away(), wheel=lambda *_: inputs.append('wheel'))
    context = Context()
    context.pages = [page]
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *_a, **_k: context))
    monkeypatch.setattr(sync_api, 'sync_playwright', lambda: nullcontext(engine))
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', 'synthetic')
    pages, fault, *_ = observer.watch(Path('runtime'), Path('profile'), '42', 'Synthetic',
                                     Event(), lambda _: None, url=CLIENT_URL, trusted_page=CLIENT,
                                     trusted_wss=TRANSPORT)
    assert not pages and fault == 'network_page_origin_unconfirmed'
    assert inputs == []


@pytest.mark.parametrize(('socket_url', 'accepted'), [
    ('wss://api.oneme.ru/websocket', True),
    ('wss://api.oneme.ru:443/websocket', True),
    ('wss://oneme.ru/websocket', False),
    ('wss://other.api.oneme.ru/websocket', False),
    ('wss://api.oneme.ru:444/websocket', False),
], ids=['default-443', 'explicit-443', 'other-host', 'subdomain', 'other-port'])
def test_default_wss_policy_before_sqlite(tmp_path, monkeypatch, socket_url, accepted):
    from contextlib import nullcontext
    from playwright import sync_api
    from max_logistics_collector.desktop_workspace import DesktopSession
    from max_logistics_collector.storage import MessageKey

    workspace = prepare_workspace(tmp_path / 'workspace')
    database = workspace / 'messages.sqlite3'
    sidecar = workspace / 'passive-network-private.json'
    sidecar.write_bytes(b'{}')
    before = database.read_bytes()
    page = Page('about:blank')
    socket = Events()
    socket.url = socket_url

    def goto(url, **_options):
        assert url == 'https://web.max.ru/42'
        page.navigate(url)

    delivered = False

    def deliver(milliseconds):
        nonlocal delivered
        if delivered:
            sleep(milliseconds / 1000)
            return
        delivered = True
        page.emit('websocket', socket)
        start, end = (int(value.timestamp() * 1000)
                      for value in (PERIOD.requested_from, PERIOD.requested_to))
        rows = [dict(id=mid, time=ts, sender=11, text='synthetic', attaches=[])
                for mid, ts in ((22, start-1000), (23, start+1000), (24, end))]
        socket.emit('framesent', packet(49, 1, {'chatId': 42, 'from': end}))
        socket.emit('framereceived', packet(49, 1, {'chatId': 42, 'messages': rows}))

    page.goto = goto
    page.set_default_timeout = lambda _: None
    page.wait_for_timeout = deliver
    page.evaluate = lambda _: False
    page.locator = lambda _: SimpleNamespace(all_inner_texts=lambda: ['Synthetic'], count=lambda: 1)
    context = Context()
    context.pages = [page]
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *_a, **_k: context))
    monkeypatch.setattr(sync_api, 'sync_playwright', lambda: nullcontext(engine))
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', 'synthetic')

    def collect(period, cancel, progress):
        return observer.watch(tmp_path, tmp_path, '42', 'Synthetic', cancel, progress, period=period,
                              url='https://web.max.ru/42')

    source = object.__new__(NetworkSource)
    PassiveSource.__init__(source, workspace, '42', collect, selectable=True)
    result = execute(workspace, source, PERIOD)
    assert not result.checked
    if accepted:
        assert result.stop_reason == 'coverage_not_confirmed'
        assert result.message_counts == {'inserted': 1}
        assert sidecar.read_bytes() != b'{}'
        with DesktopSession(workspace) as session:
            key = MessageKey('max', 'max_link', '42', observer.token(23))
            assert session.store.get_message(key).current_version.text == 'synthetic'
    else:
        assert result.stop_reason == 'network_wss_origin_unconfirmed'
        assert not socket.callbacks and not result.message_counts
        assert result.run_id is None and result.backup is None
        assert database.read_bytes() == before
        assert sidecar.read_bytes() == b'{}'


@pytest.mark.parametrize(('fault', 'status', 'stage', 'reason'), [
    ('network_wss_origin_unconfirmed', 'error', 'period_reading', 'network_wss_origin_unconfirmed'),
    ('network_frame_decode_error', 'error', 'period_reading', 'network_frame_decode_error'),
    ('network_no_history_pages', 'error', 'period_reading', 'network_no_history_pages'),
    (None, 'incomplete', 'verify_coverage', 'coverage_not_confirmed'),
])
def test_network_support_zip_identifies_source_and_stop(tmp_path, fault, status, stage, reason):
    from io import BytesIO
    import json
    from zipfile import ZipFile

    from max_logistics_collector.support_export import export_bytes

    workspace = prepare_workspace(tmp_path / 'saved')
    rows = () if fault else [[observer.parse(dict(
        id=23, time=observer.START_MS + 1000, sender=11, text='fixture-private-text', attaches=[]))]]
    source = object.__new__(NetworkSource)
    PassiveSource.__init__(source, workspace, '42', lambda *_: (rows, fault, 0), selectable=True)
    result = execute(workspace, source, PERIOD)
    assert result.technical_journal_saved
    with ZipFile(BytesIO(export_bytes(workspace))) as archive:
        raw = archive.read('operations.jsonl')
        assert b'fixture-private-text' not in raw
        row = json.loads(raw)
    assert (row['source_mode'], row['status'], row['stop_stage'], row['stop_reason']) == (
        'max_network', status, stage, reason)
    assert row['confirmed_bounds'] == [] and row['checked_intervals'] == 0


@pytest.mark.parametrize('url', [None, 'https://web.max.ru/', 'https://web.max.ru/43',
                                 'https://web.max.ru/42/123', 'https://web.max.ru/42?message=1',
                                 'https://web.max.ru.invalid/42'])
def test_only_configured_chat_link_is_allowed(url, monkeypatch):
    from playwright import sync_api
    monkeypatch.setattr(sync_api, 'sync_playwright', lambda: pytest.fail('unexpected browser launch'))
    pages, reason, _ = observer.watch(Path(), Path(), '42', 'Synthetic', Event(), lambda _: None, url=url)
    assert not pages and reason in {'network_chat_not_confirmed', 'network_page_origin_unconfirmed'}


@pytest.mark.parametrize('case', ['ready', 'other_url', 'other_request', 'other_response',
                                  'redirect_after_history', 'missing_history', 'http_error',
                                  'overlap', 'late_mismatch'])
def test_direct_navigation_with_identical_title(monkeypatch, case):
    from contextlib import nullcontext
    from playwright import sync_api

    page = Page('about:blank')
    page.set_default_timeout = lambda _: None
    page.evaluate = lambda _: False
    context = Context()
    context.pages = [page]
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *_a, **_k: context))
    monkeypatch.setattr(sync_api, 'sync_playwright', lambda: nullcontext(engine))
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', 'synthetic')
    url = 'https://web.max.ru/-42'
    visited = []
    cancel = Event()
    socket = Events()
    socket.url = 'wss://api.oneme.ru/websocket'

    def goto(address, **kwargs):
        visited.append(address)
        page.navigate('https://web.max.ru/-43' if case == 'other_url' else address)
        page.emit('websocket', socket)
        if case != 'missing_history':
            chat = -43 if case == 'other_request' else -42
            rows = [dict(id=23, time=observer.START_MS+1000, sender=11, text='synthetic', attaches=[])]
            if case in ('overlap', 'late_mismatch'):
                rows.append(dict(rows[0], id=24, time=observer.START_MS+2000))
            socket.emit('framesent', packet(49, 1, {'chatId': chat, 'from': observer.END_MS}))
            socket.emit('framereceived', packet(49, 1, {
                'chatId': -43 if case == 'other_response' else chat, 'messages': rows}))
        if case == 'redirect_after_history':
            page.navigate('https://web.max.ru/-43')
            page.navigate(address)
        return SimpleNamespace(ok=case != 'http_error')

    def locator(query):
        assert query == observer.TIMELINE or query.startswith('span.title')
        return SimpleNamespace(count=lambda: 1, all_inner_texts=lambda: ['Synthetic'])

    page.goto = goto
    page.locator = locator
    clock = [0]
    monkeypatch.setattr(observer, 'time', SimpleNamespace(monotonic=lambda: clock[0], time=lambda: 0))
    def wait(ms):
        clock[0] += ms/1000
        if ms == 600 and case in ('overlap', 'late_mismatch'):
            socket.emit('framesent', packet(49, 2, {'chatId': -42, 'from': observer.START_MS+1000}))
            changed = dict(id=23, time=observer.START_MS+1000, sender=11, text='changed', attaches=[])
            socket.emit('framereceived', packet(49, 2, {
                'chatId': -43 if case == 'late_mismatch' else -42, 'messages': [changed]}))

    page.wait_for_timeout = wait
    pages, fault, _, issues, _ = observer.watch(Path(), Path(), '-42', 'Synthetic', cancel, lambda _: None,
                                     url=url, step_limit=0)
    assert visited == [url]
    if case == 'overlap':
        assert fault == 'network_overlap_conflict'
        assert issues.quarantined_ids == {23}
        assert [m.mid for m in pages[0] if m.mid not in issues.quarantined_ids] == [24]
    elif case == 'ready':
        assert len(pages) == 1 and fault == 'network_upper_boundary_not_observed'
    else:
        assert not pages
        assert fault == ('network_response_chat_mismatch' if case in ('other_response', 'late_mismatch')
                         else 'network_chat_not_confirmed')
