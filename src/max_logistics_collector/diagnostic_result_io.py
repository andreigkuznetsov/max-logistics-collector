"""Bounded owned file-IO process. Parent never waits on a disk operation.

Preflight, reads and persistence run here under the original overall deadline.
A separate memory reply confirms persistence BEFORE parent permits a completion
seal. A timed-out/unconfirmed writer cannot receive that permission.
"""
from hashlib import sha256
from pathlib import Path
import json,os,time,zlib

from .diagnostic_trace import Channel,Trace,Collector,label

CAPACITY=20*1024*1024
REPLY_CAPACITY=2*1024*1024


def put(buffer,length,crc,value):
    payload=json.dumps(value,allow_nan=False,separators=(',',':')).encode('utf8')
    if len(payload)>len(buffer):raise ValueError('result_io_message_too_large')
    length.value=0;buffer[:len(payload)]=payload;crc.value=zlib.crc32(payload);length.value=len(payload)


def get(buffer,length,crc):
    size=length.value
    if not 0<size<=len(buffer):raise ValueError('result_io_reply_unavailable')
    payload=bytes(buffer[:size])
    if length.value!=size or zlib.crc32(payload)!=crc.value:raise ValueError('result_io_reply_torn')
    return json.loads(payload)


def _atomic(path,value,deadline):
    if time.monotonic()>=deadline:raise TimeoutError('result_io_deadline')
    payload=json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False).encode('utf8')
    path=Path(path);pending=path.with_suffix('.pending')
    with pending.open('wb') as stream:stream.write(payload);stream.flush();os.fsync(stream.fileno())
    if time.monotonic()>=deadline:raise TimeoutError('result_io_deadline')
    os.replace(pending,path)
    return sha256(payload).hexdigest()


def _worker_result(path):
    path=Path(path)
    if not path.exists():return {},'missing'
    try:
        if path.stat().st_size>65536:raise ValueError('worker_result_too_large')
        value=json.loads(path.read_text(encoding='utf8'))
        if not isinstance(value,dict) or value.get('status') not in ('incomplete','error','cancelled') or value.get('coverage')!='unknown' or value.get('checked')!=[]:
            raise ValueError('invalid_worker_result')
        allowed={'status','coverage','checked','messages_read','counts','read_errors','run_id','stop_reason',
                 'scrolls','copies','unique','elapsed_limit_s','error_type'}
        result={k:v for k,v in value.items() if k in allowed}
        for key in ('messages_read','read_errors','run_id','scrolls','copies','unique'):
            if key in result and result[key] is not None and (type(result[key]) is not int or result[key]<0):
                raise ValueError('invalid_worker_counter')
        for key in ('stop_reason','error_type'):
            if key in result:result[key]=label(result[key])
        if 'counts' in result and (not isinstance(result['counts'],dict) or
                any(k not in ('inserted','updated','no_change') or type(v) is not int or v<0 for k,v in result['counts'].items())):
            raise ValueError('invalid_worker_counts')
        return result,'valid'
    except (OSError,ValueError,TypeError):return {},'invalid'


def _io_main(request,request_length,request_crc,reply,reply_length,reply_crc,state,go,final_go,seal_go,cancel,deadline,channel):
    trace=Trace(channel,deadline)
    if not go.wait(max(0,deadline-time.monotonic())):return
    try:
        initial=get(request,request_length,request_crc)
        def step(name):
            if initial.get('test_hang')==name:
                while True:time.sleep(1)
        with trace.span('diagnostic','file.preflight',max_s=1):
            step('preflight')
            paths=initial['paths']
            if any(Path(p).exists() for p in paths.values()):raise ValueError('fresh_attempt_result_required')
        state.value=1
        with trace.span('phase','await_finalization'):
            while not final_go.wait(min(.1,max(0,deadline-time.monotonic()))):
                if time.monotonic()>=deadline:return
                if initial.get('cancel_file'):
                    with trace.span('diagnostic','file.cancel_probe',max_s=1):
                        if Path(initial['cancel_file']).exists():cancel.set()
        request_value=get(request,request_length,request_crc)
        value=request_value['base'];reason=request_value['reason']
        with trace.span('call','file.read_worker_result'):
            step('read_worker_result');worker,worker_state=_worker_result(paths['worker'])
        # Only the validated worker outcome/counters supplement the parent facts.
        for key,item in worker.items():
            if key not in ('coverage','checked'):value[key]=item
        value['coverage']='unknown';value['checked']=[]
        value['worker_result_state']=worker_state;value['worker_json_received']=worker_state=='valid'
        with trace.span('call','file.read_progress'):
            step('read_progress')
            try:
                p=Path(paths['progress'])
                if p.stat().st_size>8192:raise ValueError('progress_too_large')
                progress=json.loads(p.read_text(encoding='utf8'))
                count=progress.get('saved_count_lower_bound') if isinstance(progress,dict) else None
                if type(count) is int and count>=0:
                    value['saved_count_lower_bound']=max(value.get('saved_count_lower_bound',0),count)
            except (OSError,ValueError,TypeError):pass
        if reason is None and worker_state!='valid':reason='worker_result_missing'
        if reason:
            value.update(status=reason,stop_reason=reason,inspection_required=True)
        value.setdefault('status','worker_result_missing')
        value['persistence_state']='candidate'
        value['io_reserve_s']=request_value['reserve_s']
        with trace.span('call','file.write_telemetry'):
            step('write_telemetry');_atomic(paths['telemetry'],request_value['telemetry'],deadline)
        value['elapsed_s']=time.monotonic()-initial['start']
        value['elapsed_measurement']='before_result_commit'
        with trace.span('call','file.write_result'):
            step('write_result');result_hash=_atomic(paths['result'],value,deadline)
        io_collector=Collector(channel,deadline);io_collector.poll()
        receipt=dict(result_sha256=result_hash,elapsed_after_result_commit_s=time.monotonic()-initial['start'],
                     io_summary=io_collector.summary())
        with trace.span('call','file.write_receipt'):
            step('write_receipt');receipt_hash=_atomic(paths['receipt'],receipt,deadline)
        put(reply,reply_length,reply_crc,dict(result=value,receipt=receipt,receipt_sha256=receipt_hash))
        state.value=2 # Result AND receipt fsync/rename completed. No seal before this acknowledgement.
        source=request_value.get('completion_source_commit')
        if source:
            if not seal_go.wait(max(0,deadline-time.monotonic())):return
            if not value['worker_reaped']:raise ValueError('worker_cleanup_unconfirmed')
            with trace.span('call','file.write_completion'):
                step('write_completion')
                _atomic(paths['completion'],dict(source_commit=source,result_sha256=result_hash,
                    io_receipt_sha256=receipt_hash,elapsed_after_result_commit_s=receipt['elapsed_after_result_commit_s']),deadline)
        state.value=3
    except BaseException as error:
        trace.emit('error','control','result_io_failure',error_type=type(error).__name__)
        state.value=-1


class ResultIO:
    def __init__(self,ctx,deadline,start,result_path,job_factory,*,test_hang=None,cancel_file=None,cancel=None):
        self.ctx=ctx;self.deadline=deadline;self.start=start;self.job_factory=job_factory
        self.request=ctx.RawArray('B',CAPACITY);self.req_len=ctx.RawValue('I',0);self.req_crc=ctx.RawValue('I',0)
        self.reply=ctx.RawArray('B',REPLY_CAPACITY);self.rep_len=ctx.RawValue('I',0);self.rep_crc=ctx.RawValue('I',0)
        self.state=ctx.RawValue('i',0);self.go=ctx.Event();self.final_go=ctx.Event();self.seal_go=ctx.Event()
        self.channel=Channel(ctx);self.collector=Collector(self.channel,deadline)
        path=Path(result_path)
        self.paths=dict(result=str(path),worker=str(path.parent/'worker-result.json'),progress=str(path.parent/'progress.json'),
            telemetry=str(path.parent/'telemetry.json'),receipt=str(path.parent/'io-receipt.json'),completion=str(path.parent/'completion.json'))
        self.initial=dict(paths=self.paths,start=start,test_hang=test_hang,cancel_file=None if cancel_file is None else str(cancel_file))
        self.cancel=cancel if cancel is not None else ctx.Event()
        self.process=None;self.kernel=None;self.handle=None;self.response=None

    def _poll_until(self,minimum,until):
        while time.monotonic()<until:
            self.collector.poll()
            if self.state.value>=minimum:return True
            if self.collector.guard_deadline is not None and time.monotonic()>=self.collector.guard_deadline:return False
            if self.state.value<0 or self.process is not None and not self.process.is_alive():return False
            time.sleep(min(.01,max(0,until-time.monotonic())))
        self.collector.poll();return self.state.value>=minimum

    def begin(self):
        until=min(self.deadline,time.monotonic()+2)
        put(self.request,self.req_len,self.req_crc,self.initial)
        self.kernel,self.handle=self.job_factory()
        self.process=self.ctx.Process(target=_io_main,args=(self.request,self.req_len,self.req_crc,self.reply,self.rep_len,self.rep_crc,
            self.state,self.go,self.final_go,self.seal_go,self.cancel,self.deadline,self.channel))
        self.process.start()
        if not self.kernel.AssignProcessToJobObject(self.handle,self.process.sentinel):
            self.process.terminate();raise OSError('result_io_admission_failed')
        self.go.set()
        return self._poll_until(1,until)

    def finish(self,base,reason,telemetry,reserve_s,completion_source_commit):
        until=min(self.deadline,time.monotonic()+2)
        put(self.request,self.req_len,self.req_crc,dict(base=base,reason=reason,telemetry=telemetry,reserve_s=reserve_s,
            completion_source_commit=completion_source_commit))
        self.final_go.set()
        if not self._poll_until(2,until):return None
        response=get(self.reply,self.rep_len,self.rep_crc)
        self.response=response # Persistence is confirmed before completion is permitted.
        if completion_source_commit:self.seal_go.set()
        self._poll_until(3,until)
        return response

    def close(self):
        if self.handle is not None:self.kernel.CloseHandle(self.handle);self.handle=None
        if self.process is not None and self.process.pid is not None:
            self.process.join(.1)
            if self.process.is_alive():self.process.terminate();self.process.join(.1)
        self.collector.poll()

    @property
    def reaped(self):return self.process is None or self.process.pid is None or not self.process.is_alive()
