"""Windows-owned job: hard stop only this new child's process tree at deadline."""
from pathlib import Path
from uuid import uuid4
import argparse,ctypes,json,os,subprocess,sys,time
from ctypes import wintypes as w
import own_text83 as task
import recheck83 as core


def job():
    class BASIC(ctypes.Structure):
        _fields_=[('process_time',ctypes.c_int64),('job_time',ctypes.c_int64),('flags',w.DWORD),('min_ws',ctypes.c_size_t),('max_ws',ctypes.c_size_t),('active',w.DWORD),('affinity',ctypes.c_size_t),('priority',w.DWORD),('scheduling',w.DWORD)]
    class IO(ctypes.Structure):
        _fields_=[(n,ctypes.c_uint64) for n in ('reads','writes','other','read_bytes','write_bytes','other_bytes')]
    class EXT(ctypes.Structure):
        _fields_=[('basic',BASIC),('io',IO),('process_memory',ctypes.c_size_t),('job_memory',ctypes.c_size_t),('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.CreateJobObjectW.argtypes=[ctypes.c_void_p,w.LPCWSTR];k.CreateJobObjectW.restype=w.HANDLE
    k.SetInformationJobObject.argtypes=[w.HANDLE,ctypes.c_int,ctypes.c_void_p,w.DWORD];k.SetInformationJobObject.restype=w.BOOL
    k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE];k.AssignProcessToJobObject.restype=w.BOOL
    k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE
    k.IsProcessInJob.argtypes=[w.HANDLE,w.HANDLE,ctypes.POINTER(w.BOOL)];k.IsProcessInJob.restype=w.BOOL
    k.CloseHandle.argtypes=[w.HANDLE];k.CloseHandle.restype=w.BOOL
    h=k.CreateJobObjectW(None,None)
    if not h:raise ctypes.WinError(ctypes.get_last_error())
    limit=EXT();limit.basic.flags=0x2000
    if not k.SetInformationJobObject(h,9,ctypes.byref(limit),ctypes.sizeof(limit)):
        k.CloseHandle(h);raise ctypes.WinError(ctypes.get_last_error())
    return k,h


def admit(k,h,child,path,nonce,*,timeout=30):
    request=Path(path).with_name(Path(path).name+'.request.json');end=time.monotonic()+timeout
    while not request.exists():
        if child.poll() is not None:raise core.Stop('child_exited_before_admission')
        if time.monotonic()>=end:raise core.Stop('child_request_timeout')
        time.sleep(0.05)
    value=task.load(request)
    if (value.get('nonce')!=nonce or type(value.get('pid')) is not int
        or not 0<value['pid']<2**32):raise core.Stop('child_request_changed')
    process=k.OpenProcess(0x1000,False,value['pid'])
    if not process:raise ctypes.WinError(ctypes.get_last_error())
    try:
        member=w.BOOL()
        if not k.IsProcessInJob(process,h,ctypes.byref(member)):raise ctypes.WinError(ctypes.get_last_error())
        if not member.value:raise core.Stop('requested_process_outside_owned_job')
    finally:
        if not k.CloseHandle(process):raise ctypes.WinError(ctypes.get_last_error())
    core.Writer(Path(path).parent).write(Path(path).name,value)
    return value


def main(argv=None):
    p=argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument('--queue',type=Path,required=True);p.add_argument('--queue-sha256',required=True);p.add_argument('--reviewed-sha',required=True)
    p.add_argument('--run-max',action='store_true');p.add_argument('--resume',action='store_true')
    p.add_argument('--preinput-proof',type=Path)
    a=p.parse_args(argv)
    if not a.run_max:raise core.Stop('explicit_run_flag_required')
    if os.name!='nt':raise core.Stop('windows_job_required')
    if core.digest(a.queue)!=a.queue_sha256:raise core.Stop('queue_hash_changed')
    task.validate(task.load(a.queue));task.verify_runtime(Path(__file__).resolve().parents[1],a.reviewed_sha)
    from max_logistics_collector.private_files import private_directory
    from max_logistics_collector.access import session_gate
    root=a.queue.parent/'progress'
    if not root.exists():private_directory(root,exclusive=True)
    # Start one persisted budget before the child. Resume never moves its deadline.
    with session_gate(profile_dir=root,mode='maintenance',timeout=0):
        b=task.Budget(root,a.queue_sha256,resume=a.resume)
        if b.remaining()<=task.RESERVE_S+task.MIN_START_S:return 0
    nonce=uuid4().hex;admission=root/('admission-'+nonce+'.json');k,h=job();child=None
    receipt=dict(hard_deadline_epoch=b.a['expires_epoch'],queue_sha256=a.queue_sha256,runtime_sha=a.reviewed_sha)
    try:
        cmd=[sys.executable,str(Path(__file__).with_name('own_text83.py')),'--queue',str(a.queue),'--queue-sha256',a.queue_sha256,'--reviewed-sha',a.reviewed_sha,'--run-max','--resume','--admission-file',str(admission),'--admission-nonce',nonce]
        with (root/('watch-'+nonce+'.stdout')).open('x',encoding='utf8') as out,(root/('watch-'+nonce+'.stderr')).open('x',encoding='utf8') as err:
            if a.preinput_proof is not None:cmd.extend(['--preinput-proof',str(a.preinput_proof)])
            child=subprocess.Popen(cmd,stdout=out,stderr=err)
            if not k.AssignProcessToJobObject(h,int(child._handle)):raise ctypes.WinError(ctypes.get_last_error())
            admit(k,h,child,admission,nonce,timeout=min(30,max(0,b.remaining())))
            try:receipt['exit_code']=child.wait(timeout=max(0,b.remaining()))
            except subprocess.TimeoutExpired:receipt.update(hard_stop=True,exit_code=None)
    finally:
        # KILL_ON_JOB_CLOSE closes any browser descendants left by error/timeout.
        if not k.CloseHandle(h):raise ctypes.WinError(ctypes.get_last_error())
        if child is not None:
            if child.poll() is None:child.kill()
            child.wait(timeout=10)
        core.Writer(root).write('watch-'+nonce+'.json',receipt)
    print(json.dumps(receipt),flush=True)
    return 0 if receipt.get('exit_code')==0 else 1


if __name__=='__main__':raise SystemExit(main())
