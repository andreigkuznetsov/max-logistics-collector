"""Full native Reply flow keeps semantic quote identity through close/recovery."""
import pytest
from tests.test_reply_author import live, load, key


@pytest.mark.parametrize('recovery',[False,True])
@pytest.mark.parametrize('variant',['named','missing_name','wrong_emoji'])
def test_emoji_reply_open_read_and_close(live,recovery,variant):
 page,adapter,resolver,records=live;load(page)
 adapter.recovery_enabled=recovery
 page.evaluate(r"""variant=>{
  const card=document.querySelector('[data-key=B]');
  card.querySelector('.bubble > .bubbleContent > .text').innerHTML='SAME BODY<span data-lexical-emoji="😀"><img alt="😃"> </span>';
  if(variant==='missing_name')names.B='';
  window.replyNative=0;window.closeNative=0;
  document.addEventListener('click',e=>{
   for(const n of document.querySelectorAll('.menu'))n.role='menu';
   if(e.target.closest('button.close'))window.closeNative++;
   if(e.target.closest('[data-key=B] .messageControls button[aria-label="Ответить"]')){
    window.replyNative++;
    const quote=document.querySelector('[data-testid=composer] .action > .content');
    quote.innerHTML=card.querySelector('.bubble > .bubbleContent > .text').innerHTML;
    if(variant==='wrong_emoji')quote.querySelector('[data-lexical-emoji]').setAttribute('data-lexical-emoji','😃');
   }
  });
  document.addEventListener('keydown',e=>{if(e.key==='Escape')document.querySelectorAll('[role=menu]').forEach(n=>n.remove());});
 }""",variant)
 if variant=='wrong_emoji':
  with pytest.raises(Exception,match='reply_quote_mismatch|reply_panel_association_lost'):
   resolver.resolve(key('B'),'SAME BODY😀')
  assert page.evaluate('window.replyNative')==1 and page.evaluate('window.closeNative')==0
  return
 result=resolver.resolve(key('B'),'SAME BODY😀');resolver.safe()
 assert page.evaluate('window.replyNative')==1 and page.evaluate('window.closeNative')==1
 if variant=='named':
  assert result.author.name=='Bob' and result.author.origin=='reply_panel'
  assert records['reply-reading.json']['quote_semantic']=='SAME BODY😀'
 else:
  assert result.author is None
  assert resolver.resolve(key('C'),'OTHER BODY').author.name=='Carol'
  resolver.safe()
