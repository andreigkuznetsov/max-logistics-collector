"""Observed own-menu structure plus synthetic safety transitions; no real MAX."""
from pathlib import Path
from dataclasses import replace
import pytest
from tests.test_ui_recovery import setup,scenario,local,install
from max_logistics_collector.ui_recovery import UIUnsafe,UITargetLost


def owned_menu(adapter,mode='normal'):
    install(adapter);adapter.contract=replace(adapter.contract,timeout_ms=5000)
    markup=(Path(__file__).parent/'fixtures/owned_copy_popover.html').read_text(encoding='utf-8')
    adapter.page.evaluate(r"""({markup,mode})=>{
      window.copyItemInputs=0;window.ownedDialogCloses=0;
      const card=document.querySelectorAll('.history .messageWrapper')[1];
      const trigger=card.querySelector('.messageControls button:not([aria-label])');
      trigger.setAttribute('aria-haspopup','dialog');trigger.setAttribute('aria-controls','');trigger.setAttribute('aria-expanded','false');
      // The selected trigger owns the popup effect after native capture.
      trigger.onclick=e=>{
        window.sourceInputs++;
        const box=document.createElement('div');box.innerHTML=markup;
        const dialog=box.firstElementChild;document.body.append(dialog);dialog.showPopover();
        trigger.setAttribute('aria-controls',mode==='wrong_id'?'unrelated-id':dialog.id);trigger.setAttribute('aria-expanded','true');
        const item=dialog.querySelector('[role=menuitem]');
        if(mode==='missing_item')item.querySelector('.title').textContent='Unavailable action';
        item.onclick=async()=>{
          window.copyItemInputs++;
          await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/SOURCE');
          if(mode!=='keep_open'){dialog.hidePopover();dialog.remove();trigger.setAttribute('aria-controls','');trigger.setAttribute('aria-expanded','false');}
          if(mode==='foreign_after_copy'){const d=document.createElement('div');d.role='dialog';d.textContent='Unrelated prompt';document.body.append(d);}
        };
        if(mode==='extra_menu'){const d=document.createElement('div');d.role='menu';d.textContent='Unrelated menu';document.body.append(d);}
        if(mode==='extra_dialog'){const d=document.createElement('div');d.role='dialog';d.textContent='Unrelated prompt';document.body.append(d);}
        if(mode==='auth'){const n=document.createElement('input');n.type='password';document.body.append(n);}
        if(mode==='draft')document.querySelector('[data-lexical-editor]').textContent='USER DRAFT';
        if(mode==='target_lost')card.replaceWith(card.cloneNode(true));
      };
      document.addEventListener('keydown',e=>{
        if(e.key==='Escape')for(const d of document.querySelectorAll('[role=dialog][popover=manual]')){
          window.ownedDialogCloses++;d.hidePopover();d.remove();trigger.setAttribute('aria-controls','');trigger.setAttribute('aria-expanded','false');
        }
      });
    }""",{'markup':markup,'mode':mode})


def copy_source(adapter):
    node=adapter.page.locator('.history .messageWrapper').nth(1).element_handle()
    try:return adapter._copy_key(node)
    finally:node.dispose()


def test_own_dialog_matches_trigger_and_copy_keeps_fresh_identity(setup):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a)
        assert copy_source(a).source_message_id=='SOURCE'
        assert a.page.evaluate('window.sourceInputs')==1
        assert a.page.evaluate('window.copyItemInputs')==1
        assert a.page.locator('[role=dialog]').count()==0
        from max_logistics_collector.reply_author import ReplyAuthorResolver
        ReplyAuthorResolver(a).safe()


@pytest.mark.parametrize('mode,error',[
    ('wrong_id','foreign_dialog'),('extra_dialog','foreign_dialog'),('extra_menu','foreign_dialog'),
    ('auth','manual_auth'),('draft','user_editor_content'),
    ('target_lost','copy_link_target'),('foreign_after_copy','foreign_dialog')])
def test_ownership_permission_never_hides_other_safety_failures(setup,mode,error):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a,mode)
        with pytest.raises(Exception,match=error):copy_source(a)
        assert a.page.evaluate('window.sourceInputs')==1
        assert a.page.evaluate('window.copyItemInputs')==(1 if mode=='foreign_after_copy' else 0)
        assert a.page.evaluate('window.ownedDialogCloses')==0


@pytest.mark.parametrize('change',['dialog_clone','trigger_clone','aria_changed'])
def test_owned_binding_cannot_be_replaced_by_matching_objects(setup,monkeypatch,change):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);original=a._event;changed=[]
        def event(stage,**values):
            if stage=='copy_action_visible' and not changed:
                changed.append(True)
                a.page.evaluate(r"""change=>{
                  const d=document.querySelector('[role=dialog]');
                  const t=document.querySelectorAll('.history .messageWrapper')[1].querySelector('.messageControls button:not([aria-label])');
                  if(change==='dialog_clone'){const clone=d.cloneNode(true);d.hidePopover();d.replaceWith(clone);clone.showPopover();}
                  if(change==='trigger_clone')t.replaceWith(t.cloneNode(true));
                  if(change==='aria_changed')t.setAttribute('aria-controls','unrelated-id');
                }""",change)
            return original(stage,**values)
        monkeypatch.setattr(a,'_event',event)
        with pytest.raises(UIUnsafe,match='copy_dialog_ownership_lost'):copy_source(a)
        assert changed and a.page.evaluate('window.copyItemInputs')==0
        assert a.page.evaluate('window.ownedDialogCloses')==0


def test_preexisting_dialog_cannot_be_adopted_without_current_native_input(setup):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a)
        a.page.evaluate("()=>{const d=document.createElement('div');d.role='dialog';d.textContent='Preexisting prompt';document.body.append(d);}")
        with pytest.raises(RuntimeError,match='foreign_dialog'):copy_source(a)
        assert a.page.evaluate('window.sourceInputs')==0 and a.page.evaluate('window.copyItemInputs')==0


def test_successful_copy_closes_only_its_owned_popover_if_left_open(setup):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a,'keep_open')
        assert copy_source(a).source_message_id=='SOURCE'
        assert a.page.evaluate('window.copyItemInputs')==1
        assert a.page.evaluate('window.ownedDialogCloses')==1
        assert a.page.locator('[role=dialog]').count()==0


def test_native_controls_effect_timeout_resumes_the_same_owned_dialog(setup,monkeypatch):
    from playwright.sync_api import Locator,TimeoutError
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);original=Locator.click;raised=[]
        def click(self,*args,**kwargs):
            control=self.evaluate('n=>n.matches(".messageControls button:not([aria-label])")')
            value=original(self,*args,**kwargs)
            if control and not raised:raised.append(True);raise TimeoutError('after actual owned-menu input')
            return value
        monkeypatch.setattr(Locator,'click',click)
        assert copy_source(a).source_message_id=='SOURCE'
        assert raised and a.page.evaluate('window.sourceInputs')==1
        assert a.page.evaluate('window.copyItemInputs')==1


def test_missing_copy_item_closes_owned_dialog_then_next_message_succeeds(setup):
    from max_logistics_collector.ui_recovery import UIExhausted
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a,'missing_item')
        with pytest.raises(UIExhausted,match='copy_link'):copy_source(a)
        assert a.page.evaluate('window.sourceInputs')==3
        assert a.page.evaluate('window.copyItemInputs')==0
        assert a.page.locator('[role=dialog]').count()==0
        node=a.page.locator('.history .messageWrapper').nth(0).element_handle()
        try:key=a._copy_key(node)
        finally:node.dispose()
        assert key.source_message_id=='REPLY'


def test_matching_dialog_after_pre_native_timeout_is_not_adopted(setup,monkeypatch):
    from playwright.sync_api import Locator,TimeoutError
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);original=Locator.click
        markup=(Path(__file__).parent/'fixtures/owned_copy_popover.html').read_text(encoding='utf-8')
        def click(self,*args,**kwargs):
            if self.evaluate('n=>n.matches(".messageControls button:not([aria-label])")'):
                a.page.evaluate("""markup=>{
                  const box=document.createElement('div');box.innerHTML=markup;
                  const d=box.firstElementChild;document.body.append(d);d.showPopover();
                  const t=document.querySelectorAll('.history .messageWrapper')[1].querySelector('.messageControls button:not([aria-label])');
                  t.setAttribute('aria-controls',d.id);t.setAttribute('aria-expanded','true');
                }""",markup)
                raise TimeoutError('before any native input')
            return original(self,*args,**kwargs)
        monkeypatch.setattr(Locator,'click',click)
        with pytest.raises(UIUnsafe,match='copy_native_input_state_unconfirmed'):copy_source(a)
        assert a.page.evaluate('window.sourceInputs')==0 and a.page.evaluate('window.copyItemInputs')==0
        assert a.page.evaluate('window.ownedDialogCloses')==0
        assert a.page.locator('[role=dialog]').count()==1


def test_same_copy_label_in_message_does_not_escape_owned_menu(setup):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a)
        label='\u0421\u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u0441\u0441\u044b\u043b\u043a\u0443 \u043d\u0430 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435'
        a.page.locator('.history .messageWrapper').nth(2).locator('.bubble > .bubbleContent > .text').evaluate('(n,s)=>n.textContent=s',label)
        assert copy_source(a).source_message_id=='SOURCE'
        assert a.page.evaluate('window.copyItemInputs')==1
        assert a.page.evaluate('window.sourceInputs')==1


def test_popover_without_completed_native_witness_is_not_owned(setup):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a)
        a.page.evaluate("""()=>{
          const trigger=document.querySelectorAll('.history .messageWrapper')[1].querySelector('.messageControls button:not([aria-label])');
          document.addEventListener('click',e=>{
            if(trigger.contains(e.target)){e.stopImmediatePropagation();trigger.onclick(e);}
          },true);
        }""")
        with pytest.raises(Exception,match='foreign_dialog|copy_native_input_state_unconfirmed'):copy_source(a)
        assert a.page.evaluate('window.copyItemInputs')==0
        assert a.page.evaluate('window.sourceInputs')==1
        assert a.page.evaluate('window.ownedDialogCloses')==0
