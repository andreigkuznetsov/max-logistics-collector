from dataclasses import replace
from tests.test_refresh_diagnostic import page
from tests.test_grouped_refresh_author import prepare,HTML
from max_logistics_collector.observed_history import read_observed
import pytest

def full_html():
    return HTML.replace('</div></div>\n<div data-testid="composer">',
        '<div class="item" data-index="104"><div class="capsuleSeparator"><div class="capsule">2026-11-14</div></div></div></div></div>\n<div data-testid="composer">')


@pytest.mark.parametrize('inside',[False,True])
def test_unsupported_quote_on_another_day_is_not_a_selected_message_failure(page,tmp_path,inside):
    from max_logistics_collector.refresh_diagnostic import DiagnosticStop
    from max_logistics_collector.ui_recovery import UIExhausted
    a,b=prepare(page,tmp_path);page.set_content(full_html())
    if inside:target=page.locator('[data-id="GROUP-A2"]')
    else:
        card=page.locator('[data-id="GROUP-B1"]').evaluate('n=>n.outerHTML')
        page.locator('[data-index="104"]').evaluate('(n,html)=>n.insertAdjacentHTML("beforeend",`<div class="block">${html.replace("GROUP-B1","REMOTE-BAD")}</div>`)',card)
        target=page.locator('[data-id="REMOTE-BAD"]')
    target.locator('.bubbleContent').evaluate('n=>n.insertAdjacentHTML("afterbegin",`<div class="link"><div>Unsupported synthetic quotation</div></div>`)')
    copied=[];original=a._copy_key
    def copy(node):
        key=original(node);copied.append(key.source_message_id);return key
    a._copy_key=copy;batches=[]
    batches=list(read_observed(a,b))
    assert any(v.checked for v in batches)==(not inside)
    assert sum(len(v.card_problems) for v in batches)==int(inside)
    assert any(o.key.source_message_id=='GROUP-A3' for v in batches for o in v.observations)
    assert 'REMOTE-BAD' not in copied
    assert not hasattr(a,'window_selection') and not hasattr(a,'observation_author_needed')


def empty_day_setup(page,tmp_path):
    from max_logistics_collector.storage import RequestedPeriod
    a,b=prepare(page,tmp_path)
    a.period=RequestedPeriod('2026-11-13T00:00+03:00','2026-11-14T00:00+03:00')
    page.locator('[data-index="99"]').evaluate('n=>n.remove()')
    page.locator('[data-id="GROUP-A2"], [data-id="GROUP-A3"]').evaluate_all('ns=>ns.forEach(n=>n.closest(".item").remove())')
    page.locator('[data-id="GROUP-A1"]').evaluate('n=>n.classList.add("messageWrapper--last")')
    page.locator('[data-index="103"]').evaluate('''n=>{n.insertAdjacentHTML('beforebegin','<div class="item" data-index="100"><div class="capsuleSeparator"><span class="capsule">2026-11-14</span></div></div>');n.dataset.index='101'}''')
    page.locator('[data-index="98"]').evaluate('n=>n.dataset.index="98"')
    page.locator('[data-id="GROUP-A1"]').evaluate('n=>n.closest(".item").dataset.index="99"')
    return a,b


def test_empty_day_without_separator_has_fresh_neighbouring_identity_anchors(page,tmp_path):
    a,b=empty_day_setup(page,tmp_path)
    batches=list(read_observed(a,b))
    assert not any(v.observations for v in batches) and any(v.checked for v in batches)
    snapshot=next(v.checkpoint['proof'] for v in batches if v.checkpoint)
    assert snapshot['chain']==['GROUP-A1','GROUP-B1']


@pytest.mark.parametrize('missing',['before','after'])
def test_empty_interval_without_two_readable_anchors_cannot_become_durable_success(page,tmp_path,monkeypatch,missing):
    from contextlib import contextmanager
    from tests.test_grouped_refresh_author import SCOPE
    from max_logistics_collector.refresh_diagnostic import DiagnosticStop
    from max_logistics_collector.message_refresh import execute
    from max_logistics_collector.synthetic_demo import prepare_workspace
    from max_logistics_collector.offline_snapshot import read_saved
    from max_logistics_collector.refresh_state import receipt,summarize
    workspace=prepare_workspace(tmp_path/'saved');a,b=empty_day_setup(page,tmp_path/'reader');period=a.period
    if missing=='before':page.locator('[data-id="GROUP-A1"] .meta--text > .text').evaluate('n=>n.textContent="99:99"')
    else:page.locator('[data-id="GROUP-B1"] .bubbleContent').evaluate('n=>n.insertAdjacentHTML("afterbegin",`<div class="link"><div>Unsupported synthetic quotation</div></div>`)')
    def stop(*args,**kwargs):raise DiagnosticStop('synthetic_no_more_history')
    monkeypatch.setattr(a,'_scroll_window',stop)
    class Source:
        scope=SCOPE;coverage_basis='available_ui_history'
        @contextmanager
        def open(self,*args):yield read_observed(a,b)
    r=execute(workspace,Source(),period);snap=read_saved(workspace)
    run=next(v for v in snap.collection_runs if v.id==r.run_id)
    assert r.status!='success' and r.messages_read==0 and not r.checked
    assert run.coverage_status=='unknown' and receipt(run)['result']!='success'
    assert summarize(snap.collection_runs,SCOPE)['frontier'] is None


@pytest.mark.parametrize('found',[True,False])
def test_empty_period_checkpoint_outside_date_is_freshly_confirmed_or_stops(page,tmp_path,monkeypatch,found):
    from max_logistics_collector.observed_history import HistoryGap
    a,b=empty_day_setup(page,tmp_path/'first');batches=list(read_observed(a,b))
    checkpoint=next(v.checkpoint for v in reversed(batches) if v.checkpoint)
    c,d=empty_day_setup(page,tmp_path/'return')
    if found:page.locator('[data-index="100"], [data-index="101"]').evaluate_all('ns=>ns.forEach(n=>n.remove())')
    else:
        page.locator('[data-index="98"], [data-index="99"]').evaluate_all('ns=>ns.forEach(n=>n.remove())')
    def must_not_skip(*args,**kwargs):raise AssertionError('return window silently skipped')
    monkeypatch.setattr(c,'_scroll_window',must_not_skip)
    if found:
        returned=list(read_observed(c,d,checkpoint=checkpoint))
        assert any(v.checked for v in returned) and not any(v.observations for v in returned)
    else:
        with pytest.raises(HistoryGap,match='checkpoint_not_found_in_return_window'):list(read_observed(c,d,checkpoint=checkpoint))


def test_selected_continuations_keep_owner_context_outside_hour(page,tmp_path):
    a,b=prepare(page,tmp_path);page.set_content(full_html())
    page.locator('[data-id="GROUP-A1"] .meta--text > .text').evaluate('n=>n.innerHTML="09:58"')
    batches=list(read_observed(a,b));values=[o for v in batches for o in v.observations]
    assert 'GROUP-A1' not in {o.key.source_message_id for o in values}
    assert [o.author.name for o in values if o.key.source_message_id in ('GROUP-A2','GROUP-A3')]==['AUTHOR-A']*2
    assert any(v.checked for v in batches)


@pytest.mark.parametrize('prepared',[True,False])
def test_empty_current_day_needs_fresh_prior_anchor_and_observed_ui_end(page,tmp_path,monkeypatch,prepared):
    from datetime import datetime,timezone,timedelta
    from max_logistics_collector.refresh_diagnostic import DiagnosticStop
    a,b=prepare(page,tmp_path);a.latest_prepared=prepared
    a.clock=lambda:datetime(2026,11,13,13,tzinfo=timezone(timedelta(hours=3)))
    page.locator('[data-index="99"]').evaluate('n=>n.remove()')
    page.locator('.item').evaluate_all('ns=>ns.forEach((n,i)=>n.dataset.index=String(i))')
    page.locator('.scrollListContent').evaluate('n=>n.classList.add("scrollListContent--bottom")')
    def stop(*args,**kwargs):raise DiagnosticStop('synthetic_no_more_history')
    monkeypatch.setattr(a,'_scroll_window',stop);batches=[]
    try:
        for value in read_observed(a,b):batches.append(value)
    except DiagnosticStop:assert not prepared
    assert not any(v.observations for v in batches)
    assert any(v.checked for v in batches)==prepared


@pytest.mark.parametrize('case',['unknown_sibling','unknown_branch','late_boundary','late_empty_sibling','late_service_role','classification_revert'])
def test_rejected_window_cannot_publish_durable_coverage(page,tmp_path,monkeypatch,case):
    from contextlib import contextmanager
    import max_logistics_collector.refresh_diagnostic as module
    from max_logistics_collector.refresh_diagnostic import DiagnosticStop
    from max_logistics_collector.message_refresh import execute
    from max_logistics_collector.synthetic_demo import prepare_workspace
    from max_logistics_collector.offline_snapshot import read_saved
    from max_logistics_collector.refresh_state import receipt,summarize
    from max_logistics_collector.refresh_presentation import history
    from max_logistics_collector.offline_excel import prepare_export
    from tests.test_grouped_refresh_author import PERIOD,SCOPE
    a,b=prepare(page,tmp_path/'reader');page.set_content(full_html());records=[]
    if case in ('late_service_role','classification_revert'):
        from pathlib import Path
        import json
        service=json.loads((Path(__file__).parent/'fixtures/service_events.json').read_text(encoding='utf8'))['call_finished']
        page.locator('[data-index="104"]').evaluate('''(n,html)=>{n.dataset.index='105';n.insertAdjacentHTML('beforebegin',`<div class="item" data-index="104">${html}</div>`)}''',service)
        if case=='classification_revert':page.locator('.messageWrapper--control').evaluate('n=>n.setAttribute("role","button")')
    if case=='unknown_sibling':page.locator('.scrollListContent').evaluate('n=>n.insertAdjacentHTML("beforeend",`<div class="unrecognized">Unclassified entry</div>`)')
    elif case=='unknown_branch':page.locator('[data-index="102"]').evaluate('n=>n.insertAdjacentHTML("beforeend",`<div class="unrecognized">Unclassified entry</div>`)')
    else:
        original=module.history_window_shape;changed=[]
        def shape(*args):
            if case=='classification_revert' and not changed:
                page.locator('.messageWrapper--control').evaluate('n=>n.setAttribute("role","presentation")')
            result=original(*args)
            if not changed:
                changed.append(True)
                if case=='late_boundary':page.locator('[data-index="104"]').evaluate('n=>n.remove()')
                elif case=='late_service_role':page.locator('.messageWrapper--control').evaluate('n=>n.setAttribute("role","button")')
                elif case=='classification_revert':page.locator('.messageWrapper--control').evaluate('n=>n.setAttribute("role","button")')
                else:page.locator('.scrollListContent').evaluate('n=>n.insertAdjacentHTML("beforeend",`<div class="unrecognized"></div>`)')
            return result
        monkeypatch.setattr(module,'history_window_shape',shape)
    def stop(*args,**kwargs):raise DiagnosticStop('synthetic_no_more_history')
    monkeypatch.setattr(a,'_scroll_window',stop)
    class Source:
        scope=SCOPE;coverage_basis='available_ui_history'
        @contextmanager
        def open(self,*args):yield read_observed(a,b,record=records.append)
    workspace=prepare_workspace(tmp_path/'saved');r=execute(workspace,Source(),PERIOD)
    snap=read_saved(workspace);run=next(v for v in snap.collection_runs if v.id==r.run_id)
    assert r.status!='success' and not r.checked and run.coverage_status=='unknown'
    assert receipt(run)['result']!='success'
    assert summarize(snap.collection_runs,SCOPE)['frontier'] is None
    assert not any(v.get('complete') for v in records)
    assert 'control_markup' not in str(records)
    if case=='late_boundary':assert all('2026-11-14' not in v.get('proof',{}).get('days',[]) for v in records)
    assert history(snap.collection_runs,SCOPE,backup_state=snap.collection_backup)['status']
    assert dict(prepare_export(snap,ui_offset='+03:00').sheets['О выгрузке'])['Последнее успешное обновление']=='Нет подтверждённого успешного обновления'


@pytest.mark.parametrize('transition', ['identity', 'class', 'remount'])
def test_recycled_card_requires_fresh_identity_before_coverage(page, tmp_path, monkeypatch, transition):
    import time
    from max_logistics_collector import refresh_diagnostic

    adapter, budget = prepare(page, tmp_path)
    adapter.deadline = budget.deadline = time.monotonic() + 180
    page.set_content(full_html())
    original_shape = refresh_diagnostic.history_window_shape
    states = []

    def recycled_window(*args):
        shape = original_shape(*args)
        original = page.locator('[data-id="GROUP-B1"]')
        if original.count():
            original.evaluate('''async (node, transition) => {
                const parent = node.parentNode, next = node.nextSibling, classes = node.className;
                if (transition === 'class') node.className = '';
                if (transition === 'remount') node.remove();
                node.dataset.id = 'GROUP-REPLACEMENT';
                await new Promise(resolve => queueMicrotask(resolve));
                if (transition === 'class') node.className = classes;
                if (transition === 'remount') parent.insertBefore(node, next);
            }''', transition)
        return shape

    monkeypatch.setattr(refresh_diagnostic, 'history_window_shape', recycled_window)
    batches = list(read_observed(adapter, budget, record=states.append))
    complete = [state['proof']['chain'] for state in states if state.get('complete')]
    assert complete and all('GROUP-B1' not in chain and 'GROUP-REPLACEMENT' in chain for chain in complete)
    assert any(batch.checked for batch in batches)


def test_compound_item_day_card_and_observed_auxiliary_branches(page,tmp_path):
    a,b=prepare(page,tmp_path);page.set_content(full_html())
    page.locator('[data-index="100"]').evaluate('''n=>{
      const day=document.querySelector('[data-index="99"] .capsuleSeparator');n.prepend(day);
      const old=document.querySelector('[data-index="99"]');old.remove();
      for(const i of document.querySelectorAll('.item'))if(+i.dataset.index<100)i.dataset.index=99;
      n.insertAdjacentHTML('afterbegin','<div class="loader"><span class="spinner"></span></div>');
      n.insertAdjacentHTML('beforeend','<div class="messageControls"><button aria-label="Controls"></button></div>');
    }''')
    assert any(batch.checked for batch in read_observed(a,b))


def test_unknown_branch_captures_its_own_item_not_truncated_page_prefix(page,tmp_path):
    import json
    from max_logistics_collector.observed_history import HistoryGap
    a,b=prepare(page,tmp_path);page.set_content(full_html())
    page.locator('[data-index="102"]').evaluate('n=>n.insertAdjacentHTML("beforeend",`<div class="unrecognized">Synthetic unknown branch</div>`)')
    with pytest.raises(HistoryGap,match='unknown_history_item'):list(read_observed(a,b))
    captures=[json.loads(p.read_text(encoding='utf8')) for p in (tmp_path/'diagnostics').glob('history-state-*.json')]
    own=next(v for v in captures if v['stage']=='unknown_history_branch')
    assert own['count_at_failure']==own['count']==1
    assert 'data-index="102"' in own['selector']
    assert 'Synthetic unknown branch' in own['matches'][0]['dom']['html']


def test_unknown_branch_capture_timeout_does_not_change_source_retry_policy(page,tmp_path,monkeypatch):
    from playwright.sync_api import TimeoutError
    from max_logistics_collector.observed_history import HistoryGap
    from max_logistics_collector.refresh_process import outcome
    from tests.test_support_export import assert_exported_diagnostic_errors
    a,b=prepare(page,tmp_path)
    page.locator('[data-index="102"]').evaluate('n=>n.insertAdjacentHTML("beforeend",`<div>Unrecognized synthetic branch</div>`)')
    secondary=TimeoutError('PRIVATE_DIAGNOSTIC_CANARY')
    def fail(*args,**kwargs):raise secondary
    monkeypatch.setattr(a.diagnostics,'history_state',fail)
    batches=[]
    with pytest.raises(HistoryGap,match='unknown_history_item') as captured:
        for batch in read_observed(a,b):
            batches.append(batch)
    primary=captured.value
    assert not outcome(primary)['retryable']
    assert primary.diagnostic_failures==(secondary,)
    assert not any(batch.checked or batch.checkpoint for batch in batches)
    assert_exported_diagnostic_errors(tmp_path, primary, secondary)


@pytest.mark.parametrize('case',['empty_terminal','text','nested_card','middle','following_sibling'])
def test_observed_terminal_spacer_is_only_empty_layout_not_a_history_card(page,tmp_path,case):
    from max_logistics_collector.observed_history import window_facts
    a,b=prepare(page,tmp_path)
    selector='[data-index="102"]' if case=='middle' else '[data-index="103"]'
    content='Unrecognized content' if case=='text' else '<div class="messageWrapper"></div>' if case=='nested_card' else ''
    page.locator(selector).evaluate('(n,html)=>n.insertAdjacentHTML("beforeend",html)','<div class="spacer">'+content+'</div>')
    if case=='following_sibling':page.locator(selector).evaluate('n=>n.insertAdjacentHTML("beforeend",`<div class="messageControls"></div>`)')
    facts=window_facts(a._timeline(),a.contract)
    assert bool(facts['unknown_branches'])==(case!='empty_terminal')


def test_known_empty_spacer_does_not_block_reading_or_make_invisible_tail_terminal(page,tmp_path):
    from datetime import datetime,timezone,timedelta
    from max_logistics_collector.observed_history import window_facts
    a,b=prepare(page,tmp_path);a.latest_prepared=True
    a.clock=lambda:datetime(2026,11,13,13,tzinfo=timezone(timedelta(hours=3)))
    page.locator('[data-index="103"]').evaluate('n=>n.insertAdjacentHTML("beforeend",`<div class="spacer" style="height:20px"></div>`)')
    page.locator('.scrollListContent').evaluate('n=>n.classList.add("scrollListContent--bottom")')
    assert any(v.checked for v in read_observed(a,b))
    page.locator('.spacer').evaluate('n=>n.style.height="900px"')
    page.locator('.history').evaluate('n=>n.scrollTop=n.scrollHeight')
    assert not window_facts(a._timeline(),a.contract)['terminal']


@pytest.mark.parametrize('hidden',['zero','edge','visibility'])
def test_terminal_requires_positive_visible_message_area_not_spacer_only(page,tmp_path,hidden):
    from max_logistics_collector.observed_history import window_facts
    a,b=prepare(page,tmp_path)
    page.locator('.scrollListContent').evaluate('n=>n.classList.add("scrollListContent--bottom")')
    page.locator('[data-index="103"]').evaluate('n=>n.insertAdjacentHTML("beforeend",`<div class="spacer"></div>`)')
    if hidden=='edge':
        height=page.locator('.history').evaluate('n=>n.clientHeight')
        page.locator('.spacer').evaluate('(n,h)=>n.style.height=h+"px"',height)
    else:
        page.locator('[data-id="GROUP-B1"]').evaluate('(n,kind)=>{if(kind==="zero")n.style.transform="scale(0)";else n.style.visibility="hidden"}',hidden)
    page.locator('.history').evaluate('n=>n.scrollTop=n.scrollHeight')
    assert not window_facts(a._timeline(),a.contract)['terminal']

def test_virtual_overlap_enriches_unknown_group_once_owner_is_loaded(page,tmp_path,monkeypatch):
    a,b=prepare(page,tmp_path);a.contract=replace(a.contract,max_scrolls=3)
    page.set_content(full_html())
    page.locator('[data-index="98"], [data-index="100"]').evaluate_all('ns=>ns.forEach(n=>n.remove())')
    page.locator('[data-index="99"]').evaluate('n=>n.dataset.index="100"')
    def older(timeline,**kwargs):
        b.reserve('scroll')
        page.evaluate('html=>document.querySelector(".scrollListContent").innerHTML=new DOMParser().parseFromString(html,"text/html").querySelector(".scrollListContent").innerHTML',full_html())
    monkeypatch.setattr(a,'_scroll_window',older)
    batches=list(read_observed(a,b));values=[o for batch in batches for o in batch.observations]
    assert any(batch.checked for batch in batches)
    for key in ('GROUP-A2','GROUP-A3'):
        versions=[o for o in values if o.key.source_message_id==key]
        assert len(versions)==2 and versions[0].author is None
        assert versions[1].author.name=='AUTHOR-A' and versions[1].author.origin=='group_continuation'
    assert a.author_profile_opens==0

@pytest.mark.parametrize('terminal',['confirmed','not_prepared','tail_gap','loading_then_ready'])
def test_available_ui_end_requires_preparation_geometry_and_finished_load(page,tmp_path,monkeypatch,terminal):
    from datetime import datetime,timezone,timedelta
    from max_logistics_collector.refresh_diagnostic import DiagnosticStop
    a,b=prepare(page,tmp_path)
    a.clock=lambda:datetime(2026,11,13,13,tzinfo=timezone(timedelta(hours=3)))
    a.latest_prepared=terminal!='not_prepared'
    page.locator('.scrollListContent').evaluate('n=>n.classList.add("scrollListContent--bottom")')
    if terminal=='tail_gap':page.locator('.scrollListContent').evaluate('n=>n.style.paddingBottom="500px"')
    if terminal=='loading_then_ready':
        page.evaluate('''()=>{const n=document.createElement('div');n.className='loader';n.style.cssText='width:10px;height:10px';document.querySelector('.history').append(n);setTimeout(()=>n.remove(),100)}''')
    def stop(*args,**kw):raise DiagnosticStop('boundary_not_observed')
    monkeypatch.setattr(a,'_scroll_window',stop)
    checked=[]
    try:
        for batch in read_observed(a,b):checked.extend(batch.checked)
    except DiagnosticStop:
        assert terminal in ('not_prepared','tail_gap')
    assert bool(checked)==(terminal in ('confirmed','loading_then_ready'))

@pytest.mark.parametrize('known',[True,False])
def test_known_service_tail_can_end_ui_but_unknown_tail_cannot(page,tmp_path,monkeypatch,known):
    from datetime import datetime,timezone,timedelta
    from pathlib import Path
    import json
    from max_logistics_collector.observed_history import HistoryGap
    a,b=prepare(page,tmp_path);a.latest_prepared=True
    a.clock=lambda:datetime(2026,11,13,13,tzinfo=timezone(timedelta(hours=3)))
    service=json.loads((Path(__file__).parent/'fixtures/service_events.json').read_text(encoding='utf8'))['call_finished']
    if not known:service='<div class="messageWrapper"><div class="unknown">Unsupported synthetic card</div></div>'
    page.locator('.scrollListContent').evaluate('''(n,html)=>{n.classList.add('scrollListContent--bottom');
      n.insertAdjacentHTML('beforeend',`<div class="item" data-index="104">${html}</div>`)}''',service)
    page.locator('.history').evaluate('n=>n.scrollTop=n.scrollHeight')
    batches=[];records=[]
    try:
        for batch in read_observed(a,b,record=records.append):batches.append(batch)
    except HistoryGap:assert not known
    assert any(batch.checked for batch in batches)==known
    assert 'control_markup' not in str(records)

@pytest.mark.parametrize('variant',['plain','first','nested','wrong_text','wrong_position','data_child'])
def test_unread_separator_is_only_exact_adjacent_label(page,tmp_path,variant):
    from max_logistics_collector.observed_history import window_facts,HistoryGap
    a,b=prepare(page,tmp_path);page.set_content(full_html())
    cls='unreadSeparator'+(' unreadSeparator--first' if variant=='first' else '')
    text='Other content' if variant=='wrong_text' else 'Новые сообщения'
    content='<span>'+text+'</span>' if variant=='nested' else text
    if variant=='data_child':content+='<img src="synthetic.png">'
    markup='<div class="'+cls+'">'+content+'</div>'
    position='beforeend' if variant=='wrong_position' else 'afterbegin'
    page.locator('[data-index="103"]').evaluate('(n,v)=>n.insertAdjacentHTML(v.position,v.markup)',dict(position=position,markup=markup))
    facts=window_facts(a._timeline(),a.contract)
    valid=variant in ('plain','first')
    assert bool(facts['unknown_branches']) is not valid
    if valid:
        assert any(batch.checked for batch in read_observed(a,b))
    else:
        with pytest.raises(HistoryGap,match='unknown_history_item'):list(read_observed(a,b))
