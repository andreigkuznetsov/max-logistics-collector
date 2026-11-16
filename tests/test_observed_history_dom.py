from dataclasses import replace
from tests.test_refresh_diagnostic import page
from tests.test_grouped_refresh_author import prepare,HTML
from max_logistics_collector.observed_history import read_observed
import pytest

def full_html():
    return HTML.replace('</div></div>\n<div data-testid="composer">',
        '<div class="item" data-index="104"><div class="capsuleSeparator"><div class="capsule">2026-11-14</div></div></div></div></div>\n<div data-testid="composer">')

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
    batches=[]
    try:
        for batch in read_observed(a,b):batches.append(batch)
    except HistoryGap:assert not known
    assert any(batch.checked for batch in batches)==known
