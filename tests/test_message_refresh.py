"""Synthetic end-to-end refresh uses real managed/backup/Store and saved Excel."""
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from dataclasses import replace
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4
import json
import sqlite3

import pytest

from max_logistics_collector.message_refresh import execute,Batch,run_records,recover,recovery_stamp
from max_logistics_collector.refresh_state import selected_period,normal_period,summarize,receipt,MARKER,ZONE_NAME
from max_logistics_collector.refresh_sources import SyntheticSource,load_source
from max_logistics_collector.desktop_workspace import DesktopSession,digest
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_snapshot import read_saved
from max_logistics_collector.offline_excel import prepare_export,write_export
from max_logistics_collector.storage import RequestedPeriod,MessageObservation,TextReading,MessageTimeReading
from tests.statistics_exclusion_fixture import prepare_workspace
from tests.offline_fixture import SCOPE,key,NOW
from tests.test_statistics_exclusions import find

P=RequestedPeriod('2026-11-01T00:00:00+03:00','2026-11-13T12:00:00+03:00')


@pytest.fixture
def saved(tmp_path):
    return prepare_workspace(tmp_path/'refresh')


class Script:
    scope=SCOPE
    label='Синтетический источник - MAX не запускается'
    def __init__(self,events):self.events=events
    @contextmanager
    def open(self,period,cancel,progress):
        def events():
            for value in self.events:
                if isinstance(value,BaseException):raise value
                if callable(value):value();continue
                yield value
        yield events()


def obs(name='NEW',text='0711GOJMOI7'):
    return MessageObservation(key(name),NOW,TextReading('complete',text),message_time=MessageTimeReading('Тест','2026-11-07T09:10','minute','+03:00'))


def state(saved):
    with DesktopSession(saved) as session:return summarize(run_records(session.store),SCOPE)


def contents(path):
    with sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True) as conn:
        names=[r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return tuple((name,conn.execute('SELECT * FROM "'+name.replace('"','""')+'"').fetchall()) for name in names)


def test_first_default_inclusive_current_day_invalid_and_long_gap():
    now=datetime(2026,11,15,10,35,16,tzinfo=UTC)
    assert selected_period(date(2026,11,12),date(2026,11,15),now)==RequestedPeriod('2026-11-12T00:00+03:00',now)
    assert selected_period(date(2026,11,1),date(2026,11,1),now)==RequestedPeriod('2026-11-01T00:00+03:00','2026-11-02T00:00+03:00')
    for a,b in [(date(2026,11,16),date(2026,11,16)),(date(2026,11,15),date(2026,11,14))]:
        with pytest.raises(ValueError):selected_period(a,b,now)
    with pytest.raises(ValueError):normal_period({'frontier':None},now)
    normal=normal_period({'frontier':datetime(2026,9,20,14,tzinfo=UTC)},now)
    assert normal.requested_from==datetime(2026,9,9,21,tzinfo=UTC)
    assert normal.requested_to==now # Entire two-month interruption, not just last ten days.


def test_empty_success_backup_frontier_and_restart(saved):
    before=contents(saved/'messages.sqlite3')
    result=execute(saved,Script([Batch(checked=((P.requested_from,P.requested_to),))]),P)
    assert result.status=='success' and result.counts=={} and Path(result.backup).is_file()
    assert contents(result.backup)==before # Native SQLite backup may change file header bytes.
    view=state(saved)
    assert view['frontier']==P.requested_to and view['last_success'].id==result.run_id
    assert receipt(view['last_attempt'])['counts']=={}


def test_partial_then_disconnected_selected_does_not_jump_gap_and_b5_uses_exact_proof(saved):
    middle=P.requested_from+timedelta(days=2)
    result=execute(saved,Script([Batch((obs(),),((P.requested_from,middle),)),RuntimeError('synthetic transport')]),P)
    assert result.status=='error' and result.checked==((P.requested_from,middle),)
    assert state(saved)['frontier']==middle
    later=RequestedPeriod(middle+timedelta(days=3),P.requested_to)
    assert execute(saved,Script([Batch(checked=((later.requested_from,later.requested_to),))]),later).status=='success'
    assert state(saved)['frontier']==middle
    with DesktopSession(saved) as session:
        from max_logistics_collector.collection_workflow import CollectionSession
        plan=CollectionSession(session.store).plan_recollection(SCOPE,'browser',P,timedelta(days=10))
        assert plan.gaps==(RequestedPeriod(middle,later.requested_from),)
    gap=RequestedPeriod(middle,later.requested_from)
    assert execute(saved,Script([Batch(checked=((gap.requested_from,gap.requested_to),))]),gap).status=='success'
    assert state(saved)['frontier']==P.requested_to


def test_unknown_and_per_message_error_never_claim_checked(saved):
    result=execute(saved,Script([Batch((obs(),)),Batch(checked=((P.requested_from,P.requested_to),),errors=('Не прочитана карточка',))]),P)
    assert result.status=='incomplete' and not result.checked and sum(result.counts.values())==1
    assert state(saved)['frontier'] is None and state(saved)['last_success'] is None
    with DesktopSession(saved) as session:assert session.store.get_message(key('NEW'))


@pytest.mark.parametrize('stage',['before','after_batch','during_batch'])
def test_cancel_stages_keep_saved_data_and_never_unproven_coverage(saved,stage):
    event=Event()
    if stage=='before':event.set()
    events=[Batch((obs(),),((P.requested_from,P.requested_to),)),event.set]
    def progress(value):
        if stage=='during_batch' and value['stage']=='Сохранение сообщений':event.set()
    result=execute(saved,Script(events),P,cancel=event,progress=progress)
    assert result.status=='cancelled'
    if stage=='before':assert result.run_id is None
    else:
        assert sum(result.counts.values())==1
        assert not result.checked
        assert state(saved)['last_success'] is None
        assert state(saved)['frontier'] is None


def test_unchanged_corrected_excluded_then_changed_text_keeps_history(saved):
    with CorrectionSession(saved) as session:
        session.apply(find(session,'LOWER'),'0311ROVMOI1','Проверено',str(uuid4()))
        session.exclude(find(session,'LOWER'),'Служебный запрос',str(uuid4()))
        original=session.store.get_message(key('LOWER'))
        journal=session.store.flight_decision_snapshot()
        v=original.current_version
        observation=MessageObservation(key('LOWER'),NOW,TextReading('complete',v.text))
    for _ in range(2):
        assert execute(saved,Script([Batch((observation,),((P.requested_from,P.requested_to),))]),P).status=='success'
    with CorrectionSession(saved) as session:
        assert session.store.flight_decision_snapshot()==journal
        assert len(session.store.list_versions(key('LOWER')))==original.current_version.revision
        assert find(session,'LOWER').exclusion
    changed=replace(observation,text=TextReading('complete','0311ROVMOI9 - изменённый текст'))
    assert execute(saved,Script([Batch((changed,),((P.requested_from,P.requested_to),))]),P).status=='success'
    with CorrectionSession(saved) as session:
        assert session.store.flight_decision_snapshot()==journal
        assert 'decision_stale' in find(session,'LOWER').reasons
        assert session.store.list_versions(key('LOWER'))[0].text==v.text


def test_write_failure_rolls_back_one_message_and_does_not_confirm_batch(saved,monkeypatch):
    from max_logistics_collector.storage.sqlite import Store
    original=Store.observe
    def observe(store,run,operation,observation):
        if observation.key.source_message_id!='FAIL':return original(store,run,operation,observation)
        def deny(action,arg1,*other):
            return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and arg1=='messages' else sqlite3.SQLITE_OK
        store._connection.set_authorizer(deny)
        try:return original(store,run,operation,observation)
        finally:store._connection.set_authorizer(None)
    monkeypatch.setattr(Store,'observe',observe)
    result=execute(saved,Script([Batch((obs('GOOD'),obs('FAIL')),((P.requested_from,P.requested_to),))]),P)
    assert result.status=='error' and not result.checked and sum(result.counts.values())==1
    with DesktopSession(saved) as session:
        assert session.store.get_message(key('GOOD'))
        assert session.store.get_message(key('FAIL')) is None
        assert session.store.get_run(result.run_id).status=='failed'


def test_unreadable_text_keeps_previous_text_and_cannot_confirm_period(saved):
    unknown=MessageObservation(key('SERVICE'),NOW,TextReading('absent'))
    with DesktopSession(saved) as session:before=session.store.get_message(key('SERVICE')).current_version.text
    result=execute(saved,Script([Batch((unknown,),((P.requested_from,P.requested_to),))]),P)
    assert result.status=='incomplete' and not result.checked
    with DesktopSession(saved) as session:assert session.store.get_message(key('SERVICE')).current_version.text==before


def test_backup_failure_does_not_open_source_or_mutate_database(saved,monkeypatch):
    from max_logistics_collector.managed import _ManagedStore
    before=contents(saved/'messages.sqlite3')
    from unittest.mock import Mock

    backup = Mock(side_effect=OSError('synthetic backup failure'))
    monkeypatch.setattr(_ManagedStore, 'backup_to', backup)
    source = Script([])
    monkeypatch.setattr(source, 'open', Mock(side_effect=AssertionError('source must not open')))

    result = execute(saved, source, P)

    assert backup.call_count == 1
    target, = backup.call_args.args
    assert target.parent == saved and target.name.startswith('before-refresh-')
    assert backup.call_args.kwargs == {'timeout': 60}
    source.open.assert_not_called()
    assert result.status=='error' and result.run_id is None
    assert contents(saved/'messages.sqlite3')==before


def test_cancel_inside_two_message_batch_leaves_no_proof_for_unsaved_part(saved):
    event=Event()
    def progress(value):
        if value['stage']=='Сохранение сообщений':event.set()
    result=execute(saved,Script([Batch((obs('FIRST'),obs('SECOND')),((P.requested_from,P.requested_to),))]),P,cancel=event,progress=progress)
    assert result.status=='cancelled' and not result.checked and sum(result.counts.values())==1
    assert state(saved)['frontier'] is None
    with DesktopSession(saved) as session:assert session.store.get_message(key('SECOND')) is None


def test_actual_process_exit_keeps_committed_message_and_requires_explicit_recovery(saved):
    import subprocess,sys
    repo=Path(__file__).resolve().parents[1]
    code="""import sys,os
sys.path[:0]=[sys.argv[1]+'/src',sys.argv[1]]
from tests.test_message_refresh import execute,Script,Batch,obs,P
execute(sys.argv[2],Script([Batch((obs('CRASH'),)),lambda:os._exit(23)]),P)
raise AssertionError('exit was not executed')
"""
    process=subprocess.run([sys.executable,'-I','-B','-c',code,str(repo),str(saved)],capture_output=True,timeout=60)
    assert process.returncode==23,process.stderr.decode(errors='replace')
    with DesktopSession(saved) as session:
        runs=run_records(session.store)
        pending=tuple(r.id for r in runs if r.status=='running' and receipt(r))
        assert len(pending)==1 and session.store.get_message(key('CRASH'))
    assert state(saved)['frontier'] is None
    assert recover(saved,pending,recovery_stamp(saved),confirm=True).status=='success'
    result=execute(saved,Script([Batch((obs('CRASH'),),((P.requested_from,P.requested_to),))]),P)
    assert result.status=='success' and result.counts=={'no_change':1}


def test_invalid_future_and_unanchored_normal_refuse_without_source(saved):
    assert execute(saved,Script([AssertionError()]),'bad').status=='error'
    future=RequestedPeriod(datetime.now(UTC),datetime.now(UTC)+timedelta(days=1))
    assert execute(saved,Script([AssertionError()]),future).run_id is None
    assert execute(saved,Script([AssertionError()]),P,mode='normal').run_id is None


def test_receipts_validate_shape_status_and_keep_legacy_unknown_conservative():
    from types import SimpleNamespace
    from copy import deepcopy
    from max_logistics_collector.refresh_state import confirmed
    data=dict(format=MARKER,mode='selected',zone=ZONE_NAME,result='success',checked=[(P.requested_from.isoformat(),P.requested_to.isoformat())],counts={'inserted':1},errors=[])
    def run(value,**changes):
        fields=dict(status='succeeded',coverage_status='complete',requested_from=P.requested_from,requested_to=P.requested_to,coverage_reason=json.dumps(value))
        fields.update(changes);return SimpleNamespace(**fields)
    assert receipt(run(data))==json.loads(json.dumps(data))
    for field,value in [('checked',[('bad','time')]),('counts',{'inserted':-1}),('errors','not a list'),('zone','unconfirmed')]:
        broken=deepcopy(data);broken[field]=value;assert receipt(run(broken)) is None
    assert receipt(run(data,status='failed',coverage_status='partial')) is None
    assert not confirmed(run('legacy partial',status='failed',coverage_status='partial'))


def test_post_backup_failure_preserves_saved_run_and_explicit_retry_does_not_collect(saved,monkeypatch):
    from max_logistics_collector.managed import _ManagedStore
    from max_logistics_collector.collection_workflow import CollectionSession
    from max_logistics_collector.message_refresh import retry_backup
    from max_logistics_collector.storage import StorageError
    original=_ManagedStore.publish_backup
    def fail_run(store,*args,**kw):
        if kw.get('trigger')=='run':raise StorageError('synthetic publish failure')
        return original(store,*args,**kw)
    monkeypatch.setattr(_ManagedStore,'publish_backup',fail_run)
    result=execute(saved,Script([Batch((obs(),),((P.requested_from,P.requested_to),))]),P)
    assert result.status=='incomplete' and result.checked
    with DesktopSession(saved) as session:
        before=run_records(session.store)
        assert session.store.get_message(key('NEW')) and CollectionSession(session.store).backup_status().state=='backup_required'
    monkeypatch.setattr(_ManagedStore,'publish_backup',original)
    assert retry_backup(saved).status=='success'
    with DesktopSession(saved) as session:
        assert run_records(session.store)==before
        assert CollectionSession(session.store).backup_status().state=='ready'


def test_synthetic_reread_keeps_existing_minute_precision_and_manual_exclusion(saved):
    with CorrectionSession(saved) as session:
        session.apply(find(session,'LOWER'),'0311ROVMOI1','Уточнено',str(uuid4()))
        session.exclude(find(session,'LOWER'),'Не нарушение',str(uuid4()))
        original=session.store.get_message(key('LOWER')).current_version
        history=session.store.flight_decision_snapshot()
    source=SyntheticSource(dict(format=2,complete=True,expected_messages=1,snapshot_id='test-one-message',coverage={'from':P.requested_from.isoformat(),'to':P.requested_to.isoformat()},chat_id=SCOPE.chat_id,messages=[dict(id='LOWER',text=original.text,author='Автор LOWER',created_at='2026-11-03T09:10:00+03:00')]))
    result=execute(saved,source,P)
    assert result.status=='success' and result.counts=={'no_change':1}
    with CorrectionSession(saved) as session:
        assert session.store.flight_decision_snapshot()==history
        assert session.store.get_message(key('LOWER')).current_version==original
        assert find(session,'LOWER').exclusion


def test_multiple_scope_freshness_never_joins_or_hides_success():
    from types import SimpleNamespace
    from max_logistics_collector.refresh_state import freshness_rows
    def run(ident,chat):
        data=dict(format=MARKER,mode='selected',zone=ZONE_NAME,result='success',checked=[[P.requested_from.isoformat(),P.requested_to.isoformat()]],counts={},errors=[])
        return SimpleNamespace(id=ident,source_system='max',identity_namespace='max_link',chat_id=chat,adapter='browser',status='succeeded',coverage_status='complete',requested_from=P.requested_from,requested_to=P.requested_to,finished_at=NOW,coverage_reason=json.dumps(data))
    rows=freshness_rows((run(1,'one'),run(2,'two')))
    assert len([k for k,v in rows if k.startswith('Последнее успешное обновление')])==2
    assert all(v!='Нет подтверждённого успешного обновления' for k,v in rows if k.startswith('Последнее успешное'))
    assert 'не объединяются' in rows[0][1]


def test_running_reopen_blocks_retry_explicit_existing_recovery(saved):
    initial=json.dumps(dict(format=MARKER,mode='selected',zone=ZONE_NAME,result='running',checked=[],counts={},errors=[]))
    with DesktopSession(saved) as session:
        run=session.store.start_run(SCOPE,'browser',P,context_reason=initial)
        session.store.observe(run,'crash-committed',obs())
    assert state(saved)['last_attempt'].status=='running'
    refused=execute(saved,Script([]),P)
    assert refused.status=='error' and refused.run_id is None and state(saved)['frontier'] is None
    stamp=recovery_stamp(saved)
    with pytest.raises(ValueError):recover(saved,(run,),stamp)
    assert recover(saved,(run,),stamp,confirm=True).status=='success'
    result=execute(saved,Script([Batch((obs(),),((P.requested_from,P.requested_to),))]),P)
    assert result.status=='success' and result.counts=={'no_change':1}
    with DesktopSession(saved) as session:assert len(session.store.list_versions(key('NEW')))==1


def test_parallel_second_executor_refused_and_cancel_releases_gate(saved):
    ready,release=Event(),Event()
    class Blocking(Script):
        @contextmanager
        def open(self,*args):
            ready.set();assert release.wait(15)
            yield iter([Batch(checked=((P.requested_from,P.requested_to),))])
    results=[]
    thread=Thread(target=lambda:results.append(execute(saved,Blocking([]),P)))
    thread.start();assert ready.wait(15)
    second=execute(saved,Script([]),P)
    assert second.status=='error' and second.run_id is None
    with pytest.raises(Exception):CorrectionSession(saved)
    release.set();thread.join(30);assert not thread.is_alive() and results[0].status=='success'


@pytest.mark.parametrize('failure',[ConnectionError('offline'),PermissionError('expired auth')])
def test_source_access_failures_preserve_last_success(saved,failure):
    success=execute(saved,Script([Batch(checked=((P.requested_from,P.requested_to),))]),P)
    result=execute(saved,Script([failure]),P)
    assert result.status=='error' and not result.checked
    view=state(saved)
    assert view['last_success'].id==success.run_id and view['last_attempt'].id==result.run_id


def test_synthetic_inclusive_filter_export_is_detached_and_freshness_is_truthful(saved,tmp_path,monkeypatch):
    import socket
    monkeypatch.setattr(socket,'socket',lambda *a,**k: (_ for _ in ()).throw(AssertionError('network forbidden')))
    period=RequestedPeriod('2026-11-07T00:00:00+03:00','2026-11-08T00:00:00+03:00')
    config=dict(format=2,kind='synthetic',complete=True,expected_messages=2,snapshot_id='test-boundaries',coverage={'from':'2026-11-07T00:00:00+03:00','to':'2026-11-09T00:00:00+03:00'},chat_id=SCOPE.chat_id,messages=[
        dict(id='LEFT',created_at='2026-11-07T00:00:00+03:00',text='0711GOJMOI8'),
        dict(id='RIGHT',created_at='2026-11-08T00:00:00+03:00',text='0711GOJMOI9')])
    (saved/'refresh-source.json').write_text(json.dumps(config),encoding='utf8')
    result=execute(saved,load_source(saved),period)
    assert result.status=='success' and sum(result.counts.values())==1
    snapshot=read_saved(saved)
    assert any(r.source_message_id=='LEFT' for r in snapshot.messages)
    assert not any(r.source_message_id=='RIGHT' for r in snapshot.messages)
    book=prepare_export(snapshot,ui_offset='+03:00',period=(date(2026,11,7),date(2026,11,7)))
    assert len(book.sheets)==7 and 'Полнота всей истории' not in dict(book.sheets['О выгрузке']).get('Полнота','')
    metadata=dict(book.sheets['О выгрузке'])
    assert metadata['Последнее успешное обновление']!='Нет подтверждённого успешного обновления'
    assert 'полноту' in metadata['Периоды сообщений и рейсов']
    target=tmp_path/'new.xlsx';write_export(book,target)
    oldhash=digest(target)
    execute(saved,Script([RuntimeError()]),period)
    assert digest(target)==oldhash
    from openpyxl import load_workbook
    wb=load_workbook(target)
    assert len(wb.sheetnames)==7 and sum(len(sheet._charts) for sheet in wb)==3
    ids={row[-1] for row in book.sheets['Принятые'][1:]}
    assert any(value.endswith('/LEFT') for value in ids) and not any(value.endswith('/RIGHT') for value in ids)
    assert wb['Принятые'].max_row-1==len(ids)


@pytest.mark.parametrize('stop', ['source_exit', 'whole_then_error', 'store_observe', 'cancel_final', 'cancel_metadata', 'store_finish', 'success'])
def test_full_coverage_requires_terminal_success(saved, monkeypatch, stop):
    from max_logistics_collector.collection_workflow import CollectionSession
    from max_logistics_collector.storage.sqlite import Store

    event=Event()
    full=(P.requested_from,P.requested_to)
    first=(full[0],full[0]+timedelta(days=2))

    class Ending:
        scope=SCOPE

        @property
        def coverage_basis(self):
            if stop=='cancel_metadata':
                event.set()
            return None

        @contextmanager
        def open(self, period, cancel, progress):
            if stop=='whole_then_error':
                yield iter([Batch((obs(),),checked=(full,))])
                raise OSError('synthetic source exit failure after whole claim')
            yield iter([Batch((obs(),),checked=(first,)),
                        Batch(checked=((first[1],full[1]),))]
                       + ([Batch((obs('FAIL'),))] if stop=='store_observe' else []))
            if stop=='source_exit':
                raise OSError('synthetic source exit failure')

    def progress(report):
        if stop=='cancel_final' and report['stage']=='Завершение и проверка сохранённого результата':
            event.set()

    if stop=='store_observe':
        original=CollectionSession.observe

        def observe(self, *args):
            if args[-1].key==key('FAIL'):
                raise OSError('synthetic Store observe failure')
            return original(self, *args)

        monkeypatch.setattr(CollectionSession,'observe',observe)
    if stop=='store_finish':
        def fail_finish(*args):
            raise OSError('synthetic Store commit failure')

        monkeypatch.setattr(Store,'finish_run',fail_finish)

    result=execute(saved,Ending(),P,cancel=event,progress=progress)
    expected='success' if stop=='success' else 'cancelled' if stop in ('cancel_final','cancel_metadata') else 'error'
    assert result.status==expected
    expected_checked={'success':(full,), 'store_finish':(), 'whole_then_error':()}.get(stop,(first,))
    assert result.checked==expected_checked
    assert state(saved)['frontier']==(expected_checked[-1][1] if expected_checked else None)
    with DesktopSession(saved) as session:
        assert session.store.get_message(key('NEW'))
        assert session.store.get_message(key('FAIL')) is None
