"""Synthetic orchestration and real local DOM/native input; never real MAX."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import importlib.util
import json
import time
import pytest

SPEC=importlib.util.spec_from_file_location('recheck83_tool',Path(__file__).parents[1]/'tools/recheck83.py')
t=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(t)


def rows():
    result=[]
    for i in range(21):
        v=dict(text=None if i==0 else 'Old text',author_name='Old author',
               message_time_raw='saved',message_time_value='2026-11-01T09:00',
               message_time_precision='minute',message_time_zone='+03:00')
        result.append(dict(label='P01' if i==0 else f'B{i:02}',
            key=dict(source_system='max',identity_namespace='max_link',chat_id='TEST-CHAT',source_message_id=str(i)),
            expected_saved_version=v,known_text_difference=i==20,historical_author_origin='reply_panel',
            expected_text_sha256=sha256(json.dumps(v['text'],ensure_ascii=False).encode()).hexdigest(),
            expected_author_sha256=sha256(json.dumps(v['author_name'],ensure_ascii=False).encode()).hexdigest()))
    return result


def reading(row):
    return dict(key=row['key'],text=row['expected_saved_version']['text'],author='Old author',
                author_origin='message_header',safe=True,navigation_s=1.25,reading_s=2.5)


class MemoryWriter:
    def __init__(self):self.values={}
    def write(self,name,value):self.values[name]=deepcopy(value)


def test_exact_22_readings_known_difference_inside_20_and_continue_all_differences():
    sample=rows();calls=[];writer=MemoryWriter()
    def read(row,cycle,deadline):
        calls.append((row['label'],cycle));v=reading(row)
        # Baseline drift on pilot is permitted when its two readings agree.
        if row['label'] in ('P01','B01','B20'):v.update(text='New text',author='New author')
        return v
    report=t.sample(sample,read,writer,clock=lambda:0)
    assert len(calls)==len(report['completed'])==22
    assert calls==[('P01',1),('P01',2)]+[(f'B{i:02}',1) for i in range(1,21)]
    assert sum(x['outcome']=='difference' for x in report['completed'])==4
    assert report['completed'][-1]['known_text_difference']
    assert report['completed'][2]['old_text']=='Old text' and report['completed'][2]['current_text']=='New text'
    assert sample==rows()


@pytest.mark.parametrize('reason',['draft','auth','unknown_native','StorageError','card_rebound'])
def test_stop_and_durable_partial_no_outer_replay(reason):
    calls=[];writer=MemoryWriter()
    def read(row,cycle,deadline):
        calls.append((row['label'],cycle))
        if row['label']=='B02':raise t.Stop(reason)
        return reading(row)
    with pytest.raises(t.Stop,match=reason):t.sample(rows(),read,writer,clock=lambda:0)
    assert len(calls)==4
    r=writer.values['report.json']
    assert len(r['completed'])==3 and r['partial']['label']=='B02' and r['partial']['stage']=='before_read'


def test_failed_result_barrier_stops_before_input():
    writer=MemoryWriter();original=writer.write;calls=[]
    def write(name,value):
        if value.get('partial',{} ) and value['partial'].get('label')=='B01':raise OSError('disk full')
        original(name,value)
    writer.write=write
    with pytest.raises(OSError):t.sample(rows(),lambda row,*args:(calls.append(row['label']) or reading(row)),writer,clock=lambda:0)
    assert calls==['P01','P01']


def test_pilot_disagreement_stops_before_batch():
    writer=MemoryWriter()
    def read(row,cycle,deadline):
        v=reading(row);v['author']=str(cycle);return v
    with pytest.raises(t.Stop,match='pilot_readings_disagree'):t.sample(rows(),read,writer,clock=lambda:0)
    assert len(writer.values['report.json']['completed'])==2


def test_phase_deadline_not_reset_and_no_late_completion():
    now=[0];deadlines=[];writer=MemoryWriter()
    def read(row,cycle,deadline):
        deadlines.append(deadline);now[0]+=100;return reading(row)
    with pytest.raises(t.Stop,match='after_read'):t.sample(rows(),read,writer,clock=lambda:now[0])
    assert deadlines==[180,180] and len(writer.values['report.json']['completed'])==1


def test_foreign_id_and_no_safe_state_are_not_baseline_differences():
    row=rows()[0]
    for field,value in [('key',{**row['key'],'source_message_id':'OTHER'}),('safe',False)]:
        v=reading(row);v[field]=value
        with pytest.raises(t.Stop,match='identity_or_safe'):t.comparison(row,v,1)


def test_null_text_is_distinct_from_empty_string_and_csv_preserves_values(tmp_path):
    row=rows()[0];v=reading(row);v['text']=''
    result=t.comparison(row,v,1)
    assert not result['text_equal'] and result['old_text'] is None and result['current_text']==''
    t.export_table(tmp_path,dict(completed=[result]))
    assert 'TEST-CHAT' in (tmp_path/'comparisons.csv').read_text(encoding='utf-8-sig')


@pytest.mark.parametrize('alter',['extra','duplicate','known_outside','foreign','hash'])
def test_manifest_admission(alter):
    value=rows()
    if alter=='extra':value.append(value[-1])
    elif alter=='duplicate':value[1]['key']=value[0]['key']
    elif alter=='known_outside':value[0]['known_text_difference']=True;value[-1]['known_text_difference']=False
    elif alter=='foreign':value[1]['key']['chat_id']='FOREIGN'
    else:value[1]['expected_saved_version']['text']='modified'
    with pytest.raises(t.Stop):t.validate_manifest(value)


def test_writer_failure_and_durable_json(tmp_path,monkeypatch):
    w=t.Writer(tmp_path);w.write('report.json',dict(status='partial'))
    assert json.loads((tmp_path/'report.json').read_text())==dict(status='partial')
    monkeypatch.setattr(t.os,'fsync',lambda _:(_ for _ in ()).throw(OSError('fault')))
    with pytest.raises(OSError):w.write('report.json',dict(status='next'))
    assert json.loads((tmp_path/'report.json').read_text())['status']=='partial'


# The existing saved-shape local fixture intercepts all transport. Own native input/clipboard remain real.
from tests.test_addressed_minute_lookup import setup,scenario,local,text_window,CLOCK,KEY


@pytest.mark.parametrize('mode',['normal','changed','draft','auth','rebound'])
def test_integrated_reader_uses_protected_runtime_and_no_store(setup,monkeypatch,mode):
    from max_logistics_collector.chat_navigation import ChatNavigator
    from max_logistics_collector.reply_author import ReplyAuthorResolver
    import sqlite3
    with local(setup,recovery=True) as (a,*rest):
        text_window(a)
        a.page.evaluate("""()=>{const n=document.querySelector('[data-key=TARGET] .bubbleContent');
            const h=document.createElement('div');h.className='header';h.innerHTML='<span class="name">Current author</span>';n.prepend(h);}
        """)
        monkeypatch.setattr(ChatNavigator,'_goto',lambda self,url:None)
        old_open=ChatNavigator.open_message
        def open_message(self,*args,**kwargs):
            value=old_open(self,*args,**kwargs)
            if mode=='draft':a.page.evaluate("()=>document.querySelector('[data-lexical-editor]').textContent='USER DRAFT'")
            if mode=='auth':a.page.evaluate("()=>{const n=document.createElement('input');n.type='password';document.body.append(n);}")
            return value
        monkeypatch.setattr(ChatNavigator,'open_message',open_message)
        if mode=='rebound':
            old_resolve=ReplyAuthorResolver.resolve
            def resolve(self,*args,**kwargs):
                result=old_resolve(self,*args,**kwargs)
                a.page.evaluate("()=>{const n=document.querySelector('[data-key=TARGET]');n.replaceWith(n.cloneNode(true));}")
                return result
            monkeypatch.setattr(ReplyAuthorResolver,'resolve',resolve)
        row=rows()[1];row.update(key=dict(source_system=KEY.source_system,identity_namespace=KEY.identity_namespace,
            chat_id=KEY.chat_id,source_message_id=KEY.source_message_id),link='https://max.ru/c/TEST-CHAT/TARGET',ui_offset='+03:00')
        row['expected_saved_version']['text']='Old caption' if mode=='changed' else 'Repeated caption'
        class W:
            def save(self,*args):pass
        monkeypatch.setattr(sqlite3,'connect',lambda *a,**k:(_ for _ in ()).throw(AssertionError('SQLite forbidden')))
        if mode in ('normal','changed'):
            value=t.read_target(a,row,1,time.monotonic()+60,W())
            assert value['text']=='Repeated caption' and value['author']=='Current author' and value['safe']
        else:
            with pytest.raises(Exception):t.read_target(a,row,1,time.monotonic()+60,W())
        if mode=='draft':assert a.page.locator('[data-lexical-editor]').inner_text()=='USER DRAFT'
        if mode in ('draft','auth'):assert a.page.evaluate('window.lookupMenuInputs')==1


def test_bounded_lookup_uses_three_shared_attempts_and_never_retries_unsafe(monkeypatch):
    from max_logistics_collector.reply_author import ReplyAuthorResolver
    from max_logistics_collector.ui_recovery import UIFieldUnavailable,UIUnsafe
    a=SimpleNamespace(deadline=time.monotonic()+10,_budget=lambda:30000,_event=lambda *a,**k:None)
    counts=[]
    monkeypatch.setattr(ReplyAuthorResolver,'find',lambda *args,**kwargs:(counts.append(1) or (_ for _ in ()).throw(UIFieldUnavailable('local field'))))
    import max_logistics_collector.ui_recovery as recovery
    monkeypatch.setattr(recovery,'restore_after_error',lambda *args:None)
    # Resolver construction needs an inert page; recovery auth does not evaluate it.
    a.page=SimpleNamespace(is_closed=lambda:True)
    r=t.make_resolver(a,lambda *args:None)
    with pytest.raises(Exception,match='attempts_exhausted'):r.find(KEY,'text')
    assert len(counts)==3
    counts.clear()
    monkeypatch.setattr(ReplyAuthorResolver,'find',lambda *args,**kwargs:(counts.append(1) or (_ for _ in ()).throw(UIUnsafe('native_input_completion_unconfirmed'))))
    with pytest.raises(UIUnsafe):r.find(KEY,'text')
    assert len(counts)==1


def base_contract():
    from max_logistics_collector.max_browser import DomContract
    return DomContract('.history','.messageWrapper','.day','.text','.clock',None,
                       r'https://max.ru/c/(?P<chat>[^/]+)/(?P<message>[^/]+)')


def test_admission_builds_real_valid_dom_contract_without_granting_scrolls():
    from max_logistics_collector.full_history import HistoryAdapter
    from max_logistics_collector.storage import RunScope,RequestedPeriod
    from max_logistics_collector.max_browser import parse_offset
    c=t.build_contract(base_contract())
    assert c.max_scrolls==1 and c.timeout_ms==30000
    a=HistoryAdapter(SimpleNamespace(set_default_timeout=lambda _:None),c,RunScope('max','max_link','TEST-CHAT'),
                     RequestedPeriod('2026-01-01T00:00:00+00:00','2027-01-01T00:00:00+00:00'),
                     parse_offset('+03:00'),scroll_limit=0,deadline=time.monotonic()+5)
    with pytest.raises(Exception,match='collection_scroll_limit'):a._scroll(None)


def test_final_report_write_is_in_final_verdict_not_false_prewrite_green():
    now=[10];writer=MemoryWriter();write=writer.write
    def slow(name,value):write(name,value);now[0]+=61
    writer.write=slow
    result=t.publish_final(writer,dict(status='sample_completed'),10,clock=lambda:now[0])
    assert result['status']=='stopped' and result['finalization_overrun'] and result['final_report_write_s']==61
    assert writer.values['report.json']['finalization_verdict']=='pending_final_report_write'
    assert 'finalization_overrun' not in writer.values['report.json']


@pytest.mark.parametrize('mode',['startup','auth','sample'])
def test_main_failure_includes_diagnostics_and_browser_cleanup(tmp_path,monkeypatch,capsys,mode):
    from contextlib import contextmanager
    from max_logistics_collector import full_history as full,history_probe,private_files
    from max_logistics_collector.max_browser import parse_offset
    from max_logistics_collector.storage import RunScope
    now=[100.0]
    monkeypatch.setattr(t.time,'monotonic',lambda:now[0])
    values=rows()
    for value in values:value['ui_offset']='+03:00';value['link']='https://max.ru/c/TEST-CHAT/'+value['key']['source_message_id']
    history=tmp_path/'history';history.mkdir();browser=tmp_path/'browser';browser.mkdir();(browser/'browser-profile').mkdir()
    manifest=tmp_path/'selected.json';manifest.write_text(json.dumps(values),encoding='utf8')
    (tmp_path/'source-unchanged-proof-private.json').write_text(json.dumps(dict(after=[])))
    info=dict(browser_workspace=str(browser),chat_id='TEST-CHAT',chat_title='TEST CHAT',ui_offset='+03:00',
              requested_from='2026-01-01T00:00:00+00:00',requested_to='2027-01-01T00:00:00+00:00')
    (history/'trial.json').write_text(json.dumps(info))
    monkeypatch.setattr(t,'MANIFEST_HASH',t.digest(manifest));monkeypatch.setattr(t,'verify_runtime',lambda _:None)
    monkeypatch.setattr(t,'git',lambda *args:t.RUNTIME)
    monkeypatch.setattr(private_files,'private_directory',lambda path,exclusive=False:Path(path).mkdir(exist_ok=not exclusive))
    monkeypatch.setattr(private_files,'check_private',lambda _:None)
    import max_logistics_collector.access as access
    @contextmanager
    def gate(**kwargs):yield
    monkeypatch.setattr(access,'session_gate',gate)
    monkeypatch.setattr(history_probe,'load_probe_config',lambda _:(dict(chat_title='TEST CHAT'),base_contract(),RunScope('max','max_link','TEST-CHAT'),parse_offset('+03:00')))
    page=SimpleNamespace(evaluate=lambda *args:{},is_closed=lambda:True)
    @contextmanager
    def session(*args,**kwargs):
        try:
            if mode=='startup':raise t.Stop('startup_failed')
            yield page
        finally:now[0]+=9
    monkeypatch.setattr(full,'browser_session',session)
    class Diag:
        def __init__(self,*args):pass
        def failure(self,*args,**kwargs):now[0]+=61
    monkeypatch.setattr(full,'HistoryDiagnostics',Diag)
    def auth(page):
        if mode=='auth':raise t.Stop('auth_failed')
    monkeypatch.setattr(full,'require_authenticated',auth);monkeypatch.setattr(full,'assert_empty',lambda *args,**kwargs:None)
    def sample(*args,**kwargs):raise t.Stop('sample_failed')
    monkeypatch.setattr(t,'sample',sample)
    output=tmp_path/'out'
    assert t.main(['--runtime','D:/git/max-logistics-collector-main','--manifest',str(manifest),'--history',str(history),
                   '--output',str(output),'--browsers',str(tmp_path),'--run-max'])==1
    completion=json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    report=json.loads((output/'report.json').read_text(encoding='utf8'))
    assert completion['finalization_s']==(9 if mode=='startup' else 70)
    assert report['finalization_includes_failed_startup']==(mode=='startup')
    assert completion['finalization_overrun']==(mode!='startup')
