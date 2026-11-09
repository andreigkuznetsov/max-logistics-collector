"""Selected history can appear after header/sidebar; no MAX or real profile."""
from dataclasses import replace
import time
import pytest
from tests.test_copy_dialog import setup,scenario,local
from max_logistics_collector.chat_navigation import ChatNavigator
from max_logistics_collector.history_reply_probe import AuthRequired
from max_logistics_collector.ui_recovery import UIExhausted


def delayed_history(a,mode):
    a.page.context.add_init_script(r"""document.addEventListener('DOMContentLoaded',()=>{
      const aside=document.createElement('aside'),sidebar=document.createElement('div');
      sidebar.className='scrollListScrollable';aside.append(sidebar);document.body.prepend(aside);
      const root=document.querySelector('.history .scrollListScrollable'),parent=root.parentElement;
      if(MODE==='two'||MODE==='hidden_two'){
        const second=root.cloneNode(true);if(MODE==='hidden_two')second.hidden=true;
        parent.append(second);return;
      }
      if(MODE==='ready')return;
      root.remove();
      if(MODE==='delayed'||MODE==='draft')setTimeout(()=>parent.append(root),800);
      if(MODE==='auth')setTimeout(()=>{const n=document.createElement('input');n.type='password';document.body.append(n);},200);
      if(MODE==='draft')setTimeout(()=>{document.querySelector('[data-lexical-editor]').textContent='SYNTHETIC DRAFT';},150);
    });""".replace('MODE',repr(mode)))


def run(a):
    nav=ChatNavigator(a,deadline=time.monotonic()+15)
    nav.open_message('https://max.ru/c/TEST-CHAT/SOURCE','Forwarded own body')
    return nav


@pytest.mark.parametrize('mode',['delayed','ready'])
def test_header_and_sidebar_never_substitute_for_selected_history(setup,mode):
    with local(setup,recovery=True) as (a,*rest):
        a.contract=replace(a.contract,timeout_ms=30000)
        delayed_history(a,mode)
        nav=run(a)
        assert nav.report['message_confirmed'] and nav.report['fresh_message_id']=='SOURCE'
        ready=nav.report['history_readiness']
        assert len(ready)==1 and ready[0]['ready'] and ready[0]['final_count']==1
        assert ready[0]['initial_count']==(0 if mode=='delayed' else 1)
        assert ready[0]['waited']==(mode=='delayed')
        assert a.ui_operations['message_lookup']['attempts']==1


def test_never_ready_consumes_only_shared_three_attempts_and_budget(setup,monkeypatch):
    with local(setup,recovery=True) as (a,*rest):
        a.contract=replace(a.contract,timeout_ms=1500)
        delayed_history(a,'never');calls=[]
        def copy(node):calls.append(1);pytest.fail('no native copy without history')
        monkeypatch.setattr(a,'_copy_key',copy)
        nav=ChatNavigator(a,deadline=time.monotonic()+15)
        with pytest.raises(UIExhausted,match='message_lookup'):
            nav.open_message('https://max.ru/c/TEST-CHAT/SOURCE','Forwarded own body')
        assert calls==[] and a.ui_operations['message_lookup']['attempts']==3
        assert 'history_ready' not in a.ui_operations
        assert len(nav.report['history_readiness'])==3
        assert all(not x['ready'] for x in nav.report['history_readiness'])
        assert not nav.report['message_confirmed']


@pytest.mark.parametrize('mode',['two','hidden_two'])
def test_real_ambiguity_remains_immediate_stop(setup,monkeypatch,mode):
    with local(setup,recovery=True) as (a,*rest):
        delayed_history(a,mode);calls=[]
        monkeypatch.setattr(a,'_copy_key',lambda node:calls.append(1))
        with pytest.raises(Exception,match='timeline_not_unique') as caught:run(a)
        assert caught.value.history_count==2 and calls==[]
        assert a.ui_operations['message_lookup']['attempts']==1


@pytest.mark.parametrize('mode',['auth','draft'])
def test_auth_and_draft_during_readonly_wait_are_not_bypassed(setup,monkeypatch,mode):
    with local(setup,recovery=True) as (a,*rest):
        delayed_history(a,mode);calls=[]
        monkeypatch.setattr(a,'_copy_key',lambda node:calls.append(1))
        if mode=='auth':
            with pytest.raises(AuthRequired):run(a)
        else:
            with pytest.raises(RuntimeError,match='user_editor_content'):run(a)
            assert a.page.locator('[data-lexical-editor]').text_content()=='SYNTHETIC DRAFT'
        assert calls==[] and a.ui_operations.get('message_lookup',{}).get('attempts',0)<=1
