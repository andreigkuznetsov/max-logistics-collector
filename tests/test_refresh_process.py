from dataclasses import asdict,replace
from datetime import datetime,UTC
from pathlib import Path
from threading import Event,Thread
import json,sqlite3,time
import pytest
from tests.test_refresh_diagnostic import SCOPE,contract
from tests.test_grouped_refresh_author import HTML,CONTEXT,PERIOD
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.refresh_sources import MaxSource
from max_logistics_collector.message_refresh import execute
from max_logistics_collector.synthetic_demo import prepare_workspace

def source(tmp_path,options):
    browser=tmp_path/'browser';private_directory(browser,exclusive=True)
    for name in ('browser-profile','reports'):private_directory(browser/name,exclusive=True)
    (browser/'probe-workspace.json').write_text('{"format":1,"purpose":"history-probe"}')
    c=replace(contract(),day='.capsuleSeparator .capsule',context_target=CONTEXT,context_media='.media .image')
    (browser/'dom-contract.json').write_text(json.dumps(dict(format=1,**asdict(c))))
    (browser/'config.json').write_text(json.dumps(dict(chat_id=SCOPE.chat_id,chat_title='Некачественная загрузка',
        chat_url='https://web.max.ru/c/SYNTHETIC-CHAT-V1',ui_offset='+03:00',dom_contract=str(browser/'dom-contract.json'),loading=None,end=None)))
    s=MaxSource(dict(chat_id=SCOPE.chat_id,browser_workspace=str(browser)));s._test_options=options
    return s

def fault(mode):return dict(_fault_worker=['tests.refresh_worker_fakes','scenario'],_fault_mode=mode,
                           seconds=30,call_watchdog_s=.3,progress_watchdog_s=10)
def attempts(s):return sorted((s.root/'reports').glob('refresh-supervised-*/supervisor-*/attempt.json'))


@pytest.mark.parametrize('left,right',[
    ('2026-11-04T00:00:00+03:00','2026-11-08T00:00:00+03:00'),
    ('2026-11-16T00:00:00+03:00','2026-11-17T12:16:45+03:00')])
def test_selected_period_reaches_spawned_worker_despite_legacy_config(tmp_path,left,right):
    from max_logistics_collector.storage import RequestedPeriod
    period=RequestedPeriod(left,right)
    options=dict(_fault_worker=['tests.refresh_worker_fakes','selected_period_echo'],seconds=30,
        _expected_period=[period.requested_from.isoformat(),period.requested_to.isoformat()])
    original=source(tmp_path,{})
    s=MaxSource(dict(chat_id=original.scope.chat_id,browser_workspace=str(original.root),
        diagnostic_period=['2026-11-13T07:00:00Z','2026-11-13T09:00:00Z']))
    assert not hasattr(s,'diagnostic_period')
    s._test_options=options
    with s.open(period,Event(),lambda value:None) as batches:values=list(batches)
    assert [interval for batch in values for interval in batch.checked]==[(period.requested_from,period.requested_to)]
    assert len(attempts(s))==1 and json.loads(attempts(s)[0].read_text())['worker_reaped']


def test_missing_browser_is_permanent_configuration_error_not_four_restarts(tmp_path,monkeypatch):
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH',str(tmp_path/'not-installed'))
    s=source(tmp_path,dict(seconds=30));r=execute(prepare_workspace(tmp_path/'data'),s,PERIOD)
    assert r.status=='incomplete' and r.messages_read==0 and not r.checked
    assert len(attempts(s))==1
    assert json.loads(attempts(s)[0].read_text())['reason']=='browser_executable_missing'
    assert 'Не найден подготовленный браузер' in r.errors[0]

def test_three_recoveries_without_progress_stop_fourth_restart(tmp_path):
    s=source(tmp_path,fault('before'));w=prepare_workspace(tmp_path/'data');events=[]
    r=execute(w,s,PERIOD,progress=events.append)
    assert r.status=='incomplete' and r.messages_read==0 and not r.checked
    assert len(attempts(s))==4
    assert [e['stage'] for e in events if e['stage'].startswith('Восстанавливаем')]==[
        'Восстанавливаем соединение с MAX. Попытка '+str(n)+' из 3' for n in (1,2,3)]
    assert all(json.loads(p.read_text())['worker_reaped'] for p in attempts(s))
    assert 'Три восстановления' in r.errors[0]

def test_hang_after_commit_replays_overlap_without_duplicate_version(tmp_path):
    s=source(tmp_path,fault('after'));w=prepare_workspace(tmp_path/'data')
    r=execute(w,s,PERIOD)
    assert r.status=='success' and r.messages_read==1 and len(attempts(s))==2
    assert r.stop_reason is None
    assert r.message_counts=={'inserted':1}
    with sqlite3.connect((w/'messages.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        key=db.execute("SELECT id FROM messages WHERE source_message_id='FAULT-A'").fetchone()[0]
        assert db.execute('SELECT count(*) FROM message_versions WHERE message_id=?',(key,)).fetchone()[0]==1
        assert db.execute('SELECT count(*) FROM observations WHERE message_id=?',(key,)).fetchone()[0]==2
    assert json.loads(attempts(s)[-1].read_text())['checkpoint']['position']['key']=='FAULT-A'

@pytest.mark.parametrize('mode',['auth','auth_close'])
def test_auth_stops_without_recovery(tmp_path,mode):
    s=source(tmp_path,fault(mode));r=execute(prepare_workspace(tmp_path/'data'),s,PERIOD)
    assert r.status=='incomplete' and len(attempts(s))==1
    assert 'Нужен вход в MAX' in r.errors[0]
    from max_logistics_collector.refresh_presentation import result_lines
    assert any('Нужен вход в MAX' in line for line in result_lines(r))

def test_new_durable_frontier_resets_recovery_cap_but_replay_does_not(tmp_path):
    s=source(tmp_path,fault('progress'));r=execute(prepare_workspace(tmp_path/'data'),s,PERIOD)
    assert r.status=='incomplete' and len(attempts(s))==5
    assert json.loads(attempts(s)[-1].read_text())['failures']==3

def test_cancel_during_recovery_never_starts_next_browser(tmp_path):
    s=source(tmp_path,fault('after'));cancel=Event()
    def progress(value):
        if value['stage'].startswith('Восстанавливаем'):cancel.set()
    w=prepare_workspace(tmp_path/'data')
    r=execute(w,s,PERIOD,cancel=cancel,progress=progress)
    assert r.status=='cancelled' and r.messages_read==1 and len(attempts(s))==1
    assert r.stop_reason=='cancelled'
    from max_logistics_collector.offline_snapshot import read_saved
    from max_logistics_collector.refresh_state import receipt
    run=next(row for row in read_saved(w).collection_runs if row.id==r.run_id)
    assert receipt(run)['stop_reason']=='cancelled'

@pytest.mark.parametrize(('io_hang', 'termination_refused'), [(False, False), (True, False), (False, True)])
def test_admission_refusal_reaps_only_own_unadmitted_worker(tmp_path, monkeypatch, io_hang, termination_refused):
    import ctypes
    from multiprocessing.process import BaseProcess
    from max_logistics_collector import refresh_diagnostic, refresh_process

    make_job = refresh_diagnostic._job
    jobs = []
    owned_workers = []
    terminated = []
    start = BaseProcess.start
    terminate = BaseProcess.terminate

    def start_process(process):
        if process._target is refresh_process._worker:
            owned_workers.append(process)
        return start(process)

    def stop_process(process):
        if process in owned_workers:
            terminated.append(process)
            if termination_refused:
                raise PermissionError('Synthetic refusal to terminate')
        return terminate(process)

    class RefusingJob:
        def __init__(self, api):
            self.api = api

        def AssignProcessToJobObject(self, job, child):
            ctypes.set_last_error(5)
            return False

        def TerminateJobObject(self, job, code):
            pytest.fail('The rejected worker does not belong to this Job')

        def CloseHandle(self, job):
            return self.api.CloseHandle(job)

    def job():
        api, handle = make_job()
        jobs.append(handle)
        return (api if len(jobs) == 1 else RefusingJob(api)), handle

    monkeypatch.setattr(refresh_diagnostic, '_job', job)
    monkeypatch.setattr(BaseProcess, 'start', start_process)
    monkeypatch.setattr(BaseProcess, 'terminate', stop_process)
    options = fault('ok')
    if io_hang:
        options['_result_io_hang'] = 'write_result'
    s = source(tmp_path, options)
    r = execute(prepare_workspace(tmp_path/'data'), s, PERIOD)
    assert r.status == 'error' and not r.checked and r.messages_read == 0
    assert r.stop_reason == 'browser_worker_job_admission_failed'
    assert r.stop_stage == 'supervisor_admission'
    worker, = owned_workers
    assert terminated == [worker] and not worker.is_alive()
    if not io_hang:
        saved, = attempts(s)
        report = json.loads(saved.read_text())
        assert report['reason'] == r.stop_reason and report['worker_reaped']
        assert report['admission_winerror'] == 5
    else:
        assert not r.diagnostics_saved


def test_bounded_result_io_failure_never_claims_success(tmp_path):
    options=fault('ok');options['_result_io_hang']='write_result'
    s=source(tmp_path,options);start=time.monotonic()
    r=execute(prepare_workspace(tmp_path/'data'),s,PERIOD)
    assert r.status=='error' and r.messages_read==1 and not r.checked
    assert time.monotonic()-start<18 and 'диагностики' in r.source_notice
    from max_logistics_collector.refresh_presentation import result_lines
    assert not r.diagnostics_saved and not any('Подробная диагностика сохранена' in line for line in result_lines(r))

def test_heartbeat_and_replayed_counter_do_not_prove_traversal(tmp_path):
    options=fault('heartbeat');options['call_watchdog_s']=10;options['progress_watchdog_s']=.4
    s=source(tmp_path,options);r=execute(prepare_workspace(tmp_path/'data'),s,PERIOD)
    assert r.status=='incomplete' and len(attempts(s))==4
    assert all(json.loads(p.read_text())['reason']=='reading_not_advancing' for p in attempts(s))

def test_limit_then_stuck_capture_does_not_restart_with_fresh_counters(tmp_path):
    s=source(tmp_path,fault('limit_capture_hang'));r=execute(prepare_workspace(tmp_path/'data'),s,PERIOD)
    assert r.status=='incomplete' and len(attempts(s))==1
    assert json.loads(attempts(s)[0].read_text())['reason']=='copy_limit'

@pytest.mark.parametrize('case,reason',[
    ('clock','ExperimentError'),('clock_count','ExperimentError'),
    ('structure','unrecognized_body_child'),('copy_limit','copy_limit'),('auth','authorization_required')])
def test_actual_source_failure_survives_raw_hung_inner_capture(tmp_path,monkeypatch,case,reason):
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH','D:/git/max-logistics-collector/.playwright/browsers')
    html=HTML
    if case=='clock':html=html.replace('10:02','99:99')
    if case=='structure':html=html.replace('<div class="text">1311', '<div class="unknown">Unsupported synthetic node</div><div class="text">1311',1)
    s=source(tmp_path,dict(_fault_worker=['tests.refresh_worker_fakes','actual_browser_fault'],
        _actual_case=case,_fixture_html=html,seconds=60,transition_ms=100))
    if case=='clock_count':
        p=s.root/'dom-contract.json';c=json.loads(p.read_text())
        c['clock']+=', .bubbleContent > .header .name > .text';p.write_text(json.dumps(c))
    r=execute(prepare_workspace(tmp_path/'data'),s,PERIOD)
    assert r.status=='incomplete' and r.messages_read==0 and not r.checked and len(attempts(s))==1
    value=json.loads(attempts(s)[0].read_text())
    assert value['reason']==reason and value['worker_reaped']

@pytest.mark.parametrize('fault_phase',['job','spawn'])
def test_browser_admission_failure_reaps_owned_io(tmp_path,monkeypatch,fault_phase):
    import multiprocessing as mp
    from max_logistics_collector import refresh_process,refresh_diagnostic
    before={p.pid for p in mp.active_children()}
    if fault_phase=='job':
        original=refresh_diagnostic._job;calls=[0]
        def job():
            calls[0]+=1
            if calls[0]==2:raise OSError('synthetic_job_failure')
            return original()
        monkeypatch.setattr(refresh_diagnostic,'_job',job)
    else:
        ctx=mp.get_context('spawn')
        class NoStart:
            pid=None;exitcode=None
            def start(self):raise OSError('synthetic_spawn_failure')
            def is_alive(self):return False
        class Context:
            def __getattr__(self,name):return getattr(ctx,name)
            def Process(self,*args,**kwargs):
                return NoStart() if kwargs.get('target')==refresh_process._worker else ctx.Process(*args,**kwargs)
        monkeypatch.setattr(refresh_process.mp,'get_context',lambda name:Context())
    s=source(tmp_path,fault('after'));r=execute(prepare_workspace(tmp_path/'data'),s,PERIOD)
    assert r.status=='error' and r.messages_read==0
    assert {p.pid for p in mp.active_children()}==before

def test_cancel_hung_worker_is_bounded_and_never_restarts(tmp_path):
    options=fault('cancel');options['call_watchdog_s']=10
    s=source(tmp_path,options);cancel=Event()
    w=prepare_workspace(tmp_path/'data')
    def stop():
        until=time.monotonic()+8
        while not list((s.root/'reports').glob('*/fake-started')) and time.monotonic()<until:time.sleep(.02)
        cancel.set()
    t=Thread(target=stop);t.start();start=time.monotonic()
    r=execute(w,s,PERIOD,cancel=cancel);t.join()
    assert r.status=='cancelled' and len(attempts(s))==1 and time.monotonic()-start<8
    assert json.loads(attempts(s)[0].read_text())['worker_reaped']

@pytest.mark.parametrize('recover',[False,True])
def test_shared_headless_browser_reader_coverage_author_and_storage(tmp_path,monkeypatch,recover):
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH','D:/git/max-logistics-collector/.playwright/browsers')
    html=HTML.replace('</div></div>\n<div data-testid="composer">',
        '<div class="item" data-index="104"><div class="capsuleSeparator"><div class="capsule">2026-11-14</div></div></div></div></div>\n<div data-testid="composer">')
    assert 'data-index="104"' in html
    s=source(tmp_path,dict(_fixture_html=html,seconds=90,transition_ms=100,_fixture_hang_once=recover,call_watchdog_s=15))
    w=prepare_workspace(tmp_path/'data');r=execute(w,s,PERIOD)
    assert r.status=='success' and r.messages_read==4 and len(attempts(s))==(2 if recover else 1)
    with sqlite3.connect((w/'messages.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        values=[json.loads(row[0]) for row in db.execute('SELECT payload_json FROM observations WHERE run_id=?',(r.run_id,))]
    from collections import Counter
    assert Counter(v['author']['name'] for v in values)=={'AUTHOR-A':4 if recover else 3,'AUTHOR-B':1}
    a=json.loads(attempts(s)[-1].read_text())
    assert a['worker_reaped'] and a['reason'] is None

def test_recovery_of_known_message_preserves_correction_exclusion_and_undo_history(tmp_path):
    from contextlib import contextmanager
    from uuid import uuid4
    from max_logistics_collector.storage import MessageKey,MessageObservation,TextReading,MessageTimeReading
    from max_logistics_collector.flight_corrections import CorrectionSession
    s=source(tmp_path,fault('after'));w=prepare_workspace(tmp_path/'data')
    observation=MessageObservation(MessageKey('max','max_link',SCOPE.chat_id,'FAULT-A'),
        '2026-11-16T00:00Z',TextReading('complete','1311gojmoi1 Synthetic only'),
        message_time=MessageTimeReading('10:02','2026-11-13T10:02','minute','+03:00'))
    class Seed:
        scope=SCOPE
        @contextmanager
        def open(self,*args):
            from max_logistics_collector.message_refresh import Batch
            yield [Batch((observation,),checked=((PERIOD.requested_from,PERIOD.requested_to),))]
    assert execute(w,Seed(),PERIOD).status=='success'
    def find(c):
        p=c.projection()
        return next(e for e in p.accepted+p.clarification+p.excluded if e.key[-1]=='FAULT-A')
    with CorrectionSession(w,ui_offset='+03:00') as c:
        c.apply(find(c),'1311GOJMOI2','Synthetic correction',str(uuid4()))
        c.exclude(find(c),'Synthetic exclusion',str(uuid4()))
        c.undo_exclusion(find(c),'Synthetic cancellation',str(uuid4()))
        c.exclude(find(c),'Synthetic second exclusion',str(uuid4()))
        journal=c.store.flight_decision_snapshot();number=find(c).number_text
    r=execute(w,s,PERIOD)
    assert r.status=='success' and r.message_counts=={'no_change':1} and len(attempts(s))==2
    with CorrectionSession(w,ui_offset='+03:00') as c:
        assert c.store.flight_decision_snapshot()==journal
        assert find(c).exclusion and find(c).number_text==number
        c.undo_exclusion(find(c),'Synthetic final cancellation',str(uuid4()))
        assert find(c).correction and find(c).number_text==number


def test_primary_and_secondary_diagnostic_fault_survive_supervision_and_zip(tmp_path):
    from zipfile import ZipFile
    from max_logistics_collector.support_export import save
    s = source(tmp_path, dict(_fault_worker=['tests.refresh_worker_fakes', 'combined_diagnostic_failure'],
                              seconds=45))
    workspace = prepare_workspace(tmp_path/'data')
    result = execute(workspace, s, PERIOD)
    assert result.status == 'incomplete' and not result.checked and result.messages_read == 0
    assert len(attempts(s)) == 1
    destination = tmp_path/'diagnostics.zip'
    save(workspace, destination)
    with ZipFile(destination) as archive:
        assert set(archive.namelist()) == {'metadata.json','operations.jsonl','README.txt'}
        raw = archive.read('operations.jsonl').decode('utf8')
    row = json.loads(raw.splitlines()[-1])
    assert row['stop_stage'] == 'chat_selection' and row['stop_reason'] == 'TimeoutError'
    assert row['exception']['type'] == 'TimeoutError' and row['exception']['frames']
    secondary, = row['exception']['secondary_diagnostic_errors']
    file = secondary['diagnostic_file']
    assert secondary['type'] == 'FileNotFoundError' and secondary['frames']
    assert file['errno'] == 2 and 'winerror' in file and file['path_utf16'] > 0
    assert file['parent_sample'] == 'before_open' and file['parent_is_directory'] is False
    assert file['extended_prefix'] is True
    assert not row['attempts'][0]['recovery_scheduled']
    assert all(secret not in raw for secret in ('PRIVATE_MESSAGE','missing-parent-CANARY', 'copy-state-test', str(tmp_path)))
