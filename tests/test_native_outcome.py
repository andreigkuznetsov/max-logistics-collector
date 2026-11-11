"""Synthetic regressions derived from the independent audit84 probes."""
import json
import pytest
from tests.test_quote_input import page,tree,fake
from max_logistics_collector.quote_input import click_quote
from max_logistics_collector.ui_recovery import run_ui,UIUnsafe

def test_unwitnessed_timeout_after_native_quote_does_not_replay(page,monkeypatch):
    from playwright.sync_api import ElementHandle,TimeoutError
    button=tree(page);a=fake(page);records={};calls=[]
    page.evaluate("""()=>{window.unwitnessedQuoteInputs=0;
      for(const type of ['pointerdown','pointerup','click'])document.addEventListener(type,e=>{
        if(e.target.closest('button.mark')){if(type==='click')window.unwitnessedQuoteInputs++;e.preventDefault();e.stopImmediatePropagation();}
      },true);
    }""")
    original=ElementHandle.click
    def uncertain(self,*args,**kwargs):
        calls.append(1)
        original(self,*args,**kwargs)
        raise TimeoutError('transport timeout after actual native cycle')
    monkeypatch.setattr(ElementHandle,'click',uncertain)
    caught=None
    try:
        run_ui(a,'quote_transition',lambda:click_quote(a,button,guard=lambda:None,save=records.__setitem__),lambda wait:None)
    except Exception as error:caught=error
    finally:button.dispose()
    observed=page.evaluate('window.unwitnessedQuoteInputs')
    print(json.dumps({'calls':len(calls),'actual_native_cycles':observed,'error':str(caught),'records':[{k:r[k] for k in ('events','native_completed')} for r in records.values()]}))
    assert len(calls)==1 and observed==1, 'Unwitnessed native result was replayed'
    assert isinstance(caught,UIUnsafe)

from tests.test_ui_recovery import setup,scenario,local,install
from max_logistics_collector.history_reply import confirm_relation
from max_logistics_collector.storage import MessageKey

def test_full_relation_unwitnessed_timeout_after_native_quote_stops(setup,monkeypatch):
    from playwright.sync_api import ElementHandle,TimeoutError
    with local(setup,recovery=True) as (a,*rest):
        install(a,quote_fail=True);calls=[];original=ElementHandle.click
        a.page.evaluate("""()=>{window.unwitnessedQuoteInputs=0;
          for(const type of ['pointerdown','pointerup','click'])document.addEventListener(type,e=>{
            if(e.target.closest('.history button.mark')){if(type==='click')window.unwitnessedQuoteInputs++;e.preventDefault();e.stopImmediatePropagation();}
          },true);
        }""")
        def uncertain(self,*args,**kwargs):
            quote=self.evaluate('n=>n.matches(".history button.mark")')
            result=original(self,*args,**kwargs)
            if quote:calls.append(1);raise TimeoutError('transport timeout after actual native cycle')
            return result
        monkeypatch.setattr(ElementHandle,'click',uncertain)
        result=None;caught=None;records={}
        try:result=confirm_relation(a,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:None,save=records.__setitem__)
        except Exception as error:caught=error
        observed=a.page.evaluate('window.unwitnessedQuoteInputs')
        print(json.dumps({'full_relation_result':result,'error':str(caught),'calls':len(calls),'actual_native_cycles':observed,'quote_proofs':[v['native_completed'] for k,v in records.items() if k.startswith('quote-input-')]}))
        assert len(calls)==1 and observed==1
        assert isinstance(caught,UIUnsafe)

def test_copy_item_unwitnessed_timeout_stops_after_one_input(setup,monkeypatch):
    from playwright.sync_api import Locator,TimeoutError
    import tests.test_copy_dialog as d
    with local(setup,recovery=True) as (a,*rest):
        install(a);calls=[];original=Locator.click
        a.page.evaluate("""()=>{window.unwitnessedCopyInputs=0;
          for(const type of ['pointerdown','pointerup','click'])document.addEventListener(type,e=>{
            if(e.target.closest('[role=menu]')){if(type==='click')window.unwitnessedCopyInputs++;e.preventDefault();e.stopImmediatePropagation();}
          },true);
        }""")
        def uncertain(self,*args,**kwargs):
            copy=self.inner_text()=='Скопировать ссылку на сообщение'
            result=original(self,*args,**kwargs)
            if copy:calls.append(1);raise TimeoutError('transport timeout after actual copy-item cycle')
            return result
        monkeypatch.setattr(Locator,'click',uncertain)
        caught=None
        try:d.copy_source(a)
        except Exception as error:caught=error
        observed=a.page.evaluate('window.unwitnessedCopyInputs')
        print(json.dumps({'copy_item_error':str(caught),'calls':len(calls),'actual_native_cycles':observed,'sourceInputs':a.page.evaluate('window.sourceInputs')}))
        assert len(calls)==1 and observed==1
        assert isinstance(caught,UIUnsafe)

def test_reply_open_unwitnessed_timeout_stops_after_one_input(setup,monkeypatch):
    from playwright.sync_api import ElementHandle,TimeoutError
    from max_logistics_collector.reply_author import ReplyAuthorResolver
    with local(setup,recovery=True) as (a,*rest):
        install(a);calls=[];original=ElementHandle.click
        a.page.evaluate("""()=>{window.unwitnessedReplyInputs=0;
          document.querySelector('[data-key=SOURCE] .bubbleContent > .header')?.remove();
          for(const type of ['pointerdown','pointerup','click'])document.addEventListener(type,e=>{
            if(e.target.closest('.messageControls button[aria-label]')){if(type==='click')window.unwitnessedReplyInputs++;e.preventDefault();e.stopImmediatePropagation();}
          },true);
        }""")
        def uncertain(self,*args,**kwargs):
            reply=self.evaluate('n=>n.matches(".messageControls button[aria-label]")')
            result=original(self,*args,**kwargs)
            if reply:calls.append(1);raise TimeoutError('transport timeout after actual Reply cycle')
            return result
        monkeypatch.setattr(ElementHandle,'click',uncertain)
        caught=None;result=None
        try:result=ReplyAuthorResolver(a).resolve(MessageKey('max','max_link','TEST-CHAT','SOURCE'),'Forwarded own body')
        except Exception as error:caught=error
        observed=a.page.evaluate('window.unwitnessedReplyInputs')
        print(json.dumps({'reply_open_error':str(caught),'result':str(result),'calls':len(calls),'actual_native_cycles':observed}))
        assert len(calls)==1 and observed==1
        assert isinstance(caught,UIUnsafe)

def test_final_partial_reply_input_stops_globally(setup,monkeypatch):
    from playwright.sync_api import ElementHandle,TimeoutError
    from max_logistics_collector.reply_author import ReplyAuthorResolver
    with local(setup,recovery=True) as (a,*rest):
        install(a);calls=[];original=ElementHandle.click
        a.page.evaluate("""()=>{document.querySelector('[data-key=SOURCE] .bubbleContent > .header')?.remove();
          document.querySelector('[data-key=SOURCE] .messageControls button[aria-label]').onclick=()=>window.replyInputs++;
        }""")
        def partial(self,*args,**kwargs):
            reply=self.evaluate('n=>n.matches(".messageControls button[aria-label]")')
            if reply:
                calls.append(1)
                if len(calls)==3:
                    self.hover();a.page.mouse.down();raise TimeoutError('third Reply pointerdown; completion unknown')
            return original(self,*args,**kwargs)
        monkeypatch.setattr(ElementHandle,'click',partial)
        caught=None;result=None
        try:result=ReplyAuthorResolver(a).resolve(MessageKey('max','max_link','TEST-CHAT','SOURCE'),'Forwarded own body')
        except Exception as error:caught=error
        print(json.dumps({'final_partial_reply_error':str(caught),'result':str(result),'calls':len(calls),'completed_reply_inputs':a.page.evaluate('window.replyInputs')}))
        assert len(calls)==3
        assert isinstance(caught,UIUnsafe)
        notes=[note for note in caught.__notes__ if note.startswith('native_input_last_attempt: ')]
        last=json.loads(notes[0].split(': ',1)[1])
        assert last['api_invoked'] and last['events']==['pointerdown'] and not last['completed']


@pytest.mark.parametrize('binding',['copy_item','chat_row','close_button'])
def test_shared_evidence_stops_hidden_native_cycle(page,monkeypatch,binding):
    from playwright.sync_api import ElementHandle,TimeoutError
    from max_logistics_collector.ui_recovery import InputEvidence
    page.set_content('<div id="panel"><button id="input" class="close">Control</button></div>')
    page.evaluate("""()=>{window.cycles=0;for(const t of ['pointerdown','pointerup','click'])
      document.addEventListener(t,e=>{if(e.target.closest('#input')){
        if(t==='click')window.cycles++;e.stopImmediatePropagation();e.preventDefault();}},true);}""")
    root=page.locator('#panel' if binding=='close_button' else '#input').element_handle()
    button=page.locator('#input').element_handle()
    evidence=InputEvidence(root,'.close' if binding=='close_button' else '*' if binding=='copy_item' else '#input')
    original=ElementHandle.click
    def uncertain(self,*args,**kwargs):
        original(self,*args,**kwargs);raise TimeoutError('actual native cycle, missing capture')
    monkeypatch.setattr(ElementHandle,'click',uncertain)
    try:
        evidence.begin()
        with pytest.raises(UIUnsafe,match='native_input_completion_unconfirmed'):
            evidence.click(button,timeout=1000)
        assert not evidence.confirmed() and page.evaluate('window.cycles')==1
        with pytest.raises(UIUnsafe):evidence.close()
    finally:button.dispose();root.dispose()


def test_untrusted_completion_does_not_prove_native_effect(page,monkeypatch):
    from playwright.sync_api import ElementHandle
    from max_logistics_collector.ui_recovery import InputEvidence
    page.set_content('<button id="input">Control</button>');node=page.locator('#input').element_handle()
    evidence=InputEvidence(node,'*')
    def untrusted(self,*args,**kwargs):
        for event in ('pointerdown','pointerup','click'):self.dispatch_event(event)
    monkeypatch.setattr(ElementHandle,'click',untrusted)
    try:
        evidence.begin()
        with pytest.raises(UIUnsafe):evidence.click(node,timeout=1000)
        assert not evidence.confirmed()
        with pytest.raises(UIUnsafe):evidence.close()
    finally:node.dispose()


def test_shared_completed_effect_survives_transport_timeout(page,monkeypatch):
    from playwright.sync_api import ElementHandle,TimeoutError
    from max_logistics_collector.ui_recovery import InputEvidence
    page.set_content('<button id="input" onclick="window.cycles++">Control</button>')
    page.evaluate('window.cycles=0');node=page.locator('#input').element_handle();evidence=InputEvidence(node,'*')
    original=ElementHandle.click
    def completed(self,*args,**kwargs):
        original(self,*args,**kwargs);raise TimeoutError('completed owned cycle')
    monkeypatch.setattr(ElementHandle,'click',completed)
    try:
        evidence.begin()
        with pytest.raises(TimeoutError):evidence.click(node,timeout=1000)
        assert evidence.confirmed() and page.evaluate('window.cycles')==1
        evidence.require_retry_safe();evidence.close()
    finally:node.dispose()


@pytest.mark.parametrize('strategy',['controls','context'])
def test_hidden_trigger_timeout_is_not_replayed(setup,monkeypatch,strategy):
    from dataclasses import replace
    from playwright.sync_api import Locator,TimeoutError
    with local(setup,recovery=True) as (a,*rest):
        install(a);original=Locator.click;calls=[]
        if strategy=='context':a.contract=replace(a.contract,menu_button=None,context_target=None,context_media=None)
        a.page.evaluate("""()=>{window.hiddenTriggerCycles=0;
          for(const type of ['pointerdown','pointerup','click','contextmenu'])document.addEventListener(type,e=>{
            if(e.target.closest('[data-key=SOURCE]')){
              if(type==='contextmenu'||(type==='click'&&e.button===0))window.hiddenTriggerCycles++;
              e.preventDefault();e.stopImmediatePropagation();
            }
          },true);
        }""")
        def uncertain(self,*args,**kwargs):
            target=kwargs.get('button')=='right' or self.evaluate('n=>n.matches(".messageControls button:not([aria-label])")')
            result=original(self,*args,**kwargs)
            if target:calls.append(1);raise TimeoutError('actual trigger cycle with hidden capture')
            return result
        monkeypatch.setattr(Locator,'click',uncertain)
        node=a.page.locator('.history .messageWrapper').nth(1).element_handle();caught=None
        try:a._copy_key(node)
        except Exception as error:caught=error
        finally:node.dispose()
        cycles=a.page.evaluate('window.hiddenTriggerCycles')
        print(json.dumps({'strategy':strategy,'calls':len(calls),'actual_native_cycles':cycles,'error':str(caught)}))
        assert calls==[1] and cycles==1
        assert isinstance(caught,UIUnsafe)
