"""Private, read-only copy diagnostics; never grants input or recovery permission."""
import json,time
from uuid import uuid4
from .private_diagnostics import _AUTH_UI_JS
from .ui_recovery import budget_snapshot

FRAGMENT_JS=r'''const fragment=(n,limit=4000)=>{
 if(n.matches('input,textarea,script,style,iframe'))return {html:null,html_truncated:false,content_omitted:true};
 const clone=n.cloneNode(true);clone.querySelectorAll('input,textarea,script,style,iframe').forEach(e=>e.remove());
 for(const e of [clone,...clone.querySelectorAll('*')])for(const a of [...e.attributes])
   if(!['id','class','role','aria-controls','aria-expanded','aria-haspopup','aria-label','popover','disabled','data-testid'].includes(a.name))e.removeAttribute(a.name);
 const html=clone.outerHTML;return {html:html.slice(0,limit),html_truncated:html.length>limit};
};'''

STATE_JS='''v=>{if(('''+_AUTH_UI_JS+r''')())return {capture_status:'skipped_auth'};'''+FRAGMENT_JS+r'''
 const visible=n=>{const r=n.getBoundingClientRect(),s=getComputedStyle(n);return n.isConnected&&r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none';};
 const describe=n=>({tag:n.tagName,connected:n.isConnected,visible:visible(n),disabled:'disabled' in n?n.disabled:null,
   hovered:n.matches(':hover'),rect:(()=>{const r=n.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};})(),
   attributes:Object.fromEntries([...n.attributes].filter(a=>['id','class','role','aria-controls','aria-expanded','aria-haspopup','aria-label','popover'].includes(a.name)).map(a=>[a.name,a.value])),
   ...fragment(n)});
 const buttons=v.card&&v.selector?[...v.card.querySelectorAll(v.selector)]:[];
 const ids=[...document.querySelectorAll('[id]')];
 const menus=[...document.querySelectorAll('[role=menu]')],dialogs=[...document.querySelectorAll('[role=dialog]')];
 return {capture_status:'captured',card_connected:v.card?v.card.isConnected:null,
   button_count:buttons.length,buttons:buttons.slice(0,8).map(describe),buttons_truncated:buttons.length>8,
   associated_popups:buttons.slice(0,8).map(b=>{const id=b.getAttribute('aria-controls');const nodes=id?ids.filter(n=>n.id===id):[];
     return {aria_controls:id,count:nodes.length,matches:nodes.slice(0,8).map(describe),truncated:nodes.length>8};}),
   menu_count:menus.length,visible_menu_count:menus.filter(visible).length,
   dialog_count:dialogs.length,visible_dialog_count:dialogs.filter(visible).length,
   menus:menus.slice(0,8).map(describe),dialogs:dialogs.slice(0,8).map(describe),
   menus_truncated:menus.length>8,dialogs_truncated:dialogs.length>8};
}'''


def error_chain(error):
    result=[];seen=set()
    while error is not None and id(error) not in seen and len(result)<8:
        seen.add(id(error));result.append({'type':type(error).__name__,'message':str(error)})
        error=error.__cause__ or error.__context__
    return result


def capture(diag,stage,page,card,*,selector=None,token=None,adapter=None,error=None,recovery=None):
    start=time.monotonic()
    try:
        value=page.evaluate(STATE_JS,{'card':card,'selector':selector})
        if value['capture_status']=='skipped_auth':
            diag.event('copy_input_diagnostic_skipped_auth',diagnostic_stage=stage);return
        # Actual Playwright exact-text matches (including its whitespace rules),
        # not a raw textContent equality or a capped scan of all page elements.
        value['copy_items']=page.get_by_text('Скопировать ссылку на сообщение',exact=True).evaluate_all('''ns=>{'''+FRAGMENT_JS+'''
          const visible=n=>{const r=n.getBoundingClientRect(),s=getComputedStyle(n);return n.isConnected&&r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none';};
          return {count:ns.length,visible_count:ns.filter(visible).length,truncated:ns.length>8,
            matches:ns.slice(0,8).map(n=>({...fragment(n,3000),visible:visible(n)}))};}''')
        value.update(stage=stage,token=token,monotonic=start,budget=budget_snapshot(adapter) if adapter is not None else None,
            error_chain=error_chain(error),recovery=recovery)
        value['capture_elapsed_s']=time.monotonic()-start
        name='copy-input-state-'+str(uuid4())+'.json'
        with (diag.directory/name).open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=True)
        diag.event('copy_input_state_saved',diagnostic_stage=stage,file=name,capture_elapsed_s=value['capture_elapsed_s'])
    except BaseException as diagnostic:
        if error is not None:error.add_note('copy_input_diagnostic_failed: '+type(diagnostic).__name__)
        try:diag.event('copy_input_diagnostic_unavailable',diagnostic_stage=stage,error_type=type(diagnostic).__name__)
        except BaseException:pass
    finally:diag.capture_seconds=getattr(diag,'capture_seconds',0)+time.monotonic()-start


def record(adapter,stage,card,*,selector=None,token=None,error=None,recovery=None):
    """Keep diagnostic implementation/serialization errors out of UI control flow."""
    diag=getattr(adapter,'diagnostics',None)
    if diag is None:return
    try:
        method=getattr(diag,'copy_input_state',None)
        if method is None:return
        method(stage,adapter.page,card,selector=selector,token=token,adapter=adapter,error=error,recovery=recovery)
    except BaseException as diagnostic:
        if error is not None:error.add_note('copy_input_diagnostic_failed: '+type(diagnostic).__name__)
        try:diag.event('copy_input_diagnostic_unavailable',diagnostic_stage=stage,error_type=type(diagnostic).__name__)
        except BaseException:pass


def native_summary(events,dropped=0):
    """Observed cycles only: app propagation may hide an event from a listener.

    Missing/unpaired events do not authorize a retry or prove absent input.
    """
    completed=0
    for i in range(max(0,len(events)-2)):
        triplet=events[i:i+3]
        if [e['event'] for e in triplet]!=['pointerdown','pointerup','click']:continue
        if not all(e.get('trusted') and e.get('button')==0 for e in triplet):continue
        if len({e.get('input_target_token') for e in triplet})!=1 or triplet[0].get('input_target_token') is None:continue
        pointer=triplet[0].get('pointer_id')
        if pointer is None or triplet[1].get('pointer_id')!=pointer or triplet[2].get('pointer_id') not in (None,pointer):continue
        completed+=1
    downs=sum(bool(e.get('trusted') and e.get('button')==0 and e['event']=='pointerdown') for e in events)
    return {'events_observed':len(events),'events_dropped':dropped,'completed_primary_cycles':completed,
        'unpaired_observed_pointerdowns':None if dropped else max(0,downs-completed),
        'capture_sequence_status':'no_input_observed' if not events else 'unconfirmed_from_capture' if dropped or downs>completed else 'complete_observed_cycles',
        'primary_pointerdowns':downs,
        'all_observed_trusted':bool(events) and all(e.get('trusted',False) for e in events)}
