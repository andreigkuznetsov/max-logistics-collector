"""Run111-derived unread/day branch; one reused local browser, no DB/runtime clones."""
from pathlib import Path
import os,json
from dataclasses import replace
import pytest
from max_logistics_collector.observed_history import window_facts,read_observed,HistoryGap
from tests.test_refresh_diagnostic import contract
FIXTURE=(Path(__file__).parent/'fixtures/unread_first_with_day.html').read_text(encoding='utf8')

@pytest.fixture(scope='module')
def page(tmp_path_factory):
    from playwright.sync_api import sync_playwright
    configured=os.environ.get('MLC_REGRESSION_PROFILE')
    profile=Path(configured) if configured else tmp_path_factory.mktemp('shared-ui-profile')
    profile.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        context=pw.chromium.launch_persistent_context(str(profile),headless=True,args=['--disable-background-networking'])
        context.route('**/*',lambda route:route.fulfill(status=200,content_type='text/html',body='<html></html>'))
        p=context.new_page();p.goto('https://web.max.ru/c/SYNTHETIC-CHAT-V1')
        yield p
        context.close()


def facts(page,mutate=None):
    page.set_content('<div class="history scrollListScrollable"><div class="scrollListContent">'+FIXTURE+'</div></div>')
    if mutate:page.evaluate(mutate)
    return window_facts(page.locator('.history'),replace(contract(),day='.capsuleSeparator .capsule'))


def test_observed_unread_then_day_then_single_message_is_known(page):
    value=facts(page)
    assert value['unknown_branches']==0 and value['unknown_children']==0
    assert value['kinds']==[dict(cards=1,raw=1,days=1)]
    assert value['days']==['Сегодня']


def test_previously_supported_unread_directly_before_block_still_known(page):
    value=facts(page,"""()=>{document.querySelector('.capsuleSeparator').remove();
        document.querySelector('.unreadSeparator').classList.remove('unreadSeparator--first');}""")
    assert value['unknown_branches']==0


@pytest.mark.parametrize('change',[
 "document.querySelector('.unreadSeparator').textContent='OTHER CONTROL'",
 "document.querySelector('.unreadSeparator').insertAdjacentHTML('beforeend','<span>extra</span>')",
 "document.querySelector('.unreadSeparator').classList.remove('unreadSeparator--first')",
 "document.querySelector('.capsuleSeparator').insertAdjacentHTML('beforeend','<span>extra</span>')",
 "document.querySelector('.capsule').insertAdjacentHTML('beforeend','<img>')",
 "document.querySelector('.capsuleSeparator').prepend('UNKNOWN TEXT')",
 "document.querySelector('.capsule').classList.remove('capsule')",
 "document.querySelector('.block').removeAttribute('role')",
 "document.querySelector('.block').insertAdjacentHTML('beforeend','<div class=loader></div>')",
 "document.querySelector('.messageWrapper').classList.add('messageWrapper--control');document.querySelector('.bubble').remove()",
 "document.querySelector('.block').append(document.querySelector('.messageWrapper').cloneNode(true))",
 "document.querySelector('.capsuleSeparator').insertAdjacentHTML('afterend','<div class=unknown style=display:none>UNKNOWN</div>')",
 "document.querySelector('.item').append(document.querySelector('.unreadSeparator'))",
])
def test_unconfirmed_neighbour_shape_never_becomes_known(page,change):
    assert facts(page,'()=>{'+change+'}')['unknown_branches']>0


def attach_to_existing_window(page):
    page.evaluate("""()=>{
      const item=document.querySelector('[data-index="99"]');
      const block=document.querySelector('[data-id="GROUP-A1"]').closest('.block');
      const previous=block.closest('.item');block.setAttribute('role','listitem');
      item.append(block);previous.remove();
      item.insertAdjacentHTML('afterbegin','<div class="unreadSeparator svelte-3850xr unreadSeparator--first">Новые сообщения</div>');
      document.querySelectorAll('.scrollListContent>.item').forEach((n,i)=>n.dataset.index=String(98+i));
    }""")


def test_confirmed_window_still_commits_full_id_proof_after_separator(page,tmp_path,monkeypatch):
    from tests.test_reading_progress_regression import current_day
    a,b=current_day(page,tmp_path);attach_to_existing_window(page)
    monkeypatch.setattr(a,'_scroll_window',lambda *a,**k:(_ for _ in ()).throw(AssertionError('Unexpected repeated window')))
    batches=list(read_observed(a,b))
    assert len([o for v in batches for o in v.observations])==4
    assert any(v.checkpoint and v.checkpoint['proof']['generation']==1 for v in batches)
    assert any(v.checked for v in batches)


def test_unknown_modified_separator_stops_before_observation_or_checkpoint(page,tmp_path):
    from tests.test_reading_progress_regression import current_day
    a,b=current_day(page,tmp_path);attach_to_existing_window(page)
    page.locator('.unreadSeparator').evaluate("n=>n.textContent='UNKNOWN CONTROL'")
    values=[]
    with pytest.raises(HistoryGap,match='unknown_history_item'):
        for value in read_observed(a,b):values.append(value)
    assert not values


def test_history_gap_type_and_code_are_safe_without_raw_exception_content():
    from max_logistics_collector.support_details import exception_record,safe_exception
    from max_logistics_collector.refresh_process import outcome
    try:raise HistoryGap('unknown_history_item')
    except HistoryGap as error:
        error.add_note('PRIVATE_MESSAGE token=SECRET')
        record=exception_record(error)
        assert outcome(error)['code']=='unknown_history_item' and not outcome(error)['retryable']
    assert record['type']=='HistoryGap' and record['type_unavailable'] is None
    assert 'SECRET' not in json.dumps(record) and 'PRIVATE_MESSAGE' not in json.dumps(record)
    old=safe_exception(dict(type=None,type_unavailable='exception_type_not_allowlisted'))
    assert old['type'] is None and old['type_unavailable']=='exception_type_not_allowlisted'


def test_unknown_item_stop_is_specific_to_unrecognized_history_structure():
    from max_logistics_collector.message_refresh import RefreshResult
    from max_logistics_collector.refresh_presentation import stop_text
    text=stop_text(RefreshResult('incomplete',None,stop_reason='unknown_history_item'))
    assert 'элемент' in text and 'не пропустить' in text



@pytest.mark.parametrize('invalid', [
    None, 'unknown-label', 'extra-sibling', 'wrapper-text', 'second-card',
    'hidden-heading', 'nested-heading', 'nested-card',
])
def test_observed_day_span_without_capsule_class(page, tmp_path, invalid):
    from max_logistics_collector.experiment import ExperimentError
    from tests.test_reading_progress_regression import current_day

    adapter, budget = current_day(page, tmp_path)
    adapter.contract = replace(adapter.contract, day='.capsuleSeparator .capsule', calendar_year=2026)
    from max_logistics_collector.observed_day import observed_day_contract
    adapter.contract = observed_day_contract(adapter.contract)
    page.evaluate("""bad=>{
        const first = document.querySelector('[data-index="98"]');
        const second = document.querySelector('[data-index="99"]');
        const old = document.querySelector('[data-id="GROUP-A1"]').closest('.item');
        const block = old.querySelector('.block');
        for(const item of [first, second]){
            item.querySelector('.capsuleSeparator > span').classList.remove('capsule');
        }
        first.querySelector('.capsuleSeparator > span').textContent='12 ноября';
        second.querySelector('.capsuleSeparator > span').textContent='Сегодня';
        first.prepend(Object.assign(document.createElement('div'),{className:'loader'}));
        second.append(block);
        old.remove();
        if(bad==='unknown-label') second.querySelector('.capsuleSeparator > span').textContent='OTHER';
        if(bad==='extra-sibling') second.prepend(document.createElement('span'));
        if(bad==='wrapper-text') second.querySelector('.capsuleSeparator').prepend('EXTRA TEXT');
        if(bad==='second-card') block.append(block.firstElementChild.cloneNode(true));
        const heading=second.querySelector('.capsuleSeparator');
        if(bad==='hidden-heading') heading.hidden=true;
        if(bad==='nested-heading'){
            const wrapper=document.createElement('section');
            heading.replaceWith(wrapper);
            wrapper.append(heading);
        }
        if(bad==='nested-card'){
            block.firstElementChild.append(
                Object.assign(document.createElement('div'),{className:'messageWrapper'})
            );
        }
        document.querySelectorAll('.scrollListContent > .item').forEach((item,i)=>item.dataset.index=String(98+i));
        document.querySelector('.history').scrollTop=document.querySelector('.history').scrollHeight;
    }""", invalid)
    first_block = page.locator('[data-index="98"] > .block')
    first_block.evaluate('n=>n.setAttribute("role","listitem")')
    page.locator('[data-index="99"] > .block').evaluate('n=>n.setAttribute("role","listitem")')
    batches = []
    target = page.locator('[data-id="GROUP-A1"]').first.element_handle()
    try:
        if invalid:
            with pytest.raises(ExperimentError):
                adapter._day_for(target)
        else:
            assert adapter._day_for(target).isoformat() == '2026-11-13'
    finally:
        target.dispose()
    if invalid:
        with pytest.raises((HistoryGap, ExperimentError)) as exc:
            for batch in read_observed(adapter, budget):
                batches.append(batch)
        assert str(exc.value) in ('unknown_history_item', 'unconfirmed_day_context')
        assert not batches
    else:
        batches = list(read_observed(adapter, budget))
        assert len([o for batch in batches for o in batch.observations]) == 4
        assert any(batch.checkpoint for batch in batches)
        assert any(batch.checked for batch in batches)
