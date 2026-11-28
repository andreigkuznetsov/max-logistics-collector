from pathlib import Path
from types import SimpleNamespace
from threading import Event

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
CLIENT_URL = 'https://client.invalid/messages'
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


def test_missing_production_transport_stops_without_browser(monkeypatch):
    from playwright import sync_api

    def unexpected():
        pytest.fail('An unconfirmed production transport must not launch a browser.')

    monkeypatch.setattr(sync_api, 'sync_playwright', unexpected)
    assert observer.watch(Path('runtime'), Path('profile'), '42', 'Synthetic', Event(), lambda _: None) == (
        (), 'network_wss_origin_unconfigured', 0)


@pytest.mark.parametrize('action', ['click', 'wheel'])
def test_late_redirect_prevents_browser_input(monkeypatch, action):
    from contextlib import nullcontext
    from playwright import sync_api

    inputs = []
    page = Page(CLIENT_URL)
    page.goto = lambda *_args, **_kwargs: page.navigate(CLIENT_URL)
    page.set_default_timeout = lambda _: None
    page.wait_for_timeout = lambda _: None
    page.evaluate = lambda _expression: False

    def navigate_away():
        page.navigate('https://redirect.invalid/')
        return True

    row = SimpleNamespace(is_visible=navigate_away, click=lambda: inputs.append('click'),
                          locator=lambda _: SimpleNamespace(inner_text=lambda: 'Synthetic'))
    rows = SimpleNamespace(locator=lambda _: SimpleNamespace(all_inner_texts=lambda: ['Synthetic']),
                           nth=lambda _: row)
    headings = SimpleNamespace(all_inner_texts=lambda: ['Synthetic'] if action == 'wheel' else [])
    timeline = SimpleNamespace(count=lambda: 1, bounding_box=lambda: dict(x=0, y=0, width=30, height=30))

    def locator(query):
        if query == observer.TIMELINE:
            return timeline
        return rows if query.startswith('.scrollListScrollable') else headings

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
