"""Synthetic queue/budget/resume and intercepted headless native control."""
from pathlib import Path
from types import SimpleNamespace
from copy import deepcopy
from hashlib import sha256
from contextlib import contextmanager
import importlib.util
import json
import sys
import time
import pytest

TOOLS=Path(__file__).parents[1]/'tools'
sys.path.insert(0,str(TOOLS))
import recheck83_queue as q


def row(i):
    old=dict(text='Saved text',author_name='Saved author',message_time_raw='saved',
             message_time_value='2026-11-01T09:00',message_time_precision='minute',message_time_zone='+03:00')
    return dict(label=f'Q{i:04}',key=dict(source_system='max',identity_namespace='max_link',chat_id='TEST-CHAT',source_message_id=str(i)),
                link='https://max.ru/c/TEST-CHAT/'+str(i),ui_offset='+03:00',historical_author_origin='reply_panel',
                author_binding_recheck=True,known_text_difference=False,expected_saved_version=old,
                expected_text_sha256=sha256(json.dumps(old['text'],ensure_ascii=False).encode()).hexdigest(),
                expected_author_sha256=sha256(json.dumps(old['author_name'],ensure_ascii=False).encode()).hexdigest())


def plan():
    control=row(-1);control['label']='C01'
    return dict(runtime_sha=q.core.RUNTIME,records=[row(i) for i in range(446)],control=control,
                control_confirmed=dict(key=control['key'],text='Saved text',author='Saved author'),
                excluded_confirmed_keys=[row(i)['key'] for i in range(1000,1008)],source_states=[])


def value(row):return dict(key=row['key'],text='Saved text',author='Saved author',author_origin='reply_panel',safe=True,navigation_s=1,reading_s=2)


class Memory:
    def __init__(self):self.values={}
    def write(self,name,value):self.values[name]=deepcopy(value)
    def save(self,name,value):self.write(name,value)


class Room:
    def can_start(self):return True
    def action_deadline(self):return time.monotonic()+600


def ledger(tmp_path,rows):
    (tmp_path/'records').mkdir(exist_ok=True)
    return q.Ledger(tmp_path,rows)


def test_selection_uses_full_key_not_names_text_or_bare_id():
    a=row(1);b=deepcopy(a);b['key']['chat_id']='OTHER';c=row(2)
    remaining,excluded=q.select_remaining([a,b,c],[a['key']])
    assert remaining==[b,c] and excluded==[a['key']]
    with pytest.raises(q.core.Stop):q.select_remaining([a,a],[])


@pytest.mark.parametrize('change',['count','duplicate','excluded','category','textless','hash','scope'])
def test_pinned_queue_admission(change):
    p=plan()
    if change=='count':p['records'].pop()
    elif change=='duplicate':p['records'][1]['key']=p['records'][0]['key']
    elif change=='excluded':p['excluded_confirmed_keys'][0]=p['records'][0]['key']
    elif change=='category':p['records'][0]['historical_author_origin']='message_header'
    elif change=='textless':
        p['records'][0]['expected_saved_version']['text']=None
        p['records'][0]['expected_text_sha256']=sha256(b'null').hexdigest()
    elif change=='hash':p['records'][0]['expected_saved_version']['author_name']='Changed'
    else:p['records'][0]['key']['chat_id']='OTHER'
    with pytest.raises(q.core.Stop):q.validate_queue(p)


def test_budget_same_expiry_on_resume_and_no_reset(tmp_path):
    now=[100.0];mono=[1000.0]
    b=q.Budget(tmp_path,wall=lambda:now[0],clock=lambda:mono[0]);expiry=b.authorization['expires_epoch']
    assert b.can_start()
    now[0]+=500;mono[0]+=500
    resumed=q.Budget(tmp_path,resume=True,wall=lambda:now[0],clock=lambda:mono[0])
    assert resumed.authorization['expires_epoch']==expiry and resumed.remaining()==10300
    now[0]=expiry-130;mono[0]+=10170
    assert not resumed.can_start() #120reserve+45admission cannot be spent on another record.
    now[0]=expiry+1;mono[0]+=131
    expired=q.Budget(tmp_path,resume=True,wall=lambda:now[0],clock=lambda:mono[0])
    assert not expired.can_start() and expired.remaining()<0


def test_clock_rollback_within_process_and_after_resume(tmp_path):
    now=[100.0];mono=[0]
    b=q.Budget(tmp_path,wall=lambda:now[0],clock=lambda:mono[0])
    now[0]=200;b.can_start();now[0]=150
    with pytest.raises(q.core.Stop,match='rollback'):b.remaining()
    with pytest.raises(q.core.Stop,match='rollback'):q.Budget(tmp_path,resume=True,wall=lambda:now[0],clock=lambda:mono[0])


def test_portions_and_resume_skip_committed_before_checkpoint(tmp_path):
    rows=[row(i) for i in range(43)];l=ledger(tmp_path,rows);calls=[];w=Memory()
    def first(r,*args):
        calls.append(r['label'])
        if r['label']=='Q0023':raise q.core.Stop('interruption')
        v=value(r)
        if r['label']=='Q0005':v.update(text='Changed text',author='Changed name')
        return v
    with pytest.raises(q.core.Stop):q.run_portions(rows,l,first,w,Room())
    assert len(l.results)==23 and len(w.values['batch-0001.json']['keys'])==20
    assert len(w.values['batch-0002.json']['keys'])==3
    # A stale progress pointer is ignored: committed full-key files are canonical.
    (tmp_path/'progress.json').write_text('{}')
    resumed=q.Ledger(tmp_path,rows);again=[]
    result=q.run_portions(rows,resumed,lambda r,*a:(again.append(r['label']) or value(r)),Memory(),Room())
    assert again==[f'Q{i:04}' for i in range(23,43)]
    assert result['counts']['verified']==43 and result['counts']['difference']==1
    assert l.results[q.token(rows[5]['key'])]['current_author']=='Changed name'


@pytest.mark.parametrize('reason',['draft','auth','native_input_completion_unconfirmed','StorageError','foreign_target'])
def test_critical_failure_stops_with_partial_no_replay(tmp_path,reason):
    rows=[row(i) for i in range(3)];l=ledger(tmp_path,rows);w=Memory();calls=[]
    def read(r,*args):
        calls.append(r['label'])
        if r['label']=='Q0001':raise q.core.Stop(reason)
        return value(r)
    with pytest.raises(q.core.Stop,match=reason):q.run_portions(rows,l,read,w,Room(),allow_local_failure=lambda e:False)
    assert calls==['Q0000','Q0001'] and len(l.results)==1
    assert w.values['progress.json']['partial']['label']=='Q0001'


def test_exhausted_safe_local_failure_is_unverified_not_a_difference_or_fresh_retry(tmp_path):
    rows=[row(i) for i in range(3)];l=ledger(tmp_path,rows);calls=[]
    def read(r,*args):
        calls.append(r['label'])
        if r['label']=='Q0001':raise q.core.Stop('already_exhausted_3')
        return value(r)
    result=q.run_portions(rows,l,read,Memory(),Room(),allow_local_failure=lambda e:True)
    assert result['counts']['verified']==2 and result['counts']['failed_unverified']==1
    again=[]
    q.run_portions(rows,q.Ledger(tmp_path,rows),lambda r,*a:again.append(1),Memory(),Room())
    assert not again and len(calls)==3


def test_no_input_after_failed_barrier_and_primary_storage_error_survives(tmp_path):
    rows=[row(0)];l=ledger(tmp_path,rows);w=Memory();calls=[]
    w.write=lambda *args:(_ for _ in ()).throw(OSError('disk full'))
    with pytest.raises(OSError):q.run_portions(rows,l,lambda *a:calls.append(1),w,Room())
    assert calls==[]
    from max_logistics_collector.storage import StorageError
    primary=StorageError('primary')
    w=Memory();original=w.write
    def write(name,value):
        if name=='progress.json' and value.get('status')=='stopped':raise OSError('secondary checkpoint')
        original(name,value)
    w.write=write
    with pytest.raises(StorageError) as caught:q.run_portions(rows,l,lambda *a:(_ for _ in ()).throw(primary),w,Room())
    assert caught.value is primary and any('checkpoint_failed' in note for note in primary.__notes__)


def test_budget_stop_saves_partial_portion_and_starts_no_further_record(tmp_path):
    rows=[row(i) for i in range(25)];l=ledger(tmp_path,rows);calls=[]
    class Limit(Room):
        def can_start(self):return len(calls)<7
    result=q.run_portions(rows,l,lambda r,*a:(calls.append(1) or value(r)),Memory(),Limit())
    assert len(calls)==7 and result['status']=='budget_stopped' and result['counts']['not_attempted']==18


@pytest.mark.parametrize('change',['text','author','key','safe'])
def test_control_requires_prior_headed_values_and_two_agreeing_readings(change):
    p=plan();calls=[];w=Memory()
    def read(r,cycle,*args):
        calls.append(cycle);v=value(r)
        if change=='key':v['key']={**v['key'],'source_message_id':'OTHER'}
        elif change=='safe':v['safe']=False
        else:v[change]='Changed'
        return v
    with pytest.raises(q.core.Stop,match='control_mismatch'):q.read_controls(p['control'],p['control_confirmed'],read,w,Room())
    assert calls==[1]


def test_unknown_previous_session_blocks_resume_and_verified_receipt_allows(tmp_path):
    sid='77777777-7777-4777-8777-777777777777'
    (tmp_path/'sessions'/sid).mkdir(parents=True)
    (tmp_path/'active.json').write_text(json.dumps(dict(session_id=sid,queue_sha256=q.QUEUE_HASH)))
    with pytest.raises(q.core.Stop,match='unconfirmed'):q.resume_admission(tmp_path)
    session=tmp_path/'sessions'/sid
    (session/'report.json').write_text(json.dumps(dict(queue_sha256=q.QUEUE_HASH,runtime_sha=q.core.RUNTIME,
        headless=True,browser_closed=True,sources_unchanged=True,original_profile_unchanged=True,status='paused_operator')))
    receipt=dict(child_exit_code=0,completion=dict(safe_to_resume=True,budget_overrun=False,session_id=sid),report_sha256=q.core.digest(session/'report.json'))
    (session/'runner-receipt.json').write_text(json.dumps(receipt));q.resume_admission(tmp_path)
    receipt['child_exit_code']=1;(session/'runner-receipt.json').write_text(json.dumps(receipt))
    with pytest.raises(q.core.Stop,match='unsafe'):q.resume_admission(tmp_path)


@pytest.mark.parametrize('kind',['safe','storage','nested_storage','nested_io','unsafe','target_lost','io'])
def test_actual_local_failure_policy_does_not_skip_storage_or_unknown_input(monkeypatch,kind):
    from max_logistics_collector.ui_recovery import UIExhausted,UIUnsafe,UITargetLost
    from max_logistics_collector.storage import StorageError
    import max_logistics_collector.ui_recovery as ui
    calls=[]
    monkeypatch.setattr(ui,'restore_after_error',lambda *a:calls.append('restore'))
    monkeypatch.setattr(q.core,'make_resolver',lambda *a:SimpleNamespace(safe=lambda:calls.append('safe')))
    errors=dict(safe=UIExhausted('field',3),storage=StorageError('io'),
                nested_storage=UIExhausted('field',3,StorageError('io')),nested_io=UIExhausted('field',3,OSError('disk full')),unsafe=UIUnsafe('native_unknown'),
                target_lost=UITargetLost('field',1),io=OSError('disk full'))
    assert q.safe_local_failure(None,errors[kind],None)==(kind=='safe')
    assert calls==(['restore','safe'] if kind=='safe' else [])


def test_primary_storage_failure_never_invokes_secondary_budget_barrier(tmp_path):
    from max_logistics_collector.storage import StorageError
    rows=[row(0),row(1)];l=ledger(tmp_path,rows);b=q.Budget(tmp_path);w=Memory();calls=[];writes=[]
    original=b.writer.write
    def budget_write(name,value):
        writes.append(name)
        if len(writes)==2:raise OSError('budget_last_disk_failure')
        original(name,value)
    b.writer.write=budget_write;primary=StorageError('primary_read_error')
    def read(r,*args):calls.append(r['label']);raise primary
    with pytest.raises(StorageError) as caught:q.run_portions(rows,l,read,w,b,allow_local_failure=lambda e:False)
    assert caught.value is primary and writes==['budget-last.json'] and calls==['Q0000']


def test_recoverable_failure_keeps_primary_if_budget_barrier_also_fails(tmp_path):
    from max_logistics_collector.ui_recovery import UIExhausted
    rows=[row(0),row(1)];l=ledger(tmp_path,rows);b=q.Budget(tmp_path);calls=[];writes=[]
    original=b.writer.write
    def budget_write(name,value):
        writes.append(name)
        if len(writes)==2:raise OSError('budget_last_disk_failure')
        original(name,value)
    b.writer.write=budget_write;primary=UIExhausted('field',3)
    def read(r,*args):calls.append(r['label']);raise primary
    with pytest.raises(UIExhausted) as caught:q.run_portions(rows,l,read,Memory(),b,allow_local_failure=lambda e:True)
    assert caught.value is primary and calls==['Q0000'] and not l.results
    assert any('budget_barrier_failed: OSError' in note for note in primary.__notes__)


def test_actual_reader_secondary_diagnostic_io_stops_before_next_record(tmp_path,monkeypatch):
    from max_logistics_collector.ui_recovery import UIExhausted
    import max_logistics_collector.chat_navigation as navigation
    import max_logistics_collector.ui_recovery as ui
    rows=[row(0),row(1)];l=ledger(tmp_path,rows);calls=[]
    class Nav:
        def __init__(self,*args,**kwargs):pass
        def open_message(self,*args,**kwargs):return dict(message_confirmed=True,fresh_message_id='0',current_own_text='Saved text')
    class Resolver:
        def find(self,*args,**kwargs):raise UIExhausted('field',3)
        def safe(self):pass
    class W(Memory):
        def save(self,name,value):
            if name=='partial-timing.json':raise OSError('diagnostic_disk_full')
            super().save(name,value)
    w=W();monkeypatch.setattr(navigation,'ChatNavigator',Nav)
    monkeypatch.setattr(q.core,'make_resolver',lambda *args:Resolver())
    monkeypatch.setattr(ui,'restore_after_error',lambda *args:None)
    def read(r,c,d):calls.append(r['label']);return q.core.read_target(SimpleNamespace(),r,c,d,w)
    with pytest.raises(UIExhausted) as caught:
        q.run_portions(rows,l,read,w,Room(),allow_local_failure=lambda e:q.safe_local_failure(None,e,w.save))
    assert calls==['Q0000'] and not l.results
    assert any('partial_timing_save_failed: diagnostic_disk_full' in note for note in caught.value.__notes__)
    assert w.values['progress.json']['error_notes']==caught.value.__notes__


def test_warning_note_on_nested_error_blocks_continuation(monkeypatch):
    from max_logistics_collector.ui_recovery import UIExhausted,UIFieldUnavailable
    cause=UIFieldUnavailable('field');cause.add_note('diagnostic_flush_failed: disk full')
    error=UIExhausted('field',3,cause)
    assert not q.safe_local_failure(None,error,None)


@pytest.mark.parametrize('change',['key','text','author','outcome'])
def test_corrupt_ledger_is_not_silently_skipped(tmp_path,change):
    r=row(0);l=ledger(tmp_path,[r]);v=q.core.comparison(r,value(r),1)
    v.update(queue_sha256=q.QUEUE_HASH,id_confirmed=True,safe=True);l.commit(v)
    if change=='key':v['key']={**r['key'],'chat_id':'OTHER'}
    elif change=='text':v['old_text']='Tampered'
    elif change=='author':v['current_author']='Tampered'
    else:v['outcome']='unverified'
    (tmp_path/'records'/(q.token(r['key'])+'.json')).write_text(json.dumps(v))
    with pytest.raises(q.core.Stop):q.Ledger(tmp_path,[r])


@pytest.mark.parametrize('mode',['normal','auth'])
def test_main_forces_headless_and_never_falls_back(tmp_path,monkeypatch,capsys,mode):
    import os
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH',os.environ.get('PLAYWRIGHT_BROWSERS_PATH',''))
    from max_logistics_collector import full_history as full,history_probe,private_files,access
    from max_logistics_collector.max_browser import DomContract,parse_offset
    from max_logistics_collector.storage import RunScope
    p=plan();queue=tmp_path/'queue.json';queue.write_text(json.dumps(p),encoding='utf8')
    monkeypatch.setattr(q,'QUEUE_HASH',q.core.digest(queue));monkeypatch.setattr(q.core,'verify_runtime',lambda _:None)
    monkeypatch.setattr(q.core,'git',lambda *a:'TEST-TOOL')
    browser=tmp_path/'browser';browser.mkdir();(browser/'browser-profile').mkdir()
    history=tmp_path/'history';history.mkdir();(history/'trial.json').write_text(json.dumps(dict(browser_workspace=str(browser),chat_id='TEST-CHAT',chat_title='TEST CHAT',ui_offset='+03:00',requested_from='2026-01-01T00:00:00+00:00',requested_to='2027-01-01T00:00:00+00:00')))
    c=DomContract('.history','.messageWrapper','.day','.text','.clock',None,r'https://max.ru/c/(?P<chat>[^/]+)/(?P<message>[^/]+)')
    monkeypatch.setattr(history_probe,'load_probe_config',lambda _:(dict(chat_title='TEST CHAT'),c,RunScope('max','max_link','TEST-CHAT'),parse_offset('+03:00')))
    monkeypatch.setattr(private_files,'private_directory',lambda path,exclusive=False:Path(path).mkdir(exist_ok=not exclusive))
    monkeypatch.setattr(private_files,'check_private',lambda _:None)
    @contextmanager
    def gate(**kwargs):yield
    monkeypatch.setattr(access,'session_gate',gate)
    launches=[];page=SimpleNamespace(evaluate=lambda *args:dict(global_editor_count=1),is_closed=lambda:True)
    @contextmanager
    def session(*args,**kwargs):launches.append(kwargs['headless']);yield page
    monkeypatch.setattr(full,'browser_session',session)
    class Diag:
        def __init__(self,*a):pass
        def failure(self,*a,**k):pass
    monkeypatch.setattr(full,'HistoryDiagnostics',Diag)
    def auth(_):
        if mode=='auth':raise q.core.Stop('manual_auth_required_no_capture')
    monkeypatch.setattr(full,'require_authenticated',auth);monkeypatch.setattr(full,'assert_empty',lambda *a,**k:None)
    calls=[]
    def read(adapter,r,cycle,deadline,writer):
        calls.append(r['label'])
        if len(calls)==4:(queue.parent/'progress/operator-stop.json').write_text('{}')
        return value(r)
    monkeypatch.setattr(q.core,'read_target',read)
    code=q.main(['--runtime',str(Path(full.__file__).resolve().parents[2]),'--queue',str(queue),'--history',str(history),'--browsers',str(tmp_path),'--run-max'])
    output=[json.loads(x) for x in capsys.readouterr().out.strip().splitlines()];completion=output[-1]
    assert launches==[True]
    if mode=='auth':assert code==1 and not calls and completion['counts']['verified']==0 and not completion['safe_to_resume']
    else:assert code==0 and calls==['C01','C01','Q0000','Q0001'] and completion['counts']['verified']==2 and completion['status']=='paused_operator'


from tests.test_recheck83_tool import setup,scenario,local,text_window,KEY


def test_native_headless_two_control_reads_without_store(setup,monkeypatch):
    from max_logistics_collector.chat_navigation import ChatNavigator
    import sqlite3
    with local(setup,recovery=True) as (adapter,*rest):
        text_window(adapter)
        adapter.page.evaluate("""()=>{const b=document.querySelector('[data-key=TARGET] .bubbleContent');const h=document.createElement('div');h.className='header';h.innerHTML='<span class="name">Saved author</span>';b.prepend(h);}""")
        monkeypatch.setattr(ChatNavigator,'_goto',lambda *a:None)
        monkeypatch.setattr(sqlite3,'connect',lambda *a,**k:(_ for _ in ()).throw(AssertionError('Source SQLite forbidden')))
        control=row(0);control.update(label='C01',key=dict(source_system=KEY.source_system,identity_namespace=KEY.identity_namespace,chat_id=KEY.chat_id,source_message_id=KEY.source_message_id),link='https://max.ru/c/TEST-CHAT/TARGET')
        control['expected_saved_version']['text']='Repeated caption'
        expected=dict(key=control['key'],text='Repeated caption',author='Saved author')
        writer=Memory()
        controls=q.read_controls(control,expected,lambda r,c,d:q.core.read_target(adapter,r,c,d,writer),writer,Room())
        assert len(controls)==2 and all(v['safe'] for v in controls)
