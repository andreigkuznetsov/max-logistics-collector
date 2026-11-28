"""Observed file card, own caption vs filename, native owned controls only."""
from dataclasses import replace
from pathlib import Path
import pytest
from tests.test_refresh_diagnostic import page
from tests.test_partial_card_reading import FILE_PREVIEW
from tests.test_grouped_refresh_author import prepare,consume
from max_logistics_collector.own_text_check import own_reading
from max_logistics_collector.ui_recovery import UIFieldUnavailable,UIExhausted
from max_logistics_collector.refresh_process import outcome

FILE=(Path(__file__).parent/'fixtures/file_attachment.html').read_text(encoding='utf8')


@pytest.mark.parametrize('file_markup',[FILE,FILE_PREVIEW], ids=['glyph','image-preview'])
@pytest.mark.parametrize('caption',[False,True])
def test_file_message_via_owned_menu_keeps_empty_or_own_caption_without_file_click(page,tmp_path,caption,file_markup):
    a,b=prepare(page,tmp_path);body=page.locator('[data-id="GROUP-B1"] .bubbleContent')
    if not caption:body.locator(':scope > .text').evaluate('n=>n.remove()')
    body.evaluate('(n,html)=>n.insertAdjacentHTML("afterbegin",html)',file_markup)
    page.evaluate('''()=>{
      window.fileClicks=0;window.fileControlClicks=0;
      document.querySelector('.attaches > .container').addEventListener('click',()=>window.fileClicks++);
      for(const card of document.querySelectorAll('.messageWrapper')){
        const b=document.createElement('button');b.className='menu-trigger';b.textContent='Menu';
        b.onclick=()=>{window.fileControlClicks++;window.copyCalls++;
          const menu=document.createElement('div');menu.setAttribute('role','menu');
          const item=document.createElement('button');item.setAttribute('role','menuitem');item.textContent='Скопировать ссылку на сообщение';
          item.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/SYNTHETIC-CHAT-V1/'+card.dataset.id);menu.remove();};
          menu.append(item);document.body.append(menu);};card.append(b);
      }
    }''')
    a.contract=replace(a.contract,menu_button='.menu-trigger')
    values=consume(a,b);message=next(o for o in values if o.key.source_message_id=='GROUP-B1')
    assert message.text.value==('1311GOJMOI2 Separate synthetic group' if caption else '')
    assert message.author.name=='AUTHOR-B'
    assert page.evaluate('window.fileClicks')==0 and page.evaluate('window.fileControlClicks')>0
    assert 'synthetic-file' not in message.text.value and '9999' not in message.text.value


@pytest.mark.parametrize('change',['extra_caption','nested_title','unknown_icon','multiple'])
def test_unobserved_file_branch_stays_unresolved(page,change):
    page.set_content('<div class="messageWrapper"><div class="bubble"><div class="bubbleContent">'+FILE+'</div></div></div>')
    if change=='extra_caption':page.locator('.attaches').evaluate('n=>n.insertAdjacentHTML("beforeend","<span>Unknown caption</span>")')
    elif change=='nested_title':page.locator('.title').evaluate('n=>n.innerHTML="<span>Unknown title structure</span>"')
    elif change=='unknown_icon':page.locator('svg').evaluate('n=>n.innerHTML="<foreignObject>Unknown</foreignObject>"')
    else:page.locator('.attaches').evaluate('n=>n.appendChild(n.children[0].cloneNode(true))')
    node=page.locator('.messageWrapper').element_handle()
    try:
        with pytest.raises(UIFieldUnavailable,match='unsupported_attachment_structure'):own_reading(node)
    finally:node.dispose()


def test_file_reason_wrapping_is_static():
    assert outcome(UIExhausted('read_card',3,UIFieldUnavailable('unsupported_attachment_structure')))['code']=='unsupported_attachment_structure'
