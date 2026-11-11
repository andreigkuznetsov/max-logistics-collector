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


# Observed in MAX calibration001; generated svelte suffixes are not selectors.
TARGET_BUBBLE='.bubble.bubble--highlighted'



def recheck_reply(resolver,node,key,text,evidence):
    """Re-read the full key and evidence on the same physical card, without scroll.

    Connected state and equal text do not prove identity after a UI yield.
    This is also required for absence evidence and the calibration input path.
    """
    from .experiment import ExperimentError
    fresh=resolver.find(key,text,allow_scroll=False,diagnostic_prefix='reply-recheck-')
    try:
        if not node.evaluate('(old,current)=>old.isConnected&&old===current',fresh):
            raise ExperimentError('reply_relation_identity_changed')
        if inspect_quote(fresh)!=evidence:
            raise ExperimentError('reply_relation_quote_changed')
        # Inspection itself can yield to a connected-card reuse. Copy again
        # after the fields, rather than treating find's earlier key as final.
        if resolver.a._copy_key(fresh)!=key:
            raise ExperimentError('reply_relation_identity_changed')
    finally:fresh.dispose()


def confirm_relation(adapter,key,text,*,guard,save=lambda name,value:None):
    """Confirm the native quote destination by its OWN fresh full message key.

    No source is inferred from quote text, author or position. A missing/ambiguous
    destination after native input aborts; it is never interpreted as deletion.
    Caller confirms chat and supplies an auth guard and shared wall/scroll budget.
    """
    from .reply_author import ReplyAuthorResolver
    from .experiment import ExperimentError
    resolver=ReplyAuthorResolver(adapter,save=save)
    page=adapter.page;node=None;target=None
    guard();resolver.safe()
    try:
        node=resolver.find(key,text)
        if adapter._copy_key(node)!=key:raise ExperimentError('reply_relation_identity_changed')
        guard();resolver.safe()
        evidence=inspect_quote(node);save('history-quote.json',evidence)
        if evidence['state']!='quote_present':
            recheck_reply(resolver,node,key,text,evidence)
            return {'state':evidence['state'],'source':None,'reason':evidence['reason']}
        timeline=adapter._timeline()
        # Clear an earlier link-navigation highlight before the new native action.
        page.wait_for_function('v=>document.querySelector(v.timeline)?.querySelectorAll(v.marker).length===0',
            arg={'timeline':adapter.contract.timeline,'marker':TARGET_BUBBLE},timeout=adapter._budget())
        buttons=node.query_selector_all(QUOTE_SELECTOR)
        try:
            current_text=resolver.expected_text(node,text)
            if len(buttons)!=1 or not node.evaluate('n=>n.isConnected') or current_text!=text:
                raise ExperimentError('reply_relation_target_changed_before_input')
            guard();resolver.safe()
            recheck_reply(resolver,node,key,text,evidence)
            # The final native copy can restore a draft or expose auth UI.
            guard();resolver.safe()
            buttons[0].click(timeout=adapter._budget())
        finally:
            for button in buttons:button.dispose()
        # No handle crosses the quote navigation boundary.
        node.dispose();node=None
        guard();resolver.safe()
        page.wait_for_function('v=>document.querySelector(v.timeline)?.querySelectorAll(v.marker).length>0',
            arg={'timeline':adapter.contract.timeline,'marker':TARGET_BUBBLE},timeout=adapter._budget())
        guard();resolver.safe()
        candidates=adapter._timeline().locator(adapter.contract.message).filter(has=page.locator(TARGET_BUBBLE))
        count=candidates.count()
        save('navigation-target.json',{'selector':TARGET_BUBBLE,'count':count,
             'matches':candidates.evaluate_all('ns=>ns.slice(0,5).map(n=>({attributes:Object.fromEntries([...n.attributes].map(a=>[a.name,a.value])),html:n.outerHTML.slice(0,5000)}))')})
        if count!=1:raise ExperimentError('reply_navigation_target_not_unique')
        target=candidates.element_handle()
        if target is None or not target.evaluate('n=>n.isConnected'):raise ExperimentError('reply_navigation_target_lost')
        # The marker may expire normally. The captured destination must remain
        # the same connected physical card throughout its fresh-link operation.
        source=adapter._copy_key(target)
        if not target.evaluate('n=>n.isConnected'):raise ExperimentError('reply_navigation_target_lost')
        if adapter._copy_key(target)!=source:raise ExperimentError('reply_navigation_target_changed')
        if source==key:raise ExperimentError('reply_navigation_self_target')
        guard();resolver.safe()
        return {'state':'confirmed','source':source,'reason':None}
    finally:
        if node is not None:node.dispose()
        if target is not None:target.dispose()
