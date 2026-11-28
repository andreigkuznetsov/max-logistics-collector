"""Addressed own text/caption evidence; no author, reply or media-content reading."""
from dataclasses import asdict
from datetime import datetime,UTC
import time
from .message_text import read_message_text
from .reply_author import ReplyAuthorResolver
from .chat_navigation import ChatNavigator
from .message_lookup_time import saved_lookup_time
from .storage import MessageKey
from .ui_recovery import run_ui,restore_after_error,UIFieldUnavailable,UITargetLost


OWN_META_CHECK_JS=r'''e=>{
 const is=(n,tag,cls)=>n.tagName===tag&&n.classList.contains(cls);
 const blank=n=>[...n.childNodes].every(v=>v.nodeType!==3||!v.nodeValue.trim());
  if(!is(e,'SPAN','meta')||!blank(e)||e.children.length!==1)return false;
  const div=e.children[0];
  if(!is(div,'DIV','meta')||!(div.classList.contains('meta--text')||div.classList.contains('meta--bubbled-inside'))||!blank(div)||div.children.length!==1||!is(div.children[0],'SPAN','text'))return false;
  const clock=div.children[0],labels=[...clock.children];
  if(!labels.length)return true;
  // Observed edited-clock topology. The unchanged clock parser still validates
  // the entire raw string; this does not make metadata part of own text.
  return clock.getAttribute('role')==='button'&&labels.length===1&&is(labels[0],'SPAN','edited')&&
   !labels[0].children.length&&labels[0].textContent.trim()==='ред.';
 }'''


# Observed MAX structure: quote is a separate .link/mark branch, own caption is
# a direct .text child. No text selector match alone is never empty proof.
OWN_STRUCTURE_JS=r'''(n, allowOpaqueAttachment)=>{
 const bodies=[...n.querySelectorAll('.bubble > .bubbleContent')].filter(b=>b.closest('.messageWrapper')===n);
 const bad=reason=>({confirmed:false,reason});
 const is=(e,tag,cls)=>e.tagName===tag&&e.classList.contains(cls);
 const kids=e=>[...e.children];
 const blank=e=>[...e.childNodes].every(v=>v.nodeType!==3||!v.nodeValue.trim());
 const loadedImagePlaceholder=e=>is(e,'DIV','image-placeholder')&&blank(e)&&e.children.length===1&&
    e.children[0].matches('img[src]')&&!e.children[0].childNodes.length;
 // Complete observed photo topology, not "some image anywhere". Images are
 // structure only: no src/alt/pixel/OCR inspection. Unknown nested captions fail.
 const mediaOK=e=>{
  const grids=kids(e);if(!is(e,'DIV','media')||!blank(e)||grids.length!==1||!is(grids[0],'DIV','grid')||!blank(grids[0]))return false;
  const tiles=kids(grids[0]);if(!tiles.length)return false;
  return tiles.every(t=>{
   if(!is(t,'BUTTON','tile')||!blank(t)||t.children.length>1)return false;
   if(!t.children.length)return true; // observed pending media tile, own slot is separate
   const box=t.children[0];if(!is(box,'DIV','image-placeholder')||!blank(box)||box.children.length>1)return false;
   return !box.children.length||(is(box.children[0],'IMG','image')&&!box.children[0].children.length);
  });
 };
 const nameOK=e=>{
  if(!is(e,'SPAN','name')||!blank(e)||e.children.length!==1)return false;
  const child=e.children[0];return is(child,'SPAN','name')?nameOK(child):is(child,'SPAN','text')&&!child.children.length;
 };
 const headerOK=e=>{
  if(!is(e,'DIV','header')||!blank(e)||e.children.length!==1)return false;
  const button=e.children[0],c=kids(button);
  return is(button,'BUTTON','header')&&blank(button)&&c.length>=1&&c.length<=2&&nameOK(c[0])&&
   (c.length===1||(is(c[1],'SPAN','role')&&!c[1].children.length));
 };
 const metaOK='''+OWN_META_CHECK_JS+r''';
 // Observed source mark beside own text or an album: a label and a separate author card.
 // Only its topology is used. The label, name and avatar are not message fields.
 const sourceMarkOK=mark=>{
  const c=kids(mark);
  if(!is(mark,'DIV','mark')||!blank(mark)||c.length!==2||
    !is(c[0],'SPAN','label')||c[0].children.length||!is(c[1],'BUTTON','author')||!blank(c[1]))return false;
  const author=kids(c[1]);
  if(author.length!==2||!is(author[0],'DIV','avatarComposition')||!blank(author[0])||
    !is(author[1],'SPAN','text')||!blank(author[1])||author[1].children.length!==1||
    !nameOK(author[1].children[0]))return false;
  const avatar=author[0].children[0];
  if(author[0].children.length!==1||!is(avatar,'DIV','avatar')||!blank(avatar)||avatar.children.length!==1)return false;
  const placeholder=avatar.children[0];
  return is(placeholder,'DIV','image-placeholder')&&blank(placeholder)&&placeholder.children.length===1&&
    is(placeholder.children[0],'IMG','avatarImage')&&!placeholder.children[0].children.length;
 };
 // Observed forwarded-source preview with an image, separate from the card's
 // own direct text and header. Never read the image, forwarded name or text.
 const forwardMarkOK=(forward,attach)=>{
  if(!is(forward,'DIV','forward')||!blank(forward)||forward.children.length!==1||
    !is(attach,'DIV','attach')||!blank(attach)||attach.children.length!==1)return false;
  const nested=forward.children[0],box=attach.children[0];
  if(!is(nested,'DIV','mark')||!blank(nested)||nested.children.length!==1||
    !is(box,'DIV','image-placeholder')||!blank(box)||box.children.length>1||
    (box.children.length===1&&(!is(box.children[0],'IMG','img')||box.children[0].childNodes.length)))return false;
  const author=nested.children[0];
  if(!is(author,'BUTTON','author')||!blank(author)||author.children.length!==1)return false;
  const label=author.children[0];
  return is(label,'SPAN','text')&&blank(label)&&label.children.length===1&&nameOK(label.children[0]);
 };
 const quoteOK=(e,ownText,hasMedia)=>{
  const hasOwnText=!!ownText;
  const hasVisibleOwnText=()=>ownText&&ownText.getClientRects().length&&getComputedStyle(ownText).visibility==='visible';
  if(!is(e,'DIV','link')||!blank(e)||e.children.length!==1)return false;
  const mark=e.children[0],c=kids(mark);
  if(is(mark,'DIV','mark'))return (hasOwnText||hasMedia)&&sourceMarkOK(mark);
  if(!is(mark,'BUTTON','mark')||!blank(mark)||c.length!==2)return false;
  if(is(c[0],'DIV','forward')){
   // A pending image in this known quote has no bearing on the own slot.
   return hasVisibleOwnText()&&forwardMarkOK(c[0],c[1])&&'requires_own_text';
  }
  if(!is(c[0],'SPAN','author')||!blank(c[0])||c[0].children.length!==1||!nameOK(c[0].children[0]))return false;
  // Observed image-only quote preview; never evidence of own empty body/media.
  if(is(c[1],'DIV','attach')){
   const boxes=kids(c[1]);
   if(!hasOwnText||!blank(c[1]))return false;
   // A file citation has a decorative SVG and a leaf label inside the quote.
   if(boxes.length===2){
    const [icon,label]=boxes;
    return hasVisibleOwnText()&&icon.localName==='svg'&&icon.namespaceURI==='http://www.w3.org/2000/svg'&&blank(icon)&&
      icon.children.length===1&&icon.children[0].localName==='use'&&
      !icon.children[0].childNodes.length&&label.tagName==='SPAN'&&!label.children.length&&'requires_own_text';
   }
   return boxes.length===1&&is(boxes[0],'DIV','image-placeholder')&&
    blank(boxes[0])&&(boxes[0].children.length===0||(boxes[0].children.length===1&&
    is(boxes[0].children[0],'IMG','img')&&!boxes[0].children[0].children.length));
  }
  if(!is(c[1],'SPAN','text'))return false;
  // Quoted text stays under its explicit preview slot. A new sibling cannot
  // be silently treated as quote. Interior plain text/emoji are never parsed.
  // Observed quoted mention: button.mention > span.content (plain leaf).
  // It remains entirely in the quote preview, never own text or own author.
  let hasQuotedEmoji=false;
  for(const child of c[1].children){
   if(is(child,'BUTTON','mention')&&blank(child)&&child.children.length===1&&
      is(child.children[0],'SPAN','content')&&!child.children[0].children.length)continue;
   if(!is(child,'SPAN','emoji')||!hasVisibleOwnText()||
      child.children.length!==1||!loadedImagePlaceholder(child.children[0]))return false;
   hasQuotedEmoji=true;
  }
  return hasQuotedEmoji?'requires_own_text':true;
 };
 // Observed decorative reactions: no reaction is clicked or read as message
 // text. Their presence alone cannot prove an empty own body.
 const reactionsOK=e=>{
  const boxes=kids(e);
  if(!is(e,'DIV','reactions')||!e.classList.contains('reactions--inside')||!blank(e)||boxes.length!==1)return false;
  const box=boxes[0],buttons=kids(box);
  if(!is(box,'DIV','reactions')||!box.classList.contains('reactions--inside')||!blank(box)||!buttons.length)return false;
  return buttons.every(button=>{
   const c=kids(button);
   if(!is(button,'BUTTON','reaction')||!blank(button)||c.length!==2||!is(c[0],'DIV','animoji')||
      !blank(c[0])||c[0].children.length!==1||!is(c[1],'SPAN','counter')||c[1].children.length)return false;
   const inside=c[0].children[0];
   return inside.tagName==='DIV'&&blank(inside)&&inside.children.length===1&&
    inside.children[0].tagName==='CANVAS'&&!inside.children[0].children.length&&blank(inside.children[0]);
  });
 };
 const attachmentOK=e=>{
  if(!is(e,'DIV','attaches')||!blank(e)||e.children.length!==1)return false;
  const button=e.children[0],c=kids(button);
  if(!is(button,'BUTTON','container')||!blank(button)||c.length!==3||!is(c[0],'DIV','fileIcon')||
     !is(c[1],'DIV','title')||c[1].children.length||!is(c[2],'DIV','info')||
     !c[2].classList.contains('info--interactive')||c[2].children.length)return false;
  if(!blank(c[0])||c[0].children.length!==1)return false;
  const wrapper=c[0].children[0];
  if(c[0].classList.contains('preview')&&loadedImagePlaceholder(wrapper))return true;
  if(!is(wrapper,'DIV','wrapper')||!blank(wrapper)||wrapper.children.length!==1)return false;
  const svg=wrapper.children[0],parts=kids(svg);
  return svg.localName==='svg'&&svg.namespaceURI==='http://www.w3.org/2000/svg'&&blank(svg)&&parts.length===6&&
   parts.slice(0,5).every(p=>p.localName==='path'&&!p.children.length&&blank(p))&&
   parts[5].localName==='text'&&!parts[5].children.length;
 };
 if(!n.isConnected||bodies.length!==1)return bad('own_body_not_unique');
 const b=bodies[0],box=b.getBoundingClientRect();
 if(box.width<=0||box.height<=0)return bad('own_body_not_visible');
 if(b.querySelector('[aria-busy="true"],.loader,.spinner,.skeleton'))return bad('own_body_loading');
 const children=kids(b),texts=children.filter(e=>e.classList.contains('text'));
 if(texts.length>1)return bad('own_text_not_unique');
 const kinds=[];let media=0,quotes=0,attachments=0,requiresOwnText=false;
 for(const e of children){
  if(e.classList.contains('text')){kinds.push('own_text');continue;}
  if(e.classList.contains('header')){if(!headerOK(e))return bad('unsupported_header_structure');kinds.push('header');continue;}
  if(e.classList.contains('meta')){if(!metaOK(e))return bad('unsupported_meta_structure');kinds.push('meta');continue;}
  if(e.classList.contains('media')){if(!mediaOK(e))return bad('unsupported_media_structure');media++;kinds.push('media');continue;}
  if(e.classList.contains('link')){
   const quote=quoteOK(e,texts[0],children.some(mediaOK));
   if(!quote)return bad('unsupported_quote_structure');
   if(quote==='requires_own_text')requiresOwnText=true;
   quotes++;kinds.push('quote');continue;
  }
  if(e.classList.contains('reactions')){if(!reactionsOK(e))return bad('unsupported_reactions_structure');kinds.push('reactions');continue;}
  if(e.classList.contains('attaches')){
   if(!attachmentOK(e)){
    if(!(allowOpaqueAttachment && texts.length===1 &&
         is(e,'DIV','attaches') && e.classList.length===1 &&
         texts[0].getClientRects().length && getComputedStyle(texts[0]).visibility==='visible' &&
         !texts[0].classList.contains('attaches')))return bad('unsupported_attachment_structure');
    requiresOwnText=true;
   }
   attachments++;kinds.push('attachment');continue;
  }
  return bad('unrecognized_body_child');
 }
 if(!blank(b))return bad('own_text_outside_supported_slot');
 if(!texts.length&&!media&&!quotes&&!attachments)return bad('own_body_content_unconfirmed');
 if(texts.some(e=>e.querySelector('.link,.mark,.meta,.header')))return bad('technical_or_quote_inside_own_slot');
 return {confirmed:true,body_count:1,text_count:texts.length,media_branches:media,quote_branches:quotes,requires_own_text:requiresOwnText,kinds};
}'''


def own_reading(node, *, allow_opaque_attachment=False):
    shape=node.evaluate(OWN_STRUCTURE_JS,allow_opaque_attachment)
    if not shape.get('confirmed'):raise UIFieldUnavailable(shape.get('reason','own_structure_unconfirmed'))
    from .experiment import ExperimentError
    texts=node.query_selector_all('.bubble > .bubbleContent > .text')
    try:
        if len(texts)!=shape['text_count'] or (texts and not texts[0].evaluate(
                '''(text, card)=>text.closest('.messageWrapper')===card &&
                    !text.matches('.attaches,.link,.media,.mark,.meta,.header,.reactions') &&
                    !text.querySelector('.attaches,.media,.messageWrapper')''',node)):
            raise UIFieldUnavailable('own_slot_changed')
        try:
            text=read_message_text(texts[0]) if texts else ''
        except ExperimentError as error:
            if str(error) not in ('message_emoji_value_unconfirmed','message_text_unconfirmed'):
                raise
            raise UIFieldUnavailable(str(error)) from error
        if shape.get('requires_own_text') and not text.strip():
            # These neighbouring structures are supported only alongside
            # established own text. An empty placeholder cannot supply it.
            raise UIFieldUnavailable('own_body_content_unconfirmed')
    finally:
        for element in texts:element.dispose()
    # A visible supported body, exact direct slots and a stable second reading
    # are required even for complete-empty, not merely absence of a value.
    return text,shape


def read_target(adapter,row,deadline,save):
    from types import SimpleNamespace
    key=MessageKey(**row['key']);minute=saved_lookup_time(SimpleNamespace(**row['clock']),confirmed_ui_offset=row['ui_offset'])
    resolver=ReplyAuthorResolver(adapter,save=save);done=[]
    adapter.deadline=deadline;adapter.own_expected_key=asdict(key)
    def action():
        adapter.own_target_confirmed=None;adapter.own_chat_confirmed=None
        nav=ChatNavigator(adapter,deadline=deadline,save=lambda value:save('navigation.json',value))
        result=nav.open_message('https://max.ru/c/'+key.chat_id+'/'+key.source_message_id,None,expected_time=minute,match_saved_text=False)
        if not result.get('message_confirmed') or result.get('fresh_message_id')!=key.source_message_id:
            raise UITargetLost('own_target_key_unconfirmed',1)
        adapter.own_target_confirmed=asdict(key)
        node=resolver.find(key,None,allow_scroll=False,expected_time=minute,match_saved_text=False)
        try:
            first,shape=own_reading(node)
            fresh=adapter._copy_key(node)
            second,after=own_reading(node)
            if fresh!=key or first!=second or shape!=after or not node.evaluate('n=>n.isConnected'):
                raise UITargetLost('own_target_changed_during_read',1)
            resolver.safe()
            done.append(dict(key=asdict(key),text=second,structure=after,identity_confirmed=True,
                observed_at=datetime.now(UTC).isoformat(),source='automatic_max_read'))
        except BaseException as error:
            try:
                save('own-text-failure.json',dict(key=asdict(key),error_type=type(error).__name__,error=str(error),
                    structure=node.evaluate(OWN_STRUCTURE_JS),fragment=node.evaluate('n=>n.outerHTML.slice(0,12000)')))
            except BaseException as secondary:error.add_note('own_diagnostic_failed: '+str(secondary))
            raise
        finally:node.dispose()
    return run_ui(adapter,'own_text_read',action,lambda wait:done[-1] if done else None,
        lambda error:restore_after_error(adapter,error),deadline=deadline,budget_ms=max(1,(deadline-time.monotonic())*1000))
