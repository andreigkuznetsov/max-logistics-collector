"""Post-copy mismatch rejects the reading, then boundedly re-enumerates DOM."""
from dataclasses import replace
import pytest
from tests.test_refresh_diagnostic import page
from tests.test_grouped_refresh_author import prepare
from tests.test_observed_history_dom import full_html
from max_logistics_collector.observed_history import read_observed
from max_logistics_collector.experiment import ExperimentError
from max_logistics_collector.ui_recovery import UITargetLost


@pytest.mark.parametrize('changed',['day','text','author','clock'])
@pytest.mark.parametrize('persistent',[False,True])
def test_observed_reread_discards_mixed_fields_and_freshly_confirms_window(page,tmp_path,changed,persistent):
    a,b=prepare(page,tmp_path);page.set_content(full_html())
    a.contract=replace(a.contract,max_scrolls=3)
    # Positive fresh lower/upper anchors, including compound day/card items.
    template=page.locator('[data-id="GROUP-B1"]').evaluate('n=>n.outerHTML')
    lower=template.replace('GROUP-B1','LOWER').replace('11:09','09:59')
    page.locator('[data-index="99"]').evaluate('(n,html)=>n.insertAdjacentHTML("beforeend",`<div class="block">${html}</div>`)',lower)
    upper=template.replace('GROUP-B1','UPPER')
    page.locator('[data-index="104"]').evaluate('(n,html)=>n.insertAdjacentHTML("beforeend",`<div class="block">${html}</div>`)',upper)
    original_copy=a._copy_key;original_event=a._event;copies=[];records=[];events=[];pending=[False];changed_once=[False]
    selectors={'text':'[data-id="GROUP-A1"] .bubbleContent > .text',
               'author':'[data-id="GROUP-A1"] .bubbleContent > .header .text',
               'clock':'[data-id="GROUP-A1"] .meta--text > .text',
               'day':'[data-index="99"] .capsule'}
    originals={name:page.locator(selector).inner_html() for name,selector in selectors.items()}
    def copy(node):
        key=original_copy(node);copies.append(key.source_message_id)
        if key.source_message_id=='GROUP-A1' and (persistent or not changed_once[0]):
            pending[0]=True;changed_once[0]=True
            value={'day':'2026-11-14','text':'1311GOJMOI9 Changed own text',
                   'author':'OTHER-OWN-AUTHOR','clock':'10:03'}[changed]
            page.locator(selectors[changed]).evaluate('(n,text)=>n.textContent=text',value)
        return key
    def event(stage,**kw):
        events.append(dict(stage=stage,**kw))
        # Model completion of pending rendering before the NEW enumeration.
        if stage=='read_window' and pending[0]:
            page.locator(selectors[changed]).evaluate('(n,html)=>n.innerHTML=html',originals[changed]);pending[0]=False
        return original_event(stage,**kw)
    a._copy_key=copy;a._event=event;values=[];batches=[]
    try:
        for batch in read_observed(a,b,record=records.append):batches.append(batch);values.extend(batch.observations)
    except ExperimentError as error:
        assert persistent and str(error)=='window_changed_during_reading'
    if persistent:
        assert not values and not any(batch.checked for batch in batches)
        assert copies.count('GROUP-A1')==4
        assert not any(r['stage']=='observed_window' for r in records)
    else:
        assert any(batch.checked for batch in batches)
        # Further owner copies for continuation-author evidence remain valid.
        assert copies[:4]==['LOWER','GROUP-A1','LOWER','GROUP-A1']
        assert {o.key.source_message_id for o in values}=={'GROUP-A1','GROUP-A2','GROUP-A3','GROUP-B1'}
        first=next(o for o in values if o.key.source_message_id=='GROUP-A1')
        assert first.text.value=='1311GOJMOI1 Synthetic loading observation'
        assert first.author.name=='AUTHOR-A' and first.message_time.value=='2026-11-13T10:02'
    mismatches=[e for e in events if e['stage']=='copy_reading_changed']
    assert mismatches
    if changed=='day':assert mismatches[0]['day_before']!=mismatches[0]['day_after']
    else:assert mismatches[0][changed+'_changed']
    assert sum(e['stage']=='read_window_rescan' for e in events)==(3 if persistent else 1)


def test_confirm_guard_still_raises_without_observed_window_recovery(page,tmp_path):
    a,b=prepare(page,tmp_path);node=page.locator('[data-id="GROUP-A1"]').element_handle()
    try:
        day=a._day_for(node);fields=a._fields(node,day=day,day_raw='2026-11-13')
        page.locator('[data-id="GROUP-A1"] .bubbleContent > .text').evaluate('n=>n.textContent="Changed"')
        with pytest.raises(UITargetLost):a._confirm_message_reading(node,None,fields,day,'2026-11-13')
    finally:node.dispose()


def test_legacy_or_incomplete_proof_hooks_cannot_enable_window_reread(page,tmp_path):
    from tests.test_grouped_refresh_author import consume
    a,b=prepare(page,tmp_path);a.window_committer=lambda *args:None
    assert a.window_observer is None
    original=a._copy_key;calls=[]
    def copy(node):
        key=original(node)
        calls.append(key)
        page.locator('[data-id="GROUP-A1"] .bubbleContent > .text').evaluate('(n,text)=>n.textContent=text','Changed '+str(len(calls)))
        return key
    a._copy_key=copy
    with pytest.raises(UITargetLost):consume(a,b)
