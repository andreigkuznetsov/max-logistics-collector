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
    return isinstance(error,(Error,UIFieldUnavailable,UIExhausted)) and not isinstance(error,UITargetLost)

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
    end=min(deadline or float('inf'),time.monotonic()+cap/1000,
            adapter.deadline if adapter.deadline is not None else float('inf'))
    state={'deadline':end,'slice':end,'id':str(uuid4())};token=_active.set(state);last=None;used=0
    try:
        for number in range(1,4):
            if time.monotonic()>=end:break
            used=number
            state['slice']=time.monotonic()+(end-time.monotonic())/(4-number)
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
    """Read-only native event evidence on one pinned object; not a locator."""
    def __init__(self,node,selector):
        self.handle=node.evaluate_handle("""(n,selector)=>{
            const state={started:false,completed:false};
            const take=e=>{const b=e.target instanceof Element?e.target.closest(selector):null;
                if(b&&n.contains(b)){state.started=true;if(e.type==='pointerup'||e.type==='click')state.completed=true;}};
            for(const t of ['pointerdown','pointerup','click'])n.addEventListener(t,take,true);
            return {state,reset:()=>{state.started=false;state.completed=false;},
                stop:()=>{for(const t of ['pointerdown','pointerup','click'])n.removeEventListener(t,take,true);}};
        }""",selector)
    def begin(self):self.handle.evaluate('v=>v.reset()')
    def confirmed(self):
        state=self.handle.evaluate('v=>v.state')
        return bool(state['started'] and state['completed'])
    def require_retry_safe(self):
        state=self.handle.evaluate('v=>v.state')
        if state['started'] and not state['completed']:raise UIUnsafe('native_input_completion_unconfirmed')
    def close(self):
        original=sys.exception()
        try:
            self.handle.evaluate('v=>v.stop()');self.handle.dispose()
        except BaseException as error:
            if original is None:raise
            original.add_note('input_evidence_cleanup_failed: '+type(error).__name__)
