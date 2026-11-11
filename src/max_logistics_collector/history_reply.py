"""Observed in-history quotation structure, separate from the composer panel.

This inspection does not confirm a reply relationship. A native quote transition
and fresh source message link are required; text/author/index are never identity.
"""
import sys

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
 const forwarded=q.querySelectorAll(':scope > .forward'), attachments=q.querySelectorAll(':scope > .attach');
 evidence.quote_author_count=authors.length;evidence.quote_text_count=texts.length;
 evidence.quote_forward_count=forwarded.length;evidence.quote_attachment_count=attachments.length;
 // Saved MAX fragments: own author + photo, or a nested forward header +
 // photo/text. These fields describe a preview, never the source identity.
 const ordinary=authors.length===1&&texts.length===1&&forwarded.length===0&&attachments.length===0;
 const forwardHeader=authors.length===0&&forwarded.length===1&&
   forwarded[0].children.length===1&&
   forwarded[0].querySelectorAll(':scope > .mark').length===1&&
   forwarded[0].querySelector(':scope > .mark').children.length===1&&
   forwarded[0].querySelectorAll(':scope > .mark > button.author[aria-label="Открыть профиль"]').length===1&&
   [...forwarded[0].querySelectorAll('*')].every(c=>c.matches('div.mark,button.author[aria-label="Открыть профиль"],span.text,span.name'))&&
   forwarded[0].querySelectorAll('button').length===1;
 const photo=attachments.length===1&&texts.length===0&&
   attachments[0].children.length===1&&
   attachments[0].querySelectorAll(':scope > .image-placeholder').length===1&&
   attachments[0].querySelector(':scope > .image-placeholder').children.length===1&&
   attachments[0].querySelectorAll(':scope > .image-placeholder > img').length===1;
 const header=(authors.length===1&&forwarded.length===0)||forwardHeader;
 const payload=(texts.length===1&&attachments.length===0)||photo;
 const knownChildren=[...q.children].every(c=>c.matches('.author,.text,.forward,.attach'));
 if(!ordinary&&!(header&&payload&&knownChildren))return {state:'unresolved',reason:'quote_fields_not_unique',...evidence};
 const variant=(forwardHeader?'forward_':'author_')+(photo?'photo':'text');
 return {state:'quote_present',reason:null,...evidence,quote_variant:variant,
 quote_text:texts.length===1?texts[0].innerText:null,
 // A forwarded sender's name is not the author of the quoted chat message.
 quote_author:authors.length===1?authors[0].innerText:null,attributes:Object.fromEntries([...q.attributes].map(a=>[a.name,a.value])),
 links:[...q.querySelectorAll('a[href]')].map(a=>a.getAttribute('href'))};
}"""


def inspect_quote(node):
    """Detached, privacy-sensitive evidence only; never infer a source ID."""
    return node.evaluate(QUOTE_JS)


# Observed in MAX calibration001; generated svelte suffixes are not selectors.
TARGET_BUBBLE='.bubble.bubble--highlighted'


def recheck_reply(resolver,node,key,text,evidence,*,expected_time=None):
    """Re-read the full key and evidence on the same physical card, without scroll.

    Connected state and equal text do not prove identity after a UI yield.
    This is also required for absence evidence and the calibration input path.
    """
    from .experiment import ExperimentError
    fresh=resolver.find(key,text,allow_scroll=False,diagnostic_prefix='reply-recheck-',expected_time=expected_time)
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


def confirm_relation(adapter,key,text,*,guard,save=lambda name,value:None,expected_time=None):
    """Confirm the native quote destination by its OWN fresh full message key.

    No source is inferred from quote text, author or position. A missing/ambiguous
    destination after native input aborts; it is never interpreted as deletion.
    Caller confirms chat and supplies an auth guard and shared wall/scroll budget.
    """
    from .reply_author import ReplyAuthorResolver
    from .experiment import ExperimentError
    resolver=ReplyAuthorResolver(adapter,save=save)
    page=adapter.page;node=None;target=None
    from .quote_input import click_quote
    input_evidence=None
    def before_input():
        if getattr(adapter,'recovery_enabled',False) and adapter._timeline().locator(TARGET_BUBBLE).count():
            from .ui_recovery import UIUnsafe
            raise UIUnsafe('quote_destination_not_owned_native_input')
        if not node.evaluate('n=>n.isConnected') or resolver.expected_text(node,text)!=text:
            raise ExperimentError('reply_relation_target_changed_before_input')
        recheck_reply(resolver,node,key,text,evidence,expected_time=expected_time)
        # Final native copy may expose draft/auth/chat changes.
        guard();resolver.safe()
        if input_evidence is not None:input_evidence.begin()
    guard();resolver.safe()
    try:
        node=resolver.find(key,text,expected_time=expected_time)
        if adapter._copy_key(node)!=key:raise ExperimentError('reply_relation_identity_changed')
        guard();resolver.safe()
        if getattr(adapter,'recovery_enabled',False):
            from .ui_recovery import run_ui
            inspection={}
            def inspect():
                inspection['value']=inspect_quote(node);save('history-quote.json',inspection['value'])
            evidence=run_ui(adapter,'quote_inspection',inspect,lambda wait:inspection.get('value') if inspection.get('value',{}).get('state') in ('quote_present','no_quote_checked') else None,lambda error:(guard(),resolver.safe()))
        else:evidence=inspect_quote(node);save('history-quote.json',evidence)
        if evidence['state']!='quote_present':
            recheck_reply(resolver,node,key,text,evidence,expected_time=expected_time)
            guard();resolver.safe()
            return {'state':evidence['state'],'source':None,'reason':evidence['reason']}
        timeline=adapter._timeline()
        # Clear an earlier link-navigation highlight before the new native action.
        if getattr(adapter,'recovery_enabled',False):
            from .ui_recovery import run_ui
            def ready(wait_ms=0):
                if wait_ms:
                    try:page.wait_for_function('v=>document.querySelector(v.timeline)?.querySelectorAll(v.marker).length===0',
                        arg={'timeline':adapter.contract.timeline,'marker':TARGET_BUBBLE},timeout=max(1,wait_ms))
                    except Exception as error:
                        from playwright.sync_api import TimeoutError
                        if not isinstance(error,TimeoutError):raise
                return True if adapter._timeline().locator(TARGET_BUBBLE).count()==0 else None
            run_ui(adapter,'quote_marker_ready',lambda:None,ready,lambda error:(guard(),resolver.safe()))
        else:
            page.wait_for_function('v=>document.querySelector(v.timeline)?.querySelectorAll(v.marker).length===0',
                arg={'timeline':adapter.contract.timeline,'marker':TARGET_BUBBLE},timeout=adapter._budget())
        buttons=node.query_selector_all(QUOTE_SELECTOR)
        try:
            current_text=resolver.expected_text(node,text)
            if len(buttons)!=1 or not node.evaluate('n=>n.isConnected') or current_text!=text:
                raise ExperimentError('reply_relation_target_changed_before_input')
            guard();resolver.safe()
            if getattr(adapter,'recovery_enabled',False):
                from .ui_recovery import run_ui,UITargetLost,InputEvidence
                input_evidence=InputEvidence(node,QUOTE_SELECTOR)
                native_proof={}
                def action():
                    if not node.evaluate('n=>n.isConnected'):raise UITargetLost('quote_target',1)
                    guard();resolver.safe()
                    click_quote(adapter,buttons[0],guard=before_input,save=save,proof=native_proof)
                def probe(wait_ms=0):
                    resolver.safe()
                    if wait_ms:
                        try:page.wait_for_function('v=>document.querySelector(v.timeline)?.querySelectorAll(v.marker).length>0',
                            arg={'timeline':adapter.contract.timeline,'marker':TARGET_BUBBLE},timeout=max(1,wait_ms))
                        except Exception as error:
                            from playwright.sync_api import TimeoutError
                            if not isinstance(error,TimeoutError):raise
                    count=adapter._timeline().locator(adapter.contract.message).filter(has=page.locator(TARGET_BUBBLE)).count()
                    if count>1:raise UITargetLost('quote_destination_ambiguous',1)
                    if count==1 and (not input_evidence.confirmed() or not native_proof.get('completed',False)):
                        from .ui_recovery import UIUnsafe
                        raise UIUnsafe('quote_destination_not_owned_native_input')
                    return True if count==1 else None
                # Rechecking all same-text candidates is required for identity.
                # Account for that measured scan, one final key copy and the
                # quote primitive. The owner still has only three attempts,
                # nested helpers run once, and run_ui clamps the wall deadline.
                scan_checks=max(1,getattr(resolver,'lookup_key_checks',1))
                transition_budget=(scan_checks+2)*adapter._budget()
                adapter._event('quote_transition_budget',identity_candidates=scan_checks,primitive_budget_ms=adapter._budget(),combined_budget_ms=transition_budget)
                try:run_ui(adapter,'quote_transition',action,probe,lambda error:(input_evidence.require_retry_safe(),guard(),resolver.safe()),budget_ms=transition_budget)
                finally:input_evidence.close()
            else:click_quote(adapter,buttons[0],guard=before_input,save=save)
        finally:
            for button in buttons:button.dispose()
        # No handle crosses the quote navigation boundary.
        node.dispose();node=None
        guard();resolver.safe()
        page.wait_for_function('v=>document.querySelector(v.timeline)?.querySelectorAll(v.marker).length>0',
            arg={'timeline':adapter.contract.timeline,'marker':TARGET_BUBBLE},timeout=adapter._budget())
        guard();resolver.safe()
        candidates=adapter._timeline().locator(adapter.contract.message).filter(has=page.locator(TARGET_BUBBLE))
        # Resolve the transient marker ONCE, before diagnostic I/O. Counting
        # then resolving the locator again can lose an expiring highlight.
        captured=candidates.element_handles()
        try:
            count=len(captured)
            if count==1:target=captured[0]
            save('navigation-target.json',{'selector':TARGET_BUBBLE,'count':count,
                 'matches':[item.evaluate('n=>({connected:n.isConnected,attributes:Object.fromEntries([...n.attributes].map(a=>[a.name,a.value])),html:n.outerHTML.slice(0,5000)})') for item in captured[:5]]})
            if count!=1:
                if getattr(adapter,'recovery_enabled',False):
                    from .ui_recovery import UITargetLost
                    raise UITargetLost('quote_destination',1)
                raise ExperimentError('reply_navigation_target_not_unique')
        finally:
            original=sys.exception()
            for item in captured:
                if item is target:continue # The outer finally owns the selected handle.
                try:item.dispose()
                except BaseException as cleanup_error:
                    if original is None:raise
                    original.add_note('quote_destination_handle_cleanup_failed: '+type(cleanup_error).__name__)
        def destination_live():
            if target is None:return False
            return target.evaluate("""(n,v)=>{
                const roots=[...document.querySelectorAll(v.timeline)];
                if(roots.length!==1||!n.isConnected||!roots[0].contains(n))return false;
                const marked=[...roots[0].querySelectorAll(v.message)].filter(c=>c.querySelector(v.marker));
                return marked.length<=1&&marked.every(c=>c===n);
            }""",{'timeline':adapter.contract.timeline,'message':adapter.contract.message,'marker':TARGET_BUBBLE})
        if not destination_live():raise ExperimentError('reply_navigation_target_lost')
        # The marker may expire normally. The captured destination must remain
        # the same connected physical card throughout its fresh-link operation.
        source=adapter._copy_key(target)
        if not destination_live():raise ExperimentError('reply_navigation_target_lost')
        if adapter._copy_key(target)!=source:raise ExperimentError('reply_navigation_target_changed')
        guard();resolver.safe()
        if source==key:raise ExperimentError('reply_navigation_self_target')
        guard();resolver.safe()
        return {'state':'confirmed','source':source,'reason':None}
    except Exception as error:
        from .ui_recovery import UIExhausted
        if not getattr(adapter,'recovery_enabled',False) or not isinstance(error,UIExhausted):raise
        from .ui_recovery import restore_after_error
        restore_after_error(adapter,error)
        guard();resolver.safe()
        save('quote-unfinished.json',{'operation':error.operation,'attempts':error.attempts,'reason':str(error)})
        return {'state':'unresolved','source':None,'reason':str(error)}
    finally:
        original=sys.exception()
        for item in (node,target):
            if item is None:continue
            try:item.dispose()
            except BaseException as cleanup_error:
                if original is None:
                    from .ui_recovery import UIUnsafe
                    raise UIUnsafe('reply_relation_handle_cleanup_unconfirmed') from cleanup_error
                original.add_note('reply_relation_handle_cleanup_failed: '+type(cleanup_error).__name__)
