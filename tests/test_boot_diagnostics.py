"""Faults use fresh synthetic workspaces and locally fulfilled HTML only."""
from collections import Counter
from pathlib import Path
from threading import Thread
import json,multiprocessing as mp,sqlite3,time
import pytest

from tests.test_refresh_diagnostic import make_stand
from max_logistics_collector.diagnostic_trace import Channel,Trace,Collector,SLOTS,attach_signals
from max_logistics_collector.refresh_diagnostic import Limits,supervise
from max_logistics_collector.message_refresh import recover,recovery_stamp,run_records,retry_backup
from max_logistics_collector.desktop_workspace import DesktopSession
from max_logistics_collector.refresh_state import summarize,receipt


def rows(database):
    with sqlite3.connect(Path(database).as_uri()+'?mode=ro&immutable=1',uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        return {name:tuple(db.execute('SELECT * FROM "'+name+'"')) for name, in db.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")}


def test_ring_is_nonblocking_without_consumer_and_reports_overwrite_and_torn_frame():
    channel=Channel(mp.get_context('spawn'));trace=Trace(channel,time.monotonic()+30)
    start=time.monotonic()
    for i in range(SLOTS*5):trace.emit('point','state','probe',state={'iteration':i,'cookie':'DO-NOT-LOG'})
    assert time.monotonic()-start<5
    latest,events,gaps=channel.drain(0)
    assert latest==SLOTS*5 and gaps==SLOTS*4 and len(events)==SLOTS
    assert all('cookie' not in event['state'] for event in events)
    trace.emit('point','state','probe',state={'iteration':999})
    channel.data[(trace.seq%SLOTS)*2048]=0 # Simulate a torn payload, not a browser fault.
    latest,events,gaps=channel.drain(latest)
    assert not events and gaps==1


def test_trace_records_only_static_names_not_args_results_or_exception_messages():
    class FakePage:
        def evaluate(self,value):
            if value=='raise':raise RuntimeError('PRIVATE-TOKEN https://private.invalid/messages')
            return {'private':'PRIVATE-MESSAGE'}
    FakePage.__module__='playwright.sync_api._generated'
    channel=Channel(mp.get_context('spawn'));deadline=time.monotonic()+5;trace=Trace(channel,deadline)
    page=trace.wrap(FakePage())
    with trace.span('phase','navigation'):
        assert page.evaluate('PRIVATE-COOKIE')=={'private':'PRIVATE-MESSAGE'}
        with pytest.raises(RuntimeError):page.evaluate('raise')
    collector=Collector(channel,deadline);collector.poll();summary=collector.summary()
    serialized=json.dumps(list(collector.events))
    assert 'PRIVATE' not in serialized and 'private.invalid' not in serialized
    assert summary['last_started_call']['name']=='FakePage.evaluate'
    assert summary['last_completed_call']['event']=='error'
    assert summary['last_completed_call']['duration_s']>=0
    assert not summary['pending_spans']


def test_signal_observers_do_not_read_messages_urls_or_failure_strings():
    class Page:
        def __init__(self):self.handlers={}
        def on(self,event,handler):self.handlers[event]=handler
    class Event:
        type='error';resource_type='script'
        def __getattr__(self,name):raise AssertionError('Private event field must not be accessed')
    channel=Channel(mp.get_context('spawn'));deadline=time.monotonic()+5;trace=Trace(channel,deadline)
    page=Page();attach_signals(page,trace)
    for name in ('console','pageerror','requestfailed'):page.handlers[name](Event())
    collector=Collector(channel,deadline);collector.poll()
    assert collector.summary()['signals']==dict(console_errors=1,page_errors=1,request_failures=1,resource_type='script')


def test_real_local_console_and_page_errors_are_metadata_only(tmp_path):
    root,source,settings=make_stand(tmp_path)
    settings['fixture_html']+="<script>console.error('PRIVATE-COOKIE-TOKEN');setTimeout(()=>{throw Error('PRIVATE-MESSAGE')},50)</script>"
    value=supervise(settings,Limits(seconds=20,unique=2,transition_ms=100),root/'attempts/test/result.json')
    assert value['messages_read']==2 and value['telemetry']['signals']['console_errors']>=1
    assert value['telemetry']['signals']['page_errors']>=1
    text=(root/'attempts/test/telemetry.json').read_text(encoding='utf8')
    assert 'PRIVATE-' not in text


def test_hung_protocol_keeps_last_call_and_parent_result_without_worker_json(tmp_path):
    root,source,settings=make_stand(tmp_path);original=rows(source/'messages.sqlite3')
    settings['_test_protocol_hang']=True
    value=supervise(settings,Limits(seconds=7),root/'attempts/test/result.json')
    assert value['status']=='time_limit' and value['coverage']=='unknown' and value['checked']==[]
    assert not value['worker_json_received'] and value['worker_result_state']=='missing'
    assert value['worker_reaped'] and value['inspection_required'] and value['elapsed_s']<9
    calls=[v for v in value['telemetry']['pending_spans'] if v['category']=='call']
    assert any(v['name']=='Page.evaluate' and v['purpose']=='fault_protocol' and v['age_s']>1 for v in calls)
    assert value['telemetry']['last_completed_call']['name']!='Page.evaluate'
    assert rows(source/'messages.sqlite3')==original
    assert json.loads((root/'attempts/test/result.json').read_text(encoding='utf8'))['worker_reaped']


def test_responsive_zero_history_has_heartbeats_and_completed_observations(tmp_path):
    from tests.test_diagnostic_readiness import SHELL
    root,source,settings=make_stand(tmp_path);settings['fixture_html']=SHELL
    value=supervise(settings,Limits(seconds=8),root/'attempts/test/result.json')
    summary=value['telemetry']
    assert value['status']=='time_limit' and value['coverage']=='unknown' and value['worker_reaped']
    assert summary['last_worker_heartbeat']['state']['iteration']>1
    assert summary['last_observed_state']['state']['history_count']==0
    assert any(v['name']=='readiness_wait' and v['event']=='begin' for v in summary['phase_events'])
    assert summary['last_completed_call'] is not None


@pytest.mark.parametrize('stage',['job','spawn'])
def test_supervisor_startup_failure_also_persists_unknown_without_worker_json(tmp_path,monkeypatch,stage):
    from max_logistics_collector import refresh_diagnostic as module
    root,source,settings=make_stand(tmp_path)
    def fail(*args,**kwargs):raise OSError('PRIVATE-STARTUP-TEXT')
    if stage=='job':monkeypatch.setattr(module,'_job',fail)
    else:monkeypatch.setattr(mp.context.SpawnProcess,'start',fail)
    value=supervise(settings,Limits(seconds=5),root/'attempts/test/result.json')
    assert value['status']=='supervisor_error' and value['coverage']=='unknown' and value['checked']==[]
    assert not value['worker_started'] and value['worker_reaped'] and not value['worker_json_received']
    assert value['supervisor_error_type']=='OSError'
    assert 'PRIVATE-' not in json.dumps(value)


def test_hung_secondary_diagnostics_is_stopped_before_global_deadline(tmp_path):
    root,source,settings=make_stand(tmp_path);settings['_test_diagnostic_hang']=True
    value=supervise(settings,Limits(seconds=20),root/'attempts/test/result.json')
    assert value['status']=='diagnostic_timeout' and value['inspection_required'] and value['worker_reaped']
    assert value['elapsed_s']<15 and not value['worker_json_received']
    assert value['coverage']=='unknown' and value['checked']==[]
    pending=value['telemetry']['pending_spans']
    assert any(v['category']=='diagnostic' and v['name']=='fault_capture' and 1<=v['age_s']<3 for v in pending)
    assert value['telemetry']['last_started_call']['name']=='Page.evaluate'


def test_forced_worker_stop_preserves_commit_and_standard_recovery_keeps_unknown(tmp_path):
    root,source,settings=make_stand(tmp_path,hang=True)
    source_before=rows(source/'messages.sqlite3');threads=[]
    progress=root/'attempts/test/progress.json'
    def started(process):
        def stop():
            until=time.monotonic()+12
            while not progress.exists() and time.monotonic()<until:time.sleep(.01)
            if progress.exists():time.sleep(.1);process.terminate()
        thread=Thread(target=stop);thread.start();threads.append(thread)
    value=supervise(settings,Limits(seconds=18,transition_ms=100),root/'attempts/test/result.json',_worker_started=started)
    for thread in threads:thread.join(1)
    assert value['status']=='worker_terminated' and value['worker_reaped'] and not value['worker_json_received']
    assert value['coverage']=='unknown' and value['saved_count_lower_bound']==1 and value['inspection_required']
    workspace=root/'saved';before=rows(workspace/'messages.sqlite3')
    with DesktopSession(workspace) as session:
        runs=run_records(session.store);selected=runs[-1]
        assert selected.status=='running' and selected.coverage_status=='unknown'
    recovery=recover(workspace,(selected.id,),recovery_stamp(workspace),confirm=True)
    assert recovery.status=='success' and recovery.requested is None # Service operation, not successful reading.
    after=rows(workspace/'messages.sqlite3')
    assert all(before[name]==after[name] for name in before if name!='runs')
    with DesktopSession(workspace) as session:
        recovered=session.store.get_run(selected.id);runs=run_records(session.store)
        assert recovered.status=='interrupted' and recovered.coverage_status=='unknown'
        assert recovered.coverage_reason==selected.coverage_reason and receipt(recovered)['result']=='running'
        assert summarize(runs)['last_success'] is None
    native=list(workspace.glob('before-refresh-recovery-*.sqlite3'))
    assert len(native)==1 and rows(native[0])==before
    assert retry_backup(workspace).status=='success'
    with DesktopSession(workspace) as session:
        catalog=session.store.backup_catalog(timeout=30)
        latest=workspace/'control/backups'/catalog['storage_id']/catalog['latest']['backup_id']/'database.sqlite3'
        # Existing B5 retry is a no-op when no succeeded run owes publication.
        # Do not pretend it captures interrupted metadata/committed partial data.
        assert rows(latest)!=after
        explicit=workspace/'after-interruption.sqlite3'
        session.store.backup_to(explicit,timeout=30)
        assert rows(explicit)==after
    assert rows(source/'messages.sqlite3')==source_before


def test_invalid_worker_json_is_preserved_and_never_prevents_parent_result(tmp_path):
    root,source,settings=make_stand(tmp_path);settings['_test_hang']=True;threads=[]
    raw=root/'attempts/test/worker-result.json'
    def started(process):
        def stop():
            time.sleep(.5);raw.write_text('{incomplete-private-worker-json',encoding='utf8');process.terminate()
        thread=Thread(target=stop);thread.start();threads.append(thread)
    value=supervise(settings,Limits(seconds=10),root/'attempts/test/result.json',_worker_started=started)
    for thread in threads:thread.join(1)
    assert value['status']=='worker_terminated' and value['worker_result_state']=='invalid'
    assert value['coverage']=='unknown' and value['worker_reaped'] and value['inspection_required']
    assert raw.read_text(encoding='utf8')=='{incomplete-private-worker-json'
    assert json.loads((raw.parent/'result.json').read_text(encoding='utf8'))['worker_result_state']=='invalid'


def test_unconfirmed_worker_cleanup_cannot_seal_attempt(tmp_path):
    from max_logistics_collector.private_files import private_directory
    from max_logistics_collector.refresh_diagnostic import write_json
    from max_logistics_collector.diagnostic_attempts import finish_attempt
    directory=tmp_path/'attempt';private_directory(directory,exclusive=True)
    write_json(directory/'result.json',dict(status='worker_terminated',coverage='unknown',checked=[],worker_reaped=False))
    with pytest.raises(ValueError,match='cleanup_unconfirmed'):finish_attempt(directory,'a'*40)
    assert not (directory/'completion.json').exists()


@pytest.mark.parametrize('stage',['progress','worker_result'])
def test_worker_file_logger_has_short_guard_and_keeps_committed_lower_bound(tmp_path,stage):
    root,source,settings=make_stand(tmp_path)
    settings['_test_'+stage+'_hang']=True
    value=supervise(settings,Limits(seconds=20,unique=2,transition_ms=100),root/'attempts/test/result.json')
    assert value['status']=='diagnostic_timeout' and value['worker_reaped'] and value['io_worker_reaped']
    assert value['coverage']=='unknown' and value['checked']==[] and value['persistence_state']=='written'
    assert value['saved_count_lower_bound']>=1 and not value['worker_json_received']
    assert value['elapsed_s']<15
    assert any(v['category']=='diagnostic' and v['name']==stage+'_persistence' for v in value['telemetry']['pending_spans'])


@pytest.mark.parametrize('stage',['read_worker_result','write_telemetry','write_completion'])
def test_parent_io_is_bounded_and_unconfirmed_io_never_seals(tmp_path,stage):
    root,source,settings=make_stand(tmp_path);settings['_test_hang']=True;settings['_test_io_hang']=stage
    threads=[]
    def started(process):
        def stop():time.sleep(.2);process.terminate()
        thread=Thread(target=stop);thread.start();threads.append(thread)
    value=supervise(settings,Limits(seconds=4),root/'attempts/test/result.json',_worker_started=started,_completion_source_commit='a'*40)
    for thread in threads:thread.join(1)
    assert value['coverage']=='unknown' and value['inspection_required'] and value['worker_reaped'] and value['io_worker_reaped']
    assert value['elapsed_s']<4.5 and value['elapsed_s']-value['execution_elapsed_s']>=1.5
    assert not (root/'attempts/test/completion.json').exists()
    if stage=='write_completion':
        assert value['persistence_state']=='written' and value['completion_state']=='unconfirmed'
        assert (root/'attempts/test/io-receipt.json').exists()
    else:
        assert value['persistence_state']=='unconfirmed'
        assert not (root/'attempts/test/result.json').exists()
    assert any(v['name']=='file.'+stage for v in value['io_telemetry']['pending_spans'])


def test_io_timeout_does_not_reset_short_overall_deadline(tmp_path):
    root,source,settings=make_stand(tmp_path);settings['_test_hang']=True;settings['_test_io_hang']='write_telemetry'
    value=supervise(settings,Limits(seconds=1),root/'attempts/test/result.json',_completion_source_commit='a'*40)
    assert value['elapsed_s']<1.7 and value['persistence_state']=='unconfirmed' and value['inspection_required']
    assert not (root/'attempts/test/completion.json').exists()


def test_confirmed_result_receipt_and_completion_have_matching_hashes(tmp_path):
    from hashlib import sha256
    root,source,settings=make_stand(tmp_path)
    path=root/'attempts/test/result.json'
    value=supervise(settings,Limits(seconds=20,unique=2,transition_ms=100),path,_completion_source_commit='a'*40)
    result=json.loads(path.read_text(encoding='utf8'))
    receipt=json.loads((path.parent/'io-receipt.json').read_text(encoding='utf8'))
    completion=json.loads((path.parent/'completion.json').read_text(encoding='utf8'))
    assert value['persistence_state']==value['completion_state']=='written'
    assert value['worker_reaped'] and value['io_worker_reaped'] and value['messages_read']==2
    assert result['coverage']=='unknown' and result['status']=='incomplete'
    assert completion['source_commit']=='a'*40
    assert completion['result_sha256']==receipt['result_sha256']==sha256(path.read_bytes()).hexdigest()
    assert completion['io_receipt_sha256']==sha256((path.parent/'io-receipt.json').read_bytes()).hexdigest()
    assert result['elapsed_measurement']=='before_result_commit'
    assert value['elapsed_s']>=receipt['elapsed_after_result_commit_s']>=result['elapsed_s']
