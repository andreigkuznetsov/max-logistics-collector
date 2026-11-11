"""Reply-panel provenance for an already identified card without own text.

No media/name/text matching and no search for an ID in the composer panel.
The native command, a new physical panel and the original full key form the
evidence chain. Caller owns the card handle; no replacement card is substituted.
"""
import sys
from .ui_recovery import run_ui,UIExhausted,UIUnsafe,UITargetLost,UIFieldUnavailable,copy_recovery_budget
from .quote_input import click_quote
from .reply_ui import read_reply

REPLY_BUTTON='.messageControls button[aria-label="Ответить"]:has(use[href="#icon_reply_fill"])'

WATCH_JS=r'''(card,v)=>{
 const roots=[...document.querySelectorAll(v.composer)];
 if(roots.length!==1)throw Error('causal_composer_not_unique');
 const composer=roots[0],button=v.button;
 const state={events:[],close_events:[],card_lost:false,button_lost:false,foreign_input:false,
   premature_panel:false,panel_changed:false,panel_count:0,started:false,completed:false};
 let panel=null,close=null,confirming=false;
 const check=()=>{
   if(!card.isConnected)state.card_lost=true;
   if(!state.completed&&(!button.isConnected||!card.contains(button)))state.button_lost=true;
   if(!composer.isConnected||document.querySelectorAll(v.composer).length!==1)state.panel_changed=true;
   const panels=[...composer.querySelectorAll(v.panel)];state.panel_count=panels.length;
   if(panels.length>1)state.panel_changed=true;
   if(panels.length===1){
     if(!state.started)state.premature_panel=true;
     if(panel&&panel!==panels[0])state.panel_changed=true;
     panel=panels[0];
   }
 };
 const observer=new MutationObserver(records=>{
   for(const record of records){
     if(record.target===composer||composer.contains(record.target))for(const n of record.addedNodes){
       if(!(n instanceof Element))continue;
       const added=[...(n.matches(v.panel)?[n]:[]),...n.querySelectorAll(v.panel)];
       for(const p of added){
         if(!state.started)state.premature_panel=true;
         if(panel&&panel!==p)state.panel_changed=true;
         panel=p;
       }
     }
     for(const n of record.removedNodes){
       if(n===card||(n instanceof Element&&n.contains(card)))state.card_lost=true;
       if(!state.completed&&(n===button||(n instanceof Element&&n.contains(button))))state.button_lost=true;
     }
   }
   check();
 });
 const take=e=>{
   if(!e.isTrusted||confirming)return;
   const reply=button.contains(e.target),closing=close&&close.contains(e.target);
   if(!reply&&!closing)state.foreign_input=true;
   if(closing)state.close_events.push(e.type);
   if(reply){
     if(!card.isConnected||!button.isConnected||!card.contains(button))state.button_lost=true;
     state.events.push(e.type);
     if(e.type==='pointerdown')state.started=true;
     if(e.type==='click')state.completed=true;
   }
 };
 check();observer.observe(document.documentElement,{subtree:true,childList:true});
 for(const t of ['pointerdown','pointerup','click'])document.addEventListener(t,take,true);
 return {read:()=>{check();return {...state};},panel:()=>panel,
   closing:b=>{close=b;},confirming:()=>{confirming=true;},
   stop:()=>{observer.disconnect();for(const t of ['pointerdown','pointerup','click'])document.removeEventListener(t,take,true);}};
}'''


def resolve_textless(resolver,key,node):
    from .reply_author import AuthorResult
    from .storage import AuthorReading
    r=resolver;a=r.a;page=r.page;watch=None;button=None;panel_id=None
    proof={};reading=None;failure=None;closed=False;close_invoked=False
    panel=page.locator(r.settings['composer']).locator(r.settings['panel'])
    cleanup=copy_recovery_budget(a)
    snapshot=r._lookup_clock(node)

    def state(*,card=True):
        if watch is None:raise UIUnsafe('reply_causal_watch_missing')
        value=watch.evaluate('v=>v.read()')
        if value['foreign_input'] or value['premature_panel'] or value['panel_changed'] or value['button_lost']:
            raise UIUnsafe('reply_causal_ownership_lost')
        if card:
            if value['card_lost']:raise UITargetLost('reply_causal_card',1)
            r._same_textless_card(node,snapshot)
        return value

    def active(*,card=True):
        nonlocal panel_id
        value=state(card=False)
        if not proof.get('completed') or value['events']!=['pointerdown','pointerup','click']:
            raise UIUnsafe('reply_causal_native_input_unconfirmed')
        r.active()
        if panel_id is None:panel_id=watch.evaluate_handle('v=>v.panel()').as_element()
        if panel.count()!=1 or panel_id is None:raise UIUnsafe('reply_causal_panel_not_unique')
        if not panel_id.evaluate('(n,s)=>n.isConnected&&document.querySelectorAll(s).length===1&&document.querySelector(s)===n',
                r.settings['composer']+' '+r.settings['panel']):
            raise UIUnsafe('reply_causal_panel_replaced')
        if card:state()
        return value

    def close_owned():
        nonlocal closed,close_invoked
        # Cleanup must not create a second close operation/reset its attempt
        # allowance after a normal close has already run or become uncertain.
        if close_invoked:raise UIUnsafe('reply_causal_close_not_restarted')
        close_invoked=True
        active(card=False)
        buttons=panel_id.query_selector_all(r.settings['close'])
        try:
            if len(buttons)!=1:raise UIUnsafe('reply_causal_close_not_unique')
            cross=buttons[0];watch.evaluate('(v,b)=>v.closing(b)',cross);close_proof={}
            def close_guard():
                active(card=False)
                if reading is not None and read_reply(page,r.settings)['name']!=reading['name']:
                    raise UIUnsafe('reply_causal_name_changed_before_close')
            def action():
                close_guard();click_quote(a,cross,guard=close_guard,save=r.save,proof=close_proof)
            def probe(wait=0):
                if wait:
                    try:panel.wait_for(state='hidden',timeout=max(1,wait))
                    except Exception as error:
                        from playwright.sync_api import TimeoutError
                        if not isinstance(error,TimeoutError):raise
                if panel.count()==0:
                    if not close_proof.get('completed'):raise UIUnsafe('reply_causal_close_not_owned')
                    r.safe();return True
                active(card=False);return None
            def restore(error):
                if close_proof.get('completed') or state(card=False)['close_events']:
                    raise UIUnsafe('reply_causal_completed_close_not_replayed')
                active(card=False)
            run_ui(a,'reply_causal_close',action,probe,restore);closed=True
        finally:
            for b in buttons:b.dispose()

    try:
        r.safe();r.evidence('reply-causal-baseline',page.locator(r.settings['composer']),r.settings['panel'])
        if panel.count()!=0:raise UIUnsafe('reply_causal_preexisting_panel')
        if a._copy_key(node)!=key:raise UITargetLost('reply_causal_initial_key',1)
        r._same_textless_card(node,snapshot);r.safe()
        node.hover(timeout=a._budget())
        buttons=node.query_selector_all(REPLY_BUTTON)
        if len(buttons)!=1:
            r.evidence('reply-causal-button',node,REPLY_BUTTON)
            for b in buttons:b.dispose()
            raise UIFieldUnavailable('reply_causal_button_not_unique')
        button=buttons[0]
        watch=node.evaluate_handle(WATCH_JS,{'composer':r.settings['composer'],'panel':r.settings['panel'],'button':button})
        def guard():
            r.safe();state()
            if panel.count()!=0:raise UIUnsafe('reply_causal_panel_before_input')
        def action():
            guard();click_quote(a,button,guard=guard,save=r.save,proof=proof)
        def opened(wait=0):
            nonlocal panel_id
            state(card=False)
            if wait:
                try:panel.wait_for(state='visible',timeout=max(1,wait))
                except Exception as error:
                    from playwright.sync_api import TimeoutError
                    if not isinstance(error,TimeoutError):raise
            if not panel.count():return None
            if panel_id is None:panel_id=watch.evaluate_handle('v=>v.panel()').as_element()
            active();return True
        def restore(error):
            value=state()
            if value['started']:raise UIUnsafe('reply_causal_input_not_replayed')
            r.safe()
        run_ui(a,'reply_causal_open',action,opened,restore)
        def name_probe(wait=0):
            active()
            try:return read_reply(page,r.settings)
            except RuntimeError as error:
                if str(error)!='reply_name_unconfirmed':raise UIUnsafe(str(error)) from error
                return None
        reading=run_ui(a,'reply_causal_name',lambda:None,name_probe,lambda e:active())
        reading['quote_matches']=None # No absent-text comparison is claimed.
        close_owned();r.safe();state()
        # Re-enumerate, preserving physical identity; never use a neighbour/index.
        current=a._timeline().locator(a.contract.message).element_handles()
        try:
            matched=[n for n in current if n.evaluate('(n,old)=>old.isConnected&&n===old',node)]
            if len(matched)!=1:raise UITargetLost('reply_causal_card_after_close',1)
            watch.evaluate('v=>v.confirming()')
            if a._copy_key(matched[0])!=key:raise UITargetLost('reply_causal_final_key',1)
            state();r.safe()
        finally:
            for n in current:n.dispose()
        r.save('reply-causal-reading.json',{'key':key.source_message_id,'binding':'native_reply_causality',
            'initial_fresh_full_key':True,'new_unique_panel':True,'post_close_fresh_full_key':True,
            'empty_editor_restored':True,'watch':state(),**reading})
        return AuthorResult(AuthorReading(reading['name'],'reply_panel'))
    except BaseException as error:
        failure=error
        try:
            r.save('reply-causal-failure.json',{'error':str(error),'type':type(error).__name__,
                'watch':watch.evaluate('v=>v.read()') if watch else None,'native':proof})
        except BaseException as diagnostic:error.add_note('reply_causal_diagnostic_failed: '+type(diagnostic).__name__)
        # A proven owned panel can be closed after target loss, but never after
        # panel/chat/draft ambiguity. Cleanup has bounded time inside the session.
        try:
            if watch is not None and panel.count() and not closed:
                with cleanup.use():close_owned()
            r.safe()
        except BaseException as cleanup_error:
            error.add_note('reply_causal_cleanup_failed: '+type(cleanup_error).__name__+': '+str(cleanup_error))
            if isinstance(error,(UIExhausted,UIFieldUnavailable)):
                raise UIUnsafe('reply_causal_ui_not_restored') from error
            raise error from cleanup_error
        if isinstance(error,(UIExhausted,UIFieldUnavailable)):
            return AuthorResult(None,str(error),False)
        raise
    finally:
        for obj in (watch,panel_id,button):
            if obj is None:continue
            try:
                if obj is watch:obj.evaluate('v=>v.stop()')
                obj.dispose()
            except BaseException as cleanup_error:
                if failure is not None:failure.add_note('reply_causal_handle_cleanup_failed: '+type(cleanup_error).__name__)
                elif sys.exception() is not None:sys.exception().add_note('reply_causal_handle_cleanup_failed: '+type(cleanup_error).__name__)
                else:raise UIUnsafe('reply_causal_handle_cleanup_unconfirmed') from cleanup_error
