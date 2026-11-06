"""Local synthetic DOM only. Every browser request is fulfilled, never MAX."""
import json
import os
from pathlib import Path

import pytest

from max_logistics_collector.history_probe import probe, prepare, workspace_path, _outside
from max_logistics_collector.max_browser import BrowserAdapter, DomContract, parse_offset
from max_logistics_collector.storage import RunScope
from max_logistics_collector.experiment import ExperimentError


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
window.edgeRequests=0; window.loadDelay=150;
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
 edgeRequests++; transitions++; ignore=true; root.setAttribute('aria-busy','true'); document.querySelector('#loading').hidden=false;
 if(window.loadDelay===null)return;
 setTimeout(()=>{render(['X','A','B']);root.scrollTop=120;
 root.setAttribute('aria-busy','false');document.querySelector('#loading').hidden=true;
 setTimeout(()=>ignore=false,100);},window.loadDelay);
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
    with pytest.raises(ExperimentError,match='probe_first_card_outside_window'):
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


def test_loaded_edge_farther_than_one_viewport_is_not_sought(page):
    page.evaluate('''() => {
        document.querySelector('.spacer').style.height='500px';
        document.querySelector('#timeline').scrollTop=500;
        window.delayed=true;
    }''')
    report=probe(adapter(page),wait_ms=100)
    assert report['loading_check']=={'result':'not_checked','reason':'edge_outside_local_budget'}
    assert report['transitions'][0]['motion']['allowed'] is False
    assert page.evaluate('edgeRequests')==0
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
        probe(adapter(page),wait_ms=100,save=lambda r:reports.append(json.loads(json.dumps(r))))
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
