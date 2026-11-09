"""Reader/lookup/Store share semantic text; existing dynamic UI mechanisms."""
from dataclasses import asdict
from pathlib import Path
import json
import pytest
from tests.test_addressed_history import seeded,setup,scenario
from max_logistics_collector import addressed_history as addressed,full_history as full

@pytest.mark.parametrize('edit',[None,'text','emoji'])
def test_delayed_emoji_shared_reader_comparison_save_and_reopen(seeded,monkeypatch,edit):
 root,sha,state,plan,before,keys=seeded;native_session=full.browser_session
 from contextlib import contextmanager
 @contextmanager
 def emoji_session(*args,**kwargs):
  with native_session(*args,**kwargs) as page:
   page.context.add_init_script(r"""document.addEventListener('DOMContentLoaded',()=>{
    const c=document.querySelectorAll('.history .messageWrapper')[0];
    const t=c.querySelector('.bubbleContent > .text');
    t.style.whiteSpace='pre-wrap';
    t.innerHTML='Reply own body<span class="emoji" data-lexical-emoji="😀"><span class="placeholder"></span></span>';
    const clock=c.querySelector('.meta > .text');
    clock.style.whiteSpace='pre-wrap';clock.textContent='ред.\n09:01';
   });""")
   page.reload();yield page
 monkeypatch.setattr(full,'browser_session',emoji_session)
 native=addressed.AddressedAdapter._copy_key;rendered=[]
 def copying(self,node):
  if node.get_attribute('data-key')=='REPLY':
   raw_before=node.evaluate('(n,s)=>n.querySelector(s).innerText',self.contract.text)
   node.evaluate("""n=>{const e=n.querySelector('[data-lexical-emoji]');if(!e.querySelector('img'))e.innerHTML='<img alt="😀"> ';}""")
   raw_after=node.evaluate('(n,s)=>n.querySelector(s).innerText',self.contract.text)
   rendered.append((raw_before,raw_after))
  key=native(self,node)
  if key==keys['REPLY'] and edit:
   node.evaluate("""(n,k)=>{const t=n.querySelector('.bubbleContent > .text');
    if(k==='text')t.firstChild.nodeValue+='!';else t.querySelector('[data-lexical-emoji]').setAttribute('data-lexical-emoji','😃');}""",edit)
  return key
 monkeypatch.setattr(addressed.AddressedAdapter,'_copy_key',copying)
 report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
 assert report['browser_closed'] and report['reopen_verified']
 if edit:
  assert report['status']=='stopped' and report['error']=='frontier_reading_changed_during_link'
  assert set(after['messages'])==set(before['messages'])
 else:
  assert report['status']=='finished_addressed_unknown' and report['added_messages']==1
  assert after['messages'][keys['REPLY']].current_version.text=='Reply own body😀'
  assert after['messages'][keys['REPLY']].current_version.message_time_raw=='ред.\n09:01'
  assert ('Reply own body','Reply own body ') in rendered
  original_versions=after['versions'];plan['expected_before']=3
  plan['candidates'].append({'key':asdict(keys['REPLY']),'legacy_ref':'fixture-repeat-only'})
  repeated,again=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
  assert repeated['reopen_verified'] and repeated['added_messages']==0 and repeated['observation_results']=={'no_change':5}
  assert repeated['candidate_checks'][-1]['status']=='confirmed_current_message'
  assert again['versions']==original_versions
