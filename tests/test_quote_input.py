"""Saved anonymized quote tree; synthetic layout/events, never MAX."""
from pathlib import Path
from types import SimpleNamespace
import json,time
import pytest
from tests.test_message_text import page
from tests.test_full_history import setup
from tests.test_history_reply import scenario
from tests.test_preliminary_links import local
from tests.test_ui_recovery import install
from max_logistics_collector.quote_input import click_quote
from max_logistics_collector.ui_recovery import UIFieldUnavailable,UIUnsafe,run_ui
from max_logistics_collector.history_reply import confirm_relation
from max_logistics_collector.storage import MessageKey

TREE=json.loads((Path(__file__).parent/'fixtures/quote-with-mention.json').read_text())
BUILD="""tree=>{const build=v=>{if('text' in v)return document.createTextNode(v.text);
 const n=document.createElement(v.tag);for(const [k,w] of Object.entries(v.attrs))n.setAttribute(k,w);
 for(const c of v.children)n.append(build(c));return n;};return build(tree);} """
STYLE='.mark{display:block;position:relative;width:300px;height:110px;border:2px solid;padding:12px;margin:10px}.mention{position:absolute;left:20px;right:20px;top:30px;height:55px}'


def tree(page,replace=None):
 node=page.evaluate_handle(BUILD,TREE)
 if replace:replace.evaluate('(n,other)=>n.replaceWith(other)',node)
 else:page.locator('body').evaluate('(n,other)=>n.append(other)',node)
 node.dispose();page.add_style_tag(content=STYLE)
 page.evaluate("""()=>{window.mentionInputs=0;window.quoteInputs=0;
  document.querySelector('button.mark').onclick=()=>window.quoteInputs++;
  document.querySelector('button.mention').onclick=()=>window.mentionInputs++;
 }""")
 return page.locator('button.mark').element_handle()


def fake(page):
 return SimpleNamespace(page=page,contract=SimpleNamespace(timeout_ms=3000),deadline=time.monotonic()+15,
  _budget=lambda:3000,_capture_history=lambda *a,**k:None,_event=lambda *a,**k:None)


def test_old_default_center_activates_mention_on_saved_tree(page):
 button=tree(page)
 try:button.click()
 finally:button.dispose()
 assert page.evaluate('window.mentionInputs')==1


def test_native_safe_quote_hit_does_not_activate_nested_mention(page):
 button=tree(page);records={}
 try:click_quote(fake(page),button,guard=lambda:None,save=records.__setitem__)
 finally:button.dispose()
 assert page.evaluate('window.mentionInputs')==0 and page.evaluate('window.quoteInputs')==1
 events=next(iter(records.values()))['events']
 assert {e['event'] for e in events}=={'pointerdown','pointerup','click'}
 assert all(e['safe'] and e['inside_quote'] and not e['target']['mention'] for e in events)
 assert all(e['trusted'] for e in events) and next(iter(records.values()))['native_completed']


def test_incomplete_capture_cannot_confirm_native_input(page):
 button=tree(page);records={}
 page.evaluate("""()=>{for(const t of ['pointerdown','pointerup'])document.addEventListener(t,e=>e.stopImmediatePropagation(),true);}""")
 try:
  with pytest.raises(UIUnsafe):click_quote(fake(page),button,guard=lambda:None,save=records.__setitem__)
 finally:button.dispose()
 value=next(iter(records.values()))
 assert [e['event'] for e in value['events']]==['click'] and not value['native_completed']


def test_untrusted_dom_click_cannot_confirm_native_input(page,monkeypatch):
 from playwright.sync_api import ElementHandle
 button=tree(page);records={}
 monkeypatch.setattr(ElementHandle,'click',lambda self,*a,**k:self.dispatch_event('click'))
 try:
  with pytest.raises(UIUnsafe):click_quote(fake(page),button,guard=lambda:None,save=records.__setitem__)
 finally:button.dispose()
 value=next(iter(records.values()))
 assert value['events'] and not value['native_completed'] and not any(e['trusted'] for e in value['events'])


def test_no_safe_surface_exhausts_three_attempts_without_input(page):
 button=tree(page);page.add_style_tag(content='.mention{inset:0;width:100%;height:100%;box-sizing:border-box}')
 a=fake(page);records={}
 try:
  with pytest.raises(Exception,match='quote_transition_attempts_exhausted') as caught:
   run_ui(a,'quote_transition',lambda:click_quote(a,button,guard=lambda:None,save=records.__setitem__),lambda wait:None)
  assert caught.value.attempts==3
 finally:button.dispose()
 assert len(records)==3 and all(not r['events'] for r in records.values())
 assert page.evaluate('window.mentionInputs')==0 and page.evaluate('window.quoteInputs')==0


def test_repaint_after_hover_does_not_click_replacement(page,monkeypatch):
 from playwright.sync_api import ElementHandle
 button=tree(page);original=ElementHandle.hover;records={}
 def hover(self,*args,**kwargs):
  value=original(self,*args,**kwargs)
  self.evaluate('n=>n.replaceWith(n.cloneNode(true))');return value
 monkeypatch.setattr(ElementHandle,'hover',hover)
 try:
  with pytest.raises(UIFieldUnavailable,match='quote_hit_changed_before_input'):
   click_quote(fake(page),button,guard=lambda:None,save=records.__setitem__)
 finally:button.dispose()
 assert page.evaluate('window.mentionInputs')==0 and all(not r['events'] for r in records.values())


def test_actual_unsafe_native_target_is_recorded_and_rejected(page,monkeypatch):
 from playwright.sync_api import ElementHandle
 button=tree(page);original=ElementHandle.click;records={}
 def bad_hit(self,*args,**kwargs):
  kwargs.pop('position',None) # Adversarial native input; never production logic.
  return original(self,*args,**kwargs)
 monkeypatch.setattr(ElementHandle,'click',bad_hit)
 try:
  with pytest.raises(UIUnsafe):click_quote(fake(page),button,guard=lambda:None,save=records.__setitem__)
 finally:button.dispose()
 events=next(iter(records.values()))['events']
 assert any(not e['safe'] and e['target']['mention'] for e in events)


def test_evidence_failure_does_not_mask_original_fatal_error(page):
 button=tree(page);original=UIUnsafe('original target loss')
 def lost():raise original
 def disk(*a):raise OSError('synthetic disk failure')
 try:
  with pytest.raises(UIUnsafe) as caught:click_quote(fake(page),button,guard=lost,save=disk)
 finally:button.dispose()
 assert caught.value is original and 'synthetic disk failure' in original.__notes__[0]
 assert page.evaluate('window.quoteInputs')==0


def test_cleanup_failure_preserves_actual_native_target_record(page,monkeypatch):
 from playwright.sync_api import JSHandle
 button=tree(page);records={};original=JSHandle.dispose
 def fail(self):raise RuntimeError('synthetic observer disposal failure')
 monkeypatch.setattr(JSHandle,'dispose',fail)
 try:
  with pytest.raises(UIUnsafe):click_quote(fake(page),button,guard=lambda:None,save=records.__setitem__)
 finally:
  monkeypatch.setattr(JSHandle,'dispose',original);button.dispose()
 value=next(iter(records.values()))
 assert value['events'] and value['cleanup_error']=='RuntimeError: synthetic observer disposal failure'
 assert page.evaluate('window.quoteInputs')==1


def test_full_quote_confirmation_uses_safe_hit_and_fresh_source_id(setup):
 with local(setup,recovery=True) as (a,h,s,run,root,p):
  install(a);page=a.page
  old=page.locator('.history .link').nth(0)
  previous=page.evaluate_handle('()=>document.querySelector(".history button.mark").onclick')
  button=tree(page,old)
  try:button.evaluate('(n,fn)=>n.onclick=fn',previous)
  finally:previous.dispose();button.dispose()
  records={}
  result=confirm_relation(a,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:None,save=records.__setitem__)
  assert result['state']=='confirmed' and result['source'].source_message_id=='SOURCE'
  assert page.evaluate('window.mentionInputs')==0
  evidence=[v for k,v in records.items() if k.startswith('quote-input-')]
  assert len(evidence)==1 and all(e['safe'] for e in evidence[0]['events'])


def test_ambiguous_quote_structure_never_clicks_first(setup):
 with local(setup,recovery=True) as (a,h,s,run,root,p):
  install(a);page=a.page
  page.locator('.history .link').nth(0).evaluate('n=>n.after(n.cloneNode(true))')
  reading=confirm_relation(a,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:None)
  assert reading['state']=='unresolved'


def test_foreign_chat_after_native_quote_is_not_accepted(setup):
 with local(setup,recovery=True) as (a,h,s,run,root,p):
  install(a)
  a.page.evaluate('''()=>{const q=document.querySelector('.history button.mark'),old=q.onclick;
   q.onclick=()=>{old();document.querySelector('span.title .name .text').textContent='OTHER CHAT';};}''')
  with pytest.raises(Exception,match='reply_target_chat_changed'):
   confirm_relation(a,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:None)


def test_synthetic_effect_during_hover_does_not_replace_native_proof(setup,monkeypatch):
 from playwright.sync_api import ElementHandle,TimeoutError
 with local(setup,recovery=True) as (a,h,s,run,root,p):
  install(a);hover=ElementHandle.hover;click=ElementHandle.click
  def effect(self,*args,**kwargs):
   result=hover(self,*args,**kwargs)
   if self.evaluate('n=>n.matches("button.mark")'):self.dispatch_event('click')
   return result
  def no_native(self,*args,**kwargs):
   if self.evaluate('n=>n.matches("button.mark")'):raise TimeoutError('before native quote input')
   return click(self,*args,**kwargs)
  monkeypatch.setattr(ElementHandle,'hover',effect);monkeypatch.setattr(ElementHandle,'click',no_native)
  with pytest.raises(UIUnsafe,match='quote_destination_not_owned_native_input'):
   confirm_relation(a,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:None)
