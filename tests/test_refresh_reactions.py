"""Known decorative branch is ignored without clicking, guessing or own leakage."""
from pathlib import Path
import pytest
from tests.test_refresh_diagnostic import page
from tests.test_grouped_refresh_author import prepare,consume
from max_logistics_collector.own_text_check import own_reading
from max_logistics_collector.ui_recovery import UIFieldUnavailable,UIExhausted
from max_logistics_collector.refresh_process import outcome

REACTIONS=(Path(__file__).parent/'fixtures/reactions_inside.html').read_text(encoding='utf8')


@pytest.mark.parametrize('photo',[False,True])
def test_reactions_never_enter_text_or_author_and_are_never_clicked(page,tmp_path,photo):
    a,b=prepare(page,tmp_path)
    target='[data-id="GROUP-A2"]' if photo else '[data-id="GROUP-B1"]'
    page.locator(target+' .bubbleContent').evaluate('(n,html)=>n.insertAdjacentHTML("beforeend",html)',REACTIONS)
    page.evaluate('''()=>{window.reactionClicks=0;document.querySelectorAll('.reaction').forEach(n=>n.addEventListener('click',()=>window.reactionClicks++));}''')
    values=consume(a,b);message=next(o for o in values if o.key.source_message_id==('GROUP-A2' if photo else 'GROUP-B1'))
    assert message.text.value==('' if photo else '1311GOJMOI2 Separate synthetic group')
    assert message.author.name==('AUTHOR-A' if photo else 'AUTHOR-B')
    assert page.evaluate('window.reactionClicks')==0
    assert all('9999' not in (o.text.value or '') for o in values)


@pytest.mark.parametrize('change',['extra','unknown_icon','nested_counter','no_content'])
def test_unknown_reaction_markup_or_reactions_alone_do_not_prove_own_text(page,change):
    own='<span class="text">Own text</span>' if change!='no_content' else ''
    page.set_content('<div class="messageWrapper"><div class="bubble"><div class="bubbleContent">'+own+REACTIONS+'</div></div></div>')
    if change=='extra':page.locator('.reactions > .reactions').evaluate('n=>n.insertAdjacentHTML("beforeend","<span>Unknown content</span>")')
    elif change=='unknown_icon':page.locator('.animoji').first.evaluate('n=>n.innerHTML="<img>"')
    elif change=='nested_counter':page.locator('.counter').first.evaluate('n=>n.innerHTML="<span>Unknown</span>"')
    node=page.locator('.messageWrapper').element_handle()
    try:
        with pytest.raises(UIFieldUnavailable,match='own_body_content_unconfirmed' if change=='no_content' else 'unsupported_reactions_structure'):own_reading(node)
    finally:node.dispose()


def test_wrapped_unknown_body_code_is_safe_and_keeps_actual_reason():
    assert outcome(UIExhausted('read_card',3,UIFieldUnavailable('unrecognized_body_child')))['code']=='unrecognized_body_child'


def test_observed_combination_plain_quote_own_mentions_reactions_keeps_only_own_text(page,tmp_path):
    from tests.test_grouped_refresh_author import add_quote
    a,b=prepare(page,tmp_path);add_quote(page)
    body=page.locator('[data-id="GROUP-A1"] .bubbleContent')
    mentions='1311GOJMOI1 Own '+''.join('<button class="mention"><span class="content">PERSON-'+str(i)+'</span></button> ' for i in range(4))
    body.locator(':scope > .text').evaluate('(n,html)=>n.innerHTML=html',mentions)
    body.evaluate('(n,html)=>n.insertAdjacentHTML("beforeend",html)',REACTIONS)
    expected=body.locator(':scope > .text').inner_text()
    values=consume(a,b);message=next(o for o in values if o.key.source_message_id=='GROUP-A1')
    assert message.text.value==expected and 'QUOTED' not in message.text.value and '9999' not in message.text.value
    assert message.author.name=='AUTHOR-A'
