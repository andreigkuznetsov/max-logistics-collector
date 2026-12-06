"""Qt-independent refresh using the existing managed B5/observe/backup path."""
from dataclasses import dataclass, field
from datetime import UTC, datetime
import json
from pathlib import Path
from threading import Event
import time
from uuid import uuid4

from .desktop_workspace import DesktopSession
from .collection_workflow import CollectionSession
from .backup import failure_details
from .storage import RequestedPeriod
from .refresh_state import MARKER, ZONE_NAME, union, gaps, summarize


UPPER_BOUNDARY_UNCONFIRMED = 'network_upper_boundary_not_observed'


class RefreshCancelled(Exception):
    pass


@dataclass(frozen=True)
class Batch:
    observations: tuple = ()
    checked: tuple = ()
    errors: tuple[str, ...] = ()
    checkpoint: dict | None = None
    card_problems: tuple = ()
    incomplete_reason: str | None = None


@dataclass(frozen=True)
class RefreshResult:
    status: str
    requested: object
    checked: tuple = ()
    counts: dict = field(default_factory=dict)
    errors: tuple = ()
    run_id: int | None = None
    backup: str | None = None
    read_errors: int | None = None
    backup_failure: str | None = None
    messages_read: int | None = None
    message_counts: dict | None = None
    categories: dict | None = None
    coverage_basis: str | None = None
    source_notice: str | None = None
    observed_end_at: str | None = None
    diagnostics_saved: bool | None = None
    stop_reason: str | None = None
    technical_journal_saved: bool | None = None
    stop_stage: str | None = None
    exception: dict | None = None
    card_problems: tuple = ()
    skipped_cards: bool = False
    source_details: dict | None = None
    backup_diagnostic: dict | None = None
    technical_journal_failure: str | None = None


class MessageTotals:
    """Current-run unique keys; durable observations remain unchanged."""
    def __init__(self):self.outcomes={};self.unreadable=set()
    def observe(self,key,outcome,readable):
        if not readable:self.unreadable.add(key)
        priority={'no_change':0,'updated':1,'inserted':2}
        previous=self.outcomes.get(key)
        if previous is None or priority[outcome]>priority[previous]:self.outcomes[key]=outcome
    def counts(self):
        counts={}
        for key,outcome in self.outcomes.items():
            if key not in self.unreadable:counts[outcome]=counts.get(outcome,0)+1
        return counts
    def read(self):return len(self.outcomes.keys()-self.unreadable)


def read_categories(store, message_ids, *, ui_offset):
    """Classify only durable, successfully read IDs through the normal decision view."""
    from .flight_corrections import project
    snapshot = store.saved_flight_snapshot()
    messages = tuple(m for m in snapshot.messages if m.id in message_ids)
    if len(messages) != len(message_ids):
        raise ValueError('read_message_missing_from_snapshot')
    view = project(messages, snapshot.terminal_codes, snapshot.decisions,
                   ui_offset=ui_offset, directory=snapshot.directory)
    categories = dict(accepted=len(view.accepted), clarification=len(view.clarification),
                      excluded=len(view.excluded), not_included=view.not_included)
    if sum(categories.values()) != len(message_ids):
        raise ValueError('read_categories_do_not_partition_messages')
    return categories


def run_records(store):
    with store._read():
        return tuple(store._fetch_run(row[0]) for row in store._connection.execute('SELECT id FROM runs ORDER BY id'))


def _execute(workspace, source, period, *, mode='selected', cancel=None, progress=lambda event: None, ui_offset='+03:00'):
    """One owning thread/gate. No export, Qt, source/profile inference or recovery."""
    from .support_details import NETWORK_STOP_REASONS, exception_record

    cancel = cancel or Event()
    if not isinstance(period, RequestedPeriod) or mode not in ('normal', 'selected'):
        return RefreshResult('error',period,errors=('Нужен явный режим и корректный период сообщений.',),
                             stop_stage='validation', stop_reason='invalid_request')
    if period.requested_to>datetime.now(UTC):
        return RefreshResult('error',period,errors=('Период сообщений не может заканчиваться в будущем.',),
                             stop_stage='validation', stop_reason='period_in_future')
    checked, terminal_checked, errors, counts = [], [], [], {}
    totals=MessageTotals()
    categories=dict(accepted=0,clarification=0,excluded=0,not_included=0)
    read_errors_known=True
    card_problems={}
    skipped_cards=False
    skipped_identified=True
    skipped_ids=set()

    def read_error_count():
        if not read_errors_known or not skipped_identified or (skipped_cards and totals.unreadable):
            return None
        return len(totals.unreadable)+len(skipped_ids)
    run_id = None
    backup = None
    backup_failure=None
    backup_diagnostic = None
    backup_started = None
    status = 'error'
    last_stage='Подготовка'
    stage='open_store'
    def failure(error):
        supervisor_codes = {
            (RuntimeError, 'refresh_diagnostics_unavailable'): 'supervisor_admission',
            (OSError, 'browser_worker_job_admission_failed'): 'supervisor_admission',
            (OSError, 'result_io_admission_failed'): 'supervisor_admission',
            (RuntimeError, 'refresh_diagnostics_unconfirmed'): 'supervisor_finalize',
            (RuntimeError, 'browser_worker_not_reaped'): 'supervisor_reap',
        }
        if stage == 'read' and len(error.args) == 1 and type(error.args[0]) is str:
            code = error.args[0]
            if type(error) is RuntimeError and code in NETWORK_STOP_REASONS:
                return 'period_reading', code
            label = supervisor_codes.get((type(error), code))
            if label:
                return label, code
        return stage, 'operation_exception'

    exception=None
    stop_stage=None
    stop_reason=None
    def report(stage):
        nonlocal last_stage
        last_stage=stage
        progress(dict(stage=stage,counts=dict(counts),messages_read=totals.read(),message_counts=totals.counts(),read_errors=read_error_count()))
    def source_progress(value):
        # Browser phases must retain this owner's durable counters, including
        # during reconnect; an empty source counter map is not a reset to zero.
        report(value['stage'])
    def cancelled():
        if cancel.is_set():
            raise RefreshCancelled()
    try:
        cancelled()
        with DesktopSession(workspace) as session:
            store = session.store
            collection = CollectionSession(store)
            try:
                stage='validation'
                if mode=='normal' and summarize(run_records(store),source.scope)['frontier'] is None:
                    raise ValueError('initial_boundary_missing')
                cancelled()
                reading = None
                prepare = getattr(source, 'prepare_with_history', None)
                if prepare is not None:
                    # Provenance must be accepted before even opening a durable run.
                    stage='read'
                    report('Чтение сообщений')
                    reading = prepare(period, cancel, source_progress, collection.get_message,
                                      storage_identity=store.storage_identity())
                    cancelled()
                stage='backup'
                report('Создание проверенной резервной копии')
                target = Path(workspace) / ('before-refresh-' + str(uuid4()) + '.sqlite3')
                backup_failure='creation'
                backup_started = time.monotonic()
                store.backup_to(target, timeout=60)
                backup_failure=None
                backup = str(target)
                cancelled()
                initial = json.dumps(dict(format=MARKER,mode=mode,zone=ZONE_NAME,result='running',checked=[],counts={},errors=[]))
                stage='start_run'
                run_id = collection.start_run(source.scope, 'browser', period,context_reason=initial)
                stage='read'
                report('Чтение сообщений')
                if reading is None:
                    open_with_history = getattr(source, 'open_with_history', None)
                    reading = (open_with_history(period, cancel, source_progress, collection.get_message,
                                                 storage_identity=store.storage_identity())
                               if open_with_history else source.open(period, cancel, source_progress))
                incomplete_reason = None
                with reading as batches:
                    for batch in batches:
                        cancelled()
                        stage='verify_coverage'
                        from .card_failures import safe_card_problem
                        for raw in batch.card_problems:
                            problem=safe_card_problem(raw)
                            if problem is None:raise ValueError('invalid_card_problem')
                            if problem['result']=='skipped':
                                skipped_cards=True
                                skipped_identified &= problem['identity']=='confirmed'
                                skipped_ids.add(problem['id'])
                                checked.clear()
                                terminal_checked.clear()
                            if len(card_problems)<64 or problem['id'] in card_problems:
                                card_problems[problem['id']]=problem
                        candidate = union(batch.checked)
                        if any(a < period.requested_from or b > period.requested_to for a, b in candidate):
                            raise ValueError('source_coverage_outside_request')
                        for observation in batch.observations:
                            cancelled()
                            if (observation.key.source_system, observation.key.identity_namespace, observation.key.chat_id) != (
                                source.scope.source_system, source.scope.identity_namespace, source.scope.chat_id):
                                raise ValueError('source_scope_changed')
                            # Existing Store transaction preserves versions/decisions and rolls back one observation on failure.
                            stage='save_messages'
                            result = collection.observe(run_id, str(uuid4()), observation)
                            totals.observe(observation.key,result.result,observation.text.state=='complete' and observation.availability.state=='present')
                            counts[result.result] = counts.get(result.result, 0) + 1
                            report('Сохранение сообщений')
                        if batch.incomplete_reason is not None:
                            incomplete_reason = batch.incomplete_reason
                        errors.extend(batch.errors)
                        if batch.errors:read_errors_known=False
                        readable=all(o.text.state=='complete' and o.availability.state=='present' for o in batch.observations)
                        if not readable:errors.append('Собственный текст части сообщений не подтверждён. Сохранённые прежние тексты не заменяются ошибкой чтения.')
                        if candidate and not batch.errors and readable and not skipped_cards:
                            # Keep independently completed subintervals on interruption.
                            # Coverage of the whole request also requires a clean source exit.
                            if not gaps(period, (*checked, *candidate)):
                                terminal_checked.extend(candidate)
                            else:
                                checked.extend(candidate)
                        stage='read'
                        report('Чтение и проверка истории')
                cancelled()
                stage='verify_coverage'
                status = 'success' if not skipped_cards and not errors and not gaps(period, (*checked, *terminal_checked)) else 'incomplete'
                if skipped_cards:
                    stop_reason='unreadable_cards'
                elif incomplete_reason == UPPER_BOUNDARY_UNCONFIRMED and not errors and totals.read():
                    status = 'incomplete'
                    stop_reason = incomplete_reason
                    checked.clear()
                elif status == 'incomplete' and not errors:
                    stop_reason='coverage_not_confirmed'
                    errors.append('Источник не подтвердил исчерпывающее чтение запрошенного интервала.')
            except RefreshCancelled:
                stop_stage, stop_reason = stage, 'cancelled'
                status = 'cancelled'
                errors.append('Обновление отменено. Сохранённая часть остаётся в базе.')
            except Exception as error:
                stop_stage, stop_reason = failure(error)
                exception = exception_record(error)
                if stage == 'backup':
                    backup_diagnostic = failure_details(error, stage='prepare', started=backup_started)
                status = 'error'
                errors.append(last_stage+': ошибка ('+type(error).__name__+'). Проверьте доступ, авторизацию и состояние хранилища. Автоматического повтора нет.')
            # A recoverable attempt's code is not the final operation outcome.
            # Cancellation or a storage failure must not inherit that old code.
            if status == 'incomplete':
                stop_reason = getattr(source, 'stop_reason', None) or stop_reason or 'source_reported_read_errors'
                if stop_reason == UPPER_BOUNDARY_UNCONFIRMED:
                    stop_stage = 'period_reading'
                else:
                    stop_stage = 'verify_coverage' if stop_reason == 'coverage_not_confirmed' else 'read'
            if run_id is not None:
                # Only durable public observations count. An unresolved transaction is refused by B5.
                stage='summarize'
                observations = collection.list_run_observations(run_id)
                counts = {}
                totals=MessageTotals()
                for observation in observations:
                    counts[observation.result] = counts.get(observation.result, 0) + 1
                    payload=observation.payload
                    totals.observe(observation.message_id,observation.result,payload['text']['state']=='complete' and payload['availability']['state']=='present')
                # The gate is still owned. Apply current decisions/catalog rules to
                # this run's successful IDs, never to the whole saved DB's totals.
                categories=read_categories(store,totals.outcomes.keys()-totals.unreadable,ui_offset=ui_offset)
                coverage_basis = getattr(source, 'coverage_basis', None)
                observed_end_at = getattr(source, 'observed_end_at', None)
                stage='finish_run'
                report('Завершение и проверка сохранённого результата')
                # This last poll is the cancellation boundary before committing the result.
                if status in ('success', 'incomplete') and cancel.is_set():
                    status = 'cancelled'
                    stop_stage, stop_reason = stage, 'cancelled'
                    errors.append('Обновление отменено. Сохранённая часть остаётся в базе.')
                if status == 'success':
                    checked.extend(terminal_checked)
                if status!='success' and sum(counts.values()):
                    errors.append('Сохранённая часть: '+str(sum(counts.values()))+' наблюдений. Обновление не объявлено успешно завершённым.')
                checked = union(checked)
                coverage = 'complete' if status == 'success' else 'partial' if checked else 'unknown'
                reason = json.dumps(dict(format=MARKER, mode=mode, zone=ZONE_NAME, result=status,
                    checked=[(a.isoformat(), b.isoformat()) for a, b in checked], counts=counts, errors=errors,
                    coverage_basis=coverage_basis,observed_end_at=observed_end_at,
                    stop_reason=stop_reason), ensure_ascii=False)
                finished = collection.finish_run(run_id, 'succeeded' if status in ('success', 'incomplete') else 'failed',
                    coverage, reason, None if status in ('success', 'incomplete') else 'refresh_' + status)
                if finished.backup_state == 'failed':
                    backup_diagnostic = getattr(finished, 'backup_diagnostic', None)
                    errors.append('Результат сохранён, но итоговая резервная копия не опубликована. Перед следующим сбором повторите резервное копирование.')
                    if status == 'success' or stop_reason in ('coverage_not_confirmed', UPPER_BOUNDARY_UNCONFIRMED):
                        stop_stage, stop_reason = 'backup', 'final_backup_failed'
                    status = 'incomplete'
            stage='close_store'
            return RefreshResult(status, period, tuple(checked), counts, tuple(errors), run_id, backup,
                                 read_error_count(),backup_failure,totals.read(),totals.counts(),categories,
                                 getattr(source,'coverage_basis',None),getattr(source,'notice',None),getattr(source,'observed_end_at',None),
                                 getattr(source,'diagnostics_saved',None),stop_reason,
                                 stop_stage=stop_stage or 'completed',exception=exception,
                                 card_problems=tuple(card_problems.values()),skipped_cards=skipped_cards,
                                 source_details=getattr(source,'details',None), backup_diagnostic=backup_diagnostic)
    except RefreshCancelled:
        return RefreshResult('cancelled', period, backup=backup, stop_stage=stage, stop_reason='cancelled')
    except Exception as error:
        # Includes gate contention and uncertain write/finish/close outcomes. Never invent confirmed counters/coverage.
        stop_stage, stop_reason = failure(error)
        return RefreshResult('error', period, errors=('Обновление не завершено. Закройте конфликтующую операцию или явно восстановите незавершённый запуск. Проверьте сохранённое состояние перед повтором.',), run_id=run_id, backup=backup,
                             stop_stage=stop_stage, stop_reason=stop_reason,exception=exception_record(error),
                             backup_diagnostic=failure_details(error))



def execute(workspace, source, period, *, mode='selected', cancel=None, progress=lambda event: None, ui_offset='+03:00'):
    from .refresh_process import collect_support_attempts
    with collect_support_attempts() as attempts:
        result = _execute(workspace, source, period, mode=mode, cancel=cancel, progress=progress, ui_offset=ui_offset)
    from dataclasses import replace
    from .support_details import failure_context
    phase, exception = failure_context(result, attempts)
    result = replace(result, stop_stage=phase, exception=exception)
    journal_failures = []
    try:
        from .support_export import append_bounded
        journal_saved = append_bounded(workspace, result, attempts=attempts, ui_offset=ui_offset,
                                       source_mode=getattr(source, 'source_mode', None),
                                       on_failure=journal_failures.append)
    except Exception:
        # Failure of technical journaling cannot turn a partial collection into success,
        # change stored coverage or mask the actual collection outcome.
        from dataclasses import replace
        result = replace(result, technical_journal_saved=False)
    else:
        from dataclasses import replace
        result = replace(result, technical_journal_saved=journal_saved,
                         technical_journal_failure=next(iter(journal_failures), None))
    return result


def recovery_stamp(workspace):
    from dataclasses import asdict
    from .managed import _load
    from .backup_catalog import _hash, _json
    return _hash(_json(asdict(_load(Path(workspace)/'control'))))


def retry_backup(workspace, *, cancel=None, progress=lambda event:None):
    if cancel is not None and cancel.is_set():return RefreshResult('cancelled',None)
    stage='creation'
    try:
        with DesktopSession(workspace) as session:
            progress(dict(stage='Проверка и публикация резервной копии',counts={}))
            collection=CollectionSession(session.store)
            collection.retry_backup(timeout=30)
            stage='verification'
            # Explicit writable maintenance also establishes the existing initial
            # receipt. A later read-only UI snapshot must not have to do that work.
            if collection.backup_status(timeout=30).state!='ready':
                raise ValueError('backup_readiness_not_confirmed')
        return RefreshResult('success',None)
    except Exception:
        return RefreshResult('error',None,errors=('Резервная копия не подтверждена. Сбор не запускался; проверьте хранилище перед повтором.',),backup_failure=stage)


def recover(workspace, run_ids, stamp, *, confirm=False, cancel=None, progress=lambda event: None):
    """Explicit existing run-maintenance, never infer interruption from age."""
    from .run_recovery import run_maintenance
    from .refresh_state import receipt
    from .managed import _load
    registration = _load(Path(workspace)/'control')
    with run_maintenance(registration.storage_id,profile_dir=Path(workspace)/'control',timeout=0) as maintenance:
        records = tuple(maintenance.get_run(i,expected_registration=stamp) for i in run_ids)
        if any(not receipt(r) or r.status!='running' for r in records):
            raise ValueError('Можно завершить только явно выбранные незавершённые обновления.')
        if not confirm:
            raise ValueError('Нужно явное подтверждение прерывания выбранных запусков.')
        if cancel is not None and cancel.is_set():
            return RefreshResult('cancelled',None)
        progress(dict(stage='Резервная копия перед явным восстановлением',counts={}))
        maintenance._store.backup_to(Path(workspace)/('before-refresh-recovery-'+str(uuid4())+'.sqlite3'),timeout=30)
        if cancel is not None and cancel.is_set():
            return RefreshResult('cancelled',None)
        maintenance.interrupt_runs(tuple(run_ids),expected_registration=stamp,confirm=True)
        return RefreshResult('success',None)
