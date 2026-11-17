"""Only local fulfilled HTML/fresh disposable profiles. No live MAX/profile."""
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime,UTC
from pathlib import Path
from threading import Event,Thread
from hashlib import sha256
import json,os,sqlite3,time
import pytest

from max_logistics_collector.refresh_diagnostic import (Limits,Budget,DiagnosticStop,DiagnosticSource,
    bounded_adapter,read_windows,supervise,validate_settings)
from max_logistics_collector.message_refresh import execute,RefreshCancelled
from max_logistics_collector.max_browser import DomContract,parse_offset
from max_logistics_collector.storage import RunScope,RequestedPeriod
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.desktop_workspace import create_copy
from max_logistics_collector.synthetic_demo import prepare_workspace
from max_logistics_collector.reply_diagnostics import ReplyDiagnostics

PERIOD=RequestedPeriod('2026-11-15T12:00+03:00','2026-11-15T13:00+03:00')
SCOPE=RunScope('max','max_link','SYNTHETIC-CHAT-V1')
BROWSERS='D:/git/max-logistics-collector/.playwright/browsers'


def contract():
    return DomContract('.history','.messageWrapper:has(.bubble)','.day','.bubbleContent > .text',
        '.bubbleContent > .meta > .meta > .text',None,
        r'https://max\.ru/c/(?P<chat>[^/]+)/(?P<message>[^/]+)',chat_title='#title',
        context_target='.bubbleContent > .text',calendar_year=2026,timeout_ms=1500)


def html(*,hang=False):
    return '''<!doctype html><meta charset="utf-8"><style>
.history{height:430px;overflow:auto;width:600px}.messageWrapper{height:65px}.bubbleContent>.text{white-space:pre-wrap}
[contenteditable]{width:300px;height:25px}</style><h1 id="title">Некачественная загрузка</h1>
<div class="history"><div class="day">2026-11-15</div>'''+''.join(
        '<div class="messageWrapper" data-id="DIAG-'+str(i)+'"><div class="bubble"><div class="bubbleContent">'
        '<div class="text">1511GOJMOI1 Синтетический текст '+str(i)+'</div>'
        '<span class="meta"><div class="meta meta--text"><span class="text">12:'+str(10+i)+'</span></div></span>'
        '</div></div></div>' for i in (1,2))+'''</div>
<div data-testid="composer"><div role="textbox" data-lexical-editor="true" contenteditable="true"><p><br></p></div></div>
<script>window.syntheticClip='SYNTHETIC-OLD';window.copyCalls=0;
Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async x=>{window.syntheticClip=x},readText:async()=>window.syntheticClip}});
document.querySelector('.history').addEventListener('contextmenu',e=>{
 const n=e.target.closest('.messageWrapper');if(!n)return;e.preventDefault();
 window.copyCalls++;'''+('if(n.dataset.id==="DIAG-2")while(true){};' if hang else '')+'''
 const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
 b.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/SYNTHETIC-CHAT-V1/'+n.dataset.id);b.remove()};document.body.append(b);
});</script>'''


@pytest.fixture
def page(monkeypatch):
    from playwright.sync_api import sync_playwright
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH',BROWSERS)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,args=['--disable-background-networking'])
        context=browser.new_context()
        context.route('**/*',lambda route:route.fulfill(status=200,content_type='text/html',body=html()))
        p=context.new_page();p.goto('https://web.max.ru/c/SYNTHETIC-CHAT-V1');yield p
        browser.close()


def adapter(page,tmp_path,limits=Limits(),cancel=None):
    if not tmp_path.exists():private_directory(tmp_path,exclusive=True)
    folder=tmp_path/'diagnostics';private_directory(folder,exclusive=True)
    budget=Budget(limits,time.monotonic()+limits.seconds,cancel or Event())
    return bounded_adapter(page,contract(),SCOPE,PERIOD,parse_offset('+03:00'),budget=budget,
        diagnostics=ReplyDiagnostics(folder),title='Некачественная загрузка'),budget


def test_time_counters_and_cancel_do_not_reset():
    now=[10.0];cancel=Event();b=Budget(Limits(seconds=1,scrolls=2,unique=2,copies=3),11,cancel,clock=lambda:now[0])
    b.reserve('copy');b.identify('A');b.reserve('copy');b.identify('A');assert len(b.keys)==1
    now[0]=10.9;assert b.ms(1500)<=100
    b.reserve('copy')
    with pytest.raises(DiagnosticStop,match='copy_limit'):b.reserve('copy')
    now[0]=11
    with pytest.raises(DiagnosticStop,match='time_limit'):b.ms()
    cancel.set()
    with pytest.raises(RefreshCancelled):b.check()
    with pytest.raises(ValueError):Limits(seconds=7201)


def test_default_maxima_and_debug_cannot_bypass_limits(monkeypatch):
    b=Budget(Limits(),time.monotonic()+300,Event())
    for _ in range(50):b.reserve('copy');b.identify('same-key')
    with pytest.raises(DiagnosticStop,match='copy_limit'):b.reserve('copy')
    assert b.copies==50
    b=Budget(Limits(),time.monotonic()+300,Event())
    for i in range(40):b.identify(i)
    with pytest.raises(DiagnosticStop,match='unique_limit'):b.check()
    monkeypatch.setenv('PWDEBUG','1')
    with pytest.raises(ValueError,match='debug_logging'):validate_settings({})
    monkeypatch.delenv('PWDEBUG');monkeypatch.setenv('DEBUG','release')
    with pytest.raises(KeyError):validate_settings({}) # Benign host DEBUG must reach path validation.


def test_real_dom_copy_limit_includes_preflight_and_preserves_unique(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=20,copies=3))
    a.preflight();values=[]
    with pytest.raises(DiagnosticStop,match='copy_limit'):
        for value in read_windows(a,b):values.append(value)
    assert page.evaluate('window.copyCalls')==3
    assert b.copies==3 and len(b.keys)==2 and len(values)==2
    assert not any(v.checked for v in values)


@pytest.mark.parametrize('case',['unknown','read_error','missing_day'])
def test_unsupported_card_and_reading_never_confirm_coverage(page,tmp_path,case):
    if case=='unknown':page.locator('.history').evaluate("n=>n.insertAdjacentHTML('beforeend','<div class=messageWrapper>Unknown</div>')")
    elif case=='read_error':page.locator('.bubbleContent').first.evaluate("n=>n.insertAdjacentHTML('beforeend','<div class=unsupported>?</div>')")
    else:page.locator('.day').evaluate('n=>n.remove()')
    a,b=adapter(page,tmp_path)
    with pytest.raises(Exception):list(read_windows(a,b))
    assert b.copies==0


def test_native_scroll_limit_stops_without_waiting_for_quiet_dom(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=20,scrolls=1))
    started=time.monotonic();values=[]
    with pytest.raises(DiagnosticStop,match='scroll_limit'):
        for value in read_windows(a,b):values.append(value)
    assert len(values)==2 and b.scrolls==1 and time.monotonic()-started<5


def test_lost_chat_blocks_read_and_scroll_before_input(page,tmp_path):
    a,b=adapter(page,tmp_path)
    root=page.locator('.history');page.locator('#title').evaluate("n=>n.textContent='Другой чат'")
    with pytest.raises(DiagnosticStop,match='target_chat_lost'):list(read_windows(a,b))
    with pytest.raises(DiagnosticStop,match='target_chat_lost'):a._scroll(root)
    assert b.scrolls==b.copies==0


def test_offscreen_card_positioning_consumes_same_scroll_budget(page,tmp_path):
    page.locator('.history').evaluate("n=>n.style.height='90px'")
    a,b=adapter(page,tmp_path,Limits(seconds=20,scrolls=1))
    values=[]
    with pytest.raises(DiagnosticStop,match='scroll_limit'):
        for value in read_windows(a,b):values.append(value)
    assert len(values)==1 and b.scrolls==1 and b.copies==1
    assert page.evaluate('window.copyCalls')==1


def test_gap_and_missing_upper_boundary_never_prove_fullness(page,tmp_path):
    a,b=adapter(page,tmp_path)
    original=a._scroll
    def scroll(root,**kw):
        original(root,**kw)
        # Disjoint replacement with identical rendered own text must still be a gap.
        root.locator('.messageWrapper').evaluate_all("ns=>ns.forEach(n=>{n.dataset.id+='-NEXT'})")
        root.evaluate("n=>n.insertAdjacentHTML('beforeend','<i>changed</i>')")
    a._scroll=scroll
    with pytest.raises(DiagnosticStop,match='window_gap'):list(read_windows(a,b))
    # A separate older window does not establish the upper bound.
    page.set_content(html());page.locator('.meta > .text').first.evaluate("n=>n.textContent='11:59'")
    a2,b2=adapter(page,tmp_path/'bounds')
    with pytest.raises(DiagnosticStop,match='upper_boundary_unconfirmed'):list(read_windows(a2,b2))


def test_both_boundaries_and_overlap_still_need_authoritative_segment(page,tmp_path):
    page.locator('.messageWrapper').nth(0).locator('.meta > .text').evaluate("n=>n.textContent='13:00'")
    page.locator('.messageWrapper').nth(1).locator('.meta > .text').evaluate("n=>n.textContent='13:01'")
    a,b=adapter(page,tmp_path);original=a._scroll
    def scroll(root,**kw):
        original(root,**kw)
        root.locator('.messageWrapper').nth(1).evaluate('n=>n.remove()')
        root.locator('.messageWrapper').first.evaluate('''n=>{
            const older=n.cloneNode(true);older.dataset.id='OLDER';
            older.querySelector('.meta > .text').textContent='11:59';n.before(older);
        }''')
    a._scroll=scroll;events=[]
    with pytest.raises(DiagnosticStop,match='bounded_interval_observed_not_exhaustive'):
        list(read_windows(a,b,record=events.append))
    assert events[-1]['upper_anchor_observed'] and events[-1]['lower_anchor_observed']
    assert events[-1]['shared']==1 and not events[-1]['full_segment_proven']


def make_stand(tmp_path,*,hang=False):
    source=prepare_workspace(tmp_path/'source')
    source_profile=tmp_path/'source-profile';private_directory(source_profile,exclusive=True)
    root=tmp_path/'stand';private_directory(root,exclusive=True);create_copy(source/'messages.sqlite3',root/'saved')
    private_directory(root/'browser',exclusive=True);private_directory(root/'browser/browser-profile',exclusive=True)
    private_directory(root/'attempts',exclusive=True);private_directory(root/'attempts/test',exclusive=True)
    c=asdict(contract());(root/'browser/dom-contract.json').write_text(json.dumps(dict(format=1,**c)),encoding='utf8')
    settings=dict(root=str(root),workspace=str(root/'saved'),profile=str(root/'browser/browser-profile'),
        source_database=str(source/'messages.sqlite3'),source_profile=str(source_profile),contract=str(root/'browser/dom-contract.json'),
        browsers_path=BROWSERS,chat_id=SCOPE.chat_id,title='Некачественная загрузка',url='https://web.max.ru/c/SYNTHETIC-CHAT-V1',
        fixture_html=html(hang=hang),**{'from':'2026-11-15T12:00+03:00','to':'2026-11-15T13:00+03:00'})
    return root,source,settings


def test_full_worker_copies_only_unknown_and_original_unchanged(tmp_path):
    root,source,settings=make_stand(tmp_path)
    before=(source/'messages.sqlite3').read_bytes()
    value=supervise(settings,Limits(seconds=20,unique=2,transition_ms=100),root/'attempts/test/result.json')
    assert value['coverage']=='unknown' and value['checked']==[] and value['messages_read']==2
    # Navigation confirms one fresh full key before preflight and two readings.
    assert value['unique']==2 and value['copies']==4
    assert (source/'messages.sqlite3').read_bytes()==before
    with sqlite3.connect((root/'saved/messages.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        assert db.execute("SELECT COUNT(*) FROM messages WHERE source_message_id LIKE 'DIAG-%'").fetchone()==(2,)
        assert db.execute('SELECT coverage_status FROM runs ORDER BY id DESC LIMIT 1').fetchone()==('unknown',)
    bad=dict(settings,workspace=str(source))
    with pytest.raises(ValueError,match='copy_paths'):validate_settings(bad)


def test_watchdog_bounds_stuck_dom_wait_and_preserves_committed_part(tmp_path):
    root,source,settings=make_stand(tmp_path,hang=True)
    before=sha256((source/'messages.sqlite3').read_bytes()).hexdigest()
    # Owned IO startup and the finalization reserve consume the same budget;
    # leave enough synthetic time to commit before the intentional second-card hang.
    value=supervise(settings,Limits(seconds=8,transition_ms=100),root/'attempts/test/result.json')
    assert value['status']=='time_limit' and value['coverage']=='unknown' and value['inspection_required']
    assert value['elapsed_s']<9.5 and value['saved_count_lower_bound']==1
    with sqlite3.connect((root/'saved/messages.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        assert db.execute("SELECT COUNT(*) FROM messages WHERE source_message_id LIKE 'DIAG-%'").fetchone()==(1,)
        assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
    assert sha256((source/'messages.sqlite3').read_bytes()).hexdigest()==before


def test_cancel_preserves_read_messages_in_test_copy(tmp_path):
    root,source,settings=make_stand(tmp_path,hang=True)
    cancel=root/'cancel.request';progress=root/'attempts/test/progress.json'
    def request():
        end=time.monotonic()+8
        while not progress.exists() and time.monotonic()<end:time.sleep(.01)
        cancel.touch()
    thread=Thread(target=request);thread.start()
    value=supervise(settings,Limits(seconds=12,transition_ms=100),root/'attempts/test/result.json',cancel_file=cancel)
    thread.join()
    assert value['status']=='cancelled' and value['coverage']=='unknown'
    assert value.get('messages_read',value.get('saved_count_lower_bound'))==1
    with sqlite3.connect((root/'saved/messages.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        assert db.execute("SELECT COUNT(*) FROM messages WHERE source_message_id='DIAG-1'").fetchone()==(1,)
