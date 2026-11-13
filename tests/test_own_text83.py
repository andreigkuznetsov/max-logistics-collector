from pathlib import Path
from types import SimpleNamespace
import json,time
import pytest
import own_text83 as task
from max_logistics_collector.own_text_check import own_reading,read_target
from max_logistics_collector.ui_recovery import UIFieldUnavailable,UIExhausted,UIUnsafe


def key(i):return dict(source_system='max',identity_namespace='max_link',chat_id='-42',source_message_id=str(i))
def rows(n=3):return [dict(key=key(i),expected_revision=1) for i in range(n)]
def value(i,text=''):
    return dict(key=key(i),text=text,identity_confirmed=True,structure=dict(confirmed=True,text_count=0 if not text else 1),
        source='automatic_max_read',observed_at='2026-11-14T00:00:00+00:00',outcome='read',queue_sha256='hash')


@pytest.fixture(scope='module')
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page()
        yield page
        browser.close()


def card(page,body):
    page.set_content('<div class="messageWrapper"><div class="bubble"><div class="bubbleContent" style="width:500px;min-height:30px">'+body+'</div></div></div>')
    return page.query_selector('.messageWrapper')


@pytest.mark.parametrize('body,expected',[
 ('<div class="media"><div class="grid"><button class="tile"><div class="image-placeholder"></div></button></div></div><span class="meta"><div class="meta meta--text"><span class="text">12:00</span></div></span>',''),
 ('<div class="link"><button class="mark"><span class="author"><span class="name"><span class="text">Quote author</span></span></span><span class="text">0311ROVMOI1</span></button></div><span class="meta"><div class="meta meta--text"><span class="text">12:00</span></div></span>',''),
 ('<div class="header"><button class="header"><span class="name"><span class="name"><span class="text">Example author</span></span></span><span class="role"></span></button></div><span class="text">0311ROVMOI1 own caption</span><span class="meta"><div class="meta meta--text"><span class="text">12:00</span></div></span>','0311ROVMOI1 own caption'),
 ('<div class="media"><div class="grid"><button class="tile"><div class="image-placeholder"></div></button></div></div><span class="text">Own caption</span>','Own caption'),
])
def test_structural_own_text_not_quote_or_clock(page,body,expected):
    node=card(page,body)
    try:
        text,shape=own_reading(node);assert text==expected and shape['confirmed']
    finally:node.dispose()


@pytest.mark.parametrize('body',[
 '<span class="meta"><div class="meta meta--text"><span class="text">12:00</span></div></span>',
 '<div class="media"><span class="caption">caption not supported</span><button class="tile"></button></div>',
 '<div class="unknown">content</div>',
 '<span class="text">one</span><span class="text">two</span>',
 '<div class="media"><button class="tile"></button><div class="skeleton"></div></div>',
 'unmapped own text<div class="media"><div class="grid"><button class="tile"><div class="image-placeholder"></div></button></div></div>',
 '<span class="text"><span class="link">quote</span></span>',
])
def test_missing_slot_alone_never_proves_empty(page,body):
    node=card(page,body)
    try:
        with pytest.raises(UIFieldUnavailable):own_reading(node)
    finally:node.dispose()


def test_ledger_resume_and_exact_queue(tmp_path):
    (tmp_path/'records').mkdir();ledger=task.Ledger(tmp_path,rows(),'hash');ledger.commit(value(0))
    reopened=task.Ledger(tmp_path,rows(),'hash');assert len(reopened.results)==1
    with pytest.raises(task.core.Stop,match='repeat'):reopened.commit(value(0))
    with pytest.raises(task.core.Stop,match='foreign'):reopened.commit(value(88))
    bad=value(1);bad['identity_confirmed']=False
    with pytest.raises(task.core.Stop):reopened.commit(bad)
    with pytest.raises(task.core.Stop):task.Ledger(tmp_path,rows(),'other_hash')


def test_budget_resume_never_renews_and_rejects_clock_rollback(tmp_path):
    wall=[1000.];mono=[1.]
    b=task.Budget(tmp_path,'hash',wall=lambda:wall[0],clock=lambda:mono[0]);assert b.remaining()==3600
    assert b.can_start();wall[0]+=100;mono[0]+=100
    resumed=task.Budget(tmp_path,'hash',resume=True,wall=lambda:wall[0],clock=lambda:mono[0]);assert resumed.remaining()==3500
    wall[0]+=3500;mono[0]+=3500;assert not resumed.can_start()
    wall[0]=800
    with pytest.raises(task.core.Stop,match='rollback'):resumed.remaining()


def test_partition_excludes_manual_full_keys():
    plan=dict(records=rows(166),manual=[dict(key=key(i),source='user_manual_statement',verification_time=None,outcome='no_own_text') for i in range(166,171)],all_keys=[key(i) for i in range(171)],budget_s=3600)
    assert len(task.validate(plan))==166
    plan['records'][0]['key']=key(166)
    with pytest.raises(task.core.Stop,match='partition'):task.validate(plan)


def fake_budget():return SimpleNamespace(can_start=lambda:True,action_deadline=lambda:time.monotonic()+200)


def test_local_exhaustion_moves_next_completed_not_repeated(tmp_path):
    (tmp_path/'records').mkdir();ledger=task.Ledger(tmp_path,rows(),'hash');calls=[]
    def read(row,end):
        i=int(row['key']['source_message_id']);calls.append(i)
        if i==1:raise UIExhausted('own_text_read',3,UIFieldUnavailable('unknown_body'))
        return value(i)
    task.run_queue(rows(),ledger,fake_budget(),read,allow_local_failure=lambda e:isinstance(e,UIExhausted))
    assert calls==[0,1,2] and ledger.results[task.token(key(1))]['outcome']=='unresolved'
    task.run_queue(rows(),ledger,fake_budget(),read,allow_local_failure=lambda e:False);assert calls==[0,1,2]


def test_failed_durable_write_stops_before_next_ui(tmp_path,monkeypatch):
    (tmp_path/'records').mkdir();ledger=task.Ledger(tmp_path,rows(),'hash');calls=[];original=ledger.writer.write
    def write(name,v):
        if name.startswith('records/'):raise OSError('disk unavailable')
        original(name,v)
    monkeypatch.setattr(ledger.writer,'write',write)
    with pytest.raises(OSError):task.run_queue(rows(),ledger,fake_budget(),lambda r,d:(calls.append(r) or value(0)),allow_local_failure=lambda e:False)
    assert len(calls)==1 and not ledger.results


def test_global_unsafe_stops_without_negative_evidence(tmp_path):
    (tmp_path/'records').mkdir();ledger=task.Ledger(tmp_path,rows(),'hash')
    def read(*args):raise UIUnsafe('native_input_completion_unconfirmed')
    with pytest.raises(UIUnsafe):task.run_queue(rows(),ledger,fake_budget(),read,allow_local_failure=lambda e:False)
    assert not ledger.results


@pytest.mark.parametrize('mode',['ok','foreign','unsupported'])
def test_target_full_key_stability_and_shared_three_attempts(monkeypatch,mode):
    import max_logistics_collector.own_text_check as reader
    from max_logistics_collector.storage import MessageKey
    from max_logistics_collector.ui_recovery import UITargetLost
    expected=MessageKey(**key(0));events=[];copies=[]
    class Node:
        def evaluate(self,expression):return True
        def dispose(self):pass
    class Resolver:
        def __init__(self,a,**kw):pass
        def find(self,k,text,**kw):return Node()
        def safe(self):pass
        def resolve(self,*args,**kw):raise AssertionError('author or reply verification is out of scope')
    class Navigator:
        def __init__(self,*args,**kw):pass
        def open_message(self,*args,**kw):return dict(message_confirmed=True,fresh_message_id='0')
    monkeypatch.setattr(reader,'ReplyAuthorResolver',Resolver);monkeypatch.setattr(reader,'ChatNavigator',Navigator)
    monkeypatch.setattr(reader,'restore_after_error',lambda *a:None)
    def reading(n):
        if mode=='unsupported':raise UIFieldUnavailable('unrecognized_body_child')
        return '',dict(confirmed=True,text_count=0)
    monkeypatch.setattr(reader,'own_reading',reading)
    def copy(n):copies.append(n);return MessageKey(**key(99)) if mode=='foreign' else expected
    adapter=SimpleNamespace(page=None,deadline=None,contract=SimpleNamespace(timeout_ms=1000),_budget=lambda:1000,_event=lambda *args,**kw:events.append((args,kw)),_copy_key=copy)
    row=dict(key=key(0),clock=dict(message_time_raw='saved',message_time_value='2026-11-03T04:38',message_time_precision='minute',message_time_zone='+03:00'),ui_offset='+03:00')
    if mode=='ok':
        result=reader.read_target(adapter,row,time.monotonic()+10,lambda *a:None)
        assert result['key']==key(0) and result['text']=='' and result['identity_confirmed'] and len(copies)==1
    else:
        with pytest.raises(UITargetLost if mode=='foreign' else UIExhausted):reader.read_target(adapter,row,time.monotonic()+10,lambda *a:None)
        attempts=[kw for args,kw in events if args==('ui_attempt',)]
        assert len(attempts)==(1 if mode=='foreign' else 3)


def test_windows_job_closes_only_its_owned_child(tmp_path):
    import os,subprocess,sys
    if os.name!='nt':pytest.skip('Windows job API')
    from own_text83_watch import job
    marker=tmp_path/'normal-finish';start=time.monotonic()
    k,h=job();child=subprocess.Popen([sys.executable,'-c',"import time;from pathlib import Path;time.sleep(120);Path("+repr(str(marker))+").touch()"])
    try:assert k.AssignProcessToJobObject(h,int(child._handle))
    finally:k.CloseHandle(h)
    child.wait(timeout=10)
    assert time.monotonic()-start<10 and not marker.exists()


@pytest.mark.parametrize('name',['photo','reply'])
def test_anonymized_real_topology_and_textless_variant(page,name):
    html=(Path(__file__).parent/'fixtures'/'own_text83'/(name+'.html')).read_text('utf8')
    page.set_content('<style>.bubbleContent{width:500px;min-height:30px}</style>'+html)
    node=page.query_selector('.messageWrapper')
    try:
        text,shape=own_reading(node);assert text=='Example own '+('caption' if name=='photo' else 'reply')
        node.query_selector('.bubbleContent > .text').evaluate('n=>n.remove()')
        assert own_reading(node)[0]==''
    finally:node.dispose()


@pytest.mark.parametrize('name,selector,mutation',[
 ('photo','.media','sibling'),('photo','.tile','sibling'),('photo','.image-placeholder','sibling'),
 ('photo','.media','raw'),('photo','.grid','raw'),('photo','.tile','raw'),
 ('reply','.link','sibling'),('reply','.mark','sibling'),('reply','.author','sibling'),
 ('reply','.link','raw'),('reply','.mark','raw'),('reply','.header','sibling'),
 ('reply','.meta','sibling'),('reply','.meta--text','sibling'),
])
def test_unknown_caption_anywhere_in_ignored_branch_is_not_empty(page,name,selector,mutation):
    html=(Path(__file__).parent/'fixtures'/'own_text83'/(name+'.html')).read_text('utf8')
    page.set_content('<style>.bubbleContent{width:500px;min-height:30px}</style>'+html)
    node=page.query_selector('.messageWrapper')
    try:
        node.query_selector('.bubbleContent > .text').evaluate('n=>n.remove()')
        node.query_selector(selector).evaluate("(n,kind)=>{if(kind==='raw')n.append('Own text 0311ROVMOI1');else{const c=document.createElement('span');c.className='unknownCaption';c.textContent='Own text 0311ROVMOI1';n.append(c)}}",mutation)
        with pytest.raises(UIFieldUnavailable):own_reading(node)
    finally:node.dispose()


def test_first_unresolved_stops_before_next_and_does_not_repeat(tmp_path):
    (tmp_path/'records').mkdir();ledger=task.Ledger(tmp_path,rows(),'hash');calls=[]
    def read(r,end):calls.append(r);raise UIExhausted('own_text_read',3,UIFieldUnavailable('unknown_first_body'))
    status=task.run_queue(rows(),ledger,fake_budget(),read,allow_local_failure=lambda e:True)
    assert status=='pilot_unresolved' and len(calls)==1 and len(ledger.results)==1
    assert not (tmp_path/'first-success.json').exists()
    assert task.run_queue(rows(),ledger,fake_budget(),read,allow_local_failure=lambda e:True)=='pilot_unresolved' and len(calls)==1


def test_resume_restores_gate_from_durable_first_read_without_ui_replay(tmp_path):
    (tmp_path/'records').mkdir();ledger=task.Ledger(tmp_path,rows(),'hash');ledger.commit(value(0));calls=[]
    task.run_queue(rows(),ledger,fake_budget(),lambda r,d:(calls.append(r['key']['source_message_id']) or value(int(r['key']['source_message_id']))),allow_local_failure=lambda e:False)
    assert calls==['1','2'] and (tmp_path/'first-success.json').exists()
    assert task.run_queue(rows(),ledger,fake_budget(),lambda *args:pytest.fail('completed UI must not repeat'),allow_local_failure=lambda e:False)=='queue_finished'
