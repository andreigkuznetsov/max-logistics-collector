"""Owned browser worker for ordinary GUI refresh; Store stays in its owner thread.

Shared bounded CRC mailbox is acknowledged only AFTER execute() saved a batch.
The existing Windows Job and protocol telemetry bound a stuck browser call.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
import multiprocessing as mp
import sys
import time

from .message_refresh import Batch, RefreshCancelled


support_attempts = ContextVar('support_attempts', default=None)


@contextmanager
def collect_support_attempts():
    from collections import deque
    attempts = deque(maxlen=16)
    token = support_attempts.set(attempts)
    try:
        yield attempts
    finally:
        support_attempts.reset(token)


def outcome(error):
    from .diagnostic_file import has_diagnostic_failure, original_error
    error = original_error(error)
    # UI retries wrap the useful static parser code; keep it across IPC instead
    # of reporting only UIExhausted. Never forward arbitrary exception text.
    if type(error).__name__=='UIExhausted' and getattr(error,'cause',None) is not None:
        nested=outcome(error.cause)
        if nested['code'] in ('unsupported_quote_structure','unsupported_media_structure','unsupported_meta_structure',
                              'unsupported_reactions_structure','unsupported_attachment_structure','unrecognized_body_child'):
            return nested
    text=str(error);kind=type(error).__name__
    auth=kind in ('AuthRequired','UIAuthenticationRequired') or text.startswith('manual_auth_required')
    if kind=='Error' and "Executable doesn't exist at" in text:
        return dict(auth=False,retryable=False,code='browser_executable_missing')
    retryable=((kind in ('TimeoutError','TargetClosedError') or text=='history_traversal_progress_unconfirmed')
               and not auth and not has_diagnostic_failure(error))
    # Only static contract codes cross IPC; never Playwright's raw error text.
    codes={'copy_native_input_state_unconfirmed','native_input_completion_unconfirmed','native_input_evidence_unavailable','time_limit','scroll_limit','copy_limit','unique_limit','unknown_card',
        'history_item_gap','window_overlap_missing','window_overlap_changed','window_overlap_reordered',
        'window_overlap_ambiguous','history_loading_not_finished','window_changed_during_reading',
        'unknown_history_item','duplicate_identity_in_window','message_order_unconfirmed',
        'empty_history_without_identity_anchors','message_time_changed_between_windows',
        'checkpoint_not_found_in_return_window','period_boundary_not_observed',
        'history_traversal_progress_unconfirmed','target_chat_lost','identity_card_not_visible','card_read_target_unconfirmed',
        'unsupported_quote_structure','unsupported_media_structure','unsupported_meta_structure',
        'unsupported_reactions_structure','unsupported_attachment_structure','unrecognized_body_child'}
    from .support_details import chat_stop_code
    code = chat_stop_code(error) or (text if text in codes else kind)
    return dict(auth=auth,retryable=retryable,code='authorization_required' if auth else code)


def exception_scope(trace):
    """Preserve active failure BEFORE nested captures/protocol teardown can hang.

    A successfully returned helper clears its provisional outcome, so a handled
    transient error does not poison a later independent browser call. Fatal outer
    outcomes are separate. Authorization is always terminal and never captured.
    """
    from .support_details import exception_record
    stack=[]
    def publish(result):
        trace.emit('point','capture_outcome',result['code'],state=dict(auth_detected=result['auth'],retryable=result['retryable']),exception=result['exception'])
    @contextmanager
    def scope(name,details=None):
        error=(details or {}).get('error') or sys.exception()
        if error is None:
            yield;return
        result=dict(outcome(error), exception=exception_record(error));stack.append(result);publish(result)
        try:
            if result['auth']:
                trace.emit('point','outcome','authorization_required',state=dict(auth_detected=True,retryable=False),
                           exception=result['exception'])
                raise error
            yield
        finally:
            stack.pop()
            if stack:publish(stack[-1])
            else:trace.emit('clear','capture_outcome','capture_finished')
    return scope


def _attempt_phase(collector, outcome_event):
    from .support_details import STAGES

    # Anchor to a primary failure before teardown. Diagnostics spans such as
    # failure_capture are not worker phases, so use the enclosing phase events.
    if outcome_event and outcome_event.get('phase') in STAGES:
        return outcome_event['phase']
    if not outcome_event:
        active = [event for (category, _), event in collector.active.items() if category == 'phase']
        if active:
            return max(active, key=lambda event: event['seq'])['name']
    bound = outcome_event['seq'] if outcome_event else float('inf')
    events = [event for event in collector.phase_events if event['seq'] <= bound]
    if outcome_event:
        active_at_outcome = {}
        for event in events:
            span_id = event['span_id']
            if event['event'] == 'begin':
                active_at_outcome[span_id] = event
            elif event['event'] in ('end', 'error'):
                active_at_outcome.pop(span_id, None)
        if active_at_outcome:
            return active_at_outcome[max(active_at_outcome)]['name']
    failed = [event for event in events if event['event'] == 'error']
    if failed:
        # A nested span starts later, even though the parent's error event is
        # published afterwards as the same exception unwinds.
        return max(failed, key=lambda event: event['span_id'])['name']
    return next((event['name'] for event in reversed(events) if event['event'] == 'begin'), None)


def encode(batch):
    def obs(o):
        d=asdict(o);d['observed_at']=o.observed_at.isoformat();return d
    return dict(observations=[obs(o) for o in batch.observations],
        checked=[(a.isoformat(),b.isoformat()) for a,b in batch.checked],
        errors=list(batch.errors),checkpoint=batch.checkpoint,card_problems=list(batch.card_problems))


def decode(value):
    from .storage import (MessageKey,MessageObservation,TextReading,AuthorReading,MessageTimeReading)
    from .storage.observations import AvailabilityReading,SourceEditEvidence
    observations=[]
    for raw in value.get('observations',[]):
        d=dict(raw);d['key']=MessageKey(**d['key']);d['text']=TextReading(**d['text'])
        for field,model in [('author',AuthorReading),('message_time',MessageTimeReading),('availability',AvailabilityReading)]:
            if d.get(field) is not None:d[field]=model(**d[field])
        if d.get('source_edit') is not None:
            s=dict(d['source_edit'])
            if s.get('edited_time') is not None:s['edited_time']=MessageTimeReading(**s['edited_time'])
            d['source_edit']=SourceEditEvidence(**s)
        observations.append(MessageObservation(**d))
    return Batch(tuple(observations),tuple((datetime.fromisoformat(a),datetime.fromisoformat(b)) for a,b in value.get('checked',[])),
                 tuple(value.get('errors',[])),value.get('checkpoint'),tuple(value.get('card_problems',[])))


class RecoveryCounter:
    """Only an acknowledged extension beyond the old frontier resets failures."""
    def __init__(self):self.failures=0;self.generation=0
    def committed(self,checkpoint):
        generation=checkpoint.get('proof',{}).get('generation',0)
        if generation>self.generation:self.generation=generation;self.failures=0
    def recover(self):
        if self.failures>=3:return False
        self.failures+=1;return True


def _browser_batches(settings,period,cancel,deadline,trace,checkpoint):
    from playwright.sync_api import sync_playwright
    from .history_probe import load_probe_config
    from .max_browser import parse_offset
    from .access import session_gate
    from .diagnostic_trace import attach_signals,observed_diagnostics
    from .refresh_diagnostic import Limits,Budget,bounded_adapter,wait_for_history,select_chat
    from .observed_history import read_observed
    from .observed_day import observed_day_contract
    from .chat_navigation import ChatNavigator
    root=Path(settings['root'])
    cfg,contract,scope,offset=load_probe_config(root)
    if scope.chat_id!=settings['chat_id'] or offset.utcoffset(None).total_seconds()!=10800:
        raise ValueError('refresh_profile_scope_or_zone_changed')
    limits=Limits(seconds=settings.get('seconds',1800),scrolls=200,unique=10000,copies=30000,
                  transition_ms=settings.get('transition_ms',15000))
    budget=Budget(limits,deadline,cancel);budget.telemetry=trace
    contract=observed_day_contract(replace(contract,timeout_ms=30000,max_scrolls=200))
    directory=Path(settings['directory'])
    from .private_files import private_directory
    private_directory(directory,exclusive=True)
    diag=observed_diagnostics(directory,trace)
    with session_gate(profile_dir=root,mode='maintenance',timeout=0):
        with trace.span('phase','driver_start'):
            with trace.span('call','PlaywrightManager.start'):engine=trace.wrap(sync_playwright().start())
        try:
            with trace.span('phase','browser_launch'):
                context=engine.chromium.launch_persistent_context(str(root/'browser-profile'),headless=True,channel='chromium',
                    accept_downloads=False,permissions=['clipboard-read','clipboard-write'],timeout=budget.ms(),
                    args=['--disable-background-networking'])
            try:
                context.set_default_timeout(budget.ms())
                if settings.get('_fixture_html'):
                    html=settings['_fixture_html']
                    if settings.get('_fixture_hang_once') and directory.name=='browser-01':
                        html+='<script>document.addEventListener("contextmenu",e=>{if(e.target.closest("[data-id=GROUP-A2]"))while(true){}},true)</script>'
                    context.route('**/*',lambda route:route.fulfill(status=200,content_type='text/html',body=html))
                with trace.span('phase','page_create'):page=context.new_page();attach_signals(page,trace)
                with trace.span('phase','navigation'):page.goto(cfg['chat_url'],wait_until='domcontentloaded',timeout=budget.ms())
                with trace.span('phase','readiness_wait'):wait_for_history(page,contract,budget,diag,cfg['chat_title'],allow_chat_list=True)
                adapter=bounded_adapter(page,contract,scope,period,offset,budget=budget,diagnostics=diag,title=cfg['chat_title'])
                with trace.span('phase','chat_selection'):select_chat(adapter,budget,diag)
                if checkpoint:
                    # Reuse the shipped addressed route, then insist on a freshly
                    # copied checkpoint identity in the complete return window.
                    from urllib.parse import quote
                    key=checkpoint['position']['key']
                    link='https://max.ru/c/'+quote(scope.chat_id,safe='')+'/'+quote(key,safe='')
                    with trace.span('phase','checkpoint_return'):
                        nav=ChatNavigator(adapter,deadline=min(deadline,time.monotonic()+90),save=lambda v:diag.event('resume_navigation',report=v))
                        from .storage import MessageTimeReading
                        local=datetime.fromisoformat(checkpoint['position']['instant']).astimezone(offset)
                        expected=MessageTimeReading('Контрольная точка',local.isoformat(timespec='minutes')[:-6],'minute','+03:00')
                        nav.open_message(link,'',expected_time=expected,match_saved_text=False)
                    adapter.deadline=deadline
                else:
                    with trace.span('phase','seek_latest'):adapter._seek_newest(adapter._timeline())
                    adapter.latest_prepared=True
                with trace.span('phase','period_reading'):
                    from .refresh_authors import with_authors
                    yield from with_authors(adapter,read_observed(adapter,budget,checkpoint=checkpoint,record=lambda v:diag.event('period_proof',detail=v)))
            except BaseException as error:
                from .support_details import exception_record
                result=outcome(error)
                trace.emit('point','outcome',result['code'],state=dict(auth_detected=result['auth'],retryable=result['retryable']),exception=exception_record(error))
                if result['auth']:
                    trace.emit('point','state','authorization_required',state=dict(auth_detected=True))
                else:
                    try:
                        diag.failure('refresh_worker',error,page if 'page' in locals() else None)
                    except Exception as diagnostic_error:
                        from .diagnostic_file import remember_diagnostic_failure
                        remember_diagnostic_failure(error, diagnostic_error)
                        result=outcome(error)
                        trace.emit('point','outcome',result['code'],
                                   state=dict(auth_detected=False,retryable=result['retryable']),
                                   exception=exception_record(error))
                raise
            finally:
                with trace.span('phase','browser_close'):context.close()
        finally:
            with trace.span('phase','driver_stop'):engine.stop()


def _worker(settings,period,cancel,deadline,go,ready,buffer,length,crc,channel,checkpoint):
    from .support_details import exception_record
    from .diagnostic_trace import Trace
    from .diagnostic_result_io import put
    trace=Trace(channel,deadline)
    trace.exception_scope=exception_scope(trace)
    def send(value):
        if cancel.is_set():raise RefreshCancelled()
        put(buffer,length,crc,value);ready.set()
        while ready.is_set():
            if cancel.wait(.02):raise RefreshCancelled()
            if time.monotonic()>=deadline:raise TimeoutError('refresh_deadline')
    try:
        while not go.is_set():
            remaining=deadline-time.monotonic()
            if remaining<=0 or cancel.wait(min(.02,remaining)):return
        if cancel.is_set():return
        checked=[]
        if settings.get('_fault_worker'):
            # Private test seam, never loaded from a user source JSON.
            import importlib
            target=importlib.import_module(settings['_fault_worker'][0])
            iterator=getattr(target,settings['_fault_worker'][1])(settings,period,cancel,deadline,trace,checkpoint)
        else:iterator=_browser_batches(settings,period,cancel,deadline,trace,checkpoint)
        for batch in iterator:
            checked.extend(batch.checked)
            packet=encode(replace(batch,checked=()))
            send(dict(kind='batch',batch=packet))
        send(dict(kind='done',checked=[(a.isoformat(),b.isoformat()) for a,b in checked]))
    except RefreshCancelled:
        pass
    except BaseException as error:
        try:send(dict(kind='error',exception=exception_record(error),**outcome(error)))
        except BaseException:pass


@contextmanager
def supervised_open(source,period,cancel,progress):
    from .diagnostic_trace import Channel,Collector
    from .diagnostic_result_io import get,ResultIO
    from .refresh_diagnostic import _job
    from ctypes import WinError, get_last_error, wintypes as w
    from .private_files import private_directory
    from uuid import uuid4
    from .history_probe import workspace_path,load_probe_config
    root=workspace_path(source.root)
    cfg,contract,scope,offset=load_probe_config(root)
    if scope!=source.scope or offset.utcoffset(None).total_seconds()!=10800:
        raise ValueError('refresh_profile_scope_or_zone_changed')
    directory=root/'reports'/('refresh-supervised-'+str(uuid4()))
    private_directory(directory,exclusive=True)
    settings=dict(root=str(root),directory=str(directory/'browser-01'),seconds=1800,chat_id=scope.chat_id)
    settings.update(getattr(source,'_test_options',{}))
    deadline=time.monotonic()+settings['seconds'];ctx=mp.get_context('spawn')
    counter=RecoveryCounter();checkpoint=None;attempt=0
    source.notice=None;source.observed_end_at=None
    source.diagnostics_saved=None
    source.stop_reason=None
    def batches():
        nonlocal checkpoint,attempt
        saw_card_skip=False
        while True:
            if cancel.is_set():raise RefreshCancelled()
            if time.monotonic()>=deadline:
                source.stop_reason='refresh_deadline'
                source.notice='Истекло время обновления. Прочитанные сообщения сохранены; полнота периода не подтверждена.'
                yield Batch(errors=(source.notice,));return
            attempt+=1
            attempt_started=time.monotonic()
            last_reported_phase=None
            settings['directory']=str(directory/('browser-'+str(attempt).zfill(2)))
            go=ctx.Event();stop=ctx.Event();ready=ctx.Event()
            buffer=ctx.RawArray('B',8*1024*1024);length=ctx.RawValue('I',0);crc=ctx.RawValue('I',0)
            channel=Channel(ctx);collector=Collector(channel,deadline)
            journal=directory/('supervisor-'+str(attempt).zfill(2));private_directory(journal,exclusive=True)
            io=ResultIO(ctx,deadline,time.monotonic(),journal/'attempt.json',_job,
                        test_hang=settings.get('_result_io_hang'))
            try:io_ready=io.begin()
            except BaseException:
                io.close();raise
            if not io_ready:
                source.diagnostics_saved=False
                source.notice='Не удалось подготовить сохранение диагностики. Чтение MAX не запускалось.'
                io.close();raise RuntimeError('refresh_diagnostics_unavailable')
            if cancel.is_set():io.close();raise RefreshCancelled()
            try:k,job=_job()
            except BaseException:
                io.close();raise
            process=ctx.Process(target=_worker,args=(settings,period,stop,deadline,go,ready,buffer,length,crc,channel,checkpoint))
            reason=None;retryable=False;done=None;packet=None
            start=time.monotonic();last_traversal=start
            initial_generation=counter.generation
            committed_observations=0
            supervisor_error=None
            admission_failure=None
            admitted=False
            worker_error=None
            worker_reason=None
            known_outcome=None
            try:
                process.start()
                if not k.AssignProcessToJobObject(job,w.HANDLE(process.sentinel)):
                    native_error=WinError(get_last_error())
                    reason='browser_worker_job_admission_failed'
                    admission_failure=OSError(reason)
                    raise admission_failure from native_error
                admitted=True
                if cancel.is_set():raise RefreshCancelled()
                go.set()
                while True:
                    if cancel.is_set():raise RefreshCancelled()
                    now=time.monotonic();collector.poll()
                    known_outcome=collector.outcome or collector.capture_outcome
                    phase=_attempt_phase(collector,None)
                    if phase!=last_reported_phase:
                        last_reported_phase=phase
                        labels=dict(driver_start='Запуск браузера MAX',browser_launch='Запуск браузера MAX',
                            navigation='Открытие MAX',readiness_wait='Ожидание истории MAX',
                            chat_selection='Проверка выбранного чата',seek_latest='Переход к последним сообщениям',
                            checkpoint_return='Возврат к подтверждённой позиции',author_enrichment='Уточнение авторов',
                            browser_close='Завершение чтения MAX',driver_stop='Завершение чтения MAX')
                        progress(dict(stage=labels.get(phase,'Чтение и проверка истории'),counts={}))
                    if known_outcome is not None and known_outcome.get('state',{}).get('auth_detected'):
                        reason='authorization_required';break
                    if collector.last_state is not None and collector.last_state.get('state',{}).get('auth_detected'):
                        reason='authorization_required';break
                    if collector.last_traversal is not None:
                        last_traversal=max(last_traversal,collector.last_traversal['monotonic'])
                    if ready.is_set():
                        packet=get(buffer,length,crc)
                        if packet['kind']=='batch':
                            batch=decode(packet['batch'])
                            saw_card_skip |= any(p.get('result')=='skipped' for p in batch.card_problems)
                            # generator resumes only after execute() commits ALL
                            # observations in this batch. Failed writes close us.
                            yield batch
                            committed_observations+=len(batch.observations)
                            old_generation=counter.generation
                            if batch.checkpoint:
                                checkpoint=batch.checkpoint;counter.committed(checkpoint)
                                source.observed_end_at=checkpoint.get('proof',{}).get('end_at')
                            if batch.observations or counter.generation>old_generation:last_traversal=time.monotonic()
                        elif packet['kind']=='done':done=packet
                        else:
                            worker_error=packet.get('exception')
                            reason='authorization_required' if packet['auth'] else packet['code'];retryable=packet['retryable']
                            worker_reason=reason
                            # The worker publishes its primary outcome before
                            # setting the mailbox event. It may have done both
                            # since the poll at the top of this iteration.
                            collector.poll()
                            known_outcome=collector.outcome or collector.capture_outcome
                            if known_outcome is not None:
                                reason=known_outcome['name'];retryable=known_outcome.get('state',{}).get('retryable',False)
                        ready.clear()
                        if done is not None or reason is not None:break
                    if not process.is_alive():
                        if ready.is_set():continue
                        reason='browser_worker_interrupted';retryable=True
                        if known_outcome is not None:reason=known_outcome['name'];retryable=known_outcome.get('state',{}).get('retryable',False)
                        break
                    call=collector.last_started_call
                    completed=collector.last_completed_call
                    call_pending=call is not None and (completed is None or completed['seq']<call['seq'])
                    if collector.guard_deadline is not None and now>=collector.guard_deadline:
                        reason='diagnostic_timeout';retryable=True
                        if known_outcome is not None:reason=known_outcome['name'];retryable=known_outcome.get('state',{}).get('retryable',False)
                        break
                    if call_pending and now-call['monotonic']>settings.get('call_watchdog_s',35):
                        reason='browser_call_stalled';retryable=True
                        if known_outcome is not None:reason=known_outcome['name'];retryable=known_outcome.get('state',{}).get('retryable',False)
                        break
                    if now-last_traversal>settings.get('progress_watchdog_s',180):
                        reason='reading_not_advancing';retryable=True
                        if known_outcome is not None:reason=known_outcome['name'];retryable=known_outcome.get('state',{}).get('retryable',False)
                        break
                    if now>=deadline-2:reason='refresh_deadline';break
                    process.join(.02)
            except Exception as error:
                from .support_details import exception_record
                supervisor_error=exception_record(error)
                raise
            finally:
                collector.poll()
                if cancel.is_set() and admission_failure is None:reason='cancelled'
                outcome_event=known_outcome or collector.outcome or collector.capture_outcome
                if not outcome_event or outcome_event['name'] != reason:
                    outcome_event=None
                phase='supervisor_admission' if admission_failure else _attempt_phase(collector, outcome_event)
                stop.set();ready.clear()
                try:
                    try:
                        if process.pid is not None:
                            if admitted:
                                process.join(.2)
                                if process.is_alive():k.TerminateJobObject(job,1)
                            elif process.is_alive():
                                # The worker is waiting for go and is outside this Job.
                                process.terminate()
                    finally:
                        try:k.CloseHandle(job)
                        finally:
                            if process.pid is not None:process.join(2)
                except Exception as error:
                    if admission_failure is None:raise
                    admission_failure.add_note('worker_cleanup_failed: '+type(error).__name__)
                collector.poll()
                attempts=support_attempts.get()
                attempt_record=None
                if attempts is not None:
                    attempt_record=dict(number=attempt,stage=phase,reason=reason or (
                        'completed' if done is not None else 'operation_exception' if supervisor_error else 'stream_closed'),
                        elapsed_s=time.monotonic()-attempt_started,
                        checkpoint_before=initial_generation,checkpoint_after=counter.generation,
                        committed_observations=committed_observations,traversed=collector.traversal_count,
                        worker_exitcode=process.exitcode,worker_reaped=process.pid is None or not process.is_alive(),
                        exception=supervisor_error or (outcome_event or {}).get('exception') or (
                            worker_error if worker_reason == reason else None),
                        telemetry_gaps=collector.gaps, recovery_scheduled=False)
                    attempts.append(attempt_record)
                base=dict(reason=reason,worker_exitcode=process.exitcode,
                    worker_reaped=process.pid is None or not process.is_alive(),checkpoint=checkpoint,failures=counter.failures,
                    telemetry=collector.summary())
                if admission_failure:
                    base['admission_winerror']=native_error.winerror
                try:
                    try:
                        persisted=io.finish(base,'browser_attempt_diagnostics',dict(events=list(collector.events)),2,None)
                    finally:io.close()
                except Exception as error:
                    if admission_failure is None:raise
                    admission_failure.add_note('worker_diagnostics_failed: '+type(error).__name__)
                    persisted=None
                source.diagnostics_saved=persisted is not None
                if persisted is None:
                    source.notice='Не удалось подтвердить сохранение диагностики. Прочитанные сообщения сохранены; обновление остановлено.'
                    if admission_failure is None:raise RuntimeError('refresh_diagnostics_unconfirmed')
                    admission_failure.add_note('refresh_diagnostics_unconfirmed')
                if process.is_alive():
                    if admission_failure is None:raise RuntimeError('browser_worker_not_reaped')
                    admission_failure.add_note('browser_worker_not_reaped')
            if done is not None:
                source.stop_reason=None
                yield Batch(checked=tuple((datetime.fromisoformat(a),datetime.fromisoformat(b)) for a,b in done['checked']));return
            if cancel.is_set():raise RefreshCancelled()
            source.stop_reason=reason
            if reason=='authorization_required':
                source.notice='Нужен вход в MAX. Откройте браузер для авторизации и затем повторите обновление. Автоматический перезапуск не выполнялся.'
                yield Batch(errors=(source.notice,));return
            if reason=='browser_executable_missing':
                source.notice='Не найден подготовленный браузер Chromium. Проверьте установку браузера и путь к его кэшу. MAX не прочитан; автоматический перезапуск не выполнялся.'
                yield Batch(errors=(source.notice,));return
            if reason in ('UIUnsafe', 'copy_native_input_state_unconfirmed',
                          'native_input_completion_unconfirmed', 'native_input_evidence_unavailable'):
                source.notice=('Не удалось подтвердить безопасность действия в MAX. Автоматический повтор не выполнялся. '
                    'Прочитанные сообщения сохранены; полнота периода не подтверждена.')
                yield Batch(errors=(source.notice,));return
            if retryable and not saw_card_skip and time.monotonic()<deadline and counter.recover():
                if attempt_record is not None:
                    attempt_record['recovery_scheduled']=True
                progress(dict(stage='Восстанавливаем соединение с MAX. Попытка '+str(counter.failures)+' из 3',counts={}))
                continue
            source.notice=(('Три восстановления подряд не продвинули чтение. ' if retryable and counter.failures==3 else 'Чтение MAX остановлено. ')+
                'Прочитанные сообщения сохранены. Полнота периода не подтверждена.')
            yield Batch(errors=(source.notice+' Причина: '+str(reason)+'.',));return
    stream=batches()
    try:yield stream
    finally:stream.close()
