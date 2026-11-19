"""Opt-in isolated diagnostic reader. It never emits confirmed coverage."""
from contextlib import contextmanager
from dataclasses import dataclass, asdict, replace
from datetime import UTC, datetime
from pathlib import Path
import argparse
import ctypes
from ctypes import wintypes as w
import json
import multiprocessing as mp
import os
import time

from .message_refresh import Batch, RefreshCancelled, execute
from .storage import RunScope, RequestedPeriod, MessageObservation, AuthorReading
from .max_browser import parse_day


class DiagnosticStop(Exception):
    pass


@dataclass(frozen=True)
class Limits:
    seconds: float = 1800
    scrolls: int = 200
    unique: int = 40
    copies: int = 50
    operation_ms: int = 30000
    transition_ms: int = 15000
    navigation_s: int = 90

    def __post_init__(self):
        if (isinstance(self.seconds,bool) or not 0 < self.seconds <= 7200 or
                any(type(v) is not int or not 1 <= v <= maximum for v,maximum in
                    ((self.scrolls,200),(self.unique,10000),(self.copies,30000))) or
                type(self.operation_ms) is not int or not 100<=self.operation_ms<=30000 or
                type(self.transition_ms) is not int or not 100<=self.transition_ms<=30000 or
                type(self.navigation_s) is not int or not 10<=self.navigation_s<=120):
            raise ValueError('diagnostic_limits')


class Budget:
    def __init__(self, limits, deadline, cancel, *, clock=time.monotonic):
        self.limits=limits; self.deadline=deadline; self.cancel=cancel; self.clock=clock
        self.scrolls=0; self.copies=0; self.keys=set()
        self.stop_reason=None
        self.telemetry=None

    def check(self, *, counters=True):
        if self.cancel.is_set():raise RefreshCancelled()
        if self.clock() >= self.deadline:raise DiagnosticStop('time_limit')
        if counters:
            for value,maximum,reason in ((self.scrolls,self.limits.scrolls,'scroll_limit'),
                    (self.copies,self.limits.copies,'copy_limit'),(len(self.keys),self.limits.unique,'unique_limit')):
                if value >= maximum:raise DiagnosticStop(reason)

    def ms(self, cap=None):
        self.check(counters=False)
        if cap is None:cap=self.limits.operation_ms
        return max(1,min(cap,int((self.deadline-self.clock())*1000)))

    def reserve(self, kind):
        self.check()
        if kind=='scroll':self.scrolls+=1
        elif kind=='copy':self.copies+=1
        else:raise ValueError('diagnostic_operation')

    def identify(self, key):
        if key not in self.keys and len(self.keys)>=self.limits.unique:
            raise DiagnosticStop('unique_limit')
        self.keys.add(key)

    def values(self):
        return dict(scrolls=self.scrolls,copies=self.copies,unique=len(self.keys),
                    elapsed_limit_s=self.limits.seconds)


def wait_for_history(page, contract, budget, diagnostics, title, *, allow_chat_list=False):
    """Observe readiness, never equate DOMContentLoaded/zero roots with logout.

    Uses the unchanged contract and existing auth guard. No native input, seek,
    fixed long pause or new phase deadline. The parent also bounds stuck calls.
    """
    from .history_reply_probe import require_authenticated
    from contextlib import nullcontext
    from .chat_navigation import NavigationContract
    trace=getattr(diagnostics,'telemetry',None);previous=None;iteration=0
    while True:
        budget.check(counters=False)
        page.set_default_timeout(budget.ms())
        with trace.purpose('readiness_auth') if trace else nullcontext():require_authenticated(page)
        with trace.purpose('readiness_observe') if trace else nullcontext():
            state=page.evaluate('''c=>{
            const visible=n=>{const r=n.getBoundingClientRect(),s=getComputedStyle(n);
                return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none';};
            const roots=[...document.querySelectorAll(c.timeline)];
            const titles=[...document.querySelectorAll(c.title)];
            return {history_count:roots.length,history_visible:roots.length===1&&visible(roots[0]),
                title_count:titles.length,title_visible:titles.length===1&&visible(titles[0]),
                title_matches:titles.length===1&&titles[0].innerText===c.expected,
                message_count:roots.length===1?roots[0].querySelectorAll(c.message).length:0,
                ready_state:document.readyState,visibility:document.visibilityState,
                ...(c.rows?{chat_rows_visible:[...document.querySelectorAll(c.rows)].filter(visible).length,
                  matching_chat_rows:[...document.querySelectorAll(c.rows)].filter(n=>visible(n)&&n.querySelectorAll(c.row_title).length===1&&n.querySelector(c.row_title).innerText===c.expected).length}:{})};
        }''',dict(timeline=contract.timeline,title=contract.chat_title,expected=title,message=contract.message,
                  rows=NavigationContract().chat_buttons if allow_chat_list else None,row_title=NavigationContract().row_title))
        iteration+=1
        if trace:
            trace.emit('point','state','readiness_observation',state=state)
            trace.heartbeat(dict(state,iteration=iteration))
        structural={k:v for k,v in state.items() if k!='message_count'}
        structural['has_messages']=bool(state['message_count'])
        if structural!=previous:
            diagnostics.event('readiness_state',state=state,remaining_s=max(0,budget.deadline-budget.clock()))
            diagnostics.history_state('readiness_transition',page,contract.timeline,
                                      count_at_failure=state['history_count'])
            previous=structural
        if state['history_count']>1 or state['title_count']>1:
            raise DiagnosticStop('readiness_ambiguous')
        if allow_chat_list and state['chat_rows_visible']:
            diagnostics.event('chat_list_ready',state=state,remaining_s=max(0,budget.deadline-budget.clock()))
            return state
        if state['title_count']==1 and state['title_visible'] and not state['title_matches'] and not allow_chat_list:
            raise DiagnosticStop('target_chat_mismatch')
        if (state['history_count']==1 and state['history_visible'] and state['message_count'] and
                state['title_visible'] and state['title_matches']):
            budget.check(counters=False)
            diagnostics.event('readiness_candidate',remaining_s=max(0,budget.deadline-budget.clock()))
            return state
        with trace.purpose('readiness_poll_pause') if trace else nullcontext():page.wait_for_timeout(budget.ms(100))


def select_chat(adapter,budget,diagnostics):
    """Reuse current native navigator with the same counters/deadline/IO guard."""
    from .chat_navigation import ChatNavigator
    from .reply_ui import EDITOR_JS,DEFAULT_SETTINGS,assert_empty
    from contextlib import nullcontext
    trace=getattr(diagnostics,'telemetry',None)
    class Navigator(ChatNavigator):
        def _position_confirmation_card(self,node):
            budget.reserve('scroll')
            return super()._position_confirmation_card(node)
        def _remaining(self,cap=None):
            budget.check()
            value=min(super()._remaining(cap),budget.ms(cap or adapter.contract.timeout_ms))
            self.page.set_default_timeout(value)
            return value
        def _save_report(self,value):
            actions=value.get('actions',[])
            if trace:trace.emit('point','state','chat_navigation',state=dict(
                selection_started='open_unique_exact_title' in actions,chat_selected='target_header_visible' in actions,
                chat_already_open='target_already_open' in actions,target_history_ready='target_history_ready' in actions,
                chat_confirmed=value.get('confirmed',False),**budget.values()))
            with trace.span('diagnostic','navigation_persistence',max_s=1) if trace else nullcontext():
                super()._save_report(value)
    budget.check()
    state=adapter.page.evaluate(EDITOR_JS,DEFAULT_SETTINGS)
    assert_empty(state,configured=bool(state['global_editor_count']))
    previous=getattr(adapter,'recovery_enabled',False)
    adapter.recovery_enabled=True
    try:
        nav=Navigator(adapter,deadline=min(budget.deadline,budget.clock()+budget.limits.navigation_s),
            save=lambda value:diagnostics.event('chat_navigation',report=value))
        return nav.select_chat()
    finally:
        adapter.recovery_enabled=previous
        adapter.deadline=budget.deadline


def bounded_adapter(page, contract, scope, period, offset, *, budget, diagnostics, title):
    from .refresh_sources import make_max_adapter
    base=make_max_adapter(page,contract,scope,period,offset,cancel=budget.cancel,
        deadline=budget.deadline,expected_title=title,diagnostics=diagnostics)
    # Same observed card/own-slot/nonce path, with limits covering preflight too.
    class Bounded(type(base)):
        def _event(self,name,**details):
            # Recovery's actual attempts share the same cap, including navigation.
            if name=='ui_attempt' and details.get('operation')=='copy_link':budget.reserve('copy')
            return super()._event(name,**details)
        def prepare_chat_row(self,row):
            def visible():return row.evaluate('''n=>{
                const r=n.getBoundingClientRect(),p=n.closest('.scrollListScrollable').getBoundingClientRect();
                return n.isConnected&&r.width>0&&r.height>0&&r.top>=Math.max(0,p.top)&&r.bottom<=Math.min(innerHeight,p.bottom);
            }''')
            budget.check()
            if not visible():
                budget.reserve('scroll');row.scroll_into_view_if_needed(timeout=budget.ms())
                budget.check()
                if not visible():raise DiagnosticStop('navigation_row_not_fully_visible')
        def _timeline(self):
            value=super()._timeline()
            header=self.page.locator(self.contract.chat_title)
            if header.count()!=1 or not header.is_visible() or header.inner_text()!=self.expected_title:
                raise DiagnosticStop('target_chat_lost')
            return value

        def _budget(self):
            budget.check(counters=False)
            return super()._budget() # Existing operation/slice/session deadlines.

        def _read_card_recovering(self,node,day,day_raw):
            value=super()._read_card_recovering(node,day,day_raw)
            instant=value[2].replace(tzinfo=self.offset).astimezone(UTC)
            self._event('existing_reader_clock',day=day.isoformat(),local=value[2].isoformat(),
                in_period=self.period.requested_from<=instant<self.period.requested_to)
            return value

        def _copy_key(self,node):
            def visible(*,whole):
                return node.evaluate('''(n,s)=>{
                    const root=n.closest(s.selector);if(!n.isConnected||!root)return false;
                    const a=n.getBoundingClientRect(),r=root.getBoundingClientRect(),style=getComputedStyle(n);
                    if(a.width<=0||a.height<=0||style.visibility==='hidden'||style.display==='none')return false;
                    if(s.whole)return a.top>=Math.max(0,r.top)&&a.bottom<=Math.min(innerHeight,r.bottom);
                    return a.bottom>Math.max(0,r.top)&&a.top<Math.min(innerHeight,r.bottom)&&
                        a.right>Math.max(0,r.left)&&a.left<Math.min(innerWidth,r.right);
                }''',dict(selector=self.contract.timeline,whole=whole))
            budget.check()
            if not visible(whole=True):
                # Account for card positioning explicitly, rather than letting
                # Playwright silently scroll dozens of offscreen DOM cards.
                budget.reserve('scroll');node.scroll_into_view_if_needed(timeout=budget.ms())
                budget.check()
                # The shipped native copy pins its own control/target and checks
                # the fresh key plus fields/day. A tall card or a clipped border
                # need not fit wholly in the history viewport to use that path.
                if not visible(whole=False):raise DiagnosticStop('identity_card_not_visible')
            root=self._timeline()
            position=root.evaluate('n=>[n.scrollTop,n.scrollLeft,scrollX,scrollY]')
            if not getattr(self,'recovery_enabled',False):budget.reserve('copy')
            key=super()._copy_key(node);budget.identify(key)
            after=root.evaluate('n=>[n.scrollTop,n.scrollLeft,scrollX,scrollY]')
            if position!=after:
                self.diagnostics.event('copy_history_position_change',before=position,after=after)
                if position[1:]!=after[1:]:raise DiagnosticStop('copy_page_position_changed')
                budget.reserve('scroll')
                # The shipped caller rechecks the same card's fields/day after
                # fresh key extraction. History scrollTop can change on loading;
                # geometry alone is not evidence of a changed message identity.
            return key

        def _scroll(self,timeline,*,newest=False):
            from .reply_author import ReplyAuthorResolver
            ReplyAuthorResolver(self).safe()
            budget.reserve('scroll');self._budget()
            self.scrolls+=1
            position=timeline.evaluate('''(n,newest)=>{
                const before=n.scrollTop;
                n.scrollTop=newest?n.scrollHeight:0;
                return {before,after:n.scrollTop,height:n.scrollHeight,viewport:n.clientHeight,
                    direction:getComputedStyle(n).flexDirection};
            }''',newest)
            self._event('history_scroll',number=self.scrolls,newest=newest,position=position)

    value=Bounded(page,contract,scope,period,offset,deadline=budget.deadline,expected_title=title,
        diagnostics=diagnostics,quiet_limit=3,transition_wait_ms=budget.limits.transition_ms)
    value.recovery_enabled=True;value.navigation_budget_s=budget.limits.navigation_s;value.card_limit=1000
    return value


def history_window_shape(timeline,contract):
    """Same raw/configured check as the previous diagnostic traversal, one DOM read."""
    from .service_events import classify_control
    from collections import Counter
    shape=timeline.evaluate('''(root,c)=>{
        const all=[...root.querySelectorAll('.messageWrapper')];
        const other=all.filter(n=>!n.matches(c.message));
        return {all:all.length,selected:root.querySelectorAll(c.message).length,
            unknown:other.length,candidates:other.slice(0,64).map(n=>{
                const html=n.outerHTML;return {html:html.slice(0,12000),truncated:html.length>12000};}),
            outside_history:[...root.ownerDocument.querySelectorAll('.messageWrapper')].filter(n=>!root.contains(n)).length,
            busy:!!root.querySelector('[aria-busy="true"],.loader,.spinner,.skeleton'),
            top:root.scrollTop,height:root.scrollHeight,viewport:root.clientHeight};
    }''',{'message':contract.message})
    services=Counter()
    for candidate in shape.pop('candidates'):
        if candidate['truncated']:continue
        classification=classify_control(candidate['html'])
        if classification['kind']=='service_event':services[classification['event_type']]+=1
    shape['service_observations']=sum(services.values())
    shape['service_types']=dict(services)
    shape['unknown']-=shape['service_observations']
    # Never persist classifier participant displays or its source markup here.
    return shape


def read_existing(adapter,budget,*,record=lambda value:None):
    """Use the shipped BrowserAdapter.read_pass, without a second collector."""
    def guard(stage):
        budget.check(counters=False)
        shape=history_window_shape(adapter._timeline(),adapter.contract)
        record(dict(stage='existing_reader_shape',at=stage,shape=shape,**budget.values()))
        if shape['unknown'] or shape['all']!=shape['selected']+shape['service_observations']:
            if adapter.diagnostics is not None:
                adapter.diagnostics.history_state('existing_reader_unknown_card',adapter.page,
                    adapter.contract.timeline+' .messageWrapper:not('+adapter.contract.message+')')
            raise DiagnosticStop('unknown_card')
        # History-level loaders concern coverage; the working reader can read
        # already loaded cards. Each own body still rejects loading/unknown data.
        if not shape['all']:raise DiagnosticStop('empty_window_unconfirmed')
    def window(value):
        guard('window_after')
        budget.check(counters=False)
        record(dict(stage='existing_reader_window',number=value['number'],cards=value['cards'],
            outside_period=value['outside_period'],stable=value['stable'],keys=[asdict(k) for k in value['keys']],
            full_segment_proven=False,**budget.values()))
    adapter.window_observer=window
    adapter._seek_newest(adapter._timeline())
    if adapter.diagnostics is not None:
        adapter.diagnostics.history_state('existing_reader_day_context',adapter.page,adapter.contract.day)
    guard('before_read')
    # Existing addressed mode avoids parsing unrelated days; newest preparation
    # still uses the shipped traversal before narrowing to the requested day.
    for observation in adapter.read_pass(1,prepare_newest=False):
        yield Batch((observation,))
    record(dict(stage='existing_reader_stop',reason=adapter.pass_stops.get(1),full_segment_proven=False,**budget.values()))
    # execute() reports unconfirmed coverage separately; it is not a read error.


def read_windows(adapter, budget, *, record=lambda value:None):
    """Read all identified entries (including boundary anchors) within the cap.

    Shared IDs are only a gap guard. No full-segment authority exists in the DOM
    contract; even both anchors and overlap never become Batch.checked.
    """
    seen={};previous=None;upper=False;lower=False;number=0
    while True:
        budget.check();timeline=adapter._timeline();c=adapter.contract
        shape=history_window_shape(timeline,c)
        record(dict(stage='window_before',number=number,shape=shape))
        if shape['unknown'] or shape['all']!=shape['selected']+shape['service_observations']:raise DiagnosticStop('unknown_card')
        if shape['busy']:raise DiagnosticStop('loading_not_confirmed')
        if not shape['all']:raise DiagnosticStop('empty_window_unconfirmed')
        original=timeline.inner_text();nodes=timeline.locator(c.day+', '+c.message).element_handles()
        day=None;raw=None;keys=[];last_time=None
        try:
            for node in nodes:
                budget.check()
                if node.evaluate('(n,s)=>n.matches(s)',c.day):
                    raw=node.inner_text();day=parse_day(raw,adapter.clock().astimezone(adapter.offset),c.calendar_year)
                    continue
                if day is None:raise DiagnosticStop('day_unconfirmed')
                fields=adapter._fields(node,day=day,day_raw=raw)
                reading,local=adapter._message_time(node,day,fields[2],raw)
                instant=local.replace(tzinfo=adapter.offset).astimezone(UTC)
                if last_time is not None and instant<last_time:raise DiagnosticStop('window_order_unconfirmed')
                last_time=instant
                key=adapter._copy_key(node)
                fields=adapter._confirm_message_reading(node,key,fields,day,raw)
                observation=MessageObservation(key,adapter.clock(),fields[0],
                    AuthorReading(fields[1],'message_header') if fields[1] else None,reading)
                payload=observation.payload()
                if key in seen and seen[key]!=payload:raise DiagnosticStop('card_changed_inside_pass')
                duplicate=key in seen;seen[key]=payload;keys.append(key)
                upper=upper or instant>=adapter.period.requested_to
                lower=lower or instant<adapter.period.requested_from
                if not duplicate and adapter.period.requested_from<=instant<adapter.period.requested_to:
                    yield Batch((observation,))
                budget.check()
                if lower and not upper:raise DiagnosticStop('upper_boundary_unconfirmed')
            stable=timeline.evaluate('''(root,v)=>{
                const now=[...root.querySelectorAll(v.selector)];
                return now.length===v.nodes.length&&now.every((n,i)=>n===v.nodes[i]);
            }''',{'selector':c.day+', '+c.message,'nodes':nodes}) and timeline.inner_text()==original
            if not stable:raise DiagnosticStop('window_changed_during_copy')
        finally:
            for node in nodes:node.dispose()
        shared=set(keys)&set(previous or ())
        record(dict(stage='window_after',number=number,keys=[asdict(k) for k in keys],
            upper_anchor_observed=upper,lower_anchor_observed=lower,shared=len(shared),
            full_segment_proven=False,**budget.values()))
        if previous is not None and not shared:raise DiagnosticStop('window_gap')
        if upper and lower:raise DiagnosticStop('bounded_interval_observed_not_exhaustive')
        previous=tuple(keys);budget.check();adapter._scroll(timeline);budget.check()
        # Small cooperative waits, never a refreshed operation/session deadline.
        from contextlib import nullcontext
        trace=budget.telemetry
        with trace.span('phase','history_transition_wait') if trace else nullcontext():
            until=min(budget.deadline,time.monotonic()+5)
            while timeline.inner_text()==original:
                budget.check(counters=False)
                if trace:trace.heartbeat(budget.values())
                if time.monotonic()>=until:raise DiagnosticStop('no_observable_progress')
                adapter.page.wait_for_timeout(min(50,budget.ms(50)))
        number+=1


class DiagnosticSource:
    label='Диагностическое чтение - полнота DOM не подтверждается'
    def __init__(self, settings, budget, directory):
        self.settings=settings;self.budget=budget;self.directory=Path(directory)
        self.scope=RunScope('max','max_link',settings['chat_id'])

    @contextmanager
    def open(self, period, cancel, progress):
        from .max_browser import load_contract,parse_offset
        from .diagnostic_trace import observed_diagnostics,attach_signals
        from .access import session_gate
        from playwright.sync_api import sync_playwright
        b=self.budget;cfg=self.settings
        trace=b.telemetry
        if trace is None:raise ValueError('diagnostic_supervisor_required')
        contract=replace(load_contract(cfg['contract']),timeout_ms=b.limits.operation_ms,max_scrolls=b.limits.scrolls)
        diag=observed_diagnostics(self.directory,trace)
        def batches():
            context=None;engine=None
            try:
                b.check()
                if cfg.get('browsers_path'):os.environ['PLAYWRIGHT_BROWSERS_PATH']=cfg['browsers_path']
                with session_gate(profile_dir=Path(cfg['profile']).parent,mode='maintenance',timeout=0):
                    try:
                        with trace.span('phase','driver_start'):
                            with trace.span('call','PlaywrightManager.start'):engine=trace.wrap(sync_playwright().start())
                        with trace.span('phase','browser_launch'):
                            context=engine.chromium.launch_persistent_context(cfg['profile'],headless=bool(cfg.get('fixture_html')),
                                accept_downloads=False,permissions=['clipboard-read','clipboard-write'],
                                timeout=b.ms(30000),executable_path=cfg.get('executable'),args=['--disable-background-networking'])
                        try:
                            with trace.span('phase','context_setup'):
                                context.set_default_timeout(b.ms())
                                if cfg.get('fixture_html'):
                                    context.route('**/*',lambda route:route.fulfill(status=200,content_type='text/html',body=cfg['fixture_html']))
                            with trace.span('phase','page_create'):page=context.new_page();b.check()
                            with trace.span('phase','signal_observers'):attach_signals(page,trace)
                            with trace.span('phase','navigation'):
                                page.goto(cfg['url'],wait_until='domcontentloaded',timeout=b.ms(30000))
                            if cfg.get('_test_protocol_hang'):
                                with trace.purpose('fault_protocol'):page.evaluate('()=>{while(true){}}')
                            if cfg.get('_test_diagnostic_hang'):
                                with trace.span('diagnostic','fault_capture',max_s=1):page.evaluate('()=>{while(true){}}')
                            with trace.span('phase','readiness_wait'):wait_for_history(page,contract,b,diag,cfg['title'],allow_chat_list=True)
                            adapter=bounded_adapter(page,contract,self.scope,period,parse_offset('+03:00'),
                                budget=b,diagnostics=diag,title=cfg['title'])
                            with trace.span('phase','chat_selection'):select_chat(adapter,b,diag)
                            diag.event('preflight_begin',**b.values())
                            with trace.span('phase','preflight'):
                                nodes=adapter._timeline().locator(contract.message).element_handles()
                                try:
                                    visible=[n for n in nodes if n.evaluate('''(n,s)=>{
                                        const a=n.getBoundingClientRect(),r=n.closest(s).getBoundingClientRect();
                                        return n.isConnected&&a.width>0&&a.height>0&&a.top>=Math.max(0,r.top)&&a.bottom<=Math.min(innerHeight,r.bottom);
                                    }''',contract.timeline)]
                                    if not visible:raise DiagnosticStop('no_visible_identity_card')
                                    adapter.preflight(selected_node=visible[0])
                                finally:
                                    for n in nodes:n.dispose()
                            with trace.span('phase','message_reading'):
                                yield from read_existing(adapter,b,record=lambda value:diag.event('diagnostic_window',detail=value))
                        except BaseException as error:
                            try:diag.failure('diagnostic',error,page if 'page' in locals() else None)
                            except BaseException as diagnostic_error:error.add_note('diagnostic_capture_failed: '+type(diagnostic_error).__name__)
                            raise
                        finally:
                            if context is not None:
                                with trace.span('phase','browser_close'):context.close()
                    finally:
                        if engine is not None:
                            with trace.span('phase','driver_stop'):engine.stop()
            except RefreshCancelled:raise
            except Exception as error:
                code=str(error) if isinstance(error,DiagnosticStop) else type(error).__name__
                b.stop_reason=code
                diag.event('diagnostic_stop',code=code,full_segment_proven=False,**b.values())
                yield Batch(errors=('Диагностика остановлена: '+code+'. Полнота периода не подтверждена.',))
        yield batches()


def _job():
    """Existing Windows KILL_ON_JOB_CLOSE pattern, only for our newborn worker."""
    class Basic(ctypes.Structure):
        _fields_=[('process_time',ctypes.c_int64),('job_time',ctypes.c_int64),('flags',w.DWORD),('min_ws',ctypes.c_size_t),('max_ws',ctypes.c_size_t),('active',w.DWORD),('affinity',ctypes.c_size_t),('priority',w.DWORD),('scheduling',w.DWORD)]
    class IO(ctypes.Structure):
        _fields_=[(n,ctypes.c_uint64) for n in ('reads','writes','other','read_bytes','write_bytes','other_bytes')]
    class Extended(ctypes.Structure):
        _fields_=[('basic',Basic),('io',IO),('process_memory',ctypes.c_size_t),('job_memory',ctypes.c_size_t),('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    for name,args,ret in (
        ('CreateJobObjectW',[ctypes.c_void_p,w.LPCWSTR],w.HANDLE),
        ('SetInformationJobObject',[w.HANDLE,ctypes.c_int,ctypes.c_void_p,w.DWORD],w.BOOL),
        ('AssignProcessToJobObject',[w.HANDLE,w.HANDLE],w.BOOL),
        ('TerminateJobObject',[w.HANDLE,w.UINT],w.BOOL),('CloseHandle',[w.HANDLE],w.BOOL)):
        fn=getattr(k,name);fn.argtypes=args;fn.restype=ret
    handle=k.CreateJobObjectW(None,None)
    if not handle:raise ctypes.WinError(ctypes.get_last_error())
    info=Extended();info.basic.flags=0x2000
    if not k.SetInformationJobObject(handle,9,ctypes.byref(info),ctypes.sizeof(info)):
        k.CloseHandle(handle);raise ctypes.WinError(ctypes.get_last_error())
    return k,handle


def _worker(settings, limits, deadline, go, cancel, result_path,channel):
    # No browser or writable DB before the parent assigns this process to its job.
    from .diagnostic_trace import Trace
    trace=Trace(channel,deadline)
    with trace.span('phase','worker_admission'):
        if not go.wait(max(0,deadline-time.monotonic())):return
    result_path=Path(result_path)
    try:
        with trace.span('phase','settings_validation'):validate_settings(settings,Path(result_path))
        budget=Budget(limits,deadline,cancel)
        budget.telemetry=trace
        if settings.get('_test_hang'):
            # Only reachable by direct test API, never an admitted live manifest.
            with trace.span('phase','fault_worker_loop'):
                while True:time.sleep(1)
        source=DiagnosticSource(settings,budget,result_path.parent)
        period=RequestedPeriod(settings['from'],settings['to'])
        def progress(value):
            trace.emit('point','progress','collection_progress',state=budget.values())
            if value['stage']=='Сохранение сообщений':
                trace.emit('point','progress','committed_messages',state=dict(budget.values(),saved_count_lower_bound=value['messages_read']))
                with trace.span('diagnostic','progress_persistence',max_s=1):
                    if settings.get('_test_progress_hang'):
                        while True:time.sleep(1)
                    write_json(result_path.parent/'progress.json',dict(saved_count_lower_bound=value['messages_read'],**budget.values()))
        with trace.span('phase','collection_execute'):
            result=execute(settings['workspace'],source,period,cancel=cancel,progress=progress)
        value=dict(status=result.status,coverage='unknown',checked=[],messages_read=result.messages_read,
            counts=result.message_counts,read_errors=result.read_errors,run_id=result.run_id,
            stop_reason=budget.stop_reason or ('cancelled' if result.status=='cancelled' else 'unconfirmed'),**budget.values())
    except BaseException as error:
        value=dict(status='error',coverage='unknown',checked=[],error_type=type(error).__name__)
    with trace.span('diagnostic','worker_result_persistence',max_s=1):
        if settings.get('_test_worker_result_hang'):
            while True:time.sleep(1)
        write_json(result_path,value)


def supervise(settings, limits, result_path, *, cancel_file=None,_worker_started=None,_completion_source_commit=None):
    """Whole worker/browser tree is bounded, including stuck protocol/close calls."""
    start=time.monotonic();deadline=start+limits.seconds
    result_path=Path(result_path);worker_path=result_path.parent/'worker-result.json'
    reserve_s=min(2,limits.seconds*.25);operation_deadline=deadline-reserve_s
    ctx=mp.get_context('spawn');go=ctx.Event();cancel=ctx.Event()
    from .diagnostic_trace import Channel,Collector
    from .diagnostic_result_io import ResultIO
    channel=Channel(ctx);collector=Collector(channel,deadline)
    k=None;handle=None;process=None;reason=None;cancel_end=None;supervisor_error=None
    termination_api_ok=None;io=None;io_ready=False
    try:
        collector.local('begin','io_preflight')
        io=ResultIO(ctx,deadline,start,result_path,_job,test_hang=settings.get('_test_io_hang'),cancel_file=cancel_file,cancel=cancel)
        io_ready=io.begin()
        if not io_ready:
            reason='diagnostic_io_timeout';raise RuntimeError('result_io_preflight_failed')
        collector.local('end','io_preflight')
        collector.local('begin','job_setup');k,handle=_job();collector.local('end','job_setup')
        collector.local('begin','worker_spawn')
        process=ctx.Process(target=_worker,args=(settings,limits,deadline,go,cancel,str(worker_path),channel))
        process.start()
        collector.local('end','worker_spawn');collector.local('begin','job_admission')
        if not k.AssignProcessToJobObject(handle,w.HANDLE(process.sentinel)):
            # Worker has not passed go, so no browser/DB can have opened.
            code=ctypes.get_last_error();process.terminate();process.join(max(0,min(1,deadline-time.monotonic())))
            raise ctypes.WinError(code)
        if _worker_started is not None:_worker_started(process)
        go.set()
        collector.local('end','job_admission');collector.local('begin','supervision')
        while process.is_alive():
            try:
                now=time.monotonic()
                collector.poll()
                io.collector.poll()
                if io.state.value<0 or not io.process.is_alive() or (io.collector.guard_deadline is not None and now>=io.collector.guard_deadline):
                    reason='diagnostic_io_timeout';termination_api_ok=bool(k.TerminateJobObject(handle,1));break
                if collector.guard_deadline is not None and now>=collector.guard_deadline:
                    collector.local('begin','diagnostic_timeout_stop')
                    reason='diagnostic_timeout';termination_api_ok=bool(k.TerminateJobObject(handle,1))
                    collector.local('end' if termination_api_ok else 'error','diagnostic_timeout_stop');break
                if cancel.is_set() and cancel_end is None:
                    cancel_end=min(operation_deadline,now+2);reason='cancelled'
                if now>=operation_deadline or cancel_end is not None and now>=cancel_end:
                    reason=reason or 'time_limit'
                    collector.local('begin','deadline_or_cancel_stop')
                    termination_api_ok=bool(k.TerminateJobObject(handle,1))
                    collector.local('end' if termination_api_ok else 'error','deadline_or_cancel_stop');break
                process.join(min(.02,max(0,operation_deadline-now)))
            except KeyboardInterrupt:
                cancel.set();cancel_end=min(operation_deadline,time.monotonic()+2);reason='cancelled'
        process.join(max(0,min(.2,deadline-time.monotonic())))
        collector.local('end','supervision')
    except BaseException as error:
        supervisor_error=type(error).__name__;reason=reason or 'supervisor_error'
        collector.local('error','supervisor_failure')
        if handle is not None and process is not None and process.pid is not None:
            termination_api_ok=bool(k.TerminateJobObject(handle,1))
    finally:
        collector.local('begin','job_close')
        if handle is not None:k.CloseHandle(handle) # Only our surviving browser descendants.
        collector.local('end','job_close')
        if process is not None and process.pid is not None:
            collector.local('begin','worker_reap');process.join(.2);collector.local('end','worker_reap')
    collector.poll()
    exitcode=process.exitcode if process is not None and process.pid is not None else None
    if reason is None and exitcode!=0:reason='worker_terminated'
    started=process is not None and process.pid is not None
    value=dict(status=reason or 'worker_result_unavailable',coverage='unknown',checked=[],stop_reason=reason or 'unconfirmed',
        worker_json_received=False,worker_result_state='unread',worker_exitcode=exitcode,worker_started=started,
        worker_reaped=process is None or process.pid is None or not process.is_alive(),hard_stop=started and exitcode!=0,
        inspection_required=True,termination_api_ok=termination_api_ok,execution_elapsed_s=time.monotonic()-start,
        io_reserve_s=reserve_s,persistence_state='unconfirmed',completion_state='not_requested')
    if supervisor_error:value['supervisor_error_type']=supervisor_error
    if collector.saved_count_lower_bound is not None:value['saved_count_lower_bound']=collector.saved_count_lower_bound
    value['telemetry']=collector.summary()
    response=None
    try:
        if io_ready and time.monotonic()<deadline:
            collector.local('begin','result_io')
            response=io.finish(value,reason,dict(summary=value['telemetry'],events=list(collector.events)),reserve_s,
                _completion_source_commit if value['worker_reaped'] else None)
            collector.local('end' if response is not None else 'error','result_io')
        if response is not None:
            value=response['result'];value['persistence_state']='written'
            value['persistence_receipt']=response['receipt'];value['persisted_elapsed_s']=value['elapsed_s']
            if _completion_source_commit:value['completion_state']='written' if io.state.value==3 else 'unconfirmed'
        else:
            value['persistence_state']='unconfirmed';value['inspection_required']=True
            if reason is None:value.update(status='result_io_unconfirmed',stop_reason='result_io_unconfirmed')
    except BaseException as error:
        value.update(persistence_state='unconfirmed',inspection_required=True,result_io_error_type=type(error).__name__)
    finally:
        if io is not None:io.close()
    value['io_worker_reaped']=True if io is None else io.reaped
    value['io_telemetry']=None if io is None else io.collector.summary()
    value['elapsed_s']=time.monotonic()-start;value['elapsed_measurement']='supervisor_return'
    return value


def write_json(path,value):
    path=Path(path);pending=path.with_suffix('.pending')
    with pending.open('w',encoding='utf8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
    os.replace(pending,path)


def validate_settings(settings,result_path=None):
    from .desktop_workspace import outside
    from .private_files import check_private
    debug=os.environ.get('DEBUG','')
    if os.environ.get('PWDEBUG') or 'pw:' in debug.lower() or '*' in debug:
        raise ValueError('diagnostic_debug_logging_forbidden')
    root=outside(settings['root']).resolve(strict=True);check_private(root)
    workspace=outside(settings['workspace']).resolve(strict=True)
    profile=outside(settings['profile']).resolve(strict=True)
    if workspace!=root/'saved' or profile!=root/'browser/browser-profile':raise ValueError('diagnostic_copy_paths')
    database=workspace/'messages.sqlite3'
    if database.is_symlink() or database.is_junction() or database.stat().st_nlink!=1:
        raise ValueError('diagnostic_database_alias')
    if Path(settings['source_database']).resolve()==workspace/'messages.sqlite3':raise ValueError('diagnostic_source_is_copy')
    if profile==Path(settings['source_profile']).resolve():raise ValueError('diagnostic_source_profile')
    for original in (Path(settings['source_database']).parent,Path(settings['source_profile'])):
        if root.is_relative_to(original.resolve()) or original.resolve().is_relative_to(root):raise ValueError('diagnostic_source_overlap')
    if result_path is not None and not result_path.resolve().is_relative_to(root/'attempts'):
        raise ValueError('diagnostic_output_outside_stand')
    check_private(workspace);check_private(profile)
    period=RequestedPeriod(settings['from'],settings['to'])
    # Original diagnostic hour is retained for archived attempts. The second
    # interval was selected by the user after confirming the original hour empty.
    allowed_periods={('2026-11-15T09:00:00+00:00','2026-11-15T10:00:00+00:00'),
        ('2026-11-13T07:00:00+00:00','2026-11-13T09:00:00+00:00')}
    if (period.requested_from.isoformat(),period.requested_to.isoformat()) not in allowed_periods:
        raise ValueError('diagnostic_period')
    if settings['title']!='Некачественная загрузка':raise ValueError('diagnostic_title')
    return root


def load_settings(root):
    from hashlib import sha256
    root=Path(root).resolve(strict=True)
    manifest=json.loads((root/'stand.json').read_text(encoding='utf8'))
    if manifest.get('format')!='refresh-diagnostic-stand/1' or manifest['root']!=str(root):raise ValueError('diagnostic_stand_format')
    for name,expected in manifest['runtime_files'].items():
        path=root/'runtime'/name
        if not path.resolve().is_relative_to(root/'runtime') or sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('diagnostic_runtime_changed')
    settings=manifest['settings'];validate_settings(settings)
    if settings.get('fixture_html') or any(k.startswith('_test_') for k in settings):raise ValueError('diagnostic_live_test_seam')
    from .history_probe import load_probe_config,workspace_path
    cfg,contract,scope,offset=load_probe_config(workspace_path(root/'browser'))
    if (cfg['chat_id'],cfg['chat_title'],cfg['ui_offset'],cfg['chat_url'])!=(settings['chat_id'],settings['title'],'+03:00',settings['url']):
        raise ValueError('diagnostic_profile_config_changed')
    if settings['contract']!=str(root/'browser/dom-contract.json'):raise ValueError('diagnostic_contract_path')
    # Settings cannot raise any hard maximum; manifests use the approved defaults.
    Limits(**manifest['limits']) # Finite, validated per-run budgets; pinned in each artifact.
    return settings,manifest


def main(argv=None):
    parser=argparse.ArgumentParser(description='Изолированный стенд; inspect не открывает MAX.')
    parser.add_argument('command',choices=('inspect','run','cancel'))
    parser.add_argument('--root',required=True,type=Path)
    parser.add_argument('--allow-live-read',action='store_true')
    args=parser.parse_args(argv)
    settings,manifest=load_settings(args.root);root=Path(settings['root'])
    from .diagnostic_attempts import attempt_state,registered_attempt
    if args.command=='inspect':
        print(json.dumps(dict(source_commit=manifest['source_commit'],period=[settings['from'],settings['to']],
            limits=manifest['limits'],workspace=settings['workspace'],profile=settings['profile'],
            **attempt_state(root)),ensure_ascii=False));return 0
    if args.command=='cancel':
        state=attempt_state(root,strict=True)
        if not state['attempts'] or state['attempts'][-1]['state']!='registered_without_completion':
            raise ValueError('Нет зарегистрированной незавершённой попытки.')
        (root/'attempts'/state['attempts'][-1]['name']/'cancel.request').touch(exist_ok=False)
        print('Отмена запрошена.');return 0
    if not args.allow_live_read:raise ValueError('Для будущего запуска нужен явный --allow-live-read; сейчас MAX не запускался.')
    with registered_attempt(root,manifest['source_commit']) as attempt:
        value=supervise(settings,Limits(**manifest['limits']),attempt/'result.json',cancel_file=attempt/'cancel.request',
            _completion_source_commit=manifest['source_commit'])
        if value['persistence_state']!='written' or value['completion_state']!='written':
            print(json.dumps(value,ensure_ascii=False));return 2
    print(json.dumps(value,ensure_ascii=False));return 0


if __name__=='__main__':raise SystemExit(main())
