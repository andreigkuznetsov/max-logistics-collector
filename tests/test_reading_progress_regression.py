"""Regression from retained window geometry; only anonymized, local HTML."""
from datetime import datetime
from dataclasses import replace
import pytest
from tests.test_refresh_diagnostic import page
from tests.test_grouped_refresh_author import prepare
from max_logistics_collector.observed_history import read_observed
from max_logistics_collector.storage import RequestedPeriod
from max_logistics_collector.refresh_diagnostic import DiagnosticStop


def current_day(page,tmp_path):
    a,b=prepare(page,tmp_path)
    a.period=RequestedPeriod('2026-11-13T00:00+03:00','2026-11-13T14:00+03:00')
    a.clock=lambda:datetime.fromisoformat('2026-11-13T15:00+03:00')
    a.latest_prepared=True
    page.locator('.messageWrapper').evaluate_all('ns=>ns.forEach(n=>n.style.minHeight="130px")')
    # Preserve real-derived .item/.block topology; a day and card can share an item.
    page.locator('[data-index="98"]').evaluate('''n=>{
      const source=document.querySelector('[data-id="GROUP-A1"]').closest('.block').cloneNode(true);
      const card=source.querySelector('.messageWrapper');card.dataset.id='BOUNDARY-BEFORE';
      card.classList.add('messageWrapper--last');
      source.querySelector('.bubbleContent > .text').textContent='1211GOJMOI1 Synthetic boundary';
      source.querySelector('.meta--text > .text').textContent='19:00';n.append(source);
    }''')
    page.locator('[data-index="103"]').evaluate('n=>n.insertAdjacentHTML("beforeend",`<div class="spacer" style="height:84px"></div>`)')
    page.locator('.scrollListContent').evaluate('n=>n.classList.add("scrollListContent--bottom")')
    page.locator('.history').evaluate('n=>n.scrollTop=n.scrollHeight')
    native=a._copy_key
    def copy(node):
        key=native(node)
        # Real retained facts: copy input left end_distance=84, valid=True.
        page.locator('.history').evaluate('n=>n.scrollTop=n.scrollHeight-n.clientHeight-84')
        return key
    a._copy_key=copy
    return a,b


def test_copy_input_displacement_restores_end_before_atomic_proof(page,tmp_path,monkeypatch):
    a,b=current_day(page,tmp_path)
    def no_repeated_walk(*args,**kwargs):raise DiagnosticStop('synthetic_repeated_window')
    monkeypatch.setattr(a,'_scroll_window',no_repeated_walk)
    batches=[]
    try:
        for batch in read_observed(a,b):batches.append(batch)
    except DiagnosticStop as error:
        if str(error)!='synthetic_repeated_window':raise
    assert any(v.checked for v in batches)
    assert len([o for v in batches for o in v.observations])==4
    assert any(v.checkpoint and v.checkpoint['proof']['generation']==1 for v in batches)


def test_confirmed_checkpoint_reaches_owner_without_next_new_message(page,tmp_path,monkeypatch):
    a,b=current_day(page,tmp_path)
    a.period=RequestedPeriod('2026-11-11T00:00+03:00','2026-11-13T14:00+03:00')
    def disconnect(*args,**kwargs):raise DiagnosticStop('synthetic_disconnect')
    monkeypatch.setattr(a,'_scroll_window',disconnect)
    batches=[]
    with pytest.raises(DiagnosticStop,match='synthetic_disconnect'):
        for batch in read_observed(a,b):batches.append(batch)
    assert not any(v.checked for v in batches)
    checkpoints=[v.checkpoint for v in batches if v.checkpoint]
    assert checkpoints and checkpoints[-1]['proof']['generation']==1
    assert all(v['position']['key'] in v['proof']['chain'] for v in checkpoints)
    assert all(not v.observations for v in batches if v.checkpoint)


@pytest.mark.parametrize('present',[True,False])
def test_return_uses_last_confirmed_identity_and_preserves_incomplete_coverage(page,tmp_path,monkeypatch,present):
    from max_logistics_collector.observed_history import HistoryGap
    a,b=current_day(page,tmp_path/'first')
    a.period=RequestedPeriod('2026-11-11T00:00+03:00','2026-11-13T14:00+03:00')
    def disconnect(*args,**kwargs):raise DiagnosticStop('synthetic_disconnect')
    monkeypatch.setattr(a,'_scroll_window',disconnect)
    batches=[]
    with pytest.raises(DiagnosticStop):
        for v in read_observed(a,b):batches.append(v)
    cp=next(v.checkpoint for v in reversed(batches) if v.checkpoint)
    assert cp['proof']['generation']==1
    c,d=current_day(page,tmp_path/'return');c.period=a.period
    if not present:page.locator('[data-id="BOUNDARY-BEFORE"]').evaluate('n=>n.dataset.id="WRONG-BOUNDARY"')
    monkeypatch.setattr(c,'_scroll_window',disconnect)
    returned=[]
    if present:
        with pytest.raises(DiagnosticStop,match='synthetic_disconnect'):
            for v in read_observed(c,d,checkpoint=cp):returned.append(v)
        assert any(v.checkpoint and v.checkpoint['proof']['generation']==1 for v in returned)
        assert not any(v.checked for v in returned)
    else:
        with pytest.raises(HistoryGap,match='checkpoint_not_found_in_return_window'):
            list(read_observed(c,d,checkpoint=cp))
