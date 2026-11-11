"""Saved real preview shapes; additional synthetic input/state failures."""
from pathlib import Path
from dataclasses import replace
import json
import pytest
from tests.test_copy_dialog import setup, scenario, local
from tests.test_ui_recovery import install
from max_logistics_collector.history_reply import inspect_quote, confirm_relation
from max_logistics_collector.storage import MessageKey

FIXTURE=json.loads((Path(__file__).parent/'fixtures/history_quote_variants.json').read_text(encoding='utf8'))
VARIANTS=['author_photo','forward_photo','forward_text']
KEY=MessageKey('max','max_link','TEST-CHAT','REPLY')


def mount(a, variant):
    a.page.evaluate("""tree=>{
      const build=v=>{if('text' in v)return document.createTextNode(v.text);
        const n=document.createElement(v.tag);for(const [k,w] of Object.entries(v.attrs))n.setAttribute(k,w);
        for(const c of v.children)n.append(build(c));return n;};
      const replacement=build(tree);
      const previous=document.querySelector('.history .link'),click=previous.querySelector('button.mark').onclick;
      previous.replaceWith(replacement);
      replacement.querySelector('button.mark').onclick=click;
      window.profileInputs=0;
      for(const n of replacement.querySelectorAll('[aria-label="Открыть профиль"]'))n.onclick=e=>{
        window.profileInputs++;e.stopPropagation();
      };
    }""", FIXTURE[variant])


@pytest.mark.parametrize('variant',VARIANTS)
def test_saved_variant_native_transition_and_fresh_source_key(setup,variant):
    with local(setup,recovery=True) as (a,*rest):
        install(a);a.contract=replace(a.contract,timeout_ms=30000)
        mount(a,variant);saved={}
        result=confirm_relation(a,KEY,'Reply own body',guard=lambda:None,save=saved.__setitem__)
        assert result['state']=='confirmed' and result['source'].source_message_id=='SOURCE'
        quote=saved['history-quote.json']
        assert quote['state']=='quote_present' and quote['quote_variant']==variant
        assert (quote['quote_text'] is None)==variant.endswith('photo')
        assert (quote['quote_author'] is None)==variant.startswith('forward')
        assert a.page.evaluate('window.profileInputs')==0
        assert a.page.evaluate('window.quoteClicks')==1
        evidence=[v for n,v in saved.items() if n.startswith('quote-input-')]
        assert len(evidence)==1 and evidence[0]['native_completed']
        assert all(e['trusted'] and e['safe'] and e['inside_quote'] for e in evidence[0]['events'])


@pytest.mark.parametrize('change',[
    'duplicate_header','duplicate_payload','empty_button','unknown_payload',
    'duplicate_forward_profile','duplicate_image','unknown_child','missing_forward_profile',
    'different_profile_label','unknown_forward_child','unknown_attachment_child','unknown_image_child'])
def test_unsupported_or_ambiguous_preview_never_selects_first(setup,change):
    with local(setup,recovery=True) as (a,*rest):
        mount(a,'forward_photo')
        a.page.evaluate("""change=>{
          const q=document.querySelector('.history .link > button.mark');
          if(change==='duplicate_header')q.append(q.querySelector('.forward').cloneNode(true));
          if(change==='duplicate_payload')q.append(q.querySelector('.attach').cloneNode(true));
          if(change==='empty_button')q.replaceChildren();
          if(change==='unknown_payload')q.querySelector('.attach').className='unsupported';
          if(change==='duplicate_forward_profile'){const n=q.querySelector('button.author');n.parentElement.append(n.cloneNode(true));}
          if(change==='duplicate_image'){const n=q.querySelector('img');n.parentElement.append(n.cloneNode(true));}
          if(change==='unknown_child')q.append(document.createElement('aside'));
          if(change==='missing_forward_profile')q.querySelector('button.author').remove();
          if(change==='different_profile_label'){const n=q.querySelector('button.author').cloneNode(true);n.setAttribute('aria-label','Other action');q.querySelector('.forward > .mark').append(n);}
          if(change==='unknown_forward_child')q.querySelector('.forward').append(document.createElement('aside'));
          if(change==='unknown_attachment_child')q.querySelector('.attach').append(document.createElement('aside'));
          if(change==='unknown_image_child')q.querySelector('.image-placeholder').append(document.createElement('aside'));
        }""",change)
        result=inspect_quote(a.page.locator('.history .messageWrapper').nth(0))
        assert result['state']=='unresolved' and result['reason']=='quote_fields_not_unique'
        assert a.page.evaluate('window.quoteClicks||0')==0
        assert a.page.evaluate('window.profileInputs')==0
