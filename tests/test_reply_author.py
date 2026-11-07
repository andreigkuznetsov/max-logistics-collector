"""Synthetic DOM and Store only; original user HTML and MAX are never loaded."""
from datetime import UTC, datetime
from pathlib import Path
import json
import time
import pytest
from max_logistics_collector.author_enrichment import ReplyBrowserAdapter, enrich_pass
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.reply_diagnostics import ReplyDiagnostics
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.max_browser import DomContract, parse_offset
from max_logistics_collector.storage import MessageKey, RunScope, open_store, MessageObservation, TextReading
from max_logistics_collector.managed import bootstrap_store, managed_open

ROOT=Path(__file__).parent
SCOPE=RunScope('max','max_link','TEST-CHAT')
def key(value):return MessageKey('max','max_link','TEST-CHAT',value)

@pytest.fixture
def live(tmp_path):
    from playwright.sync_api import sync_playwright
    contract=DomContract(**json.loads((ROOT/'reply-author-config.json').read_text())['contract'])
    html=(ROOT/'reply-author-page.html').read_text(encoding='utf-8')
    report=tmp_path/'report';private_directory(report,exclusive=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        context=browser.new_context(permissions=['clipboard-read','clipboard-write'])
        context.route('**/*',lambda route:route.fulfill(body=html,content_type='text/html') if route.request.url.startswith(('https://web.max.ru/','https://max.ru/')) else route.abort())
        page=context.new_page();page.goto('https://web.max.ru/')
        adapter=ReplyBrowserAdapter(page,contract,SCOPE,None,parse_offset('+03:00'),
            expected_title='TEST CHAT',deadline=time.monotonic()+30,scroll_limit=4,diagnostics=ReplyDiagnostics(report))
        records={}
        resolver=ReplyAuthorResolver(adapter,save=lambda name,value:records.__setitem__(name,value))
        yield page,adapter,resolver,records
        context.close();browser.close()

def load(page):
    page.locator('.history .scrollListScrollable').evaluate('n=>n.scrollTop=0')
    page.locator('[data-key=B]').wait_for()

def test_same_unknown_twice_nested_names_duplicate_body_and_repaint(live):
    page,adapter,resolver,records=live
    for _ in range(2):
        result=resolver.resolve(key('B'),'SAME BODY')
        assert result.author.name=='Bob' and result.author.origin=='reply_panel'
        resolver.safe()
    assert resolver.inputs==2 and records['reply-reading.json']['quote_matches']
    assert records['reply-button.json']['count']==1

def test_own_header_ignores_nested_quote_names(live):
    page,adapter,resolver,records=live
    load(page)
    page.locator('[data-key=A] > .bubble > .bubbleContent > .header').evaluate("n=>n.innerHTML='<span class=\"name\"><span class=\"name\"><span class=\"text\">Alice</span></span></span>'")
    result=resolver.resolve(key('A'),'SAME BODY')
    assert result.author.name=='Alice' and result.author.origin=='message_header'
    assert resolver.inputs==0


def test_later_failure_keeps_prior_committed_author(live,tmp_path,monkeypatch):
    page,adapter,resolver,records=live
    db=tmp_path/'partial.sqlite3';control=tmp_path/'control'
    with open_store(db,create=True) as store:
        run=store.start_run(SCOPE,'browser')
        for k,text in [('B','SAME BODY'),('C','OTHER BODY')]:
            store.observe(run,k,MessageObservation(key(k),datetime.now(UTC),TextReading('complete',text)))
        store.finish_run(run,'succeeded')
    sid=bootstrap_store(db,profile_dir=control).storage_id
    original=ReplyAuthorResolver.resolve
    def fail(self,target,text):
        if target==key('C'):raise RuntimeError('synthetic_target_lost')
        return original(self,target,text)
    monkeypatch.setattr(ReplyAuthorResolver,'resolve',fail)
    runs=[]
    with managed_open(sid,profile_dir=control) as store:
        store.enable_reply_authors(tmp_path/'backup.sqlite3')
        with pytest.raises(RuntimeError,match='synthetic_target_lost'):
            enrich_pass(store,adapter,[key('B'),key('C')],run_started=runs.append)
    with managed_open(sid,profile_dir=control) as store:
        assert store.get_message(key('B')).current_version.author_name=='Bob'
        assert store.get_message(key('C')).current_version.author_name is None
        assert store.get_run(runs[0]).status=='failed'
        assert len(store.list_run_observations(runs[0]))==1

def test_missing_name_closes_then_next_author_succeeds(live):
    page,adapter,resolver,records=live;load(page)
    page.evaluate("names.B=''")
    missing=resolver.resolve(key('B'),'SAME BODY')
    assert missing.author is None and missing.unknown_reason=='reply_name_absent'
    resolver.safe()
    assert resolver.resolve(key('C'),'OTHER BODY').author.name=='Carol'

def test_duplicate_key_stops_before_reply(live):
    page,adapter,resolver,records=live;load(page)
    page.locator('[data-key=B]').evaluate('n=>n.after(n.cloneNode(true))')
    with pytest.raises(Exception,match='author_target_ambiguous'):resolver.resolve(key('B'),'SAME BODY')
    assert resolver.inputs==0

def test_replacement_before_reply_is_not_neighbor(live,monkeypatch):
    page,adapter,resolver,records=live;load(page)
    original=adapter._copy_key;calls=0
    def replace(node):
        nonlocal calls
        value=original(node);calls+=1
        if calls==3:node.evaluate('n=>n.replaceWith(n.cloneNode(true))')
        return value
    monkeypatch.setattr(adapter,'_copy_key',replace)
    with pytest.raises(Exception):resolver.resolve(key('B'),'SAME BODY')
    assert resolver.inputs==0

@pytest.mark.parametrize('draft',['text','attachment','reply'])
def test_user_draft_untouched(live,draft):
    page,adapter,resolver,records=live
    if draft=='text':page.locator('[data-lexical-editor]').evaluate("n=>n.textContent='USER DRAFT'")
    elif draft=='attachment':page.locator('[data-testid=composer]').evaluate("n=>n.insertAdjacentHTML('beforeend','<img src=\"data:,\">')")
    else:page.locator('[data-testid=composer]').evaluate("n=>n.insertAdjacentHTML('beforeend','<div>Ответ для User</div>')")
    before=page.locator('[data-testid=composer]').inner_html()
    with pytest.raises(RuntimeError):resolver.resolve(key('B'),'SAME BODY')
    assert page.locator('[data-testid=composer]').inner_html()==before and resolver.inputs==0

def test_failed_close_aborts_and_saves_evidence(live):
    page,adapter,resolver,records=live;load(page)
    page.evaluate("document.addEventListener('click',e=>{if(e.target.closest('button.close')){e.preventDefault();e.stopImmediatePropagation();}},true)")
    with pytest.raises(Exception):resolver.resolve(key('B'),'SAME BODY')
    assert resolver.inputs==1 and 'reply-failure-editor.json' in records
    assert records['reply-failure-locators.json']['count']==1

@pytest.mark.parametrize('change',["document.querySelector('[data-lexical-editor]').setAttribute('contenteditable','false')",
    "document.querySelector('span.title .name .text').textContent='OTHER CHAT'"])
def test_lost_editor_or_chat_after_reply_does_not_close_or_accept(live,change):
    page,adapter,resolver,records=live;load(page)
    page.evaluate('''change=>{window.closeClicks=0;document.addEventListener('click',e=>{
      if(e.target.closest('button.close'))window.closeClicks++;
      if(e.target.closest('.messageControls button[aria-label="Ответить"]'))(new Function(change))();});}''',change)
    with pytest.raises(Exception):resolver.resolve(key('B'),'SAME BODY')
    assert resolver.inputs==1 and page.evaluate('window.closeClicks')==0

def test_draft_appearing_after_hover_prevents_reply(live,monkeypatch):
    page,adapter,resolver,records=live;load(page)
    original=resolver.evidence
    def evidence(stage,*args):
        result=original(stage,*args)
        if stage=='reply-button':page.locator('[data-lexical-editor]').evaluate("n=>n.textContent='NEW USER DRAFT'")
        return result
    monkeypatch.setattr(resolver,'evidence',evidence)
    with pytest.raises(RuntimeError,match='user_editor_content'):resolver.resolve(key('B'),'SAME BODY')
    assert resolver.inputs==0
    assert page.locator('[data-lexical-editor]').text_content()=='NEW USER DRAFT'

def test_backup_migration_enrich_repeat_and_public_reopen(live,tmp_path):
    page,adapter,resolver,records=live
    db=tmp_path/'messages.sqlite3';control=tmp_path/'control';backup=tmp_path/'before.sqlite3'
    with open_store(db,create=True) as store:
        run=store.start_run(SCOPE,'browser')
        for k,body in [('B','SAME BODY'),('C','OTHER BODY')]:
            store.observe(run,k,MessageObservation(key(k),datetime.now(UTC),TextReading('complete',body)))
        store.finish_run(run,'succeeded')
    sid=bootstrap_store(db,profile_dir=control).storage_id
    with managed_open(sid,profile_dir=control) as store:
        old=[store.get_message(key(k)) for k in ['B','C']]
        result=store.enable_reply_authors(backup)
        assert result.schema_version==1
        with open_store(backup,create=False) as copied:
            assert [copied.get_message(key(k)) for k in ['B','C']]==old
        first,one=enrich_pass(store,adapter,[key('B'),key('C')])
        second,two=enrich_pass(store,adapter,[key('B'),key('C')])
        assert [r['result'] for r in one]==['updated','updated']
        assert [r['result'] for r in two]==['no_change','no_change']
        assert store.backup_to(tmp_path/'after.sqlite3').schema_version==2
    with managed_open(sid,profile_dir=control) as reopened:
        for k in ['B','C']:
            m=reopened.get_message(key(k));assert m.current_version.author_name_origin=='reply_panel'
            assert len(reopened.list_versions(key(k)))==2
            assert m.current_version.last_content_change_detected_at is None
            assert m.current_version.last_source_edit_detected_at is None
        assert len(reopened.list_run_observations(first))==2
        assert len(reopened.list_run_observations(second))==2


def test_complete_session_backup_before_input_two_passes_and_reopen(live,tmp_path,monkeypatch):
    from contextlib import contextmanager
    from dataclasses import asdict
    from max_logistics_collector import reply_author_session as session
    page,adapter,resolver,records=live
    root=tmp_path/'trial';root.mkdir();browser_root=tmp_path/'browser';browser_root.mkdir()
    db=root/'messages.sqlite3'
    with open_store(db,create=True) as store:
        run=store.start_run(SCOPE,'browser')
        store.observe(run,'old',MessageObservation(key('B'),datetime.now(UTC),TextReading('complete','SAME BODY')))
        store.finish_run(run,'succeeded')
    sid=bootstrap_store(db,profile_dir=root/'control').storage_id
    info={'run_ids':[run],'storage_id':sid,'chat_id':'TEST-CHAT','chat_title':'TEST CHAT',
          'requested_from':'2030-01-01T00:00:00+03:00','requested_to':'2030-01-03T00:00:00+03:00'}
    (root/'trial.json').write_text(json.dumps(info))
    monkeypatch.setattr(session,'verified_source',lambda sha:None)
    monkeypatch.setattr(session,'load_probe_config',lambda path:({'chat_title':'TEST CHAT'},adapter.contract,SCOPE,adapter.offset))
    @contextmanager
    def browser(*args,**kwargs):
        assert list((root/'reply-author-enrichment').glob('*/verified-backup.json'))
        yield page
    monkeypatch.setattr(session,'browser_session',browser)
    directory,plan=session.execute(root,browser_root,source_sha='synthetic')
    assert plan['public_reopen_verified'] and plan['status']=='passes_finished'
    assert plan['before_counts']=={'messages':1,'observations':1,'versions':1}
    assert plan['after_counts']=={'messages':1,'observations':3,'versions':2}
    assert plan['known_authors']==1 and plan['unknown_authors']==0
    assert plan['manual_author_review']=='pending' and plan['coverage']=='unknown'


@pytest.mark.parametrize('name', ['Bob', ''])
def test_multiline_raw_quote_survives_rendered_whitespace(live,name):
    page,adapter,resolver,records=live;load(page)
    text='FIRST LINE \nSECOND LINE'
    page.locator('[data-key=B] > .bubble > .bubbleContent > .text').evaluate("(n,t)=>{n.textContent=t;n.style.whiteSpace='pre-wrap'}",text)
    page.evaluate('(name)=>names.B=name',name)
    result=resolver.resolve(key('B'),text)
    resolver.safe()
    assert resolver.inputs==1
    if name:
        assert result.author.name==name
        reading=records['reply-reading.json']
        assert reading['quote_raw'].strip()==text
        assert reading['quote_rendered'].strip()!=text
    else:assert result.unknown_reason=='reply_name_absent'


def test_different_raw_quote_is_not_whitespace_normalized(live):
    page,adapter,resolver,records=live;load(page)
    text='FIRST LINE \nSECOND LINE'
    page.locator('[data-key=B] > .bubble > .bubbleContent > .text').evaluate("(n,t)=>{n.textContent=t;n.style.whiteSpace='pre-wrap'}",text)
    page.evaluate('''document.addEventListener('click',e=>{
      if(e.target.closest('.messageControls button[aria-label]'))
        document.querySelector('[data-testid=composer] .action > .content').textContent='FIRST LINE SECOND LINE';
    })''')
    with pytest.raises(RuntimeError,match='reply_quote_mismatch'):resolver.resolve(key('B'),text)
    assert resolver.inputs==1
