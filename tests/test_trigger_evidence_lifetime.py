"""Independent PR64 fixed-head probes; author source remains frozen."""
import json
import pytest
from tests.test_ui_recovery import setup, scenario, local, install

@pytest.mark.parametrize('strategy',['controls','context'])
def test_trigger_witness_is_released_after_success(setup,monkeypatch,strategy):
    from dataclasses import replace
    with local(setup,recovery=True) as (a,*_):
        install(a)
        if strategy=='context':
            a.contract=replace(a.contract,menu_button=None,context_target=None,context_media=None)
            a.page.evaluate("""()=>{document.querySelector('[data-key=SOURCE]').addEventListener('contextmenu',e=>{e.preventDefault();document.querySelector('[data-key=SOURCE] .messageControls button:not([aria-label])').click();});}""")
        a.page.evaluate("""()=>{const add=document.addEventListener.bind(document),remove=document.removeEventListener.bind(document);window.reviewListeners=new Map();for(const t of ['pointerdown','pointerup','click'])window.reviewListeners.set(t,new Set());document.addEventListener=(t,f,o)=>{window.reviewListeners.get(t)?.add(f);return add(t,f,o);};document.removeEventListener=(t,f,o)=>{window.reviewListeners.get(t)?.delete(f);return remove(t,f,o);};}""")
        node=a.page.locator('[data-key=SOURCE]').element_handle();observed=[]
        try:
            for _ in range(3):
                assert a._copy_key(node).source_message_id=='SOURCE'
                observed.append(a.page.evaluate('Object.fromEntries([...window.reviewListeners].map(([t,s])=>[t,s.size]))'))
        finally:node.dispose()
        print(json.dumps({'strategy':strategy,'active_document_listeners_after_each_success':observed}))
        assert observed==[{'pointerdown':0,'pointerup':0,'click':0}]*3



@pytest.mark.parametrize('primary_failure',[False,True])
def test_all_copy_cleanup_runs_after_secondary_witness_failure(setup,monkeypatch,primary_failure):
    from max_logistics_collector.ui_recovery import InputEvidence,UIUnsafe
    from max_logistics_collector.storage import StorageError
    with local(setup,recovery=True) as (a,*_):
        install(a)
        a.page.evaluate("""()=>{const add=document.addEventListener.bind(document),remove=document.removeEventListener.bind(document);window.reviewListeners=new Map();for(const t of ['pointerdown','pointerup','click'])window.reviewListeners.set(t,new Set());document.addEventListener=(t,f,o)=>{window.reviewListeners.get(t)?.add(f);return add(t,f,o);};document.removeEventListener=(t,f,o)=>{window.reviewListeners.get(t)?.delete(f);return remove(t,f,o);};}""")
        closed=[];native=InputEvidence.close;primary=StorageError('uncertain primary after fresh key')
        def close(evidence):
            native(evidence);closed.append(1)
            if len(closed)==1:raise RuntimeError('secondary trigger close')
        monkeypatch.setattr(InputEvidence,'close',close)
        if primary_failure:
            def copied(*args):raise primary
            monkeypatch.setattr(a.link_handler,'copied',copied)
        node=a.page.locator('[data-key=SOURCE]').element_handle()
        try:
            with pytest.raises(StorageError if primary_failure else UIUnsafe) as caught:a._copy_key(node)
        finally:node.dispose()
        if primary_failure:assert caught.value is primary and any('copy_cleanup_failed: trigger_input' in n for n in primary.__notes__)
        else:assert str(caught.value)=='copy_cleanup_unconfirmed'
        assert len(closed)==2
        assert a.page.evaluate('Object.fromEntries([...window.reviewListeners].map(([t,s])=>[t,s.size]))')=={'pointerdown':0,'pointerup':0,'click':0}
        assert a.page.locator('[data-e1-copy-target]').count()==0
        assert a.page.evaluate('window.sourceInputs')==1
