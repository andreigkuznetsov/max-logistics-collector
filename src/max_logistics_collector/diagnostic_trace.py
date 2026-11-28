"""Nonblocking worker telemetry: bounded shared ring, no pipe, disk or browser IO.

Only static operation names and allowlisted numeric/enum page state cross the
channel. Supervisor owns collection and persistence. Torn/overwritten frames are
reported as gaps; neither a missing frame nor a killed worker means success.
"""
from collections import deque
from contextlib import contextmanager,nullcontext
from functools import wraps
import json,math,re,time,zlib

SLOTS=256
FRAME=4096
STATE_KEYS={'history_count','history_visible','title_count','title_visible','title_matches',
            'message_count','ready_state','visibility','auth_detected','iteration',
            'copies','scrolls','unique','saved_count_lower_bound',
            'console_errors','page_errors','request_failures','resource_type',
            'chat_rows_visible','matching_chat_rows','selection_started','chat_selected',
            'chat_already_open','chat_confirmed','target_history_ready','traversal_count','retryable'}
ENUMS={'loading','interactive','complete','visible','hidden','unknown',
       'document','script','stylesheet','image','media','font','xhr','fetch','websocket','other'}


def label(value):
    return value if isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.]{1,90}',value) else 'unclassified'


def safe_state(state):
    result={}
    for key,value in state.items():
        if key not in STATE_KEYS:continue
        if value is None or type(value) in (int,bool):result[key]=value
        elif type(value) is float and math.isfinite(value):result[key]=value
        elif isinstance(value,str) and value in ENUMS:result[key]=value
    return result


@contextmanager
def failure_scope(diagnostics,error):
    """Enter before calling an auxiliary sink, including an injected raw sink."""
    trace=getattr(diagnostics,'telemetry',None)
    observer=getattr(trace,'exception_scope',None)
    if not observer:
        yield;return
    with observer('source_failure',{'error':error}):
        with trace.span('diagnostic','failure_capture',max_s=1):yield


class Channel:
    def __init__(self,ctx):
        self.data=ctx.RawArray('B',SLOTS*FRAME)
        self.ready=ctx.RawArray('Q',SLOTS)
        self.length=ctx.RawArray('I',SLOTS)
        self.crc=ctx.RawArray('I',SLOTS)
        self.latest=ctx.RawValue('Q',0)

    def publish(self,seq,value):
        payload=json.dumps(value,allow_nan=False,separators=(',',':')).encode('utf8')
        if len(payload)>FRAME:raise ValueError('telemetry_frame_too_large')
        index=seq%SLOTS;start=index*FRAME
        self.ready[index]=0
        self.data[start:start+len(payload)]=payload
        self.length[index]=len(payload);self.crc[index]=zlib.crc32(payload)
        self.ready[index]=seq;self.latest.value=seq

    def drain(self,previous):
        latest=self.latest.value;events=[];missing=max(0,latest-previous-SLOTS)
        for seq in range(max(previous+1,latest-SLOTS+1),latest+1):
            index=seq%SLOTS
            if self.ready[index]!=seq:missing+=1;continue
            length=self.length[index]
            if not 0<length<=FRAME:missing+=1;continue
            payload=bytes(self.data[index*FRAME:index*FRAME+length])
            crc=self.crc[index]
            if self.ready[index]!=seq or zlib.crc32(payload)!=crc:missing+=1;continue
            try:value=json.loads(payload)
            except (ValueError,UnicodeError):missing+=1;continue
            if value.get('seq')!=seq:missing+=1;continue
            events.append(value)
        return latest,events,missing


class Trace:
    def __init__(self,channel,deadline):
        self.channel=channel;self.deadline=deadline;self.seq=0;self.frames=[];self.guards={}
        self.role='unspecified';self.last_heartbeat=0;self.callbacks={}

    def emit(self,event,category,name,*,span_id=None,duration_s=None,state=None,error_type=None,exception=None):
        self.seq+=1;now=time.monotonic()
        value=dict(seq=self.seq,event=label(event),category=label(category),name=label(name),
            monotonic=now,remaining_s=max(0,self.deadline-now),phase=self.frames[-1][1] if self.frames else None,
            purpose=self.role,guard_deadline=min(self.guards.values(),default=None))
        if span_id is not None:value['span_id']=span_id
        if duration_s is not None:value['duration_s']=max(0,duration_s)
        if state is not None:value['state']=safe_state(state)
        if error_type is not None:value['error_type']=label(error_type)
        if exception is not None:
            from .support_details import safe_exception
            value['exception']=safe_exception(exception)
        self.channel.publish(self.seq,value)
        return self.seq

    @contextmanager
    def span(self,category,name,*,max_s=None):
        start=time.monotonic();sid=self.seq+1;name=label(name)
        if max_s is not None:self.guards[sid]=min(self.deadline,start+max_s)
        if category in ('phase','diagnostic'):self.frames.append((sid,name))
        self.emit('begin',category,name,span_id=sid)
        try:yield
        except BaseException as error:
            self.guards.pop(sid,None)
            self.emit('error',category,name,span_id=sid,duration_s=time.monotonic()-start,error_type=type(error).__name__)
            raise
        else:
            self.guards.pop(sid,None)
            self.emit('end',category,name,span_id=sid,duration_s=time.monotonic()-start)
        finally:
            if category in ('phase','diagnostic'):self.frames.pop()
            self.guards.pop(sid,None)
            # Publish the cleared guard even when no further browser call follows.
            self.emit('point','control','span_closed')

    @contextmanager
    def purpose(self,name):
        previous=self.role;self.role=label(name)
        try:yield
        finally:self.role=previous

    def heartbeat(self,state):
        now=time.monotonic()
        if now-self.last_heartbeat>=.5:
            self.last_heartbeat=now;self.emit('point','heartbeat','readiness_loop',state=state)

    def wrap(self,value):
        if isinstance(value,Proxy):return value
        if type(value).__module__.startswith('playwright.sync_api.'):
            return Proxy(value,self)
        if isinstance(value,list):return [self.wrap(v) for v in value]
        if isinstance(value,tuple):return tuple(self.wrap(v) for v in value)
        return value

    def unwrap(self,value):
        if isinstance(value,Proxy):return value.raw
        if isinstance(value,list):return [self.unwrap(v) for v in value]
        if isinstance(value,tuple):return tuple(self.unwrap(v) for v in value)
        if isinstance(value,dict):return {k:self.unwrap(v) for k,v in value.items()}
        if callable(value):
            if value not in self.callbacks:
                @wraps(value)
                def callback(*args,**kwargs):
                    return self.unwrap(value(*(self.wrap(a) for a in args),**{k:self.wrap(v) for k,v in kwargs.items()}))
                self.callbacks[value]=callback
            return self.callbacks[value]
        return value


class Proxy:
    def __init__(self,raw,trace):self.raw=raw;self.trace=trace
    def __getattr__(self,name):
        value=getattr(self.raw,name)
        if not callable(value):return self.trace.wrap(value)
        def call(*args,**kwargs):
            observer=getattr(self.trace,'exception_scope',None)
            with observer(name) if observer else nullcontext():
                with self.trace.span('call',type(self.raw).__name__+'.'+name):
                    result=value(*(self.trace.unwrap(a) for a in args),**{k:self.trace.unwrap(v) for k,v in kwargs.items()})
                    return self.trace.wrap(result)
        return call


class Collector:
    def __init__(self,channel,deadline):
        self.channel=channel;self.deadline=deadline;self.sequence=0;self.gaps=0
        self.events=deque(maxlen=8000);self.phase_events=deque(maxlen=256)
        self.active={};self.last_started_call=None;self.last_completed_call=None
        self.last_state=None;self.last_heartbeat=None;self.last_event=None;self.guard_deadline=None
        self.event_count=0
        self.supervisor_events=[]
        self.signals={}
        self.saved_count_lower_bound=None
        self.last_traversal=None
        self.traversal_count=0
        self.outcome=None
        self.capture_outcome=None

    def local(self,event,name):
        now=time.monotonic()
        self.supervisor_events.append(dict(event=label(event),name=label(name),monotonic=now,
            remaining_s=max(0,self.deadline-now)))

    def poll(self):
        self.sequence,events,missing=self.channel.drain(self.sequence);self.gaps+=missing
        for value in events:
            self.event_count+=1;self.events.append(value);self.last_event=value
            self.guard_deadline=value['guard_deadline']
            key=(value['category'],value.get('span_id'))
            if value['event']=='begin':self.active[key]=value
            elif value['event'] in ('end','error'):self.active.pop(key,None)
            if value['category']=='phase':self.phase_events.append(value)
            if value['category']=='call':
                if value['event']=='begin':self.last_started_call=value
                elif value['event'] in ('end','error'):self.last_completed_call=value
            if value['category']=='heartbeat':self.last_heartbeat=value
            if value['category']=='progress' and value['name']=='history_traversal':
                count=value.get('state',{}).get('traversal_count')
                if type(count) is int and count>self.traversal_count:
                    self.last_traversal=value;self.traversal_count=count
            if value['category']=='state' and value.get('state') is not None:self.last_state=value
            if value['category']=='outcome':self.outcome=value
            if value['category']=='capture_outcome':self.capture_outcome=None if value['event']=='clear' else value
            if value['category']=='signal' and value.get('state') is not None:self.signals.update(value['state'])
            if value['category']=='progress' and value['name']=='committed_messages':
                count=value.get('state',{}).get('saved_count_lower_bound')
                if type(count) is int and count>=0:self.saved_count_lower_bound=max(self.saved_count_lower_bound or 0,count)
        if len(self.active)>128:
            self.gaps+=1
            self.active=dict(sorted(self.active.items(),key=lambda item:item[1]['seq'])[-128:])

    def summary(self):
        now=time.monotonic()
        return dict(events_observed=self.event_count,event_gaps=self.gaps,journal_capped=self.event_count>len(self.events),
            last_started_call=self.last_started_call,last_completed_call=self.last_completed_call,
            pending_spans=[dict(v,age_s=max(0,now-v['monotonic'])) for v in sorted(self.active.values(),key=lambda v:v['seq'])],
            last_observed_state=self.last_state,last_worker_heartbeat=self.last_heartbeat,
            last_worker_event=self.last_event,worker_event_age_s=None if self.last_event is None else max(0,now-self.last_event['monotonic']),
            remaining_s=max(0,self.deadline-now),phase_events=list(self.phase_events),supervisor_events=self.supervisor_events,
            signals=self.signals,failure_outcome=self.outcome or self.capture_outcome,summary_monotonic=now)


def attach_signals(page,trace):
    """Cached SDK event metadata only. Never text/stack/URL/headers/failure string."""
    counts=dict(console_errors=0,page_errors=0,request_failures=0)
    def console(message):
        if message.type=='error':
            counts['console_errors']+=1;trace.emit('point','signal','console_error',state=counts)
    def page_error(error):
        counts['page_errors']+=1;trace.emit('point','signal','page_error',state=counts)
    def request_failed(request):
        counts['request_failures']+=1
        resource=request.resource_type
        if resource not in ENUMS:resource='other'
        trace.emit('point','signal','request_failure',state=dict(counts,resource_type=resource))
    page.on('console',console);page.on('pageerror',page_error);page.on('requestfailed',request_failed)


def observed_diagnostics(directory,trace):
    from .reply_diagnostics import ReplyDiagnostics
    class Observed(ReplyDiagnostics):
        telemetry=trace
    # Whole diagnostic helpers, including their IO, have a one-second budget.
    # Parent enforces it without waiting for the helper or another protocol call.
    for name in ('event','history_state','clock_failure','copy_state','copy_input_state','failure','flush'):
        original=getattr(ReplyDiagnostics,name)
        def bounded(self,*args,_name=name,_method=original,**kwargs):
            observer=getattr(trace,'exception_scope',None)
            with observer(_name,kwargs) if observer else nullcontext():
                with trace.span('diagnostic',_name,max_s=1):
                    try:
                        return _method(self,*args,**kwargs)
                    except OSError as error:
                        from .diagnostic_file import observe_failed_open
                        observe_failed_open(error,self.directory)
                        raise
        setattr(Observed,name,bounded)
    with trace.span('diagnostic','diagnostics_init',max_s=1):return Observed(directory)
