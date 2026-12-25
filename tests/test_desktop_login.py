"""No real MAX: native gates/Jobs, recorded topology and GUI exclusion."""
from pathlib import Path
from types import SimpleNamespace
import time,json
import pytest
from max_logistics_collector import desktop_login as login
from max_logistics_collector.access import session_gate,AccessBusyError
from tests.login_worker_fakes import cooperative,hung,orphan


def wait(job,predicate,seconds=20):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        job.poll()
        if predicate():return
        time.sleep(.02)
    raise AssertionError((job.status,job.result))


@pytest.mark.parametrize('worker,action,result',[(cooperative,'finish','confirmed'),(cooperative,'cancel','cancelled'),(hung,'cancel','cancelled'),(orphan,None,'login_error')])
def test_native_profile_gate_held_until_owned_tree_reaped(tmp_path,monkeypatch,worker,action,result):
    root=tmp_path/'browser';root.mkdir()
    monkeypatch.setattr(login,'login_settings',lambda workspace:(root,{},None))
    job=login.LoginProcess(tmp_path,worker=worker)
    try:
        if action:
            wait(job,lambda:job.status=='opened')
            with pytest.raises(AccessBusyError):
                with session_gate(profile_dir=root,timeout=0):pass
            if action=='finish':job.request_finish()
            else:job.request_cancel()
        wait(job,lambda:job.done)
        assert job.result==result
        assert job.gate is None and job.job is None
        with session_gate(profile_dir=root,timeout=0):pass
    finally:
        if not job.done:
            job.request_cancel();wait(job,lambda:job.done)


def test_collection_gate_blocks_login_before_spawn(tmp_path,monkeypatch):
    monkeypatch.setattr(login,'login_settings',lambda workspace:(tmp_path,{},None))
    with session_gate(profile_dir=tmp_path,timeout=0):
        with pytest.raises(AccessBusyError):login.LoginProcess(tmp_path,worker=cooperative)


def test_source_is_open_store_not_global_profile(tmp_path,monkeypatch):
    from max_logistics_collector.refresh_sources import MaxSource,SyntheticSource
    from max_logistics_collector import refresh_sources,history_probe
    root=tmp_path/'specific-browser'
    requested=[]
    source=MaxSource(dict(chat_id='SYNTHETIC',browser_workspace=str(root)))
    monkeypatch.setattr(refresh_sources,'load_source',lambda p:requested.append(p) or source)
    monkeypatch.setattr(history_probe,'workspace_path',lambda p:p)
    monkeypatch.setattr(history_probe,'load_probe_config',lambda p:({},SimpleNamespace(chat_title='#title'),source.scope,None))
    store=tmp_path/'opened-store'
    assert login.login_settings(store)[0]==root and requested==[store]
    source.scope=SimpleNamespace(chat_id='WRONG')
    monkeypatch.setattr(history_probe,'load_probe_config',lambda p:({},SimpleNamespace(chat_title='#title'),'OTHER',None))
    with pytest.raises(login.LoginError,match='scope_changed'):login.login_settings(store)
    monkeypatch.setattr(refresh_sources,'load_source',lambda p:object())
    with pytest.raises(login.LoginError,match='source_not_max'):login.login_settings(store)


@pytest.fixture(scope='module')
def page(tmp_path_factory):
    from playwright.sync_api import sync_playwright
    # One synthetic profile/context for all login DOM scenarios.
    with sync_playwright() as p:
        context=p.chromium.launch_persistent_context(str(tmp_path_factory.mktemp('login-dom')),headless=True)
        page=context.new_page();page.set_default_timeout(1000)
        page.route('**/*',lambda route:route.fulfill(status=200,content_type='text/html',body='<html></html>'))
        page.goto('https://max.ru/c/SYNTHETIC',wait_until='domcontentloaded',timeout=30000)
        yield page
        context.close()


def test_confirm_reuses_observed_chat_and_history_guards(page):
    fixture=Path(__file__).parent/'fixtures/grouped_author.html'
    page.set_content(fixture.read_text(encoding='utf8'))
    cfg=dict(chat_title=page.locator('#title').inner_text());contract=SimpleNamespace(chat_title='#title',timeline='.history')
    login.confirm_login(page,cfg,contract)
    page.locator('#title').evaluate("n=>n.textContent='Wrong chat'")
    with pytest.raises(login.LoginError):login.confirm_login(page,cfg,contract)
    page.locator('#title').evaluate('(n,text)=>n.textContent=text',cfg['chat_title'])
    page.evaluate("document.body.insertAdjacentHTML('beforeend','<h1 id=title>Duplicate title</h1>')")
    with pytest.raises(login.LoginError):login.confirm_login(page,cfg,contract)
    page.set_content('<input type=password>')
    with pytest.raises(Exception,match='manual_auth_required'):login.confirm_login(page,cfg,contract)
    page.set_content((Path(__file__).parent/'fixtures/max_startup_shell.html').read_text(encoding='utf8'))
    with pytest.raises(login.LoginError):login.confirm_login(page,cfg,contract)


@pytest.mark.parametrize('chat_id', ['SYNTHETIC', 'SYNTHETIC_OTHER'])
def test_manual_login_shows_heading_check_for_same_title_chats(page, chat_id):
    from PySide6.QtWidgets import QApplication, QLabel
    from max_logistics_collector.network_read.help_content import network_help

    page.goto(f'https://max.ru/c/{chat_id}')
    assert page.url.endswith('/' + chat_id)
    fixture = Path(__file__).parent / 'fixtures' / 'grouped_author.html'
    page.set_content(fixture.read_text(encoding='utf8'))
    title = page.locator('#title').inner_text()
    contract = SimpleNamespace(chat_title='#title', timeline='.history')
    login.confirm_login(page, dict(chat_title=title, chat_id='SYNTHETIC'), contract)

    class Finished:
        done = True
        status = 'confirmed'
        stopping = None

        def __init__(self, workspace):
            pass

        def poll(self):
            pass

        def request_finish(self):
            pytest.fail('A finished login must not be restarted')

    app = QApplication.instance() or QApplication([])
    dialog = login.login_dialog(None, Path('.'), factory=Finished)
    status = dialog.findChild(QLabel, 'loginStatus').text()
    assert 'Вход подтверждён, видимый заголовок совпадает' in status
    assert 'Сетевой сбор проверит ID чата отдельно' in status
    dialog.close()
    help_dir = Path(login.__file__).parent / 'data' / 'help'
    sections = json.loads((help_dir / 'toc.json').read_text(encoding='utf8'))['sections']
    html = (help_dir / 'guide.html').read_text(encoding='utf8')
    assert 'У разных чатов может быть одинаковый заголовок' in html
    _, network_html = network_help(sections, html)
    login_section = network_html.split('<h1 id="chapter-2"', 1)[1].split('<h1', 1)[0]
    assert 'У разных чатов может быть одинаковый заголовок' in login_section
    assert 'Сетевой сбор проверяет ID чата отдельно' in login_section


def test_ui_mutual_exclusion_and_profile_forwarding(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QPushButton
    from max_logistics_collector.flight_corrections import CorrectionSession,project_snapshot
    from max_logistics_collector.offline_desktop import make_window
    from tests.statistics_exclusion_fixture import prepare_workspace
    from max_logistics_collector.about_dialog import make_about_dialog
    app=QApplication.instance() or QApplication([])
    store=prepare_workspace(tmp_path/'ui')
    with CorrectionSession(store,ui_offset='+03:00') as controller:
        w=make_window(project_snapshot(controller.saved_snapshot(),ui_offset='+03:00'),controller)
        def settings(workspace, *, source):
            assert workspace == store and source is w.refresh_source
            return tmp_path, {}, None

        monkeypatch.setattr(login,'login_settings',settings)
        assert w.can_login()
        w.refresh_busy=True
        d=make_about_dialog(w,open_login=w.open_login,can_login=w.can_login)
        assert not d.findChild(QPushButton,'loginMax').isEnabled()
        assert not w.can_login();w.open_login(w)
        w.refresh_busy=False
        called=[]
        class FakeDialog:
            def exec(self):
                assert w.login_busy and not w.refresh_button.isEnabled()
                w.open_refresh()
                w.launch_refresh(lambda *a:called.append('unexpected collection'))
                assert not controller.closed and called==[store]
        def dialog(parent, workspace, *, source):
            assert parent is w and source is w.refresh_source
            called.append(workspace)
            return FakeDialog()

        monkeypatch.setattr(login,'login_dialog',dialog)
        w.open_login(w)
        assert called==[store] and not w.login_busy and w.refresh_button.isEnabled()
        w.close();d.close();app.processEvents()


@pytest.mark.parametrize('configured', [False, True])
def test_synthetic_only_cannot_acquire_live_source_or_login(tmp_path, monkeypatch, configured):
    from PySide6.QtWidgets import QApplication
    from max_logistics_collector import offline_desktop
    from max_logistics_collector.refresh_sources import SyntheticSource
    from tests.statistics_exclusion_fixture import prepare_workspace

    app = QApplication.instance() or QApplication([])
    workspace = prepare_workspace(tmp_path / 'saved')
    config = workspace / 'refresh-source.json'
    if configured:
        config.write_text(json.dumps(dict(format=1, kind='synthetic', chat_id='fixture', messages=[])),
                          encoding='utf8')
    calls = []
    real_make_window = offline_desktop.make_window

    def after_startup(*args, **kwargs):
        config.write_text(json.dumps(dict(format=1, kind='max', chat_id='fixture',
                                          browser_workspace=str(tmp_path / 'unused-profile'))),
                          encoding='utf8')
        window = real_make_window(*args, **kwargs)
        if configured:
            assert isinstance(window.refresh_source, SyntheticSource)
        else:
            assert window.refresh_source is None
        assert not window.can_login()
        window.open_login(window)
        return window

    monkeypatch.setattr(offline_desktop, 'make_window', after_startup)
    monkeypatch.setattr(login, 'login_settings', lambda workspace: (tmp_path, {}, None))
    monkeypatch.setattr(login, 'login_dialog', lambda *args: calls.append(args))
    monkeypatch.setattr(QApplication, 'exec', lambda self: 0)
    assert offline_desktop.main(['--workspace', str(workspace), '--edit-flights',
                                 '--synthetic-refresh-only']) == 0
    assert calls == []
    app.processEvents()


def test_login_dialog_shows_errors_and_never_closes_with_active_worker(monkeypatch):
    from PySide6.QtWidgets import QApplication,QLabel,QPushButton
    app=QApplication.instance() or QApplication([])
    class Fake:
        done=False;stopping=None;status='opened';cancelled=False
        def __init__(self,workspace):pass
        def poll(self):pass
        def request_cancel(self):self.cancelled=True;self.stopping=1
        def request_finish(self):self.status='not_confirmed'
    d=login.login_dialog(None,Path('.'),factory=Fake);d.show();app.processEvents()
    d.reject();assert d.isVisible() and d.job.cancelled
    d.job.done=True;d.job.status='login_error'
    from PySide6.QtTest import QTest
    QTest.qWait(150)
    assert 'Не удалось' in d.findChild(QLabel,'loginStatus').text()
    assert d.findChild(QPushButton,'cancelMaxLogin').text()=='Закрыть'
    d.reject();assert not d.isVisible()


@pytest.fixture
def routed_login(tmp_path, monkeypatch):
    from tests.login_worker_fakes import routed_browser
    from max_logistics_collector.max_browser import DomContract
    root=tmp_path/'browser';root.mkdir()
    html=(Path(__file__).parent/'fixtures/grouped_author.html').read_text(encoding='utf8')
    # Preserve observed topology; replace only fixture title with a static test value.
    import re
    html=re.sub(r'<h1 id="title">.*?</h1>','<h1 id="title">TEST CHAT</h1>',html)
    cfg=dict(chat_url='https://max.ru/c/SYNTHETIC',chat_title='TEST CHAT',_fixture_html=html)
    contract=DomContract('.history','.messageWrapper','.capsule','.text','.time',None,r'https://max.ru/c/(?P<chat>[^/]+)/(?P<message>[^/]+)',chat_title='#title')
    monkeypatch.setattr(login,'login_settings',lambda workspace:(root,cfg,contract))
    return root, cfg, routed_browser


def test_real_worker_manual_finish_without_console_and_browser_reaped(tmp_path, routed_login):
    root, _, worker = routed_login
    job = login.LoginProcess(tmp_path, worker=worker)
    try:
        try:
            wait(job, lambda: job.status == 'opened')
        except AssertionError as error:
            failure = root / 'login-browser-failure.json'
            details = failure.read_text(encoding='ascii') if failure.is_file() else 'no fixture exception recorded'
            raise AssertionError(f'Browser did not open: {details}') from error
        job.request_finish();wait(job,lambda:job.done)
        assert job.result=='confirmed' and job.gate is None
        assert not (root / 'login-browser-failure.json').exists()
        with session_gate(profile_dir=root,timeout=0):pass
    finally:
        if not job.done:job.request_cancel();wait(job,lambda:job.done)


def test_failed_worker_navigation_records_sanitized_primary_reason(tmp_path, routed_login):
    root, cfg, worker = routed_login
    cfg['_fixture_abort_navigation'] = True
    job = login.LoginProcess(tmp_path, worker=worker)
    try:
        wait(job, lambda: job.done)
        assert job.result == 'login_error' and job.gate is None
        details = json.loads((root / 'login-browser-failure.json').read_text(encoding='ascii'))
        assert details == {'stage': 'navigation', 'exception': 'Error',
                           'network_code': 'ERR_FAILED', 'winerror': None}
        with session_gate(profile_dir=root, timeout=0):
            pass
    finally:
        if not job.done:job.request_cancel();wait(job,lambda:job.done)


def test_unconfirmed_job_cleanup_keeps_gate(tmp_path,monkeypatch):
    monkeypatch.setattr(login,'login_settings',lambda workspace:(tmp_path,{},None))
    job=login.LoginProcess(tmp_path,worker=cooperative)
    original=login._active
    try:
        wait(job,lambda:job.status=='opened')
        monkeypatch.setattr(login,'_active',lambda *a:(_ for _ in ()).throw(OSError('test')))
        job.request_cancel()
        wait(job,lambda:job.status=='cleanup_unconfirmed')
        assert not job.done and job.gate is not None
        with pytest.raises(AccessBusyError):
            with session_gate(profile_dir=tmp_path,timeout=0):pass
    finally:
        monkeypatch.setattr(login,'_active',original)
        job.request_cancel();wait(job,lambda:job.done)


def test_failed_admission_never_opens_browser_releases_gate_after_reap(tmp_path,monkeypatch):
    from max_logistics_collector import refresh_diagnostic
    original=refresh_diagnostic._job
    def failed_job():
        k,h=original()
        class Proxy:
            def AssignProcessToJobObject(self,*a):return False
            def __getattr__(self,name):return getattr(k,name)
        return Proxy(),h
    monkeypatch.setattr(refresh_diagnostic,'_job',failed_job)
    monkeypatch.setattr(login,'login_settings',lambda workspace:(tmp_path,{},None))
    with pytest.raises(OSError):login.LoginProcess(tmp_path,worker=cooperative)
    with session_gate(profile_dir=tmp_path,timeout=0):pass


@pytest.mark.parametrize('state', [
    'ready', 'loading', 'wrong_title', 'sidebar', 'unrelated', 'duplicate', 'hidden', 'two_titles',
])
def test_window_history_in_login_and_network(page, state):
    from max_logistics_collector.chat_history_dom import LEGACY_TIMELINE
    from max_logistics_collector.network_read import observer

    fixture = Path(__file__).parent / 'fixtures/max_window_history.html'
    page.set_content(fixture.read_text(encoding='utf8'))
    selector = 'span.title .name .text'
    headings = page.locator(selector)
    viewport = page.locator('.windowChatScrollListScrollable')
    assert page.locator(LEGACY_TIMELINE).count() == 0
    if state == 'loading':
        page.locator('.messageWrapper').evaluate('e => e.remove()')
    elif state == 'wrong_title':
        headings.evaluate("e => e.textContent = 'Other'")
    elif state == 'sidebar':
        viewport.evaluate("e => document.querySelector('aside').append(e)")
    elif state == 'unrelated':
        viewport.evaluate("e => e.className = 'scrollable'")
    elif state == 'duplicate':
        viewport.evaluate('e => e.after(e.cloneNode(true))')
    elif state == 'hidden':
        viewport.evaluate('e => e.hidden = true')
    elif state == 'two_titles':
        headings.evaluate("e => {const n=e.cloneNode(true); n.textContent='Other'; e.after(n)}")

    contract = SimpleNamespace(chat_title=selector, timeline=LEGACY_TIMELINE)
    assert observer.history_ready(page, headings, 'Target', lambda: True) == (state == 'ready')
    if state == 'ready':
        login.confirm_login(page, dict(chat_title='Target'), contract)
        assert not observer.history_ready(page, headings, 'Target', lambda: False)
    else:
        with pytest.raises(login.LoginError):
            login.confirm_login(page, dict(chat_title='Target'), contract)
