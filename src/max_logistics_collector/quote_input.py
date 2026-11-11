"""Native input on a verified quote; never activate a nested mention/link."""
import sys
import time
from uuid import uuid4
from .ui_recovery import UIFieldUnavailable,UIUnsafe,UITargetLost,recoverable

_SAFE_JS=r"""
const interactive='button,a[href],input,select,textarea,label,summary,video,audio,[tabindex],[contenteditable]:not([contenteditable="false"]),[role="button" i],[role="link" i],[role="menuitem" i],[aria-haspopup],[data-lexical-mention],.mention';
const safe=(q,t)=>{
 if(!(t instanceof Element)||!q.contains(t))return false;
 for(let p=t;p&&p!==q;p=p.parentElement)
  if(p.matches(interactive)||typeof p.onclick==='function')return false;
 return true;
};
const describe=n=>n?{tag:n.tagName,classes:[...n.classList],role:n.getAttribute('role'),
 mention:n.matches('.mention,[data-lexical-mention]')}:null;
"""

POINT_JS='''q=>{'''+_SAFE_JS+r"""
 if(!q.isConnected)return {reason:'quote_detached'};
 for(let p=q;p;p=p.parentElement){
  const s=getComputedStyle(p),m=new DOMMatrixReadOnly(s.transform==='none'?undefined:s.transform);
  if(m.a!==1||m.b!==0||m.c!==0||m.d!==1||Number(s.zoom||1)!==1)return {reason:'quote_geometry_unconfirmed'};
 }
 const r=q.getBoundingClientRect(),s=getComputedStyle(q);
 const bx=parseFloat(s.borderLeftWidth)||0,by=parseFloat(s.borderTopWidth)||0;
 const left=Math.max(r.left+bx+1,1),right=Math.min(r.right-(parseFloat(s.borderRightWidth)||0)-1,innerWidth-1);
 const top=Math.max(r.top+by+1,1),bottom=Math.min(r.bottom-(parseFloat(s.borderBottomWidth)||0)-1,innerHeight-1);
 if(right<=left||bottom<=top)return {reason:'quote_not_visible'};
 const blocks=[...q.querySelectorAll(interactive)];
 if(blocks.length>32)return {reason:'quote_interactive_limit',interactive_count:blocks.length};
 const xs=[left,right],ys=[top,bottom];
 for(const n of blocks){const b=n.getBoundingClientRect();
  for(const x of [b.left-1,b.right+1])if(x>left&&x<right)xs.push(x);
  for(const y of [b.top-1,b.bottom+1])if(y>top&&y<bottom)ys.push(y);
 }
 xs.sort((a,b)=>a-b);ys.sort((a,b)=>a-b);
 const points=[{x:left,y:top},{x:right,y:top},{x:left,y:bottom},{x:right,y:bottom}];
 for(let i=1;i<xs.length;i++)for(let j=1;j<ys.length;j++)points.push({x:(xs[i-1]+xs[i])/2,y:(ys[j-1]+ys[j])/2});
 // Prefer exposed outer-quote padding, then a verified noninteractive descendant.
 for(const outerOnly of [true,false])for(const p of points){
  const hit=document.elementFromPoint(p.x,p.y);
  if(safe(q,hit)&&(!outerOnly||hit===q))return {position:{x:p.x-r.left-bx,y:p.y-r.top-by},
   viewport:p,hit:describe(hit),interactive_count:blocks.length};
 }
 return {reason:'quote_safe_hit_unavailable',interactive_count:blocks.length};
}"""

VERIFY_JS='''(q,p)=>{'''+_SAFE_JS+r"""
 if(!q.isConnected)return false;
 const r=q.getBoundingClientRect(),s=getComputedStyle(q);
 return safe(q,document.elementFromPoint(r.left+(parseFloat(s.borderLeftWidth)||0)+p.x,
   r.top+(parseFloat(s.borderTopWidth)||0)+p.y));
}"""

EVENTS_JS='''q=>{'''+_SAFE_JS+r"""
 const events=[];
 const take=e=>{
  if(events.length>=16)return;
  const ancestry=[];for(let p=e.target instanceof Element?e.target:null;p&&ancestry.length<8;p=p.parentElement)ancestry.push(describe(p));
  events.push({event:e.type,at:performance.now(),target:describe(e.target),ancestry,
   trusted:e.isTrusted,button:e.button,pointer_id:e.pointerId??null,
   x:e.clientX,y:e.clientY,inside_quote:q.contains(e.target),safe:safe(q,e.target),quote_connected:q.isConnected});
 };
 for(const t of ['pointerdown','pointerup','click'])document.addEventListener(t,take,true);
 return {read:()=>events,stop:()=>{for(const t of ['pointerdown','pointerup','click'])document.removeEventListener(t,take,true);}};
}"""


def native_completed(events):
    native=[e for e in events if e['trusted']]
    if [e['event'] for e in native]!=['pointerdown','pointerup','click']:return False
    if any(not e['safe'] or not e['inside_quote'] or not e['quote_connected'] or e['button']!=0 for e in native):return False
    down,up,click=native
    return (down['pointer_id'] is not None and up['pointer_id']==down['pointer_id']
            and click['pointer_id'] in (None,down['pointer_id'])
            and all(abs(e['x']-down['x'])<=2 and abs(e['y']-down['y'])<=2 for e in native))


def click_quote(adapter,button,*,guard,save,proof=None):
    """One attempt; the existing operation owns all retries and its deadline."""
    record={'token':uuid4().hex,'started_monotonic':time.monotonic(),'events':[],'native_invoked':False}
    if proof is not None:proof['completed']=False
    observer=None;failure=None
    try:
        button.scroll_into_view_if_needed(timeout=adapter._budget())
        plan=button.evaluate(POINT_JS);record['plan']=plan
        if 'position' not in plan:
            if plan.get('reason')=='quote_detached':raise UITargetLost('quote_target',1)
            raise UIFieldUnavailable(plan['reason'])
        position=plan['position']
        button.hover(position=position,timeout=adapter._budget())
        adapter._capture_history('quote_before_transition')
        guard()
        if not button.evaluate(VERIFY_JS,position):raise UIFieldUnavailable('quote_hit_changed_before_input')
        observer=button.evaluate_handle(EVENTS_JS)
        timeout=adapter._budget()
        record['native_invoked']=True
        try:button.click(position=position,timeout=timeout)
        finally:adapter._capture_history('quote_after_transition',error=sys.exception())
    except BaseException as error:
        failure=error;raise
    finally:
        errors=[]
        if observer is not None:
            try:
                record['events']=observer.evaluate('v=>{v.stop();return v.read();}')
            except BaseException as error:
                errors.append(error);record['capture_error']=type(error).__name__+': '+str(error)
            try:observer.dispose()
            except BaseException as error:
                errors.append(error);record['cleanup_error']=type(error).__name__+': '+str(error)
        record['elapsed_s']=time.monotonic()-record['started_monotonic']
        record['native_completed']=native_completed(record['events'])
        if proof is not None:proof['completed']=record['native_completed'] and not errors
        try:save('quote-input-'+record['token']+'.json',record)
        except BaseException as error:errors.append(error)
        events=record['events']
        if any(not e['safe'] or not e['inside_quote'] for e in events):errors.append(UIUnsafe('quote_native_hit_not_owned'))
        if events and not record['native_completed']:errors.append(UIUnsafe('quote_native_input_incomplete'))
        if record['native_invoked'] and not record['native_completed']:errors.append(UIUnsafe('quote_native_input_unconfirmed'))
        if errors:
            if failure is not None and not recoverable(failure):
                for error in errors:failure.add_note('quote_input_evidence_failed: '+type(error).__name__+': '+str(error))
            elif not isinstance(errors[0],Exception):raise errors[0]
            else:raise UIUnsafe('quote_input_evidence_unconfirmed') from errors[0]
