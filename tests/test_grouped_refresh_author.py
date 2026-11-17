"""Local anonymized HTML only. No MAX, real profiles or live-12 database."""
from contextlib import contextmanager
from dataclasses import replace,asdict
from pathlib import Path
from threading import Event
import json
import pytest
from tests.test_refresh_diagnostic import page,adapter,SCOPE,contract
from max_logistics_collector.refresh_diagnostic import Limits,read_existing
from max_logistics_collector.storage import RequestedPeriod
from max_logistics_collector.experiment import ExperimentError

HTML=(Path(__file__).parent/'fixtures/grouped_author.html').read_text(encoding='utf8')
PERIOD=RequestedPeriod('2026-11-13T10:00+03:00','2026-11-13T12:00+03:00')
CONTEXT='.bubble > .bubbleContent > .text, .bubble > .bubbleContent > .media .image'


def prepare(page,tmp_path):
    page.set_content(HTML)
    a,b=adapter(page,tmp_path,Limits(seconds=30,transition_ms=100))
    a.period=PERIOD
    a.contract=replace(a.contract,day='.capsuleSeparator .capsule',context_target=CONTEXT,context_media='.media .image',max_scrolls=2,timeout_ms=30000)
    return a,b


def consume(a,b):
    values=[]
    for batch in read_existing(a,b):
        assert not batch.checked
        values.extend(batch.observations)
    return values


def authors(values):
    return {v.key.source_message_id:json.loads(v.payload())['author'] for v in values}


def test_three_confirmed_members_and_next_group_have_correct_authors(page,tmp_path):
    a,b=prepare(page,tmp_path);values=consume(a,b);result=authors(values)
    assert [result['GROUP-A'+str(i)] for i in (1,2,3)]==[
        {'name':'AUTHOR-A','origin':'message_header'},
        {'name':'AUTHOR-A','origin':'group_continuation'},
        {'name':'AUTHOR-A','origin':'group_continuation'}]
    assert result['GROUP-B1']=={'name':'AUTHOR-B','origin':'message_header'}
    assert a.author_profile_opens==0


def test_tall_group_owner_reuses_native_copy_without_requiring_whole_card_in_view(page,tmp_path):
    a,b=prepare(page,tmp_path)
    page.locator('[data-id="GROUP-A1"]').evaluate('n=>n.style.minHeight="900px"')
    result=authors(consume(a,b))
    assert [result['GROUP-A'+str(i)]['name'] for i in (1,2,3)]==['AUTHOR-A']*3
    assert a.author_profile_opens==0 and b.scrolls>0


def test_invisible_identity_card_still_cannot_start_native_copy(page,tmp_path):
    from max_logistics_collector.refresh_diagnostic import DiagnosticStop
    a,b=prepare(page,tmp_path)
    page.locator('[data-id="GROUP-A1"]').evaluate('n=>n.style.visibility="hidden"')
    node=page.locator('[data-id="GROUP-A1"]').element_handle()
    try:
        with pytest.raises(DiagnosticStop,match='identity_card_not_visible'):a._copy_key(node)
    finally:node.dispose()
    assert page.evaluate('window.copyCalls')==0


def test_single_first_last_card_uses_own_header(page,tmp_path):
    a,b=prepare(page,tmp_path)
    page.locator('[data-id^="GROUP-A"]').evaluate_all('ns=>ns.forEach(n=>n.closest(".item").remove())')
    result=authors(consume(a,b))
    assert result=={'GROUP-B1':{'name':'AUTHOR-B','origin':'message_header'}}


@pytest.mark.parametrize('change,reason',[
    ('missing_first','group_beginning_not_loaded'),
    ('missing_last','group_end_not_loaded'),
    ('gap','group_index_gap'),
    ('missing_index','group_index_not_confirmed'),
])
def test_incomplete_groups_keep_unknown_and_persist_specific_reason(page,tmp_path,change,reason):
    a,b=prepare(page,tmp_path)
    if change=='missing_first':page.locator('[data-id=GROUP-A1]').evaluate('n=>n.closest(".item").remove()')
    elif change=='missing_last':page.locator('[data-id=GROUP-A3]').evaluate('n=>n.classList.remove("messageWrapper--last")')
    elif change=='gap':page.locator('[data-id=GROUP-A2]').evaluate('n=>n.closest(".item").dataset.index="110"')
    else:page.locator('[data-id=GROUP-A2]').evaluate('n=>n.closest(".item").removeAttribute("data-index")')
    result=authors(consume(a,b))
    assert result['GROUP-A2'] is None and result['GROUP-A3'] is None
    assert result['GROUP-B1']['name']=='AUTHOR-B'
    records=[json.loads(s) for s in (tmp_path/'diagnostics/events.jsonl').read_text(encoding='utf8').splitlines()]
    unknown=[r for r in records if r['stage']=='author_result' and r['source_message_id'] in ('GROUP-A2','GROUP-A3')]
    assert len(unknown)==2 and all(r['origin'] is None and r['unknown_reason']==reason for r in unknown)


def add_quote(page):
    page.locator('[data-id=GROUP-A1] .bubbleContent').evaluate('''n=>n.insertAdjacentHTML('afterbegin',
      '<div class="link"><button class="mark"><span class="author"><span class="name"><span class="text">QUOTE-OTHER</span></span></span><span class="text">Synthetic quotation</span></button></div>')''')


@pytest.mark.parametrize('remove_own',[False,True])
def test_quote_author_is_never_group_owner(page,tmp_path,remove_own):
    a,b=prepare(page,tmp_path);add_quote(page)
    page.locator('[data-id=GROUP-A1] .bubbleContent > .text').evaluate('n=>n.textContent="1311GOJMOI1 Synthetic mention AUTHOR-B"')
    if remove_own:page.locator('[data-id=GROUP-A1] .bubbleContent > .header').evaluate('n=>n.remove()')
    result=authors(consume(a,b))
    assert all(v is None or v['name']!='QUOTE-OTHER' for v in result.values())
    assert [result['GROUP-A'+str(i)] is not None for i in (1,2,3)]==[not remove_own]*3


def test_cached_owner_is_not_used_after_group_beginning_leaves_window(page,tmp_path):
    a,b=prepare(page,tmp_path);stream=read_existing(a,b)
    first=next(stream).observations[0]
    assert authors([first])['GROUP-A1']['name']=='AUTHOR-A'
    page.locator('[data-id=GROUP-A1]').evaluate('n=>n.closest(".item").remove()')
    result=authors([v for batch in stream for v in batch.observations])
    assert result['GROUP-A2'] is None and result['GROUP-A3'] is None


def test_recycled_connected_target_with_same_fields_is_rejected(page,tmp_path,monkeypatch):
    a,b=prepare(page,tmp_path);original=a._copy_key;primary=[False]
    def copy(node):
        key=original(node)
        if key.source_message_id=='GROUP-A2':primary[0]=True
        if primary[0] and key.source_message_id=='GROUP-A1':
            page.locator('[data-id=GROUP-A2]').evaluate('n=>n.dataset.id="RECYCLED"')
        return key
    monkeypatch.setattr(a,'_copy_key',copy)
    stream=read_existing(a,b);assert next(stream).observations[0].key.source_message_id=='GROUP-A1'
    with pytest.raises(ExperimentError,match='author_group_target_changed'):list(stream)


@pytest.mark.parametrize('missing_first',[False,True])
def test_gui_max_source_open_uses_group_resolver_without_profile(page,tmp_path,monkeypatch,missing_first):
    from max_logistics_collector import max_browser,refresh_diagnostic as diag
    from max_logistics_collector.refresh_sources import MaxSource
    from max_logistics_collector.private_files import private_directory
    page.set_content(HTML)
    if missing_first:page.locator('[data-id=GROUP-A1]').evaluate('n=>n.closest(".item").remove()')
    browser=tmp_path/'browser';private_directory(browser,exclusive=True)
    for name in ('browser-profile','reports'):private_directory(browser/name,exclusive=True)
    (browser/'probe-workspace.json').write_text('{"format":1,"purpose":"history-probe"}')
    c=replace(contract(),day='.capsuleSeparator .capsule',context_target=CONTEXT,context_media='.media .image')
    (browser/'dom-contract.json').write_text(json.dumps(dict(format=1,**asdict(c))))
    (browser/'config.json').write_text(json.dumps(dict(chat_id=SCOPE.chat_id,chat_title='Некачественная загрузка',
        chat_url=page.url,ui_offset='+03:00',dom_contract=str(browser/'dom-contract.json'),loading=None,end=None)))
    @contextmanager
    def session(*args,**kwargs):yield page
    monkeypatch.setattr(max_browser,'browser_session',session)
    original=diag.read_existing;captured={}
    def local(a,b,**kwargs):
        a.transition_wait_ms=100;a.contract=replace(a.contract,max_scrolls=2)
        captured['contract_type']=type(a.author_contract).__name__
        yield from original(a,b,**kwargs)
        captured['profile_opens']=a.author_profile_opens
    monkeypatch.setattr(diag,'read_existing',local)
    source=MaxSource(dict(chat_id=SCOPE.chat_id,browser_workspace=str(browser)))
    from max_logistics_collector.synthetic_demo import prepare_workspace
    from max_logistics_collector.message_refresh import execute
    import sqlite3
    workspace=prepare_workspace(tmp_path/'synthetic-data')
    # This legacy local-page case checks the inline shared reader. The new
    # process/GUI transport is exercised in test_refresh_process without MAX.
    source.open=source.open_in_process
    result=execute(workspace,source,PERIOD)
    assert result.status=='incomplete' and result.counts=={'inserted':3 if missing_first else 4}
    # Reopen the newly created synthetic database, never a user's live-12 copy.
    with sqlite3.connect((workspace/'messages.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        values=[json.loads(row[0]) for row in db.execute('SELECT payload_json FROM observations WHERE run_id=?',(result.run_id,))]
    group={v['author']['name'] if v['author'] else None for v in values if v['author'] is None or v['author']['name']!='AUTHOR-B'}
    assert group==({None} if missing_first else {'AUTHOR-A'})
    assert any(v['author'] and v['author']['name']=='AUTHOR-B' for v in values)
    assert captured==dict(contract_type='GroupAuthorContract',profile_opens=0)
    if missing_first:
        records=[json.loads(s) for p in (browser/'reports').glob('*/events.jsonl') for s in p.read_text(encoding='utf8').splitlines()]
        assert sum(r.get('stage')=='author_result' and r.get('unknown_reason')=='group_beginning_not_loaded' for r in records)==2
