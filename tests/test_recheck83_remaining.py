"""No live MAX: observed restart starvation, isolation, ordering and barriers."""
from pathlib import Path
from types import SimpleNamespace
from copy import deepcopy
import json,sys,time
import pytest
sys.path.insert(0,str(Path(__file__).parents[1]/'tools'))
import recheck83_remaining as n
import recheck83_queue as q
from tests.test_recheck83_queue import row,value,plan,Memory,Room
from max_logistics_collector import ui_recovery as ui


@pytest.mark.parametrize('operation',['message_lookup','recheck_field_lookup'])
@pytest.mark.parametrize('weighted',[False,True])
def test_observed_full_scan_restart_starvation_without_larger_cap(monkeypatch,operation,weighted):
    clock=[0.0];starts=[];state={};completed=[]
    monkeypatch.setattr(ui.time,'monotonic',lambda:clock[0])
    a=SimpleNamespace(deadline=30,_budget=lambda:30000,_event=lambda *a,**k:None)
    if weighted:a.lookup_attempt_weights=(1,1,4)
    def scan():
        starts.append(clock[0])
        # Seven fresh keys, including the desired key before the last one.
        # Seeing it early never proves uniqueness of the whole candidate set.
        count=0
        for i in range(7):
            left=ui.limit_ms(2000)
            clock[0]+=left/1000
            if left<2000:raise ui.UIFieldUnavailable('ui_attempt_deadline')
            count+=1
        completed.append(count);state['done']=True
    if weighted:
        assert ui.run_ui(a,operation,scan,lambda _:state.get('done'))
        assert completed==[7]
    else:
        with pytest.raises(ui.UIExhausted):ui.run_ui(a,operation,scan,lambda _:state.get('done'))
        assert completed==[]
    assert len(starts)==3 and clock[0]<=30


def test_weights_do_not_change_other_operations_or_nested_attempt_count(monkeypatch):
    clock=[0.0];slices=[];calls=[]
    monkeypatch.setattr(ui.time,'monotonic',lambda:clock[0])
    a=SimpleNamespace(deadline=30,lookup_attempt_weights=(1,1,4),_budget=lambda:30000,_event=lambda *a,**k:None)
    def inner():
        calls.append(1);left=ui.limit_ms(30000);slices.append(left);clock[0]+=left/1000
        raise ui.UIFieldUnavailable('field')
    with pytest.raises(ui.UIExhausted):ui.run_ui(a,'other',lambda:ui.run_ui(a,'message_lookup',inner,lambda _:None),lambda _:None)
    assert calls==[1,1,1] and slices==pytest.approx([10000]*3)


@pytest.mark.parametrize('error',[ui.UIUnsafe('unknown_native'),OSError('disk')])
def test_weighted_lookup_does_not_retry_critical(error):
    a=SimpleNamespace(deadline=None,lookup_attempt_weights=(1,1,4),_budget=lambda:30000,_event=lambda *a,**k:None)
    calls=[]
    def action():calls.append(1);raise error
    with pytest.raises(type(error)) as caught:ui.run_ui(a,'message_lookup',action,lambda _:None)
    assert caught.value is error and calls==[1]


def synthetic_plan(tmp_path,monkeypatch):
    p=plan();source=tmp_path/'original.json';source.write_text(json.dumps(p),encoding='utf8')
    monkeypatch.setattr(n,'OLD_QUEUE_HASH',n.core.digest(source))
    previous=tmp_path/'old';previous.mkdir();(previous/'records').mkdir()
    old=q.Ledger(previous,p['records'])
    for r in p['records'][:392]:
        v=n.core.comparison(r,value(r),1);v.update(queue_sha256=q.QUEUE_HASH,id_confirmed=True,safe=True);old.commit(v)
    pending=[dict(key=r['key'],label=r['label'],status='not_started' if i>=405 else 'interrupted' if i==404 else 'unverified')
             for i,r in enumerate(p['records']) if i>=392]
    path=tmp_path/'remaining.json';path.write_text(json.dumps(pending),encoding='utf8')
    order={'not_started':0,'unverified':1,'interrupted':2}
    by_key={q.key_id(r['key']):r for r in p['records']}
    return dict(source_plan_path=str(source),remaining_input_path=str(path),remaining_input_sha256=n.core.digest(path),
                predecessor_state=str(previous),records=[by_key[q.key_id(r['key'])] for r in sorted(pending,key=lambda x:(order[x['status']],x['label']))])


def test_exact_54_order_and_no_400_confirmed_keys(tmp_path,monkeypatch):
    p=synthetic_plan(tmp_path,monkeypatch);rows=n.validate_plan(p)
    assert [r['label'] for r in rows[:41]]==[f'Q{i:04}' for i in range(405,446)]
    assert len(rows)==54 and rows[-1]['label']=='Q0404'
    p['records'][0]=row(0)
    with pytest.raises(n.core.Stop):n.validate_plan(p)


def test_predecessor_requires_original_unsafe_barrier(monkeypatch):
    for error in [n.core.Stop('previous_session_unsafe_no_replay'),n.core.Stop('previous_session_unconfirmed_no_replay'),None]:
        def admission(_):
            if error:raise error
        monkeypatch.setattr(n,'resume_admission',admission)
        if error and str(error)=='previous_session_unsafe_no_replay':n.predecessor_must_remain_blocked('old')
        else:
            with pytest.raises(n.core.Stop):n.predecessor_must_remain_blocked('old')


def test_fresh_budget_includes_preparation_reserve_and_forbids_resume(tmp_path):
    wall=[100.0];mono=[500.0]
    b=n.FreshBudget(tmp_path,'hash',wall=lambda:wall[0],clock=lambda:mono[0])
    wall[0]+=2200;mono[0]+=2200
    assert b.remaining()==200 and b.can_start() and b.action_deadline()==2780
    wall[0]+=36;mono[0]+=36
    assert not b.can_start()
    with pytest.raises(n.core.Stop,match='fresh_attempt_only'):n.FreshBudget(tmp_path,'hash')
    wall[0]-=3
    with pytest.raises(n.core.Stop,match='rollback'):b.remaining()


def test_new_hash_ledger_per_record_and_no_outer_retries(tmp_path):
    (tmp_path/'records').mkdir();rows=[row(i) for i in range(3)]
    l=q.Ledger(tmp_path,rows,queue_hash='new');calls=[];w=Memory()
    def read(r,*a):
        calls.append(r['label'])
        if len(calls)==2:raise ui.UIUnsafe('unknown_native')
        assert len(l.results)==0
        return value(r)
    with pytest.raises(ui.UIUnsafe):q.run_portions(rows,l,read,w,Room(),target_budget_s=None,allow_local_failure=lambda _:False)
    assert calls==['Q0000','Q0001'] and l.counts()['verified']==1
    assert len(list((tmp_path/'records').glob('*.json')))==1
    assert w.values['progress.json']['partial']['label']=='Q0001'


@pytest.mark.parametrize('duplicate',[False,True])
def test_weighted_native_dense_minute_full_read_still_rejects_duplicate(setup,monkeypatch,duplicate):
    from tests.test_textless_lookup import install_window,window_data
    from tests.test_addressed_minute_lookup import KEY
    from max_logistics_collector.chat_navigation import ChatNavigator
    import sqlite3
    with local(setup,recovery=True) as (a,*rest):
        data=window_data('same_minute');base=next(r for r in data['rows'] if r['id']=='TARGET')
        data['rows']=[dict(base,id='TARGET' if i==2 or (duplicate and i==5) else f'OTHER{i}') for i in range(7)]
        install_window(a,'same_minute',data_override=data)
        a.page.evaluate("""()=>{for(const b of document.querySelectorAll('.history .bubbleContent')){
          const h=document.createElement('div');h.className='header';h.innerHTML='<span class="name">Saved author</span>';
          const t=document.createElement('span');t.className='text';t.textContent='Saved text';b.prepend(h,t);}}
        """)
        a.lookup_attempt_weights=(1,1,4)
        monkeypatch.setattr(ChatNavigator,'_goto',lambda *a:None)
        monkeypatch.setattr(sqlite3,'connect',lambda *a,**k:(_ for _ in ()).throw(AssertionError('SQLite forbidden')))
        r=row(0);r.update(key=__import__('dataclasses').asdict(KEY),link='https://max.ru/c/TEST-CHAT/TARGET')
        if duplicate:
            with pytest.raises(ui.UITargetLost):n.core.read_target(a,r,1,time.monotonic()+180,Memory())
        else:
            got=n.core.read_target(a,r,1,time.monotonic()+180,Memory())
            assert got['key']==r['key'] and got['text']=='Saved text' and got['author']=='Saved author' and got['safe']
            assert a.page.evaluate('window.lookupMenuInputs')>=35


from tests.test_recheck83_tool import setup,scenario,local,text_window


@pytest.mark.parametrize('mode',['normal','draft','auth','chat','root','save'])
def test_fresh_admission_on_native_fixture_before_any_copy(setup,mode):
    with local(setup,recovery=True) as (a,*rest):
        text_window(a);w=Memory()
        if mode=='draft':a.page.evaluate("()=>document.querySelector('[data-lexical-editor]').textContent='PRIVATE DRAFT'")
        if mode=='auth':a.page.evaluate("()=>{const p=document.createElement('input');p.type='password';document.body.append(p);}")
        if mode=='chat':a.expected_title='OTHER CHAT'
        if mode=='root':a.contract=__import__('dataclasses').replace(a.contract,timeline='.missing-history')
        if mode=='save':w.write=lambda *a:(_ for _ in ()).throw(OSError('disk'))
        if mode=='normal':
            n.fresh_admission(a,w);assert w.values['fresh-admission.json']['chat_confirmed']
        else:
            with pytest.raises(Exception):n.fresh_admission(a,w)
            assert 'fresh-admission.json' not in w.values
        assert a.page.evaluate('window.lookupMenuInputs')==0
        if mode=='draft':assert a.page.locator('[data-lexical-editor]').inner_text()=='PRIVATE DRAFT'


@pytest.mark.parametrize('mode',['normal','auth','unknown'])
def test_new_main_one_headless_browser_no_control_replays(tmp_path,monkeypatch,capsys,mode):
    import os
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH',os.environ.get('PLAYWRIGHT_BROWSERS_PATH',''))
    from contextlib import contextmanager
    from max_logistics_collector import full_history as full,history_probe,private_files,access
    from max_logistics_collector.max_browser import DomContract,parse_offset
    from max_logistics_collector.storage import RunScope
    rows=[row(i) for i in range(3)]
    queue=tmp_path/'queue.json';queue.write_text(json.dumps(dict(records=rows,source_states=[],predecessor_state='old')))
    monkeypatch.setattr(n,'validate_plan',lambda p:rows)
    monkeypatch.setattr(n,'verify_runtime',lambda *a:None)
    monkeypatch.setattr(n,'predecessor_must_remain_blocked',lambda _:None)
    monkeypatch.setattr(n.core,'git',lambda *a:'FROZEN')
    browser=tmp_path/'browser';browser.mkdir();(browser/'browser-profile').mkdir()
    history=tmp_path/'history';history.mkdir()
    (history/'trial.json').write_text(json.dumps(dict(browser_workspace=str(browser),chat_id='TEST-CHAT',chat_title='TEST CHAT',ui_offset='+03:00',requested_from='2026-01-01T00:00:00+00:00',requested_to='2027-01-01T00:00:00+00:00')))
    c=DomContract('.history','.messageWrapper','.day','.text','.clock',None,r'https://max.ru/c/(?P<chat>[^/]+)/(?P<message>[^/]+)')
    monkeypatch.setattr(history_probe,'load_probe_config',lambda _:(dict(chat_title='TEST CHAT'),c,RunScope('max','max_link','TEST-CHAT'),parse_offset('+03:00')))
    monkeypatch.setattr(private_files,'private_directory',lambda path,exclusive=False:Path(path).mkdir(exist_ok=not exclusive))
    monkeypatch.setattr(private_files,'check_private',lambda _:None)
    @contextmanager
    def gate(**kwargs):yield
    monkeypatch.setattr(access,'session_gate',gate)
    launches=[];page=SimpleNamespace(evaluate=lambda *a:dict(global_editor_count=1),is_closed=lambda:True)
    @contextmanager
    def session(*args,**kwargs):launches.append(kwargs['headless']);yield page
    monkeypatch.setattr(full,'browser_session',session)
    class Diag:
        def __init__(self,*a):pass
        def failure(self,*a,**k):pass
    monkeypatch.setattr(full,'HistoryDiagnostics',Diag)
    def auth(_):
        if mode=='auth':raise n.core.Stop('manual_auth_required_no_capture')
    monkeypatch.setattr(full,'require_authenticated',auth);monkeypatch.setattr(full,'assert_empty',lambda *a,**k:None)
    calls=[]
    def read(adapter,r,cycle,deadline,writer):
        assert adapter.lookup_attempt_weights==(1,1,4)
        calls.append(r['label'])
        if mode=='unknown':raise ui.UIUnsafe('native_input_completion_unconfirmed')
        return value(r)
    monkeypatch.setattr(n.core,'read_target',read)
    args=['--runtime',str(Path(full.__file__).resolve().parents[2]),'--expected-sha','FROZEN','--queue',str(queue),
          '--queue-hash',n.core.digest(queue),'--output',str(tmp_path/'new-output'),'--history',str(history),'--browsers',str(tmp_path),'--authorized-start',str(time.time()),'--run-max']
    code=n.main(args)
    completion=json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert launches==[True] and completion['safe_to_resume'] is False
    if mode=='normal':assert code==0 and calls==['Q0000','Q0001','Q0002'] and completion['counts']['verified']==3
    elif mode=='auth':assert code==1 and not calls
    else:assert code==1 and calls==['Q0000'] and completion['counts']['verified']==0
    with pytest.raises(FileExistsError):n.main(args)
