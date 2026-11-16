"""Local synthetic DOM only. Every browser request is fulfilled, never MAX."""
import json
import os
import time
from dataclasses import replace
from pathlib import Path

import pytest

from max_logistics_collector.history_probe import probe, prepare, workspace_path, _outside
from max_logistics_collector.max_browser import BrowserAdapter, DomContract, parse_offset
from max_logistics_collector.storage import RunScope
from max_logistics_collector.experiment import ExperimentError
from max_logistics_collector.private_diagnostics import PrivateDiagnostics
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.storage import RequestedPeriod


@pytest.fixture(autouse=True)
def no_debug_logging(monkeypatch):
    monkeypatch.delenv('DEBUG',raising=False)
    monkeypatch.delenv('PWDEBUG',raising=False)
    # CLI intentionally changes its own process environment; isolate test invocations.
    old=os.environ.get('PLAYWRIGHT_BROWSERS_PATH')
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH',old if old is not None else '')
    if old is None:
        monkeypatch.delenv('PLAYWRIGHT_BROWSERS_PATH')


@pytest.fixture
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            context = browser.new_context()
            context.route('**/*', lambda route: route.fulfill(content_type='text/html', body='''
<meta charset="utf-8"><h1>PRIVATE-TITLE</h1><style>#timeline {height:120px;overflow:auto;width:400px}
.message {height:40px} .spacer {height:120px}</style>
<div id="timeline"><div class="spacer"></div><div id="cards"></div>
<div id="loading" hidden></div><div id="end" hidden></div><div style="height:400px"></div></div>
<script>
let clipboard='PRIVATE-OLD';
Object.defineProperty(navigator,'clipboard',{value:{writeText:async v=>{clipboard=v},readText:async()=>clipboard}});
window.calls=[]; window.delayed=false; window.lose=false; window.transitions=0;
window.edgeRequests=0; window.loadDelay=150; window.startDelay=0;
const root=document.querySelector('#timeline');
function render(ids) {
 document.querySelector('#cards').innerHTML=ids.map(id=>`<div class="message" data-id="${id}">PRIVATE-BODY</div>`).join('');
}
render(['A','B','C']); root.scrollTop=120;
root.addEventListener('contextmenu',e=>{
 const n=e.target.closest('.message'); if(!n)return; e.preventDefault(); calls.push(n.dataset.id);
 const button=document.createElement('button');button.textContent='Скопировать ссылку на сообщение';
 button.onclick=async()=>{await navigator.clipboard.writeText('https://web.max.ru/test/PRIVATE-CHAT/'+n.dataset.id);button.remove();};
 document.body.append(button); if(window.lose)n.remove();
});
let ignore=false;
root.addEventListener('scroll',()=>{
 if(!delayed || ignore || root.scrollTop!==0)return;
 edgeRequests++; transitions++; ignore=true;
 const start=()=>{
   root.setAttribute('aria-busy','true'); document.querySelector('#loading').hidden=false;
   if(window.loadDelay===null)return;
   setTimeout(()=>{render(['X','A','B']);root.scrollTop=document.querySelector('.spacer').offsetHeight;
     root.setAttribute('aria-busy','false');document.querySelector('#loading').hidden=true;
     setTimeout(()=>ignore=false,100);},window.loadDelay);
 };
 if(window.startDelay) setTimeout(start,window.startDelay); else start();
});
</script>'''))
            page = context.new_page()
            page.goto('https://web.max.ru/test/PRIVATE-CHAT')
            page.evaluate('() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
            yield page
        finally:
            browser.close()


def adapter(page):
    return BrowserAdapter(page, DomContract(timeline='#timeline',message='.message',day='.day',
        text='.text',clock='time',author=None,chat_title='h1',
        link_pattern=r'https://web\.max\.ru/test/(?P<chat>[^/]+)/(?P<message>[^/]+)',timeout_ms=1500),
        RunScope('max','max_link','PRIVATE-CHAT'),None,parse_offset('+03:00'),expected_title='PRIVATE-TITLE')


def test_delayed_load_and_overlap_are_observations_only(page):
    page.evaluate('window.delayed=true')
    report = probe(adapter(page), loading='#loading', end='#end', wait_ms=500)
    assert report['stop'] == 'bounded_scenario_finished'
    assert len(report['transitions']) == 2
    assert len(report['windows']) == 3
    first = report['transitions'][0]
    assert any(x['busy'] or x['loading_layout_boxes'] for x in first['signals'])
    assert first['signals'][-1]['busy'] is False
    assert first['overlap'] and first['new']
    assert first['conclusion'] == 'new_sampled_ids'
    assert report['transitions'][1]['conclusion'] == 'no_progress_observed'
    assert first['motion']['before']==120 and first['motion']['after']==0
    assert page.evaluate('edgeRequests')==1
    assert report['loading_check']['result']=='ui_candidate_cycle_observed'
    assert report['loading_check']['phase']=='before_identity_copy'
    assert report['sampling']['overlap_claim']=='shared_sampled_messages_only'
    assert report['sampling']['full_window_continuity']=='not_assessed'
    assert report['claims'] == 'observations_only_no_coverage'
    assert all(len(w['anchors']) <= 3 for w in report['windows'])
    serialized = json.dumps(report)
    for secret in ('PRIVATE-', 'https:', 'clipboard', 'message_id'):
        assert secret not in serialized


def test_no_progress_and_visible_end_candidate_do_not_prove_end(page):
    page.evaluate('''() => {
        const root=document.querySelector('#timeline');
        root.style.height='200px'; root.querySelector('.spacer').style.height='0';
        root.lastElementChild.style.height='0'; root.scrollTop=0;
    }''')
    page.locator('#end').evaluate('n=>{n.hidden=false;n.style.height="1px"}')
    report = probe(adapter(page), end='#end', wait_ms=100)
    assert report['loading_check']=={'result':'not_checked','reason':'already_at_container_top_no_movement'}
    assert any(s['end_candidate_layout_boxes'] for t in report['transitions'] for s in t['signals'])
    assert report['claims']=='observations_only_no_coverage'
    assert 'coverage_status' not in report


def test_shared_deadline_stops_before_more_input_and_saves(page):
    ticks = iter(i*.05 for i in range(1000))
    reports=[]
    with pytest.raises(ExperimentError, match='probe_deadline'):
        probe(adapter(page), budget_s=.3, clock=lambda:next(ticks), save=lambda r:reports.append(json.loads(json.dumps(r))))
    assert reports[-1]['stop']=='probe_deadline'
    assert len(reports[-1]['transitions'])<2
    assert len(page.evaluate('calls'))<=1


def test_target_loss_does_not_switch_to_neighbor_and_report_is_redacted(page):
    page.evaluate('window.lose=true')
    reports=[]
    with pytest.raises(ExperimentError):
        probe(adapter(page), save=lambda r:reports.append(json.loads(json.dumps(r))))
    assert page.evaluate('calls') == ['A']
    assert reports[-1]['stop']=='message_target_lost'
    assert reports[-1]['stage']=='preflight'
    assert 'PRIVATE' not in json.dumps(reports)


def test_wrong_chat_title_stops_before_input(page):
    a=adapter(page); a.expected_title='Other'
    with pytest.raises(ExperimentError,match='selected_chat_title_mismatch'):
        probe(a)
    assert page.evaluate('calls')==[]


def test_offscreen_first_card_is_not_sought_for_preflight(page):
    page.locator('#timeline').evaluate('n=>n.scrollTop=250')
    with pytest.raises(ExperimentError,match='probe_no_fully_visible_card'):
        probe(adapter(page))
    assert page.evaluate('calls')==[]


def test_duplicate_identity_in_one_window_stops(page):
    page.evaluate("document.querySelectorAll('.message')[1].dataset.id='A'")
    with pytest.raises(ExperimentError,match='probe_duplicate_anchor'):
        probe(adapter(page))
    assert page.evaluate('calls')==['A','A','A']  # preflight, first anchor, ambiguous second


def test_prepare_separate_private_workspace_and_no_database(tmp_path):
    root=tmp_path/'new-probe'
    prepare(root)
    assert workspace_path(root)==root
    assert set(p.name for p in root.iterdir())=={'browser-profile','reports','probe-workspace.json'}
    with pytest.raises(OSError):
        prepare(root)
    with pytest.raises(ExperimentError):
        _outside(tmp_path/'attempt-01'/'new')
    with pytest.raises(ExperimentError):
        _outside(Path(__file__).parents[1]/'private-output')


def test_browser_navigation_uses_same_deadline_and_closes(monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from max_logistics_collector import max_browser
    calls=[]
    class Page:
        def set_default_timeout(self, value): pass
        def goto(self, url, **options): calls.append(('goto',options['timeout']))
    class Context:
        def new_page(self): return Page()
        def close(self): calls.append(('close',None))
    def launch(*args, **options):
        calls.append(('launch',options['timeout']))
        return Context()
    @contextmanager
    def pw():
        yield SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch))
    import playwright.sync_api
    monkeypatch.setattr(playwright.sync_api,'sync_playwright',pw)
    ticks=iter((10.,12.))
    monkeypatch.setattr(max_browser.time,'monotonic',lambda:next(ticks))
    with max_browser.browser_session('UNUSED','https://web.max.ru/test',deadline=15.):
        pass
    assert calls==[('launch',5000),('goto',3000),('close',None)]


def test_invalid_private_config_cannot_launch_browser(tmp_path, monkeypatch, capsys):
    from max_logistics_collector import history_probe
    root=tmp_path/'private'
    prepare(root)
    (root/'config.json').write_text(json.dumps({'chat_url':'https://web.max.ru/test',
        'chat_id':'PRIVATE','chat_title':None,'dom_contract':str(root/'dom-contract.json'),
        'ui_offset':'+03:00'}),encoding='utf-8')
    monkeypatch.setattr(history_probe,'browser_session',lambda *a,**k:pytest.fail('browser must not start'))
    assert history_probe.main(['probe','--workspace',str(root),'--browsers','unused'])==1
    assert 'PRIVATE' not in capsys.readouterr().out


def test_layout_box_signals_explicitly_include_hidden_and_clipped(page):
    page.evaluate('''() => {
        const root=document.querySelector('#timeline');
        root.querySelector('.spacer').style.height='0'; root.scrollTop=0;
        root.insertAdjacentHTML('beforeend','<div role="progressbar" style="visibility:hidden;height:1px">PRIVATE</div><div style="height:0;overflow:hidden"><div id="clipped" style="height:10px">PRIVATE</div></div>');
    }''')
    report=probe(adapter(page),end='#clipped',wait_ms=100)
    assert report['signal_semantics']=='layout_boxes_not_visibility'
    sample=report['windows'][0]['before']
    assert sample['progress_layout_boxes']==1
    assert sample['end_candidate_layout_boxes']==1
    assert 'end_candidate' not in sample and 'progress' not in sample
    assert 'PRIVATE' not in json.dumps(report)


def test_cleanup_failure_is_separate_from_completed_probe(tmp_path, monkeypatch, capsys):
    from contextlib import contextmanager
    from dataclasses import asdict
    from max_logistics_collector import history_probe
    root=tmp_path/'private'
    prepare(root)
    (root/'config.json').write_text(json.dumps({'chat_url':'https://web.max.ru/test',
        'chat_id':'PRIVATE','chat_title':'PRIVATE','dom_contract':str(root/'dom-contract.json'),
        'ui_offset':'+03:00'}),encoding='utf-8')
    (root/'dom-contract.json').write_text(json.dumps({'format':1}|asdict(adapter(None).contract)),encoding='utf-8')
    @contextmanager
    def browser(*args,**kwargs):
        yield object()
        raise RuntimeError('PRIVATE-CLEANUP')
    def body(*args,save,**kwargs):
        report={'stop':'bounded_scenario_finished','command_outcome':'not_completed'}
        save(report)
        return report
    monkeypatch.setattr(history_probe,'browser_session',browser)
    monkeypatch.setattr(history_probe,'probe',body)
    assert history_probe.main(['probe','--workspace',str(root),'--browsers',str(tmp_path)])==1
    result=json.loads(next((root/'reports').glob('*/report.json')).read_text(encoding='utf-8'))
    assert result['stop']=='bounded_scenario_finished'
    assert result['command_outcome']=='browser_cleanup_failed'
    assert 'PRIVATE' not in capsys.readouterr().out


def test_complete_synthetic_cli_never_opens_sqlite(page,tmp_path,monkeypatch,capsys):
    from contextlib import contextmanager
    from dataclasses import asdict
    import sqlite3
    from max_logistics_collector import history_probe
    page.evaluate("document.querySelector('.spacer').style.height='0';document.querySelector('#timeline').scrollTop=0")
    root=tmp_path/'private'
    prepare(root)
    (root/'config.json').write_text(json.dumps({'chat_url':'https://web.max.ru/test/PRIVATE-CHAT',
        'chat_id':'PRIVATE-CHAT','chat_title':'PRIVATE-TITLE',
        'dom_contract':str(root/'dom-contract.json'),'ui_offset':'+03:00'}),encoding='utf-8')
    (root/'dom-contract.json').write_text(json.dumps({'format':1}|asdict(adapter(None).contract)),encoding='utf-8')
    @contextmanager
    def browser(*args,**kwargs):
        yield page
    connections=[]
    def connect(*args,**kwargs):
        connections.append(True)
        raise AssertionError('diagnostic must not open SQLite')
    monkeypatch.setattr(history_probe,'browser_session',browser)
    monkeypatch.setattr(sqlite3,'connect',connect)
    assert history_probe.main(['probe','--workspace',str(root),'--browsers',str(tmp_path)])==0
    assert connections==[]
    result=json.loads(next((root/'reports').glob('*/report.json')).read_text(encoding='utf-8'))
    assert result['command_outcome']=='browser_closed'
    assert result['stop']=='bounded_scenario_not_checked'
    assert len(result['transitions'])<=2
    assert result['loading_check']['result']=='not_checked'
    output=capsys.readouterr().out
    assert 'probe_not_checked' in output
    assert 'PRIVATE' not in json.dumps(result) and 'PRIVATE' not in output


def test_debug_mode_stops_before_browser(tmp_path,monkeypatch):
    from max_logistics_collector import history_probe
    root=tmp_path/'private'; prepare(root)
    monkeypatch.setenv('DEBUG','1')
    monkeypatch.setattr(history_probe,'browser_session',lambda *a,**k:pytest.fail('no debug browser'))
    assert history_probe.main(['probe','--workspace',str(root)])==1
    assert list((root/'reports').iterdir())==[]


def test_one_jump_to_container_top_is_allowed_from_farther_than_viewport(page):
    page.evaluate('''() => {
        document.querySelector('.spacer').style.height='500px';
        document.querySelector('#timeline').scrollTop=500;
        window.delayed=true;
    }''')
    report=probe(adapter(page),wait_ms=500)
    assert report['loading_check']['result']=='ui_candidate_cycle_observed'
    motion=report['transitions'][0]['motion']
    assert motion['allowed'] is True and motion['before']==500 and motion['after']==0
    assert motion['distance']>motion['height']
    assert len(report['transitions'])==2
    assert page.evaluate('edgeRequests')==1  # No second edge search after loading.
    assert page.locator('#timeline').evaluate('n=>n.scrollTop')==500


def test_edge_reached_without_loading_signal_is_not_checked(page):
    # A small loaded prefix keeps sampled cards visible even at the loaded edge.
    page.evaluate("document.querySelector('.spacer').style.height='40px';document.querySelector('#timeline').scrollTop=40")
    report=probe(adapter(page),wait_ms=100)
    assert report['transitions'][0]['motion']['at_container_top'] is True
    assert report['loading_check']['result']=='not_checked'
    assert report['loading_check']['reason']=='no_candidate_cycle_observed'
    assert page.evaluate('edgeRequests')==0


def test_loading_not_finished_in_observation_slice_is_not_checked(page):
    page.evaluate('window.delayed=true;window.loadDelay=null')
    reports=[]
    # At the edge the old cards are not visible until the delayed load completes.
    with pytest.raises(ExperimentError,match='probe_no_visible_anchor'):
        probe(adapter(page),wait_ms=100,active_grace_ms=0,save=lambda r:reports.append(json.loads(json.dumps(r))))
    assert page.evaluate('edgeRequests')==1
    assert reports[-1]['loading_check']['result']=='not_checked'
    assert reports[-1]['loading_check']['reason']=='candidate_still_active'
    assert reports[-1]['loading_check']['completed_channels']==[]


def test_loading_cycle_requires_same_channel_and_no_pending_candidate():
    from max_logistics_collector.history_probe import _loading_check
    base=dict(busy=False,progress_layout_boxes=0,loading_layout_boxes=None)
    assert _loading_check([base,base])['result']=='not_checked'
    started=base|{'busy':True}
    assert _loading_check([base,started])['reason']=='candidate_still_active'
    assert _loading_check([base,started,base])['result']=='ui_candidate_cycle_observed'
    # One finishing channel cannot close a different, still-active one.
    assert _loading_check([base,started,base|{'progress_layout_boxes':1}])['result']=='not_checked'


def test_sample_overlap_does_not_enumerate_the_window(page):
    page.evaluate('''() => {
        const root=document.querySelector('#timeline');
        root.style.height='250px'; root.querySelector('.spacer').style.height='0';
        root.scrollTop=0;
        const extra=document.createElement('div');extra.className='message';extra.dataset.id='UNSAMPLED';
        document.querySelector('#cards').append(extra);
    }''')
    report=probe(adapter(page),wait_ms=100)
    assert report['windows'][0]['before']['cards']==4
    assert len(report['windows'][0]['anchors'])==3
    assert page.evaluate('calls')==['A','A','B','C']
    assert report['sampling']['full_window_continuity']=='not_assessed'
    assert 'UNSAMPLED' not in json.dumps(report)


def test_original_half_viewport_motion_can_stay_inside_loaded_dom(page):
    page.evaluate('window.delayed=true')
    root=page.locator('#timeline')
    root.evaluate('n=>n.scrollTop-=n.clientHeight/2')
    page.evaluate('() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
    assert root.evaluate('n=>n.scrollTop')==60
    assert page.evaluate('edgeRequests')==0
    root.evaluate('n=>n.scrollTop+=n.clientHeight/2')
    page.evaluate('() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
    assert root.evaluate('n=>n.scrollTop')==120
    assert page.evaluate('edgeRequests')==0


def test_active_load_extends_observation_without_another_edge_action(page):
    page.evaluate('window.delayed=true;window.loadDelay=250')
    report=probe(adapter(page),wait_ms=100,active_grace_ms=500)
    first=report['transitions'][0]
    assert first['active_grace_used'] is True
    assert first['observation_ms']>=100
    assert report['loading_check']['result']=='ui_candidate_cycle_observed'
    assert page.evaluate('edgeRequests')==1
    assert len(report['transitions'])==2


def test_start_in_last_observation_interval_is_sampled_before_grace_decision(page):
    page.evaluate('window.delayed=true;window.startDelay=50;window.loadDelay=400')
    report=probe(adapter(page),wait_ms=100,active_grace_ms=1000)
    assert report['transitions'][0]['active_grace_used'] is True
    assert report['loading_check']['result']=='ui_candidate_cycle_observed'
    assert page.evaluate('edgeRequests')==1


def _session_config(root):
    from dataclasses import asdict
    prepare(root)
    (root/'config.json').write_text(json.dumps({'chat_url':'https://web.max.ru/test/PRIVATE-CHAT',
        'chat_id':'PRIVATE-CHAT','chat_title':'PRIVATE-TITLE','dom_contract':str(root/'dom-contract.json'),
        'ui_offset':'+03:00'}),encoding='utf-8')
    (root/'dom-contract.json').write_text(json.dumps({'format':1}|asdict(adapter(None).contract)),encoding='utf-8')


def test_setup_structure_does_not_capture_auth_values_or_message_text(page):
    from max_logistics_collector.history_probe_session import structure
    page.evaluate("document.body.insertAdjacentHTML('beforeend','<input type=password value=PRIVATE-PASSWORD><textarea>PRIVATE-AUTH</textarea>')")
    result=structure(page,'PRIVATE-TITLE')
    assert result['expected_title_matches']==1
    assert 'PRIVATE' not in json.dumps(result)


def test_manual_session_gates_inspection_and_runs_once_excluding_wait(page,tmp_path,monkeypatch):
    from max_logistics_collector import history_probe_session as session
    from max_logistics_collector.history_probe import report_writer
    root=tmp_path/'private';_session_config(root)
    directory,save=report_writer(root)
    actions=iter(['inspect','run','ready','inspect','run','run'])
    count=[]; now=[10.]
    def command():
        action=next(actions);count.append(action)
        if action=='ready':now[0]+=3600
        return action
    probes=[]
    def once(*args,deadline,save,**kwargs):
        probes.append(True)
        assert deadline-now[0]==59  # Startup counted; one hour of manual wait excluded.
        report={'stop':'bounded_scenario_not_checked'};save(report);return report
    monkeypatch.setattr(session,'probe',once)
    session.manual_session(page,root,directory,save,'PRIVATE-TITLE',startup_s=1,
        command=command,emit=lambda value:None,clock=lambda:now[0])
    assert probes==[True] and count==['inspect','run','ready','inspect','run']
    state=json.loads((directory/'session.json').read_text(encoding='utf-8'))
    assert state['manual_wait_excluded'] is True and state['probe_attempts']==1
    assert len(list(directory.glob('setup-*.json')))==1


def test_manual_session_error_never_retries(page,tmp_path,monkeypatch):
    from max_logistics_collector import history_probe_session as session
    from max_logistics_collector.history_probe import report_writer
    root=tmp_path/'private';_session_config(root)
    directory,save=report_writer(root)
    actions=iter(['ready','run','run'])
    def fail(*args,**kwargs):raise ExperimentError('synthetic_failure')
    monkeypatch.setattr(session,'probe',fail)
    with pytest.raises(ExperimentError,match='synthetic_failure'):
        session.manual_session(page,root,directory,save,'PRIVATE-TITLE',command=lambda:next(actions),emit=lambda value:None)
    assert next(actions)=='run'
    state=json.loads((directory/'session.json').read_text(encoding='utf-8'))
    assert state['stage']=='stopped_preserve_files' and state['probe_attempts']==1


def test_visible_preflight_card_is_bound_once_not_replaced_after_loss(page):
    page.locator('#timeline').evaluate('n=>n.scrollTop=160')
    page.evaluate('window.lose=true')
    with pytest.raises(ExperimentError,match='message_target_lost'):
        probe(adapter(page),wait_ms=100)
    assert page.evaluate('calls')==['B']  # A is offscreen; selected B lost; never C.


def test_manual_entrypoint_runs_one_synthetic_probe_without_sqlite(page,tmp_path,monkeypatch):
    from contextlib import contextmanager
    import sqlite3
    from max_logistics_collector import history_probe_session as session
    root=tmp_path/'private';_session_config(root)
    page.evaluate("document.querySelector('.spacer').style.height='0';document.querySelector('#timeline').scrollTop=0")
    @contextmanager
    def browser(*args,**kwargs):yield page
    original=session.manual_session
    commands=iter(['ready','run','run'])
    def run_once(*args,**kwargs):
        return original(*args,**kwargs,command=lambda:next(commands),emit=lambda value:None)
    connections=[]
    def connect(*args,**kwargs):
        connections.append(True);raise AssertionError('no SQLite in manual diagnostic')
    monkeypatch.setattr(session,'browser_session',browser)
    monkeypatch.setattr(session,'manual_session',run_once)
    monkeypatch.setattr(sqlite3,'connect',connect)
    assert session.main(['--workspace',str(root),'--browsers',str(tmp_path),'--expected-title','PRIVATE-TITLE'])==0
    assert connections==[] and next(commands)=='run'
    report=json.loads(next((root/'reports').glob('*/report.json')).read_text(encoding='utf-8'))
    assert report['loading_check']['result']=='not_checked'
    assert report['command_outcome']=='browser_closed'


def test_private_call_log_identifies_pointer_interception_not_generic_timeout(page,tmp_path):
    from max_logistics_collector.private_files import private_directory
    from max_logistics_collector.private_diagnostics import PrivateDiagnostics
    directory=tmp_path/'private-log';private_directory(directory,exclusive=True)
    a=adapter(page);a.diagnostics=PrivateDiagnostics(directory)
    page.evaluate("document.body.insertAdjacentHTML('beforeend','<div style=\"position:fixed;inset:0;z-index:100\"></div>')")
    node=page.locator('.message').first.element_handle()
    try:
        with pytest.raises(Exception):a._copy_key(node)
    finally:node.dispose()
    log=(directory/'failure-1.txt').read_text(encoding='utf-8')
    assert 'stage=context_click' in log and 'intercepts pointer events' in log
    context=json.loads((directory/'failure-1.json').read_text(encoding='utf-8'))
    assert context['target']['connected'] is True


def test_global_adapter_scroll_and_time_limits_prevent_more_input(page):
    import time
    a=adapter(page);a.scroll_limit=1
    timeline=a._timeline();a._scroll(timeline)
    with pytest.raises(ExperimentError,match='collection_scroll_limit'):a._scroll(timeline)
    assert a.scrolls==1
    a.deadline=time.monotonic()-1
    node=page.locator('.message').first.element_handle()
    try:
        with pytest.raises(ExperimentError,match='collection_deadline'):a._copy_key(node)
    finally:node.dispose()
    assert page.evaluate('calls')==[]


def test_real_adapter_delayed_history_replacement_two_passes_and_public_reopen(page,tmp_path):
    from max_logistics_collector import period_trial as trial
    from max_logistics_collector.max_browser import DomContract
    from max_logistics_collector.storage import RequestedPeriod
    browser=tmp_path/'browser';_session_config(browser)
    root=tmp_path/'trial'
    trial.prepare(root,browser,RequestedPeriod('2030-01-02T00:00+00:00','2030-01-03T00:00+00:00'),
                  'PRIVATE-CHAT','PRIVATE-TITLE','+00:00')
    root,info,_=trial._load(root)
    directory,plan=trial.reserve_attempt(root,source_sha='a'*40)
    page.set_content('''<meta charset="utf-8"><h1>PRIVATE-TITLE</h1>
<style>#timeline{height:180px;overflow:auto}.card{height:60px}</style><div id="timeline"></div>
<script>(()=>{
const root=document.querySelector('#timeline');window.loads=0;
function card(id,author) {return `<div class="card" data-id="${id}"><span class="text">PRIVATE-TEXT-${id}</span><time>09:05</time>${author?'<b>PRIVATE-AUTHOR</b>':''}</div>`;}
root.innerHTML='<div style="height:400px"></div><div class="day">2030-01-02</div>'+card('A',true)+card('B',false);
root.scrollTop=root.scrollHeight;
root.addEventListener('scroll',()=>{if(root.scrollTop===0 && !window.loads){window.loads++;
setTimeout(()=>{root.innerHTML='<div class="day">2030-01-01</div>'+card('C',true)+'<div class="day">2030-01-02</div>'+card('A',true)+card('B',false)},100)}});
root.addEventListener('contextmenu',e=>{const n=e.target.closest('.card');if(!n)return;e.preventDefault();
const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
b.onclick=async()=>{await navigator.clipboard.writeText('https://web.max.ru/test/PRIVATE-CHAT/'+n.dataset.id);b.remove()};document.body.append(b)});
})();
</script>''')
    contract=DomContract(timeline='#timeline',message='.card',day='.day',text='.text',clock='time',author='b',
        chat_title='h1',link_pattern=r'https://web\.max\.ru/test/(?P<chat>[^/]+)/(?P<message>[^/]+)',
        timeout_ms=600,max_scrolls=5)
    result=trial.execute(root,info,directory,plan,page,
        {'chat_title':'PRIVATE-TITLE','ui_offset':'+00:00'},contract,
        RunScope('max','max_link','PRIVATE-CHAT'),parse_offset('+00:00'),sample_check=False)
    assert result['stop']=='two_passes_reopened' and page.evaluate('loads')==1
    assert plan['public_reopen_verified'] is True and plan['unique_messages_all_attempts']==2
    assert plan['observations_all_attempts']==4 and plan['versions_all_attempts']==2
    assert plan['results_by_run'][str(plan['run_ids'][1])]=={'no_change':2}
    table=json.loads((directory/'comparison.json').read_text(encoding='utf-8'))
    assert len(table['rows'])==2 and table['manual_review']=='pending'
    assert any('автор неизвестен' in ' '.join(row['issues']) for row in table['rows'])


def test_public_merge_changes_missing_second_pass_and_escaped_manual_table(tmp_path):
    from datetime import UTC,datetime
    from max_logistics_collector.experiment import collect_two_passes
    from max_logistics_collector.period_trial import snapshot,export_table
    from max_logistics_collector.storage import MessageKey,MessageObservation,TextReading,RequestedPeriod,open_store
    scope=RunScope('max','max_link','SYNTHETIC')
    period=RequestedPeriod('2030-01-01T00:00+00:00','2030-01-02T00:00+00:00')
    def observation(key,text):
        return MessageObservation(MessageKey('max','max_link','SYNTHETIC',key),datetime.now(UTC),TextReading('complete',text))
    class Source:
        def read_pass(self,number):
            if number==1:yield from (observation('A','<script>private</script>'),observation('B','same'))
            else:yield from (observation('A','changed'),observation('C','new'))
    runs=[];database=tmp_path/'messages.sqlite3'
    with open_store(database,create=True) as store:
        result=collect_two_passes(store,Source(),scope,period,allow_empty=True,require_common=False,run_started=runs.append)
        before=snapshot(store,runs)
    with open_store(database) as store:
        after=snapshot(store,runs)
        assert before==after
        assert len(store.list_versions(MessageKey('max','max_link','SYNTHETIC','A')))==2
        assert store.get_run(runs[1]).coverage_status=='unknown'
    rows=export_table(after,runs,tmp_path)
    assert result.first_count==2 and result.second_count==2 and result.second_results=={'updated':1,'inserted':1}
    assert len(rows)==3
    assert any('удаление не подтверждено' in ' '.join(row['issues']) for row in rows)
    rendered=(tmp_path/'comparison.html').read_text(encoding='utf-8')
    assert '<script>private</script>' not in rendered and '&lt;script&gt;' in rendered
    assert json.loads((tmp_path/'comparison.json').read_text(encoding='utf-8'))['manual_review']=='pending'


def test_three_trial_attempts_require_analysis_and_preserve_files(tmp_path):
    from max_logistics_collector.period_trial import reserve_attempt
    from max_logistics_collector.private_files import private_directory
    root=tmp_path/'trial';private_directory(root,exclusive=True);private_directory(root/'attempts',exclusive=True)
    first,_=reserve_attempt(root,source_sha='a'*40)
    with pytest.raises(ExperimentError,match='retry_requires_analysis'):
        reserve_attempt(root,source_sha='b'*40)
    second,_=reserve_attempt(root,source_sha='b'*40,change_reason='synthetic established fix')
    third,_=reserve_attempt(root,source_sha='c'*40,change_reason='synthetic second fix')
    with pytest.raises(ExperimentError,match='trial_attempt_limit'):
        reserve_attempt(root,source_sha='d'*40,change_reason='not allowed')
    assert all((path/'attempt.json').exists() for path in (first,second,third))


def test_context_region_keeps_same_media_card_through_preflight_and_sample(page):
    from dataclasses import replace
    from playwright.sync_api import TimeoutError as BrowserTimeout
    page.set_content('''<meta charset="utf-8"><h1>PRIVATE-TITLE</h1>
<style>#timeline{height:250px;overflow:auto;width:400px}.message{height:60px}
#media{height:300px}img{display:block;width:380px;height:240px}.text{display:block;height:40px}</style>
<div id="timeline"><div class="message" id="media" data-id="M"><img><span class="text">PRIVATE-CAPTION</span></div>
<div class="message" data-id="T"><span class="text">PRIVATE-TEXT</span></div><div style="height:400px"></div></div>
<script>window.hits=[];document.querySelector('#timeline').scrollTop=150;
document.querySelector('#timeline').addEventListener('contextmenu',e=>{
 const card=e.target.closest('.message');if(!card)return;e.preventDefault();hits.push([card.dataset.id,e.target.tagName]);
 if(e.target.tagName==='IMG')return;
 const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
 b.onclick=async()=>{await navigator.clipboard.writeText('https://web.max.ru/test/PRIVATE-CHAT/'+card.dataset.id);b.remove()};document.body.append(b);
});</script>''')
    old=adapter(page)
    old.contract=replace(old.contract,timeout_ms=400)
    with pytest.raises(BrowserTimeout,match='visible'):
        probe(old,sample_only=True)
    assert page.evaluate('hits')==[['T','SPAN'],['M','IMG']]
    page.evaluate("document.querySelector('#timeline').scrollTop=150;hits=[]")
    fixed=adapter(page)
    fixed.contract=replace(fixed.contract,context_target='.text')
    result=probe(fixed,sample_only=True)
    assert result['stop']=='initial_sample_verified'
    assert page.evaluate('hits')==[['T','SPAN'],['M','SPAN'],['T','SPAN']]


@pytest.mark.parametrize('count',[0,2])
def test_context_region_ambiguity_never_clicks_neighbor(page,count):
    from dataclasses import replace
    page.locator('.message').first.evaluate('(n,count)=>n.innerHTML="<span class=text>x</span>".repeat(count)',count)
    a=adapter(page);a.contract=replace(a.contract,context_target='.text')
    with pytest.raises(ExperimentError,match='context_target_not_unique'):
        a.preflight()
    assert page.evaluate('calls')==[]


def test_unstarted_manual_sessions_do_not_consume_real_trial_limit(tmp_path):
    from max_logistics_collector.period_trial import reserve_attempt
    from max_logistics_collector.private_files import private_directory
    root=tmp_path/'trial';private_directory(root,exclusive=True);private_directory(root/'attempts',exclusive=True)
    kept=[]
    for i in range(2):
        directory,_=reserve_attempt(root,source_sha='a'*40,change_reason='manual session closed before Run')
        (directory/'session.json').write_text(json.dumps({'probe_attempts':0}),encoding='utf-8')
        kept.append(directory)
    for i in range(3):
        directory,_=reserve_attempt(root,source_sha='b'*40,change_reason='analyzed source fix')
        (directory/'session.json').write_text(json.dumps({'probe_attempts':1}),encoding='utf-8')
        kept.append(directory)
    with pytest.raises(ExperimentError,match='trial_attempt_limit'):
        reserve_attempt(root,source_sha='c'*40,change_reason='not allowed')
    assert len(kept)==5 and all((d/'attempt.json').exists() for d in kept)


@pytest.mark.parametrize('selector',['xpath=..','..','#timeline','body'])
def test_context_region_cannot_escape_bound_card(page,selector):
    from dataclasses import replace
    from playwright.sync_api import Error as BrowserError
    a=adapter(page);a.contract=replace(a.contract,context_target=selector)
    with pytest.raises((ExperimentError,BrowserError)):
        a.preflight()
    assert page.evaluate('calls')==[]


@pytest.mark.parametrize('run_ids',[None,False,0,'',{}])
def test_incomplete_run_history_does_not_exempt_manual_session(tmp_path,run_ids):
    from max_logistics_collector.period_trial import reserve_attempt
    from max_logistics_collector.private_files import private_directory
    root=tmp_path/'trial';private_directory(root,exclusive=True);private_directory(root/'attempts',exclusive=True)
    for i in range(3):
        directory,plan=reserve_attempt(root,source_sha='a'*40,change_reason='synthetic analysis')
        if run_ids is None:plan.pop('run_ids')
        else:plan['run_ids']=run_ids
        (directory/'attempt.json').write_text(json.dumps(plan),encoding='utf-8')
        (directory/'session.json').write_text(json.dumps({'probe_attempts':0}),encoding='utf-8')
    with pytest.raises(ExperimentError,match='trial_attempt_limit'):
        reserve_attempt(root,source_sha='b'*40,change_reason='not allowed')


def test_bounded_hover_inspection_records_controls_without_clicking(page,tmp_path):
    from max_logistics_collector.history_probe_session import manual_session
    root=tmp_path/'browser';_session_config(root)
    directory=tmp_path/'report';directory.mkdir()
    page.evaluate('''() => {window.hovers=0;document.querySelector('.message').addEventListener('mouseenter',e=>{
        window.hovers++;e.target.insertAdjacentHTML('beforeend','<div class="messageControls"><button class="menuIcon"><svg></svg></button></div>');
    });}''')
    commands=iter(['ready','hover-inspect','cancel'])
    manual_session(page,root,directory,lambda report:None,'PRIVATE-TITLE',command=lambda:next(commands),emit=lambda value:None)
    state=json.loads((directory/'session.json').read_text(encoding='utf-8'))
    setup=json.loads((directory/'setup-1.json').read_text(encoding='utf-8'))
    assert state['probe_attempts']==1 and state['hover_inspections']==1 and state['setup_action_ms']>0
    assert page.evaluate('hovers')==1 and page.evaluate('calls')==[]
    assert setup['controls'][0]['children'][0]['classes']==['menuIcon']


def test_hover_inspection_cannot_repeat_or_hover_wrong_chat(page,tmp_path):
    from max_logistics_collector.history_probe_session import manual_session
    root=tmp_path/'browser';_session_config(root)
    directory=tmp_path/'report';directory.mkdir()
    commands=iter(['ready','hover-inspect','hover-inspect'])
    with pytest.raises(ExperimentError,match='setup_hover_limit'):
        manual_session(page,root,directory,lambda report:None,'PRIVATE-TITLE',command=lambda:next(commands),emit=lambda value:None)
    page.locator('h1').inner_text()  # Keep the independent second scope case explicit.
    page.locator('h1').evaluate("n=>n.textContent='OTHER'")
    other=tmp_path/'other';other.mkdir();commands=iter(['ready','hover-inspect'])
    with pytest.raises(ExperimentError,match='selected_chat_title_mismatch'):
        manual_session(page,root,other,lambda report:None,'PRIVATE-TITLE',command=lambda:next(commands),emit=lambda value:None)
    assert page.evaluate('calls')==[]


@pytest.mark.parametrize('invalid',['budget','url'])
def test_hover_inspection_checks_budget_and_url_before_input(page,tmp_path,invalid):
    from max_logistics_collector.history_probe_session import manual_session
    root=tmp_path/'browser';_session_config(root)
    directory=tmp_path/'report';directory.mkdir()
    if invalid=='url':page.goto('https://example.invalid/synthetic')
    page.evaluate("window.hovers=0;document.addEventListener('mouseenter',()=>window.hovers++,true)")
    commands=iter(['ready','hover-inspect'])
    with pytest.raises(ExperimentError,match='collection_deadline' if invalid=='budget' else 'unsupported_chat_url'):
        manual_session(page,root,directory,lambda report:None,'PRIVATE-TITLE',
            startup_s=301 if invalid=='budget' else 0,command=lambda:next(commands),emit=lambda value:None)
    assert page.evaluate('hovers')==0


def test_private_failure_reports_survive_outer_exception_logging(tmp_path):
    from max_logistics_collector.private_files import private_directory
    from max_logistics_collector.private_diagnostics import PrivateDiagnostics
    root=tmp_path/'private';private_directory(root,exclusive=True)
    PrivateDiagnostics(root).failure('inner_copy',RuntimeError('synthetic inner'))
    original=(root/'failure-1.txt').read_bytes()
    PrivateDiagnostics(root).failure('outer_session',RuntimeError('synthetic outer'))
    assert (root/'failure-1.txt').read_bytes()==original
    assert 'outer_session' in (root/'failure-2.txt').read_text(encoding='utf-8')


@pytest.mark.parametrize('empty',[False,True])
def test_two_independent_passes_do_not_require_old_counts_or_common_keys(tmp_path,empty):
    from datetime import UTC,datetime
    from max_logistics_collector.experiment import collect_two_passes
    from max_logistics_collector.storage import MessageKey,MessageObservation,TextReading,RequestedPeriod,open_store
    scope=RunScope('max','max_link','SYNTHETIC')
    class Source:
        def read_pass(self,number):
            if not empty:
                yield MessageObservation(MessageKey('max','max_link','SYNTHETIC',str(number)),
                    datetime.now(UTC),TextReading('complete','synthetic'))
    with open_store(tmp_path/'data.sqlite3',create=True) as store:
        result=collect_two_passes(store,Source(),scope,
            RequestedPeriod('2030-01-01T00:00+00:00','2030-01-02T00:00+00:00'),allow_empty=True,require_common=False)
        assert result.common_count==0 and result.first_count==(0 if empty else 1)
        assert store.get_run(result.run_ids[1]).coverage_status=='unknown'


def test_selector_validation_reports_only_counts(page):
    from max_logistics_collector.history_probe_session import selector_counts
    result=selector_counts(page,adapter(page).contract)
    assert result['timeline_count']==1 and len(result['cards'])==3
    assert 'PRIVATE' not in json.dumps(result)


@pytest.mark.parametrize('case',['title_before_operation','chat','title','offset','scope_group',
                              'reopen_storage','read_storage','close_storage','storage_group'])
def test_outer_attempt_boundary_hard_stops_scope_and_reopen_storage(page,tmp_path,monkeypatch,case):
    from contextlib import contextmanager
    from max_logistics_collector import period_trial as trial
    from max_logistics_collector.storage import RequestedPeriod,StorageError
    browser=tmp_path/'browser';_session_config(browser)
    root=tmp_path/'trial'
    trial.prepare(root,browser,RequestedPeriod('2030-01-02T00:00+03:00','2030-01-03T00:00+03:00'),
        'PRIVATE-CHAT','PRIVATE-TITLE','+03:00')
    @contextmanager
    def fake_browser(*args,**kwargs):yield page
    def session(page,browser,directory,save,title,*,operation,startup_s=0):
        (directory/'session.json').write_text(json.dumps({'setup_action_ms':0,'probe_attempts':1}),encoding='utf-8')
        if case=='title_before_operation':raise ExperimentError('session_title_config_mismatch')
        if case=='scope_group':raise ExceptionGroup('synthetic',[ExperimentError('trial_scope_mismatch')])
        config={'chat_title':'PRIVATE-TITLE','ui_offset':'+03:00'}
        scope=RunScope('max','max_link','PRIVATE-CHAT')
        if case=='chat':scope=RunScope('max','max_link','OTHER')
        if case=='title':config['chat_title']='OTHER'
        if case=='offset':config['ui_offset']='+00:00'
        return operation(page,config,adapter(page).contract,scope,parse_offset('+03:00'))
    if case in ('reopen_storage','read_storage','close_storage','storage_group'):
        original=trial.managed_open;calls=[]
        @contextmanager
        def fail_reopen(*args,**kwargs):
            calls.append(True)
            if len(calls)==2 and case=='reopen_storage':raise StorageError('synthetic reopen uncertainty')
            with original(*args,**kwargs) as store:
                yield store
                if len(calls)==2 and case=='close_storage':raise StorageError('synthetic close uncertainty')
        def source_error(*args,**kwargs):raise ExperimentError('synthetic source failure')
        monkeypatch.setattr(trial,'managed_open',fail_reopen)
        monkeypatch.setattr(trial,'probe',source_error)
        if case in ('read_storage','storage_group'):
            def fail_read(*args,**kwargs):
                error=StorageError('synthetic read uncertainty')
                if case=='storage_group':raise ExceptionGroup('synthetic',[RuntimeError('other'),error])
                raise error
            monkeypatch.setattr(trial,'snapshot',fail_read)
    monkeypatch.setattr(trial,'browser_session',fake_browser)
    monkeypatch.setattr(trial,'manual_session',session)
    assert trial.main(['session','--root',str(root),'--browsers',str(tmp_path),'--source-sha','a'*40])==1
    plan=json.loads((root/'attempts'/'001'/'attempt.json').read_text(encoding='utf-8'))
    assert plan.get('hard_stop') is True
    with pytest.raises(ExperimentError,match='retry_requires_analysis'):
        trial.reserve_attempt(root,source_sha='b'*40,change_reason='cannot override hard stop')


def setup_clock(page,tmp_path,raw):
    directory=tmp_path/'diagnostics';private_directory(directory,exclusive=True)
    page.evaluate('''raw=>{document.querySelector('#cards').innerHTML=
        '<div class="day">2030-01-02</div><div class="message"><span class="text">PRIVATE-BODY-SENTINEL</span><time class="own-clock" data-secret="SECRET-SENTINEL"></time></div>';
        document.querySelector('time').textContent=raw;}''',raw)
    a=adapter(page)
    a.contract=replace(a.contract,timeout_ms=100)
    a.period=RequestedPeriod('2030-01-02T00:00+03:00','2030-01-03T00:00+03:00')
    a.diagnostics=PrivateDiagnostics(directory);a.ui_zone='Europe/Moscow'
    return a,directory


@pytest.mark.parametrize('raw',['09:10\u00a0ред.','\u200b09:10','25:00','09:10🙂',''])
def test_read_pass_saves_exact_rejected_input_before_close_and_outer_logging(page,tmp_path,raw):
    a,directory=setup_clock(page,tmp_path,raw)
    with pytest.raises(ExperimentError,match='unconfirmed_message_time') as caught:
        list(a.read_pass(1))
    path=directory/'clock-1.json';original=path.read_bytes()
    value=json.loads(original)
    assert value['raw']==raw and value['raw_ascii']==ascii(raw)
    assert value['unicode_code_points']==[f'U+{ord(c):04X}' for c in raw]
    assert value['stage']=='message_time_parse' and value['selector']=='time'
    assert value['match_count_at_read']==1
    assert value['context']=={'day':'2030-01-02','day_raw':'2030-01-02','ui_offset':'UTC+03:00','ui_zone':'Europe/Moscow'}
    assert value['failed_rule']['name']=='clock_fullmatch'
    assert value['dom']['card_connected'] is True
    assert value['dom']['elements'][0]['html'].startswith('<time class="own-clock">')
    assert b'PRIVATE-BODY-SENTINEL' not in original and b'SECRET-SENTINEL' not in original
    page.close()
    PrivateDiagnostics(directory).failure('outer_after_close',caught.value)
    assert path.read_bytes()==original


@pytest.mark.parametrize('count',[0,2])
def test_clock_cardinality_failure_has_rule_and_available_date(page,tmp_path,count):
    a,directory=setup_clock(page,tmp_path,'09:10')
    page.locator('.message').evaluate('(n,count)=>{n.querySelector("time").remove();n.insertAdjacentHTML("beforeend","<time>09:10</time>".repeat(count))}',count)
    with pytest.raises(ExperimentError,match='dom_field_not_unique'):list(a.read_pass(1))
    value=json.loads((directory/'clock-1.json').read_text(encoding='utf-8'))
    assert value['match_count_at_read']==count and value['raw'] is None
    assert value['context']['day']=='2030-01-02'
    assert value['failed_rule']['name']=='clock_match_count_equals_one'


def test_core_is_durable_before_dom_query_and_survives_lost_dom(tmp_path):
    directory=tmp_path/'diag';private_directory(directory,exclusive=True)
    class LostNode:
        def evaluate(self,*args):
            assert json.loads((directory/'clock-1.json').read_text(encoding='utf-8'))['raw']=='BAD\u200b'
            raise RuntimeError('synthetic closed DOM')
    d=PrivateDiagnostics(directory)
    d.clock_failure(stage='parse',selector='time',raw='BAD\u200b',count=1,context={},rule={},node=LostNode())
    first=(directory/'clock-1.json').read_bytes()
    value=json.loads(first)
    assert value['dom_status']=='unavailable' and value['dom_error_type']=='RuntimeError'
    PrivateDiagnostics(directory).clock_failure(stage='second',selector='time',raw='X',count=1,context={},rule={},node=LostNode())
    assert (directory/'clock-1.json').read_bytes()==first and (directory/'clock-2.json').exists()


def test_diagnostic_write_failure_preserves_original_parser_exception(page,tmp_path,monkeypatch):
    a,directory=setup_clock(page,tmp_path,'BAD')
    def broken(**kwargs):raise OSError('synthetic storage failure')
    monkeypatch.setattr(a.diagnostics,'clock_failure',broken)
    with pytest.raises(ExperimentError,match='unconfirmed_message_time') as caught:list(a.read_pass(1))
    assert caught.value.__notes__==['private_clock_diagnostics_failed: OSError']


def test_short_window_probe_shares_parser_and_has_no_input_or_store(page,tmp_path):
    a,directory=setup_clock(page,tmp_path,'09:10 ред.')
    with pytest.raises(ExperimentError,match='short_deadline_required'):a.inspect_time_window()
    a.deadline=time.monotonic()+10
    before=page.locator('#timeline').evaluate('n=>n.scrollTop')
    result=a.inspect_time_window()
    assert result['stop']=='not_reproduced' and result['checked_clocks']==1
    assert result['historical_target_identity']=='unknown' and result['coverage']=='unknown'
    assert page.evaluate('calls')==[] and page.locator('#timeline').evaluate('n=>n.scrollTop')==before
    page.locator('time').evaluate("n=>n.textContent='BAD'")
    with pytest.raises(ExperimentError,match='unconfirmed_message_time'):a.inspect_time_window()
    assert (directory/'clock-1.json').exists()


@pytest.mark.parametrize('mutation',['reorder','replace'])
def test_probe_keeps_pinned_card_across_reorder_and_rejects_replacement(page,tmp_path,monkeypatch,mutation):
    a,directory=setup_clock(page,tmp_path,'09:10')
    page.locator('#cards').evaluate('n=>n.insertAdjacentHTML("beforeend",\'<div class="message"><time class="bad-clock">BAD</time></div>\')')
    original=a._clock_text;calls=[]
    def mutate(node,*args):
        raw=original(node,*args);calls.append(raw)
        if len(calls)==1:
            page.evaluate('''mutation=>{const n=document.querySelector('.bad-clock').parentElement;
                if(mutation==='reorder')n.parentElement.prepend(n);
                else n.replaceWith(n.cloneNode(true));}''',mutation)
        return raw
    monkeypatch.setattr(a,'_clock_text',mutate);a.deadline=time.monotonic()+10
    with pytest.raises(ExperimentError,match='unconfirmed_message_time' if mutation=='reorder' else 'message_target_lost'):
        a.inspect_time_window()
    assert page.evaluate('calls')==[]
    if mutation=='reorder':
        value=json.loads((directory/'clock-1.json').read_text(encoding='utf-8'))
        assert value['raw']=='BAD' and 'bad-clock' in value['dom']['elements'][0]['html']
    else:assert not list(directory.glob('clock-*.json'))


def test_trial_keeps_clock_diagnostic_and_failed_run_after_public_reopen(page,tmp_path):
    from max_logistics_collector import period_trial as trial
    a,unused=setup_clock(page,tmp_path,'BAD')
    a.contract=replace(a.contract,timeout_ms=1500)
    browser=tmp_path/'browser';_session_config(browser)
    root=tmp_path/'trial'
    trial.prepare(root,browser,a.period,'PRIVATE-CHAT','PRIVATE-TITLE','+03:00')
    root,info,_=trial._load(root);directory,plan=trial.reserve_attempt(root,source_sha='a'*40)
    with pytest.raises(ExperimentError,match='unconfirmed_message_time'):
        trial.execute(root,info,directory,plan,page,{'chat_title':'PRIVATE-TITLE','ui_offset':'+03:00'},
                      a.contract,a.scope,a.offset,sample_check=False)
    assert (directory/'clock-1.json').exists() and (directory/'failure-1.txt').exists()
    assert plan['public_api_read_after_reopen'] is True
    with trial.managed_open(info['storage_id'],profile_dir=root/'control') as store:
        assert store.get_run(plan['run_ids'][0]).status=='failed'
        assert store.list_run_observations(plan['run_ids'][0])==[]


def navigation_page(page,state,raw='09:10'):
    """Every URL, including guide links and web root, is fulfilled locally."""
    requests=[]
    def route(request):
        requests.append(request.request.url)
        root=request.request.url.rstrip('/')=='https://web.max.ru'
        target=state in ('target','wrong_id')
        rows=0 if state in ('search','unavailable','auth') else 2 if state=='duplicate' else 1
        header='PRIVATE-TITLE' if target else 'OTHER' if state=='other' and not root else ''
        profile=('<aside>PRIVATE-PROFILE</aside>' if state=='profile' else '<div role=menu>PRIVATE-MENU</div>') if state in ('profile','menu') and not root else ''
        auth='<input type=tel>' if state=='auth' else ''
        buttons=''.join('<button class=cell onclick="openChat()"><h3 class=title>PRIVATE-TITLE</h3></button>' for _ in range(rows))
        body='''<meta charset="utf-8"><style>.scrollListScrollable{height:80px}#timeline{height:180px;width:400px;overflow:auto}.message{height:50px}</style>'''+profile+auth
        body+='<div class=scrollListScrollable><input placeholder="Поиск"><div id=rows>'+buttons+'</div></div><div id=chat></div>'
        body+='''<script>window.opens=0;window.copies=[];let clip='OLD';
Object.defineProperty(navigator,'clipboard',{value:{writeText:async v=>clip=v,readText:async()=>clip}});
function openChat(){window.opens++;document.querySelector('#chat').innerHTML='<h1>PRIVATE-TITLE</h1><div id="timeline"><div class="day">2030-01-02</div><div class="message" data-id="GUIDE"><span class="text">PRIVATE-BODY</span><time></time></div></div>';document.querySelector('time').textContent=RAW;}
document.querySelector('input[placeholder]').addEventListener('input',()=>{if(STATE==='search')document.querySelector('#rows').innerHTML='<button class="cell" onclick="openChat()"><h3 class="title">PRIVATE-TITLE</h3></button>'});
document.addEventListener('contextmenu',e=>{const n=e.target.closest('.message');if(!n)return;e.preventDefault();
 const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';b.onclick=async()=>{copies.push(n.dataset.id);await navigator.clipboard.writeText('https://web.max.ru/test/'+CHAT+'/'+n.dataset.id);b.remove()};document.body.append(b)});
if(TARGET)openChat();else if(HEADER)document.querySelector('#chat').innerHTML='<h1>'+HEADER+'</h1>';
</script>'''.replace('RAW',json.dumps(raw)).replace('STATE',json.dumps(state)).replace('CHAT',json.dumps('OTHER' if state=='wrong_id' else 'PRIVATE-CHAT')).replace('TARGET',json.dumps(target)).replace('HEADER',json.dumps(header))
        request.fulfill(content_type='text/html',body=body)
    page.route('**/*',route)
    return requests


@pytest.mark.parametrize('state',['list','other','target','profile','menu','search'])
def test_automatic_chat_navigation_initial_states_confirm_fresh_id(page,state):
    from max_logistics_collector.chat_navigation import ChatNavigator
    requests=navigation_page(page,state)
    nav=ChatNavigator(adapter(page),deadline=time.monotonic()+10)
    result=nav.open('https://web.max.ru/test/PRIVATE-CHAT/GUIDE')
    assert result['confirmed'] is True and result['fresh_message_id']=='GUIDE'
    assert page.evaluate('copies')==['GUIDE']
    if state in ('profile','menu','other','list','search'):assert 'https://web.max.ru/' in requests
    if state=='search':assert 'search_exact_title' in result['actions']


@pytest.mark.parametrize('state,error',[('duplicate','navigation_ambiguous_title'),
    ('unavailable','navigation_target_unavailable'),('wrong_id','link_identity_mismatch'),('auth','manual_auth_required')])
def test_chat_navigation_never_selects_first_ambiguous_or_wrong_id(page,state,error):
    from max_logistics_collector.chat_navigation import ChatNavigator
    navigation_page(page,state)
    nav=ChatNavigator(adapter(page),deadline=time.monotonic()+10)
    with pytest.raises(ExperimentError,match=error):nav.open('https://web.max.ru/test/PRIVATE-CHAT/GUIDE')
    assert nav.report['confirmed'] is False
    if state in ('duplicate','unavailable','auth'):assert page.evaluate('opens')==0


def test_navigation_deadline_and_wrong_guide_prevent_input(page):
    from max_logistics_collector.chat_navigation import ChatNavigator
    requests=navigation_page(page,'list')
    nav=ChatNavigator(adapter(page),deadline=time.monotonic()-1)
    with pytest.raises(ExperimentError,match='navigation_deadline'):nav.open('https://web.max.ru/test/PRIVATE-CHAT/GUIDE')
    nav.deadline=time.monotonic()+10
    with pytest.raises(ExperimentError,match='link_identity_mismatch'):nav.open('https://web.max.ru/test/OTHER/GUIDE')
    assert requests==[] and nav.report['actions']==[]


def test_clock_only_session_navigates_and_preserves_raw_without_store(page,tmp_path,monkeypatch):
    from max_logistics_collector.clock_probe_session import diagnose
    import max_logistics_collector.storage as storage
    root=tmp_path/'browser';_session_config(root)
    directory=tmp_path/'report';private_directory(directory,exclusive=True)
    navigation_page(page,'list',raw='BAD\u200b')
    def no_store(*args,**kwargs):raise AssertionError('Store must not open')
    monkeypatch.setattr(storage,'open_store',no_store)
    plan={'chat_id':'PRIVATE-CHAT','chat_title':'PRIVATE-TITLE','ui_offset':'+03:00',
          'ui_zone':'Europe/Moscow','guides':['https://web.max.ru/test/PRIVATE-CHAT/GUIDE'],'guide_day':'2030-01-02'}
    with pytest.raises(ExperimentError,match='unconfirmed_message_time'):
        diagnose(page,root,directory,plan,time.monotonic()+10)
    nav=json.loads((directory/'navigation.json').read_text(encoding='utf-8'))
    raw=json.loads((directory/'clock-1.json').read_text(encoding='utf-8'))
    assert nav['confirmed'] is True and nav['guide_day_present'] is True
    assert raw['raw']=='BAD\u200b' and raw['context']['ui_zone']=='Europe/Moscow'
    assert len(page.evaluate('copies'))==1


def test_navigation_reordered_result_is_not_clicked_as_neighbor(page,monkeypatch):
    from max_logistics_collector.chat_navigation import ChatNavigator
    navigation_page(page,'list')
    nav=ChatNavigator(adapter(page),deadline=time.monotonic()+10)
    original=nav._rows;calls=[]
    def change():
        rows=original();calls.append(True)
        if len(calls)==2:
            page.locator('#rows').evaluate('n=>n.insertAdjacentHTML("afterbegin",\'<button class="cell" onclick="window.opens+=100"><h3 class="title">SIMILAR</h3></button>\')')
        return rows
    monkeypatch.setattr(nav,'_rows',change)
    with pytest.raises(ExperimentError,match='navigation_target_changed'):
        nav.open('https://web.max.ru/test/PRIVATE-CHAT/GUIDE')
    assert page.evaluate('opens')==0


def test_clock_probe_cli_is_one_browser_session_and_never_opens_store(page,tmp_path,monkeypatch):
    from contextlib import contextmanager
    from max_logistics_collector import clock_probe_session as session
    import max_logistics_collector.storage as storage
    browser=tmp_path/'browser';_session_config(browser)
    root=tmp_path/'report-root';private_directory(root,exclusive=True);private_directory(root/'reports',exclusive=True)
    plan={'chat_id':'PRIVATE-CHAT','chat_title':'PRIVATE-TITLE','ui_offset':'+03:00','ui_zone':'Europe/Moscow',
          'guides':['https://web.max.ru/test/PRIVATE-CHAT/GUIDE'],'guide_day':'2030-01-02'}
    path=root/'plan.json';path.write_text(json.dumps(plan),encoding='utf-8')
    navigation_page(page,'target');opened=[]
    @contextmanager
    def fake_browser(*args,**kwargs):opened.append(True);yield page
    def forbidden(*args,**kwargs):raise AssertionError('Store opened')
    monkeypatch.setattr(session,'browser_session',fake_browser);monkeypatch.setattr(storage,'open_store',forbidden)
    args=['--workspace',str(browser),'--output-root',str(root),'--plan',str(path),'--browsers',str(tmp_path),'--source-sha','a'*40]
    assert session.main(args)==0
    assert session.main(args)==1 and len(opened)==1
    report=next((root/'reports').iterdir())
    assert json.loads((report/'outcome.json').read_text(encoding='utf-8'))['stop']=='not_reproduced'


@pytest.mark.parametrize('initial_auth',[True,False])
def test_auth_navigation_keeps_startup_and_previous_gotos_in_same_cap(page,tmp_path,initial_auth):
    from max_logistics_collector.clock_probe_session import diagnose
    root=tmp_path/'browser';_session_config(root)
    directory=tmp_path/'report';private_directory(directory,exclusive=True)
    requests=navigation_page(page,'auth')
    if initial_auth:page.set_content('<input type=tel>')
    def login():
        navigation_page(page,'list')
        page.set_content('<div class=scrollListScrollable></div>')
        return 'auth-ready'
    plan={'chat_id':'PRIVATE-CHAT','chat_title':'PRIVATE-TITLE','ui_offset':'+03:00',
          'ui_zone':'Europe/Moscow','guides':['https://web.max.ru/test/PRIVATE-CHAT/GUIDE'],'guide_day':'2030-01-02'}
    if initial_auth:
        result=diagnose(page,root,directory,plan,time.monotonic()+10,command=login,emit=lambda value:None)
        assert result['stop']=='not_reproduced'
    else:
        with pytest.raises(ExperimentError,match='navigation_transition_limit'):
            diagnose(page,root,directory,plan,time.monotonic()+10,command=login,emit=lambda value:None)
    nav=json.loads((directory/'navigation.json').read_text(encoding='utf-8'))
    assert nav['startup_transitions']==1 and nav['transitions']==(3 if initial_auth else 4)
    assert nav['auth_waits']==1


def test_second_guide_also_counts_toward_startup_navigation_cap(page):
    from max_logistics_collector.chat_navigation import ChatNavigator
    requests=navigation_page(page,'target')
    nav=ChatNavigator(adapter(page),deadline=time.monotonic()+10,initial_transitions=1)
    guide='https://web.max.ru/test/PRIVATE-CHAT/GUIDE'
    nav.open(guide);nav.go_to_guide(guide);nav.go_to_guide(guide)
    assert nav.report['transitions']==4 and len(requests)==3
    with pytest.raises(ExperimentError,match='navigation_transition_limit'):nav.go_to_guide(guide)
    assert len(requests)==3


@pytest.mark.parametrize('raw',['ред.\n09:05','ред.\n9:05','09:05 ред.','9:05','  ред.\n09:05  '])
def test_observed_prefix_edit_layout_preserves_raw_and_minute_precision(raw):
    from datetime import date
    from max_logistics_collector.max_browser import time_reading
    reading,local=time_reading(date(2030,1,2),raw)
    assert reading.raw==raw and reading.value=='2030-01-02T09:05'
    assert reading.precision=='minute' and reading.zone is None
    assert local.hour==9 and local.minute==5


@pytest.mark.parametrize('raw',['ред. 09:05','ред.\r\n09:05','ред.\n09:05 ред.',
    'Ред.\n09:05','ред.\n25:00','ред.\n09:60','09:05\nред.','ред.\n09:05 10:06',
    'ред.\n09:05:00','ред.\u00a009:05','ред.\n٠٩:٠٥','ред.\n9:5'])
def test_unobserved_edit_layouts_are_still_rejected(raw):
    from datetime import date
    from max_logistics_collector.max_browser import time_reading
    with pytest.raises(ExperimentError,match='unconfirmed_message_time'):time_reading(date(2030,1,2),raw)


def test_prefix_edit_clock_dom_full_preflight_two_passes_and_reopen(page,tmp_path):
    from max_logistics_collector import period_trial as trial
    a,unused=setup_clock(page,tmp_path,'09:05')
    a.contract=replace(a.contract,timeout_ms=1500)
    # Synthetic layout produces the exact observed inner_text shape. The real
    # CSS cause of the newline was not captured; do not claim display:block in MAX.
    page.locator('time').evaluate('''n=>{n.innerHTML='<span class="edited" style="display:block">ред.</span>09:05';}''')
    page.locator('.message').evaluate("n=>n.dataset.id='A'")
    page.locator('#cards').evaluate('n=>n.insertAdjacentHTML("afterbegin",\'<div class="day">2030-01-01</div>\')')
    assert page.locator('time').inner_text()=='ред.\n09:05'
    browser=tmp_path/'browser';_session_config(browser)
    root=tmp_path/'trial';trial.prepare(root,browser,a.period,'PRIVATE-CHAT','PRIVATE-TITLE','+03:00')
    root,info,_=trial._load(root);directory,plan=trial.reserve_attempt(root,source_sha='a'*40)
    result=trial.execute(root,info,directory,plan,page,{'chat_title':'PRIVATE-TITLE','ui_offset':'+03:00'},
                         a.contract,a.scope,a.offset,sample_check=False)
    assert result['stop']=='two_passes_reopened'
    assert plan['unique_messages_all_attempts']==1 and plan['observations_all_attempts']==2
    assert plan['versions_all_attempts']==1 and plan['public_reopen_verified'] is True
    assert plan['results_by_run'][str(plan['run_ids'][1])]=={'no_change':1}
    with trial.managed_open(info['storage_id'],profile_dir=root/'control') as store:
        for run in plan['run_ids']:
            assert store.get_run(run).status=='succeeded'
            assert store.list_run_observations(run)[0].payload['message_time']['raw']=='ред.\n09:05'


def author_page(page,mode='profile'):
    from max_logistics_collector.author_resolution import AuthorContract
    errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    page.set_content('''<meta charset="utf-8"><h1>PRIVATE-TITLE</h1>
<style>#timeline{height:260px;width:500px;overflow:auto}.message{height:70px}#profile{position:fixed;right:0;top:0;background:white}</style>
<div id=timeline></div><aside id=profile hidden><span class=name></span><div class=unavailable hidden>Unavailable</div><button class=close onclick="closePerson()">Close</button></aside>
<script>window.mode=MODE;window.opens=[];window.copies=[];window.profileCloses=0;
function card(id,first,last){const named=id==='A';const avatar=mode!=='group' && mode!=='ungrouped' || named;
 return `<div class="message ${first?'first':''} ${last?'last':''}" data-id="${id}">${named?'<div class="header"><b class="name">AUTHOR-A</b></div>':''}${avatar?'<button class="avatar" data-owner="'+id+'" onclick="openPerson(this.dataset.owner)">Avatar</button>':''}<span class="text">BODY-${window.sameBody?'SAME':id}</span><time>09:05</time>${id==='B'?'<blockquote><div class="header"><b class="name">QUOTE-OTHER</b></div></blockquote>':''}</div>`;}
function render(){const root=document.querySelector('#timeline');
 let cards=card('A',true,false)+card('B',false,true);
 if(mode==='lost' && profileCloses)cards=card('A',true,true);
 if(mode.startsWith('ambiguous') && profileCloses)cards+=card('B',false,true).replace('BODY-B',mode==='ambiguous_different'?'BODY-DIFFERENT':'BODY-B');
 if(mode==='reorder' && profileCloses)cards=card('B',false,true)+card('A',true,false);
 root.innerHTML='<div class=day>2030-01-01</div><div class=day>2030-01-02</div>'+(mode==='ungrouped'?'<div class=group>'+card('A',true,true)+'</div><div class=group>'+card('B',true,true)+'</div>':'<div class=group>'+cards+'</div>');
}
function openPerson(id){opens.push(id);const p=document.querySelector('#profile');p.hidden=false;
 p.querySelector('.name').textContent=id==='A'?'AUTHOR-A':'AUTHOR-B';
 p.querySelector('.name').hidden=mode==='unavailable';p.querySelector('.unavailable').hidden=mode!=='unavailable';
 render();}
function closePerson(){profileCloses++;document.querySelector('#profile').hidden=true;render();}
document.addEventListener('contextmenu',e=>{const n=e.target.closest('.message');if(!n)return;e.preventDefault();
 const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
 b.onclick=async()=>{copies.push(n.dataset.id);await navigator.clipboard.writeText('https://web.max.ru/test/PRIVATE-CHAT/'+n.dataset.id);b.remove()};document.body.append(b)});
render();</script>'''.replace('MODE',json.dumps(mode)))
    assert page.locator('.message').count()>0,errors
    a=adapter(page)
    a.contract=replace(a.contract,author=':scope > .header .name',timeout_ms=1500)
    a.period=RequestedPeriod('2030-01-02T00:00+03:00','2030-01-03T00:00+03:00')
    a.author_contract=AuthorContract(avatar=':scope > .avatar',profile='#profile',profile_name='.name',profile_close='button.close',
        unavailable='.unavailable',group='.group',group_first='.first',group_last='.last')
    return a


@pytest.mark.parametrize('mode',['profile','group','unavailable','ungrouped'])
def test_author_resolution_own_profile_group_and_explicit_unknown(page,tmp_path,mode):
    a=author_page(page,mode);directory=tmp_path/'diag';private_directory(directory,exclusive=True)
    a.diagnostics=PrivateDiagnostics(directory)
    observations=list(a.read_pass(1))
    assert len(observations)==2
    assert json.loads(observations[0].payload())['author']=={'name':'AUTHOR-A','origin':'message_header'}
    author=json.loads(observations[1].payload())['author']
    if mode=='profile':
        assert author=={'name':'AUTHOR-B','origin':'profile'}
        assert page.evaluate('opens')==['B'] and page.evaluate('profileCloses')==1
    elif mode=='group':
        assert author=={'name':'AUTHOR-A','origin':'group_continuation'}
        assert page.evaluate('opens')==[]
    else:
        assert author is None
        events=[json.loads(line) for line in (directory/'events.jsonl').read_text(encoding='utf-8').splitlines()]
        reasons=[v.get('unknown_reason') for v in events if v['stage']=='author_result']
        assert ('profile_unavailable_confirmed' if mode=='unavailable' else 'no_visible_own_avatar_and_group_unconfirmed') in reasons
    assert not author or author['name']!='QUOTE-OTHER'


@pytest.mark.parametrize('mode,error',[('lost','author_target_lost'),('ambiguous','author_target_ambiguous'),
    ('ambiguous_different','author_target_ambiguous')])
def test_profile_rerender_requires_original_key_not_neighbor(page,mode,error):
    a=author_page(page,mode)
    with pytest.raises(ExperimentError,match=error):list(a.read_pass(1))
    assert page.evaluate('opens')==['B']


def test_author_profile_budget_does_not_repeat_unknown_input(page):
    a=author_page(page);a.author_profile_opens=50
    with pytest.raises(ExperimentError,match='author_profile_limit'):list(a.read_pass(1))
    assert page.evaluate('opens')==[]


def test_author_enrichment_public_versions_then_unchanged_reopen(page,tmp_path):
    from max_logistics_collector import period_trial as trial
    from max_logistics_collector.storage import MessageObservation,TextReading,MessageTimeReading,MessageKey
    from datetime import datetime,UTC
    a=author_page(page);browser=tmp_path/'browser';_session_config(browser)
    root=tmp_path/'trial';trial.prepare(root,browser,a.period,'PRIVATE-CHAT','PRIVATE-TITLE','+03:00')
    root,info,_=trial._load(root)
    with trial.managed_open(info['storage_id'],profile_dir=root/'control') as store:
        old=store.start_run(a.scope,'browser',a.period)
        for key in ('A','B'):
            store.observe(old,key,MessageObservation(MessageKey('max','max_link','PRIVATE-CHAT',key),datetime.now(UTC),
                TextReading('complete','BODY-'+key),None,MessageTimeReading('09:05','2030-01-02T09:05','minute',None)))
        store.finish_run(old,'succeeded',coverage_status='unknown')
    info['run_ids'].append(old);trial._json(root/'trial.json',info)
    directory,plan=trial.reserve_attempt(root,source_sha='a'*40)
    trial.execute(root,info,directory,plan,page,{'chat_title':'PRIVATE-TITLE','ui_offset':'+03:00'},a.contract,a.scope,a.offset,
                  sample_check=False,author_contract=a.author_contract)
    assert plan['results_by_run'][str(plan['run_ids'][0])]=={'updated':2}
    assert plan['results_by_run'][str(plan['run_ids'][1])]=={'no_change':2}
    table=json.loads((directory/'comparison.json').read_text(encoding='utf-8'))
    assert all('обогащение:' in row['change_classification'] for row in table['rows'])
    with trial.managed_open(info['storage_id'],profile_dir=root/'control') as store:
        for key in ('A','B'):
            versions=store.list_versions(MessageKey('max','max_link','PRIVATE-CHAT',key))
            assert len(versions)==2
            assert versions[-1].author_name=='AUTHOR-'+key
            assert versions[-1].last_content_change_detected_at is None
            assert versions[-1].last_source_edit_detected_at is None


def test_same_text_time_is_only_prefilter_full_key_proves_author_target(page):
    a=author_page(page)
    page.evaluate('window.sameBody=true;render()')
    observations=list(a.read_pass(1))
    assert len(observations)==2 and observations[0].key!=observations[1].key
    assert json.loads(observations[1].payload())['author']['name']=='AUTHOR-B'
    assert page.evaluate('opens')==['B']


def test_author_profile_setup_discards_handles_and_reconfirms_key(page,tmp_path):
    from max_logistics_collector.author_resolution import begin_profile_setup,finish_profile_setup
    a=author_page(page);a.deadline=time.monotonic()+10
    directory=tmp_path/'setup';private_directory(directory,exclusive=True)
    context=begin_profile_setup(a,directory,':scope > .avatar')
    assert page.evaluate('opens')==['A']
    assert (directory/'profile-structure.json').exists() and (directory/'profile-setup.png').exists()
    result=finish_profile_setup(a,directory,a.author_contract,context)
    assert result['return_identity_confirmed'] is True and result['own_header_agrees'] is True
    assert page.evaluate('profileCloses')==1


def test_author_avatar_selector_cannot_escape_card(page):
    a=author_page(page)
    a.author_contract=replace(a.author_contract,avatar='xpath=..')
    from playwright.sync_api import Error as BrowserError
    with pytest.raises(BrowserError):list(a.read_pass(1))
    assert page.evaluate('opens')==[]


def test_reordered_cards_after_profile_keep_the_original_key_author(page):
    a=author_page(page,'reorder')
    observations=list(a.read_pass(1))
    assert observations[1].key.source_message_id=='B'
    assert json.loads(observations[1].payload())['author']['name']=='AUTHOR-B'


def test_unproven_group_boundaries_never_inherit_adjacent_name(page):
    a=author_page(page,'group')
    page.locator('.last').evaluate("n=>n.classList.remove('last')")
    # Preserve the invalid structure if another UI operation would render again.
    observations=list(a.read_pass(1))
    assert json.loads(observations[1].payload())['author'] is None
    assert page.evaluate('opens')==[]


def test_empty_own_header_uses_its_profile_instead_of_blank_author(page):
    a=author_page(page)
    page.locator('.message').first.locator('.header .name').evaluate("n=>n.textContent='   '")
    observations=list(a.read_pass(1))
    assert json.loads(observations[0].payload())['author']=={'name':'AUTHOR-A','origin':'profile'}


def test_profile_close_ambiguity_stops_without_retrying_input(page):
    a=author_page(page);a.author_contract=replace(a.author_contract,profile_close='.missing-close')
    with pytest.raises(ExperimentError,match='author_profile_close_not_unique'):list(a.read_pass(1))
    assert page.evaluate('opens')==['B'] and page.evaluate('profileCloses')==0


def test_profile_calibration_unknown_header_preserves_full_structural_chains(page,tmp_path):
    from max_logistics_collector.author_resolution import begin_profile_setup,finish_profile_setup
    a=author_page(page);a.deadline=time.monotonic()+15
    page.locator('#profile').evaluate('''p=>{p.className='profile-shell';p.innerHTML=
        '<div class="profile-toolbar"><button class="close" onclick="closePerson()"><svg><use href="#icon_arrow_left"></use></svg></button></div>'+
        '<div class="profile-content"><header class="person"><h2 class="person-name"><span class="name"></span></h2></header><div class="unavailable" hidden>Unavailable</div></div>'; }''')
    page.locator('.message').first.locator(':scope > .header .name').evaluate("n=>n.textContent='   '")
    directory=tmp_path/'calibration';private_directory(directory,exclusive=True)
    context=begin_profile_setup(a,directory,':scope > .avatar')
    assert context[2] is None
    # Prior guessed DIV ancestor cannot match the actual ASIDE shell. A screenshot
    # and leaf+parent metadata alone did not expose that missing relationship.
    assert page.locator('div:has(> .profile-toolbar):has(header.person)').count()==0
    data=json.loads((directory/'profile-structure.json').read_text(encoding='utf-8'))
    heading=next(x for x in data['structural_anchors'] if x['chain'][0]['classes']==['person-name'])
    assert [x['tag'] for x in heading['chain'][:4]]==['H2','HEADER','DIV','ASIDE']
    assert 'profile-shell' in heading['chain'][3]['classes']
    back=next(x for x in data['structural_anchors'] if x['kind']=='back_button')
    assert 'profile-shell' in back['chain'][2]['classes']
    assert 'AUTHOR-A' not in json.dumps(data) and 'BODY-A' not in json.dumps(data)
    c=replace(a.author_contract,profile='aside.profile-shell',profile_name='h2.person-name .name',
              profile_close=':scope > .profile-toolbar button.close')
    assert finish_profile_setup(a,directory,c,context)['return_identity_confirmed']
    assert page.evaluate('opens')==['A'] and page.evaluate('profileCloses')==1


def test_profile_return_stops_if_unrelated_card_has_no_copy_action(page,tmp_path):
    from playwright.sync_api import TimeoutError as BrowserTimeout
    a=author_page(page);directory=tmp_path/'return-stop';private_directory(directory,exclusive=True)
    a.diagnostics=PrivateDiagnostics(directory)
    # Model only the observed symptom: after close an unrelated card's input
    # does not expose the copy action. This does not assert why MAX did so.
    page.evaluate('''()=>document.addEventListener('contextmenu',e=>{
        if(profileCloses && e.target.closest('.message')?.dataset.id==='A')e.stopImmediatePropagation();
    },true)''')
    stream=a.read_pass(1)
    assert next(stream).key.source_message_id=='A'
    with pytest.raises(BrowserTimeout,match='visible'):next(stream)
    assert page.evaluate('opens')==['B'] and page.evaluate('profileCloses')==1
    assert not any(key.source_message_id=='B' for _,key in a.author_outcomes)
    failures=list(directory.glob('failure-*.json'))
    assert any(json.loads(p.read_text(encoding='utf-8'))['stage']=='copy_action_visible' for p in failures)


def test_copy_diagnostic_captures_portal_action_and_page_before_close(page,tmp_path):
    from playwright.sync_api import TimeoutError as BrowserTimeout
    a=author_page(page);directory=tmp_path/'portal-diag';private_directory(directory,exclusive=True)
    a.diagnostics=PrivateDiagnostics(directory);a.contract=replace(a.contract,menu_button='.menu-trigger')
    page.evaluate('''()=>{window.triggerInputs=0;
        const card=document.querySelector('.message');const b=document.createElement('button');
        b.className='menu-trigger';b.textContent='Menu';b.onclick=()=>{triggerInputs++;
            const menu=document.createElement('div');menu.setAttribute('role','menu');
            menu.style='position:fixed;right:0;top:0;background:white';
            const item=document.createElement('button');item.textContent='Скопировать ссылку';menu.append(item);document.body.append(menu);};card.append(b);}''')
    node=page.locator('.message').first.element_handle()
    try:
        with pytest.raises(BrowserTimeout,match='visible'):a._copy_key(node)
    finally:node.dispose()
    states=[json.loads(p.read_text(encoding='utf-8')) for p in directory.glob('copy-state-*.json')]
    assert {s['stage'] for s in states}=={'after_controls_click','failure_copy_action_visible'}
    assert all(any(x['element']['raw']=='Скопировать ссылку' for x in s['copy_texts']) for s in states)
    assert all(s['exact_visible_leaves']==0 for s in states)
    assert (directory/'failure-1-page.png').exists() and (directory/'failure-1.png').exists()
    assert page.evaluate('triggerInputs')==1


def test_failure_page_screenshot_skips_visible_auth(page,tmp_path):
    directory=tmp_path/'auth-guard';private_directory(directory,exclusive=True)
    page.set_content('<input type=password value="SYNTHETIC-SECRET"><button>Войти</button>')
    d=PrivateDiagnostics(directory)
    node=page.locator('body').element_handle()
    try:d.copy_state('auth',page,node)
    finally:node.dispose()
    d.failure('guard',ExperimentError('safe_code'),page)
    assert not list(directory.glob('copy-state-*.json'))
    data=json.loads((directory/'failure-1.json').read_text(encoding='utf-8'))
    assert data['page_screenshot']=='skipped_auth'
    assert not list(directory.glob('*.png'))
    assert 'SYNTHETIC-SECRET' not in ''.join(p.read_text(encoding='utf-8') for p in directory.iterdir())


def test_avatar_trigger_rechecks_own_card_before_input(page,monkeypatch):
    from max_logistics_collector import author_resolution as mod
    a=author_page(page);original=mod.one
    def one(root,selector,**kwargs):
        result=original(root,selector,**kwargs)
        if selector==a.author_contract.avatar and root.evaluate("n=>n.dataset.id==='B'"):
            root.query_selector('.text').evaluate("n=>n.textContent='CHANGED'")
        return result
    monkeypatch.setattr(mod,'one',one)
    with pytest.raises(ExperimentError,match='author_avatar_target_changed'):list(a.read_pass(1))
    assert page.evaluate('opens')==[]


def test_confirmed_authors_survive_later_card_failure_without_rollback(page,tmp_path,monkeypatch):
    from max_logistics_collector import period_trial as trial
    from max_logistics_collector.author_resolution import AuthorResolver
    from max_logistics_collector.storage import MessageObservation,TextReading,MessageTimeReading,MessageKey
    from datetime import datetime,UTC
    a=author_page(page)
    page.evaluate('''()=>{const old=render;window.render=()=>{old();document.querySelector('.group').insertAdjacentHTML('beforeend',card('C',false,false));};render();}''')
    original=AuthorResolver.resolve
    def resolve(self,key,fingerprint):
        if key.source_message_id=='C':raise ExperimentError('synthetic_later_card_failure')
        return original(self,key,fingerprint)
    monkeypatch.setattr(AuthorResolver,'resolve',resolve)
    browser=tmp_path/'browser';_session_config(browser);root=tmp_path/'trial'
    trial.prepare(root,browser,a.period,'PRIVATE-CHAT','PRIVATE-TITLE','+03:00');root,info,_=trial._load(root)
    with trial.managed_open(info['storage_id'],profile_dir=root/'control') as store:
        old=store.start_run(a.scope,'browser',a.period)
        for key in ('A','B','C'):
            store.observe(old,key,MessageObservation(MessageKey('max','max_link','PRIVATE-CHAT',key),datetime.now(UTC),
                TextReading('complete','BODY-'+key),None,MessageTimeReading('09:05','2030-01-02T09:05','minute',None)))
        store.finish_run(old,'succeeded',coverage_status='unknown')
    info['run_ids'].append(old);trial._json(root/'trial.json',info)
    directory,plan=trial.reserve_attempt(root,source_sha='a'*40)
    with pytest.raises(ExperimentError,match='synthetic_later_card_failure'):
        trial.execute(root,info,directory,plan,page,{'chat_title':'PRIVATE-TITLE','ui_offset':'+03:00'},a.contract,a.scope,a.offset,
                      sample_check=False,author_contract=a.author_contract)
    assert len(plan['run_ids'])==1
    with trial.managed_open(info['storage_id'],profile_dir=root/'control') as store:
        assert store.get_run(plan['run_ids'][0]).status=='failed'
        assert len(store.list_run_observations(plan['run_ids'][0]))==2
        for key in ('A','B'):
            message=MessageKey('max','max_link','PRIVATE-CHAT',key)
            assert store.get_message(message).current_version.author_name=='AUTHOR-'+key
            assert len(store.list_versions(message))==2
            assert store.get_message(message).current_version.last_content_change_detected_at is None
        assert store.get_message(MessageKey('max','max_link','PRIVATE-CHAT','C')).current_version.author_name is None


@pytest.mark.parametrize('mutation',['owner_moved','boundaries_lost','other_header'])
def test_group_evidence_is_revalidated_after_owner_link_copy(page,monkeypatch,mutation):
    a=author_page(page,'group');original=a._copy_key;owner_copies=0
    def copy(node):
        nonlocal owner_copies
        key=original(node)
        if key.source_message_id=='A':
            owner_copies+=1
            if owner_copies==2:
                if mutation=='owner_moved':
                    node.evaluate('''n=>{const g=document.createElement('div');g.className='group';n.parentElement.parentElement.append(g);g.append(n);}''')
                elif mutation=='boundaries_lost':node.evaluate("n=>n.classList.remove('first')")
                else:page.locator('[data-id=B]').evaluate('''n=>n.insertAdjacentHTML('afterbegin','<div class="header"><b class="name">OTHER-OWNER</b></div>')''')
        return key
    monkeypatch.setattr(a,'_copy_key',copy)
    stream=a.read_pass(1);assert next(stream).key.source_message_id=='A'
    with pytest.raises(ExperimentError,match='author_group_changed'):next(stream)
    assert not any(key.source_message_id=='B' for _,key in a.author_outcomes)


@pytest.mark.parametrize('body',['<input type=tel value="SYNTHETIC-PHONE">','<button>Войти</button>'])
def test_copy_diagnostics_skip_tel_or_login_only_screen(page,tmp_path,body):
    directory=tmp_path/'auth-only';private_directory(directory,exclusive=True)
    page.set_content(body);d=PrivateDiagnostics(directory);node=page.locator('body').element_handle()
    try:d.copy_state('auth',page,node)
    finally:node.dispose()
    d.failure('guard',ExperimentError('safe_code'),page)
    assert not list(directory.glob('copy-state-*.json')) and not list(directory.glob('*.png'))
    assert json.loads((directory/'failure-1.json').read_text(encoding='utf-8'))['page_screenshot']=='skipped_auth'


def test_explicit_author_structure_distinguishes_own_header_from_quote(page,tmp_path):
    from max_logistics_collector.author_resolution import profile_structure
    a=author_page(page);directory=tmp_path/'own-context';private_directory(directory,exclusive=True)
    profile_structure(a,directory,avatar_selector=a.author_contract.avatar)
    data=json.loads((directory/'profile-structure.json').read_text(encoding='utf-8'))
    cards=data['author_candidates'];assert len(cards)==2
    assert cards[0]['configured_headers'][0]['raw']=='AUTHOR-A'
    assert cards[1]['configured_headers']==[]  # QUOTE-OTHER is never an own-header match.
    assert all(len(card['avatar_triggers'])==1 for card in cards)
    assert cards[0]['configured_headers'][0]['chain'][-1]['tag']=='DIV'


def media_author_page(page):
    a=author_page(page)
    page.evaluate('''()=>{
        window.controlInputs=[];window.contextInputs=[];
        document.addEventListener('contextmenu',e=>{const n=e.target.closest('.message');
            if(n)contextInputs.push({id:n.dataset.id,trusted:e.isTrusted,caption:!!e.target.closest('.text')});
            if(n?.querySelector('img.image') && !e.target.closest('.text')){e.preventDefault();e.stopImmediatePropagation();}},true);
        const old=render;window.render=()=>{old();
            const media=document.querySelector('[data-id=A]');
            media.insertAdjacentHTML('beforeend','<img class="image" style="width:180px;height:120px">');
            media.style.height='700px';
            document.querySelectorAll('.message').forEach(n=>{
                const b=document.createElement('button');b.className='menu-trigger';b.textContent='Menu';
                b.onclick=()=>{controlInputs.push(n.dataset.id);
                    if(n.querySelector('img.image'))return;
                    n.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));};n.append(b);});
        };render();}''')
    a.contract=replace(a.contract,menu_button='.menu-trigger',context_target=':scope > .text')
    return a


def test_media_controls_symptom_old_path_stops_without_retry(page,tmp_path):
    from playwright.sync_api import TimeoutError as BrowserTimeout
    a=media_author_page(page);directory=tmp_path/'old-media';private_directory(directory,exclusive=True)
    a.diagnostics=PrivateDiagnostics(directory)
    with pytest.raises(BrowserTimeout,match='visible'):a.preflight()
    assert page.evaluate('controlInputs')==['A'] and page.evaluate('contextInputs')==[]


@pytest.mark.parametrize('mode',['media','sequence'])
def test_native_media_context_full_author_passes_and_public_reopen(page,tmp_path,mode):
    from max_logistics_collector import period_trial as trial
    from max_logistics_collector.storage import MessageObservation,TextReading,MessageTimeReading,MessageKey
    from datetime import datetime,UTC
    a=media_author_page(page) if mode=='media' else sequence_author_page(page)
    if mode=='media':a.contract=replace(a.contract,context_media='img.image')
    a.author_contract=replace(a.author_contract,verify_headers=True)
    browser=tmp_path/'browser';_session_config(browser);root=tmp_path/'trial'
    trial.prepare(root,browser,a.period,'PRIVATE-CHAT','PRIVATE-TITLE','+03:00');root,info,_=trial._load(root)
    with trial.managed_open(info['storage_id'],profile_dir=root/'control') as store:
        prior=store.start_run(a.scope,'browser',a.period)
        for key in ('A','B'):
            store.observe(prior,key,MessageObservation(MessageKey('max','max_link','PRIVATE-CHAT',key),datetime.now(UTC),
                TextReading('complete','BODY-'+key),None,MessageTimeReading('09:05','2030-01-02T09:05','minute',None)))
        store.finish_run(prior,'succeeded',coverage_status='unknown')
    info['run_ids'].append(prior);trial._json(root/'trial.json',info)
    directory,plan=trial.reserve_attempt(root,source_sha='a'*40)
    trial.execute(root,info,directory,plan,page,{'chat_title':'PRIVATE-TITLE','ui_offset':'+03:00'},a.contract,a.scope,a.offset,
                  sample_check=False,author_contract=a.author_contract)
    assert plan['results_by_run'][str(plan['run_ids'][0])]=={'updated':2}
    assert plan['results_by_run'][str(plan['run_ids'][1])]=={'no_change':2}
    if mode=='media':
        assert page.evaluate("controlInputs.every(id=>id==='B')")
        assert page.evaluate("contextInputs.some(e=>e.id==='A') && contextInputs.filter(e=>e.id==='A').every(e=>e.trusted&&e.caption)")
    with trial.managed_open(info['storage_id'],profile_dir=root/'control') as store:
        for key in ('A','B'):
            versions=store.list_versions(MessageKey('max','max_link','PRIVATE-CHAT',key))
            assert len(versions)==2 and versions[-1].author_name==('AUTHOR-'+key if mode=='media' else 'AUTHOR-A')
            assert versions[-1].last_content_change_detected_at is None
        assert all(store.get_run(r).status=='succeeded' for r in plan['run_ids'])
    assert page.evaluate('opens')==(['A','B','A','B'] if mode=='media' else ['A','A'])  # Own headers are independently checked against own profiles too.


def test_media_selector_is_native_scoped_and_cleaned_on_failure(page):
    from playwright.sync_api import Error as BrowserError
    a=media_author_page(page);a.contract=replace(a.contract,context_media='xpath=..')
    with pytest.raises(BrowserError):a.preflight()
    assert page.evaluate('controlInputs')==[] and page.evaluate('contextInputs')==[]
    assert page.locator('[data-e1-copy-target]').count()==0


def test_own_header_profile_conflict_never_accepts_quote_or_guessed_name(page,tmp_path):
    a=author_page(page);a.author_contract=replace(a.author_contract,verify_headers=True)
    directory=tmp_path/'header-conflict';private_directory(directory,exclusive=True);a.diagnostics=PrivateDiagnostics(directory)
    page.evaluate('''()=>{const old=openPerson;window.openPerson=id=>{old(id);if(id==='A')document.querySelector('#profile .name').textContent='OTHER-PROFILE';};}''')
    with pytest.raises(ExperimentError,match='author_profile_header_conflict'):list(a.read_pass(1))
    assert page.evaluate('opens')==['A'] and page.evaluate('profileCloses')==1
    assert not a.author_outcomes
    events=[json.loads(line) for line in (directory/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    evidence=next(e for e in events if e['stage']=='author_profile_evidence')
    assert evidence['own_header_raw']=='AUTHOR-A' and evidence['profile_name_raw']=='OTHER-PROFILE'


def test_profile_verification_rejects_misconfigured_quote_author_selector(page):
    a=author_page(page);a.contract=replace(a.contract,author='blockquote .name')
    a.author_contract=replace(a.author_contract,verify_headers=True)
    stream=a.read_pass(1);first=next(stream)
    assert first.key.source_message_id=='A' and json.loads(first.payload())['author']['name']=='AUTHOR-A'
    with pytest.raises(ExperimentError,match='author_profile_header_conflict'):next(stream)
    assert not any(key.source_message_id=='B' for _,key in a.author_outcomes)
    assert page.evaluate('opens')==['A','B'] and page.evaluate('profileCloses')==2


def sequence_author_page(page,*,owner_header=False):
    a=author_page(page,'group')
    page.evaluate('''keep=>{const old=render;window.render=()=>{old();
        const group=document.querySelector('.group'),stream=document.createElement('div');stream.className='stream';
        [...group.children].forEach((card,index)=>{const item=document.createElement('div');item.className='slot';item.dataset.index=String(index);item.append(card);stream.append(item);});
        group.replaceWith(stream);if(!keep)document.querySelector('[data-id=A] > .header')?.remove();};render();}''',owner_header)
    a.author_contract=replace(a.author_contract,group=None,verify_headers=True,
        group_sequence='.stream',group_item='.slot',group_card='.message')
    return a


@pytest.mark.parametrize('owner_header',[False,True])
def test_sequence_group_uses_only_current_pass_profile_verified_owner(page,owner_header):
    a=sequence_author_page(page,owner_header=owner_header)
    first=list(a.read_pass(1));second=list(a.read_pass(2))
    for items in (first,second):
        assert [json.loads(o.payload())['author']['name'] for o in items]==['AUTHOR-A','AUTHOR-A']
        assert json.loads(items[1].payload())['author']['origin']=='group_continuation'
    assert page.evaluate('opens')==['A','A']


@pytest.mark.parametrize('mutation',['owner_moved','boundary','gap','header','day','reorder','ambiguous_key'])
def test_sequence_group_change_after_owner_copy_stops(page,monkeypatch,mutation):
    from max_logistics_collector.author_resolution import AuthorResolver
    from max_logistics_collector.storage import MessageKey
    a=sequence_author_page(page);active=[False];original_group=AuthorResolver._sequence_group_name;original_copy=a._copy_key
    def group(self,*args):
        active[0]=True
        try:return original_group(self,*args)
        finally:active[0]=False
    def copy(node):
        key=original_copy(node)
        if active[0] and key.source_message_id=='A':
            if mutation=='owner_moved':node.evaluate('''n=>{const other=document.createElement('div');other.className='stream';document.querySelector('#timeline').append(other);other.append(n.closest('.slot'));}''')
            elif mutation=='boundary':node.evaluate("n=>n.classList.remove('first')")
            elif mutation=='gap':page.locator('[data-id=B]').evaluate("n=>n.closest('.slot').dataset.index='3'")
            elif mutation=='header':page.locator('[data-id=B]').evaluate('''n=>n.insertAdjacentHTML('afterbegin','<div class="header"><b class="name">OTHER</b></div>')''')
            elif mutation=='day':page.locator('[data-id=B]').evaluate('''n=>n.closest('.slot').insertAdjacentHTML('beforebegin','<div class="day">2030-01-03</div>')''')
            elif mutation=='reorder':page.locator('.stream').evaluate('n=>n.prepend(n.lastElementChild)')
            else:return MessageKey('max','max_link','PRIVATE-CHAT','B')
        return key
    monkeypatch.setattr(AuthorResolver,'_sequence_group_name',group);monkeypatch.setattr(a,'_copy_key',copy)
    stream=a.read_pass(1);assert next(stream).key.source_message_id=='A'
    with pytest.raises(ExperimentError,match='author_group_(changed|target_ambiguous)'):next(stream)
    assert not any(key.source_message_id=='B' for _,key in a.author_outcomes)


def test_sequence_owner_evidence_is_not_carried_to_next_pass(page):
    a=sequence_author_page(page)
    page.evaluate('''()=>{window.suffix='';const old=openPerson;window.openPerson=id=>{old(id);document.querySelector('#profile .name').textContent+=suffix;};}''')
    first=list(a.read_pass(1));page.evaluate("window.suffix='-NEW'");second=list(a.read_pass(2))
    assert [json.loads(o.payload())['author']['name'] for o in first]==['AUTHOR-A','AUTHOR-A']
    assert [json.loads(o.payload())['author']['name'] for o in second]==['AUTHOR-A-NEW','AUTHOR-A-NEW']
    assert page.evaluate('opens')==['A','A']


def test_sequence_group_without_confirmed_owner_stays_unknown(page):
    from max_logistics_collector.author_resolution import AuthorResolver
    from max_logistics_collector.storage import MessageKey
    a=sequence_author_page(page,owner_header=True);node=page.locator('[data-id=B]').element_handle()
    try:fields=a._fields(node);fingerprint=(fields[0],fields[2],a._day_for(node))
    finally:node.dispose()
    key=MessageKey('max','max_link','PRIVATE-CHAT','B')
    assert AuthorResolver(a,a.author_contract,1).resolve(key,fingerprint) is None
    assert a.author_outcomes[(1,key)]['unknown_reason']=='group_owner_author_not_confirmed_in_pass'
    assert page.evaluate('opens')==[]


def test_media_missing_caption_stops_before_any_input(page):
    a=media_author_page(page);a.contract=replace(a.contract,context_media='img.image')
    page.locator('[data-id=A] > .text').evaluate('n=>n.remove()')
    with pytest.raises(ExperimentError,match='context_target_not_unique'):a.preflight()
    assert page.evaluate('controlInputs')==[] and page.evaluate('contextInputs')==[]


@pytest.mark.parametrize('missing',['first','last','index'])
def test_sequence_unconfirmed_bounds_never_guess_neighbor_author(page,missing):
    a=sequence_author_page(page)
    page.evaluate('''which=>{const old=render;window.render=()=>{old();
        if(which==='first')document.querySelector('[data-id=A]').classList.remove('first');
        else if(which==='last')document.querySelector('[data-id=B]').classList.remove('last');
        else document.querySelector('[data-id=B]').closest('.slot').dataset.index='3';};render();}''',missing)
    observations=list(a.read_pass(1));target=observations[1]
    assert target.key.source_message_id=='B' and json.loads(target.payload())['author'] is None
    assert a.author_outcomes[(1,target.key)]['unknown_reason']=={
        'first':'group_beginning_not_loaded','last':'group_end_not_loaded','index':'group_index_gap'}[missing]
    assert page.evaluate('opens')==['A']


def test_sequence_identical_body_time_still_uses_distinct_fresh_keys(page):
    a=sequence_author_page(page);page.evaluate('window.sameBody=true;render()')
    observations=list(a.read_pass(1))
    assert {o.key.source_message_id for o in observations}=={'A','B'}
    assert all(json.loads(o.payload())['author']['name']=='AUTHOR-A' for o in observations)
    assert set(page.evaluate('copies'))=={'A','B'}
    assert page.evaluate('opens')==['A']
