"""Observed in-history quotation structure, separate from the composer panel.

This inspection does not confirm a reply relationship. A native quote transition
and fresh source message link are required; text/author/index are never identity.
"""
QUOTE_SELECTOR='.bubble > .bubbleContent > .link > button.mark'

QUOTE_JS=r"""n=>{
 const bodies=[...n.querySelectorAll('.bubble > .bubbleContent')].filter(b=>!b.parentElement.closest('.bubbleContent'));
 const describe=e=>({tag:e.tagName,attributes:Object.fromEntries([...e.attributes].filter(a=>!['style','src'].includes(a.name)).map(a=>[a.name,a.value])),html:e.outerHTML.slice(0,5000)});
 if(bodies.length!==1)return {state:'unresolved',reason:'own_body_not_unique',body_count:bodies.length,quote_count:null,matches:bodies.slice(0,5).map(describe)};
 const links=[...bodies[0].querySelectorAll(':scope > .link')];
 const buttons=links.flatMap(l=>[...l.querySelectorAll(':scope > button.mark')]);
 const forwards=links.filter(l=>l.querySelectorAll(':scope > div.mark > .label').length===1&&l.querySelectorAll(':scope > div.mark > button.author[aria-label="Открыть профиль"]').length===1);
 const evidence={body_count:1,link_count:links.length,quote_count:buttons.length,forward_count:forwards.length,matches:links.slice(0,5).map(describe)};
 if(!links.length)return {state:'no_quote_checked',reason:null,...evidence};
 if(buttons.length===0&&forwards.length===links.length)return {state:'no_quote_checked',reason:'forward_header_not_reply',...evidence};
 if(buttons.length!==1||links.length!==1)return {state:'unresolved',reason:'quote_structure_ambiguous',...evidence};
 const q=buttons[0], authors=q.querySelectorAll(':scope > .author'), texts=q.querySelectorAll(':scope > .text');
 if(authors.length!==1||texts.length!==1)return {state:'unresolved',reason:'quote_fields_not_unique',...evidence};
 return {state:'quote_present',reason:null,...evidence,quote_text:texts[0].innerText,
 quote_author:authors[0].innerText,attributes:Object.fromEntries([...q.attributes].map(a=>[a.name,a.value])),
 links:[...q.querySelectorAll('a[href]')].map(a=>a.getAttribute('href'))};
}"""


def inspect_quote(node):
    """Detached, privacy-sensitive evidence only; never infer a source ID."""
    return node.evaluate(QUOTE_JS)
