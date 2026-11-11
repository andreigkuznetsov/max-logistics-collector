"""Native input on anonymized real-shape DOM; data-key is a fixture oracle only."""
from dataclasses import asdict
from pathlib import Path
import json
import time

import pytest

from max_logistics_collector.max_browser import BrowserAdapter, DomContract, parse_offset
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.storage import MessageKey, RunScope

ROOT = Path(__file__).parent
SCOPE = RunScope('max', 'max_link', 'TEST-CHAT')
KEY = MessageKey('max', 'max_link', 'TEST-CHAT', 'A')
COPY = "await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+key);menu.remove();"


@pytest.fixture
def local_page():
    from playwright.sync_api import sync_playwright
    contexts = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)

        def open_page(*, change_after_copy=0, header=True, mutation=None):
            html = (ROOT/'reply-author-page.html').read_text(encoding='utf8')
            assert html.count(COPY) == 1
            mutation = mutation or """
              card.dataset.key='B';
              const header=card.querySelector('.bubble > .bubbleContent > .header .name');
              if(header)header.textContent='Bob';
            """
            html = html.replace(COPY, """
              await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+key);
              window.copyCalls=(window.copyCalls||0)+1;
              if(window.copyCalls===%s){window.rebound=true;%s}
              menu.remove();
            """ % (change_after_copy, mutation))
            context = browser.new_context(permissions=['clipboard-read', 'clipboard-write'])
            contexts.append(context)
            context.route('**/*', lambda route: route.fulfill(body=html, content_type='text/html'))
            page = context.new_page()
            page.goto('https://web.max.ru/')
            page.locator('.history .scrollListScrollable').evaluate('n=>n.scrollTop=0')
            page.locator('[data-key=B]').wait_for()
            page.locator('[data-key=B], [data-key=C]').evaluate_all('ns=>ns.forEach(n=>n.remove())')
            page.locator('[data-key=A]').evaluate('n=>window.originalCard=n')
            if not header:
                page.locator('[data-key=A] > .bubble > .bubbleContent > .header').evaluate('n=>n.remove()')
            contract = DomContract(**json.loads((ROOT/'reply-author-config.json').read_text())['contract'])
            adapter = BrowserAdapter(page, contract, SCOPE, None, parse_offset('+03:00'),
                expected_title='TEST CHAT', deadline=time.monotonic()+15, scroll_limit=4)
            records = {}
            resolver = ReplyAuthorResolver(adapter, save=lambda name,value: records.__setitem__(name,value))
            return page, adapter, resolver, records

        yield open_page
        for context in contexts:
            context.close()
        browser.close()


def result_or_error(resolver):
    try:
        value = resolver.resolve(KEY, 'SAME BODY')
        return asdict(value.author) if value.author else None, None
    except Exception as error:
        return None, type(error).__name__+': '+str(error)


@pytest.mark.parametrize('change_after_copy,header', [(1, True), (2, False)])
def test_same_connected_card_other_key_cannot_supply_author(local_page, change_after_copy, header):
    page, adapter, resolver, records = local_page(change_after_copy=change_after_copy, header=header)
    author, error = result_or_error(resolver)
    assert page.evaluate('window.rebound===true && originalCard.isConnected && originalCard.dataset.key==="B"'), {
        'author': author, 'error': error, 'calls': page.evaluate('window.copyCalls||0'),
        'connected': page.evaluate('originalCard.isConnected')}
    # The old code returns Bob for A, by own header or by Reply respectively.
    assert author is None, {'accepted_foreign_author': author, 'error': error,
        'copy_calls': page.evaluate('copyCalls'), 'reply_inputs': resolver.inputs}
    assert error is not None
    resolver.safe()


@pytest.mark.parametrize('header', [True, False])
def test_confirmed_author_twice_on_same_card(local_page, header):
    page, adapter, resolver, records = local_page(header=header)
    deadline = adapter.deadline
    for _ in range(2):
        result = resolver.resolve(KEY, 'SAME BODY')
        assert result.author.name == 'Alice'
        assert result.author.origin == ('message_header' if header else 'reply_panel')
        assert records['author-association.json']['fresh_full_key_reconfirmed']
        assert records['author-association.json']['key'] == asdict(KEY)
        assert records['author-recheck-lookup.json']['matched_key_count'] == 1
        resolver.safe()
    assert resolver.inputs == (0 if header else 2)
    assert adapter.deadline == deadline
    assert page.evaluate('copyCalls') == (4 if header else 6)


@pytest.mark.parametrize('mutation', [
    'card.replaceWith(card.cloneNode(true));',
    'card.remove();',
])
def test_replacement_or_loss_does_not_supply_author(local_page, mutation):
    page, adapter, resolver, records = local_page(change_after_copy=1, mutation=mutation)
    author, error = result_or_error(resolver)
    assert page.evaluate('window.rebound===true && !originalCard.isConnected')
    assert author is None and error is not None
    assert resolver.inputs == 0


def test_same_key_replacement_after_close_is_not_original_card(local_page):
    page, adapter, resolver, records = local_page(header=False)
    page.evaluate('''()=>document.addEventListener('click',e=>{
      if(e.target.closest('button.close'))originalCard.replaceWith(originalCard.cloneNode(true));
    })''')
    author, error = result_or_error(resolver)
    assert author is None and 'author_target_changed' in error
    assert not page.evaluate('originalCard.isConnected')
    assert resolver.inputs == 1
    resolver.safe()


def test_reorder_and_button_replacement_keep_same_source(local_page):
    page, adapter, resolver, records = local_page(change_after_copy=1, mutation='''
      card.parentElement.append(card);
      const buttons=[...card.querySelectorAll('.messageControls button')];
      for(const b of buttons)b.replaceWith(b.cloneNode(true));
    ''')
    result = resolver.resolve(KEY, 'SAME BODY')
    assert result.author.name == 'Alice'
    assert page.evaluate('originalCard.isConnected')
    assert records['author-association.json']['same_physical_card']


def test_duplicate_expected_key_during_read_is_rejected(local_page):
    page, adapter, resolver, records = local_page()
    def save(name, value):
        records[name] = value
        if name == 'own-header.json' and not page.evaluate('window.duplicated||false'):
            page.evaluate('''()=>{window.duplicated=true;originalCard.after(originalCard.cloneNode(true));}''')
    resolver.save = save
    author, error = result_or_error(resolver)
    assert author is None and 'author_target_ambiguous' in error
    assert records['lookup.json']['matched_key_count'] == 1
    assert records['author-recheck-lookup.json']['matched_key_count'] == 2
    assert resolver.inputs == 0


def test_changed_header_during_final_copy_is_not_accepted(local_page):
    page, adapter, resolver, records = local_page(change_after_copy=2,
        mutation="card.querySelector('.header .name').textContent='Bob';")
    author, error = result_or_error(resolver)
    assert author is None and 'author_target_changed' in error
    assert page.evaluate('originalCard.dataset.key') == 'A'
    assert resolver.inputs == 0


def test_unknown_reply_click_result_is_not_replayed(local_page, monkeypatch):
    from playwright.sync_api import ElementHandle, TimeoutError
    page, adapter, resolver, records = local_page(header=False)
    original = ElementHandle.click
    reply_calls = []
    def click(button, *args, **kwargs):
        is_reply = button.get_attribute('aria-label') == 'Ответить'
        value = original(button, *args, **kwargs)
        if is_reply:
            reply_calls.append(True)
            raise TimeoutError('synthetic_reply_result_unknown')
        return value
    monkeypatch.setattr(ElementHandle, 'click', click)
    author, error = result_or_error(resolver)
    assert author is None and 'synthetic_reply_result_unknown' in error
    assert len(reply_calls) == resolver.inputs == 1
    assert page.evaluate('copyCalls') == 2
    assert page.locator('[data-testid=composer] .action').count() == 1


def test_draft_appearing_after_close_is_preserved(local_page):
    page, adapter, resolver, records = local_page(header=False)
    page.evaluate('''()=>document.addEventListener('click',e=>{
      if(e.target.closest('button.close'))document.querySelector('[data-lexical-editor]').textContent='USER DRAFT';
    })''')
    author, error = result_or_error(resolver)
    assert author is None and error is not None
    assert page.locator('[data-lexical-editor]').text_content() == 'USER DRAFT'
    assert page.evaluate('copyCalls') == 2


def test_rebind_author_not_committed_and_reopen_unchanged(local_page, tmp_path):
    from datetime import UTC, datetime
    from max_logistics_collector.author_enrichment import enrich_pass
    from max_logistics_collector.storage import open_store, MessageObservation, TextReading
    page, adapter, resolver, records = local_page(change_after_copy=1)
    database = tmp_path/'synthetic.sqlite3'
    with open_store(database, create=True) as store:
        run = store.start_run(SCOPE, 'browser')
        store.observe(run, 'seed', MessageObservation(KEY, datetime.now(UTC), TextReading('complete', 'SAME BODY')))
        store.finish_run(run, 'succeeded')
        before = store.get_message(KEY)
        versions = store.list_versions(KEY)
        started = []
        with pytest.raises(Exception):
            enrich_pass(store, adapter, [KEY], run_started=started.append)
        assert store.get_run(started[0]).status == 'failed'
        assert store.list_run_observations(started[0]) == []
    with open_store(database) as store:
        assert store.get_message(KEY) == before
        assert store.list_versions(KEY) == versions


def test_session_deadline_expiring_in_recheck_prevents_acceptance(local_page):
    page, adapter, resolver, records = local_page()
    def save(name, value):
        records[name] = value
        if name == 'author-recheck-lookup.json':
            adapter.deadline = time.monotonic()-1
    resolver.save = save
    author, error = result_or_error(resolver)
    assert author is None and 'collection_deadline' in error
    assert page.evaluate('copyCalls') == 2
    assert resolver.inputs == 0
