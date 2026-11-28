"""Local anonymized HTML and stub browser lifecycle; never connects to MAX."""
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from datetime import timedelta,timezone
import os

import pytest

from max_logistics_collector.refresh_sources import make_max_adapter,MaxSource
from max_logistics_collector.message_refresh import RefreshCancelled
from max_logistics_collector.max_browser import DomContract
from tests.offline_fixture import SCOPE
from tests.test_message_refresh import P


@pytest.fixture(scope='module')
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as engine:
        settings={'executable_path':os.environ['COLLECTOR_HTML_BROWSER']} if os.environ.get('COLLECTOR_HTML_BROWSER') else {}
        browser=engine.chromium.launch(headless=True,**settings)
        page=browser.new_page();page.route('**/*',lambda route:route.abort())
        yield page
        browser.close()


def contract():
    return DomContract('.history','.messageWrapper','.day','.text','.clock',None,r'/(?P<chat>[^/]+)/(?P<message>[^/]+)')


@pytest.mark.parametrize('name,expected,author',[
    ('reply','Example own reply','Example author'),('photo','Example own caption',None),
    ('forwarded-unsupported',None,None)])
def test_existing_own_slot_bridge_excludes_quote_and_keeps_caption(page,name,expected,author):
    from max_logistics_collector.ui_recovery import UIFieldUnavailable
    page.set_content((Path(__file__).parent/'fixtures/own_text83'/(name+'.html')).read_text(encoding='utf8'))
    adapter=make_max_adapter(page,contract(),SCOPE,P,timezone(timedelta(hours=3)),cancel=Event())
    adapter._clock_text=lambda *a:'12:00'
    node=page.query_selector('.messageWrapper')
    try:
        if expected is None:
            with pytest.raises(UIFieldUnavailable):adapter._fields(node)
        else:
            reading,name,clock=adapter._fields(node)
            assert reading.value==expected and name==author and clock=='12:00'
            assert '0311ROVMOI1' not in reading.value # This flight exists only inside the quote fixture.
    finally:node.dispose()


def test_existing_adapter_budget_observes_cancel_without_browser_action(page):
    event=Event();adapter=make_max_adapter(page,contract(),SCOPE,P,timezone(timedelta(hours=3)),cancel=event)
    event.set()
    with pytest.raises(RefreshCancelled):adapter._budget()


@pytest.mark.parametrize('failure',[None,PermissionError('synthetic expired auth'),ConnectionError('synthetic unavailable')])
def test_max_wrapper_uses_configured_existing_profile_closes_and_never_proves_coverage(tmp_path,monkeypatch,failure):
    from max_logistics_collector import history_probe, max_browser, refresh_diagnostic
    from max_logistics_collector.refresh_sources import Batch
    from max_logistics_collector.private_files import private_directory
    root=tmp_path/'explicit-browser';private_directory(root,exclusive=True);private_directory(root/'reports',exclusive=True)
    monkeypatch.setattr(history_probe,'workspace_path',lambda p:p)
    monkeypatch.setattr(history_probe,'load_probe_config',lambda p:({'chat_url':'https://example.invalid','chat_title':'Synthetic'},contract(),SCOPE,timezone(timedelta(hours=3))))
    called=[]
    @contextmanager
    def browser(profile,url,**kwargs):
        called.append(('open',Path(profile)))
        try:yield object()
        finally:called.append(('close',Path(profile)))
    monkeypatch.setattr(max_browser,'browser_session',browser)
    class Adapter:
        def preflight(self):
            if failure:raise failure

    monkeypatch.setattr(refresh_diagnostic, 'wait_for_history', lambda *a, **kw: None)
    monkeypatch.setattr(refresh_diagnostic, 'select_chat', lambda *a, **kw: None)
    monkeypatch.setattr(refresh_diagnostic, 'bounded_adapter', lambda *a, **kw: Adapter())
    monkeypatch.setattr(refresh_diagnostic, 'read_existing',
                        lambda *a, **kw: iter((Batch(errors=('Интервал не подтверждён.',)),)))
    monkeypatch.setattr(MaxSource, 'open', lambda *a, **kw: pytest.fail('Inline browser fixture cannot start a worker'))
    monkeypatch.setattr('max_logistics_collector.private_diagnostics.PrivateDiagnostics.failure',lambda *a,**k:None)
    source=MaxSource(dict(chat_id=SCOPE.chat_id,browser_workspace=str(root)))
    if failure:
        with pytest.raises(type(failure)):
            with source.open_in_process(P,Event(),lambda e:None) as batches:list(batches)
    else:
        with source.open_in_process(P,Event(),lambda e:None) as batches:values=list(batches)
        assert values[-1].errors and not any(b.checked for b in values)
    assert called==[('open',root/'browser-profile'),('close',root/'browser-profile')]
