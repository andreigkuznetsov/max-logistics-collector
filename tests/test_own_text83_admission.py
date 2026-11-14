"""Actual Windows venv redirector plus owned-job membership; no browser/MAX."""
from pathlib import Path
import os,subprocess,sys,json
import pytest
import own_text83 as task
from own_text83_watch import job,admit

pytestmark=pytest.mark.skipif(os.name!='nt',reason='Windows job API')


def test_real_venv_child_admitted_by_actual_pid_in_owned_job(tmp_path):
    path=tmp_path/'admission.json';nonce='local-synthetic'
    code="from own_text83 import await_admission;import os,json;from pathlib import Path;await_admission(Path("+repr(str(path))+"),"+repr(nonce)+");print(json.dumps(dict(pid=os.getpid(),parent=os.getppid())))"
    k,h=job();child=None
    try:
        child=subprocess.Popen([sys.executable,'-c',code],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        assert k.AssignProcessToJobObject(h,int(child._handle))
        value=admit(k,h,child,path,nonce)
        out,err=child.communicate(timeout=10)
        assert child.returncode==0,err
        actual=json.loads(out);assert value==dict(pid=actual['pid'],nonce=nonce)
        assert task.load(path)==value
    finally:
        k.CloseHandle(h)
        if child is not None:
            if child.poll() is None:child.kill()
            child.wait(timeout=10)


def test_foreign_process_never_admitted(tmp_path):
    path=tmp_path/'admission.json';nonce='local-synthetic'
    task.core.Writer(tmp_path).write(path.name+'.request.json',dict(pid=os.getpid(),nonce=nonce))
    k,h=job()
    try:
        with pytest.raises(task.core.Stop,match='outside_owned_job'):admit(k,h,object(),path,nonce)
        assert not path.exists()
    finally:k.CloseHandle(h)


def test_wrong_nonce_never_admitted(tmp_path):
    path=tmp_path/'admission.json'
    task.core.Writer(tmp_path).write(path.name+'.request.json',dict(pid=os.getpid(),nonce='wrong'))
    k,h=job()
    try:
        with pytest.raises(task.core.Stop,match='request_changed'):admit(k,h,object(),path,'right')
        assert not path.exists()
    finally:k.CloseHandle(h)
