"""Three state-aware attempts per logical UI operation; nested calls share a cap."""
from contextvars import ContextVar
from contextlib import contextmanager
import time
from uuid import uuid4
import sys
from .experiment import ExperimentError

_active=ContextVar('ui_operation',default=None)
_recovering=ContextVar('ui_recovery_budget',default=None)

class UIExhausted(ExperimentError):
    def __init__(self,operation,attempts,cause=None):
        super().__init__(operation+'_attempts_exhausted')
        self.operation=operation;self.attempts=attempts;self.cause=cause

class UIUnsafe(ExperimentError):
    pass

class UITargetLost(UIExhausted):
    pass

class UIFieldUnavailable(ExperimentError):
    pass

def recoverable(error):
    from playwright.sync_api import Error
    from .diagnostic_file import has_diagnostic_failure
    return (isinstance(error, (Error, UIFieldUnavailable, UIExhausted))
            and not isinstance(error, UITargetLost) and not has_diagnostic_failure(error))

def limit_ms(value):
    recovery=_recovering.get()
    if recovery is not None:
        left=(recovery-time.monotonic())*1000
        if left<=0:raise UIUnsafe('copy_recovery_budget_exhausted')
        return min(value,left)
    current=_active.get()
    if current is None:return value
    left=(min(current['deadline'],current['slice'])-time.monotonic())*1000
    if left<=0:raise UIFieldUnavailable('ui_attempt_deadline')
    return min(value,left)


class CopyRecoveryBudget:
    """At most two seconds of cleanup, shared by a logical operation.

    Cleanup may outlive its failed attempt/operation but never the session.
    This is not an action timeout or another attempt. The live owned-menu guard
    must remain in scope; this object grants time, never permission to close UI.
    """
    def __init__(self,adapter):
        self.adapter=adapter;self.left=2.0;self.deadline=adapter.deadline

    @contextmanager
    def use(self):
        if _recovering.get() is not None:
            yield
            return
        start=time.monotonic()
        ends=[start+self.left]
        for deadline in (self.deadline,self.adapter.deadline):
            if deadline is not None:ends.append(deadline)
        end=min(ends)
        if end<=start:
            if any(d is not None and d<=start for d in (self.deadline,self.adapter.deadline)):
                raise ExperimentError('collection_deadline')
            raise UIUnsafe('copy_recovery_budget_exhausted')
        token=_recovering.set(end)
        try:
            self.adapter._budget()
            yield
        finally:
            self.left=max(0,self.left-(time.monotonic()-start))
            _recovering.reset(token)


def copy_recovery_budget(adapter):
    current=_active.get()
    if current is None:return CopyRecoveryBudget(adapter)
    if 'copy_recovery' not in current:current['copy_recovery']=CopyRecoveryBudget(adapter)
    return current['copy_recovery']


def budget_snapshot(adapter):
    """Diagnostic read only: no reset, default-timeout update or budget grant."""
    now=time.monotonic();current=_active.get();recovery=_recovering.get()
    left=lambda end:None if end is None else max(0,(end-now)*1000)
    return {'monotonic':now,'operation_id':current['id'] if current else None,
        'operation_remaining_ms':left(current['deadline']) if current else None,
        'attempt_remaining_ms':left(current['slice']) if current else None,
        'session_remaining_ms':left(getattr(adapter,'deadline',None)),
        'recovery_remaining_ms':left(recovery)}

def run_ui(adapter,name,action,probe,restore=lambda error:None,*,deadline=None,budget_ms=None):
    """probe(wait_ms) returns None until the owned effect is confirmed.
    action has no private retry loop; nested run_ui executes one shot within the
    parent attempt, never another three-attempt loop. Storage/auth are not caught.
    """
    def auth():
        page=getattr(adapter,'page',None)
        if page is not None and hasattr(page,'evaluate'):
            from .history_reply_probe import require_authenticated
            require_authenticated(page)
    def observe(wait_ms):
        auth();result=probe(wait_ms);auth();return result
    def perform():
        auth();action();auth()
    parent=_active.get()
    if parent is not None:
        result=observe(0)
        if result is not None:return result
        try:perform()
        except BaseException as error:
            if not recoverable(error):raise
            # Like the owning operation, inspect a completed effect before
            # returning a timeout to its caller. No nested retry loop or reset.
            result=observe(max(0,limit_ms(10**9)))
            if result is not None:return result
            raise
        result=observe(max(0,limit_ms(10**9)))
        if result is None:raise UIFieldUnavailable(name+'_effect_unconfirmed')
        return result
    cap=adapter._budget() if budget_ms is None else budget_ms
    # Opt-in full-window lookup policy. Keep the total cap and native guards;
    # a fresh scan must finish all candidates before asserting uniqueness.
    weights=(getattr(adapter,'copy_attempt_weights',(1,1,1)) if name=='copy_link' else
             getattr(adapter,'lookup_attempt_weights',(1,1,1)) if name in ('message_lookup','recheck_field_lookup') else (1,1,1))
    if (not isinstance(weights,tuple) or len(weights)!=3
        or any(type(w) is not int or w<=0 for w in weights)):
        raise ValueError('invalid_copy_attempt_weights' if name=='copy_link' else 'invalid_lookup_attempt_weights')
    end=min(deadline or float('inf'),time.monotonic()+cap/1000,
            adapter.deadline if adapter.deadline is not None else float('inf'))
    state={'deadline':end,'slice':end,'id':str(uuid4())};token=_active.set(state);last=None;used=0
    try:
        for number in range(1,4):
            if time.monotonic()>=end:break
            used=number
            now=time.monotonic()
            state['slice']=now+(end-now)*weights[number-1]/sum(weights[number-1:])
            adapter._event('ui_attempt',operation=name,operation_id=state['id'],attempt=number,max_attempts=3)
            try:
                result=observe(0)
                if result is not None:return result
                perform()
            except BaseException as error:
                if not recoverable(error):raise
                last=error
                adapter._event('ui_attempt_error',operation=name,operation_id=state['id'],attempt=number,error_type=type(error).__name__,call_log=str(error))
            # Inspect effect even when action returned a timeout.
            try:result=observe(max(0,(state['slice']-time.monotonic())*1000))
            except BaseException as error:
                if not recoverable(error):raise
                last=error;result=None
            if result is not None:return result
            # Recovery has the remaining common budget, not a reset timeout.
            state['slice']=end
            if number<3 and time.monotonic()<end:
                try:restore(last)
                except BaseException as error:
                    if not recoverable(error):raise
                    last=error;break
        raise UIExhausted(name,used,last) from last
    finally:
        _active.reset(token)
        stats=getattr(adapter,'ui_operations',{})
        entry=stats.setdefault(name,{'operations':0,'attempts':0})
        entry['operations']+=1;entry['attempts']+=used;adapter.ui_operations=stats
        # Attempt slices must not leak into unrelated diagnostics/teardown.
        page=getattr(adapter,'page',None)
        if page is not None and not page.is_closed():
            left=adapter.contract.timeout_ms
            if adapter.deadline is not None:left=min(left,max(1,(adapter.deadline-time.monotonic())*1000))
            page.set_default_timeout(left)

def restore_after_error(adapter,error):
    """Dismiss only a menu proven to belong to this operation; never a draft."""
    from .history_reply_probe import require_authenticated
    from .reply_author import ReplyAuthorResolver
    resolver=ReplyAuthorResolver(adapter)
    require_authenticated(adapter.page);resolver.safe()
    menus=adapter.page.locator('[role="menu"]')
    visible=[menus.nth(i) for i in range(menus.count()) if menus.nth(i).is_visible()]
    if visible:
        if len(visible)!=1 or not getattr(error,'copy_owned_input',False):
            raise UIUnsafe('unowned_menu_after_error')
        if not getattr(error,'copy_input_completed',False):raise UIUnsafe('native_input_completion_unconfirmed')
        adapter._budget();adapter.page.keyboard.press('Escape')
        if visible[0].is_visible():raise UIUnsafe('owned_menu_close_unconfirmed')
    require_authenticated(adapter.page);resolver.safe()

class InputEvidence:
    """Owned trusted cycle plus API invocation; missing capture proves no absence."""
    def __init__(self,node,selector,*,button=0):
        if button not in (0,2):raise ValueError('unsupported_native_button')
        self.invoked=False
        self.handle=node.evaluate_handle("""(n,{selector,button:expectedButton})=>{
            const state={started:false,completed:false,invalid:false,events:[]};
            let target=null,pointer=null,point=null;
            const take=e=>{
                if(!e.isTrusted)return;
                const b=e.target instanceof Element?e.target.closest(selector):null;
                if(!b||!n.contains(b)){
                    if(state.started&&!state.completed)state.invalid=true;
                    return;
                }
                state.started=true;
                if(state.events.length>=3){state.invalid=true;state.completed=false;return;}
                state.events.push(e.type);
                if(e.type==='pointerdown'){
                    target=b;pointer=e.pointerId;point={x:e.clientX,y:e.clientY};
                    if(!n.isConnected||!b.isConnected||state.events.length!==1)state.invalid=true;
                }else if(b!==target||pointer==null||
                    (e.type==='pointerup'?e.pointerId!==pointer:!([undefined,pointer].includes(e.pointerId))))state.invalid=true;
                if(e.button!==expectedButton||!point||Math.abs(e.clientX-point.x)>2||Math.abs(e.clientY-point.y)>2)state.invalid=true;
                state.completed=!state.invalid&&state.events.join(',')===(expectedButton===2?'pointerdown,pointerup':'pointerdown,pointerup,click');
            };
            for(const t of ['pointerdown','pointerup','click'])document.addEventListener(t,take,true);
            return {state,reset:()=>{state.started=false;state.completed=false;state.invalid=false;state.events=[];target=null;pointer=null;point=null;},
                stop:()=>{for(const t of ['pointerdown','pointerup','click'])document.removeEventListener(t,take,true);}};
        }""",{'selector':selector,'button':button})
    def begin(self):
        self.require_retry_safe()
        self.handle.evaluate('v=>v.reset()');self.invoked=False
    def confirmed(self):
        return bool(self.handle.evaluate('v=>v.state.completed&&!v.state.invalid'))
    def require_retry_safe(self):
        try:state=self.handle.evaluate('v=>v.state')
        except Exception as error:raise UIUnsafe('native_input_evidence_unavailable') from error
        if (self.invoked or state['started']) and not state['completed']:
            error=UIUnsafe('native_input_completion_unconfirmed')
            import json
            error.add_note('native_input_last_attempt: '+json.dumps({'api_invoked':self.invoked,**state},sort_keys=True))
            raise error
    def click(self,target,**options):
        # Callers evaluate budgets and validate identity before entering this API.
        # A timeout raised by click itself cannot establish that no input occurred.
        self.require_retry_safe();self.invoked=True;failure=None
        try:return target.click(**options)
        except BaseException as error:failure=error;raise
        finally:
            try:self.require_retry_safe()
            except BaseException as error:
                if failure is not None and not recoverable(failure):
                    failure.add_note('native_input_evidence_failed: '+type(error).__name__+': '+str(error))
                else:raise
    def close(self):
        original=sys.exception();unsafe=None
        try:self.require_retry_safe()
        except BaseException as error:unsafe=error
        cleanup=None
        try:self.handle.evaluate('v=>v.stop()')
        except BaseException as error:cleanup=error
        try:self.handle.dispose()
        except BaseException as error:
            if cleanup is None:cleanup=error
            else:cleanup.add_note('input_evidence_dispose_failed: '+type(error).__name__)
        if cleanup is not None:
            primary=original if original is not None else unsafe
            if primary is None:raise cleanup
            primary.add_note('input_evidence_cleanup_failed: '+type(cleanup).__name__)
        if unsafe is not None:
            if original is None or recoverable(original):raise unsafe
            original.add_note('native_input_evidence_failed: '+type(unsafe).__name__+': '+str(unsafe))
