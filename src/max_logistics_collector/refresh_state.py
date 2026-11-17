"""Typed refresh receipts in existing runs; conservative interval arithmetic."""
from datetime import UTC, datetime, time, timedelta, timezone
import json

from .storage import RequestedPeriod
from .storage.models import _utc
from .storage.errors import ValidationError

ZONE = timezone(timedelta(hours=3), 'Europe/Moscow UTC+03:00')
ZONE_NAME = 'Москва, UTC+03:00'
MARKER = 'message-refresh/1'


def union(intervals):
    result = []
    for start, end in sorted((_utc(a), _utc(b)) for a, b in intervals):
        if start >= end:
            raise ValueError('invalid_confirmed_interval')
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return tuple(result)


def gaps(period, intervals):
    cursor = period.requested_from
    result = []
    for start, end in union(intervals):
        start, end = max(start, cursor), min(end, period.requested_to)
        if start > cursor:
            result.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < period.requested_to:
        result.append((cursor, period.requested_to))
    return tuple(result)


def receipt(run):
    try:
        value = json.loads(run.coverage_reason or '')
        if (not isinstance(value, dict) or value.get('format') != MARKER
                or value.get('result') not in ('running', 'success', 'incomplete', 'cancelled', 'error')
                or value.get('mode') not in ('normal', 'selected')
                or value.get('zone') != ZONE_NAME):
            return None
        intervals = union(value['checked'])
        if (not isinstance(value.get('counts'),dict) or
                any(not isinstance(k,str) or type(n) is not int or n<0 for k,n in value['counts'].items()) or
                not isinstance(value.get('errors'),list) or any(not isinstance(e,str) for e in value['errors'])):
            return None
        if value['result']=='success' and (run.status!='succeeded' or run.coverage_status!='complete'):
            return None
        if run.coverage_status=='complete' and (value['result']!='success' or value['errors']):
            return None
        if value['result']=='running' and (run.status not in ('running','interrupted') or run.coverage_status!='unknown' or intervals or value['counts'] or value['errors']):
            return None
        if value['result']=='incomplete' and (run.status!='succeeded' or run.coverage_status=='complete'):
            return None
        if value['result'] in ('error','cancelled') and run.status!='failed':
            return None
        if run.coverage_status=='partial' and not intervals:
            return None
        if run.requested_from is None or any(a < run.requested_from or b > run.requested_to for a, b in intervals):
            return None
        if run.coverage_status == 'unknown' and intervals:
            return None
        if run.coverage_status == 'complete' and gaps(RequestedPeriod(run.requested_from, run.requested_to), intervals):
            return None
        return value
    except (ValueError, TypeError, KeyError, ValidationError, OverflowError):
        return None


def legacy_reason(reason):
    """Keep free-form legacy evidence, never reinterpret a broken typed shape."""
    try:value=json.loads(reason)
    except (ValueError,TypeError):
        return not reason.lstrip().startswith(('{','[','"')) and 'message-refresh' not in reason
    def typed(value):
        if isinstance(value,dict):
            if 'format' in value and (not isinstance(value['format'],str) or 'message-refresh' in value['format']):return True
            if {'result','checked'}<=value.keys():return True
            return any(typed(child) for child in value.values())
        if isinstance(value,list):return any(typed(child) for child in value)
        return isinstance(value,str) and 'message-refresh' in value
    return not typed(value)


def confirmed(run):
    if run.status == 'running' or run.requested_from is None:
        return ()
    if run.status == 'succeeded' and run.coverage_status == 'complete' and run.coverage_reason and run.coverage_reason.strip():
        if receipt(run) is None and not legacy_reason(run.coverage_reason):return ()
        return ((run.requested_from, run.requested_to),)
    info = receipt(run)
    if info and run.coverage_status == 'partial':
        return union(info['checked'])
    return ()


def summarize(runs, scope=None, adapter='browser', *, backup_state=None):
    runs = tuple(r for r in runs if (scope is None or
        (r.source_system, r.identity_namespace, r.chat_id, r.adapter) ==
        (scope.source_system, scope.identity_namespace, scope.chat_id, adapter)))
    groups = {(r.source_system, r.identity_namespace, r.chat_id, r.adapter) for r in runs}
    # Never join different chats/adapters into a fictitious contiguous frontier.
    if len(groups) > 1:
        return dict(frontier=None, checked=(), last_success=None, last_attempt=None,
                    warning='Несколько областей сбора. Общая граница не определяется.')
    checked = union(p for r in runs for p in confirmed(r))
    first = next((r for r in sorted(runs, key=lambda r: r.id) if confirmed(r)), None)
    frontier = None
    if first:
        anchor = first.requested_from
        frontier = next((b for a, b in checked if a <= anchor < b), None)
    attempts = tuple(r for r in runs if receipt(r))
    unbacked=set(backup_state.get('unbacked_run_ids',())) if backup_state else set()
    successes = tuple(r for r in attempts if r.id not in unbacked and r.status == 'succeeded' and
        (info := receipt(r)) and info['result'] == 'success')
    return dict(frontier=frontier, checked=checked,
                last_success=max(successes, key=lambda r: r.id, default=None),
                last_attempt=max(attempts, key=lambda r: r.id, default=None),
                warning='Полнота всей истории чата не подтверждена. Перекрытие не обнаруживает все старые изменения.')


def selected_period(start, end, now):
    today = _utc(now).astimezone(ZONE).date()
    if type(start) is not type(today) or type(end) is not type(today) or start > end or end > today:
        raise ValueError('Проверьте порядок дат сообщений. Будущие даты недоступны.')
    left = datetime.combine(start, time.min, ZONE)
    right = min(datetime.combine(end + timedelta(days=1), time.min, ZONE), _utc(now))
    return RequestedPeriod(left, right)


def normal_period(state, now):
    if state['frontier'] is None:
        raise ValueError('Начальная граница регулярного обновления ещё не установлена. Выберите период сообщений.')
    boundary = state['frontier'].astimezone(ZONE)
    start = datetime.combine(boundary.date() - timedelta(days=10), time.min, ZONE)
    return RequestedPeriod(start, _utc(now))


def interval_text(interval):
    a, b = interval
    return a.astimezone(ZONE).strftime('%d.%m.%Y %H:%M:%S') + ' - ' + b.astimezone(ZONE).strftime('%d.%m.%Y %H:%M:%S') + ' (до, не включая)'


def freshness_rows(runs, scope=None, *, backup_state=None):
    runs=tuple(runs)
    groups=sorted({(r.source_system,r.identity_namespace,r.chat_id,str(r.adapter)) for r in runs})
    if scope is None and len(groups)>1:
        rows=[('Ограничения покрытия','Несколько областей/адаптеров сбора. Их интервалы не объединяются.')]
        for index,key in enumerate(groups,1):
            subset=tuple(r for r in runs if (r.source_system,r.identity_namespace,r.chat_id,str(r.adapter))==key)
            rows.extend((label+' (область '+str(index)+')',value) for label,value in freshness_rows(subset,backup_state=backup_state))
        return rows
    state = summarize(runs, scope,backup_state=backup_state)
    success, attempt = state['last_success'], state['last_attempt']
    rows = [('Последнее успешное обновление', success.finished_at.astimezone(ZONE).strftime('%d.%m.%Y %H:%M:%S') if success else 'Нет подтверждённого успешного обновления'),
            ('Подтверждённые интервалы сообщений', '; '.join(interval_text(p) for p in state['checked']) or 'Нет подтверждённых интервалов'),
            ('Ограничения покрытия', state['warning']),
            ('Периоды сообщений и рейсов', 'Подтверждение периода сообщений не доказывает полноту выбранного периода рейсов.')]
    if attempt and (not receipt(attempt) or receipt(attempt)['result'] != 'success'):
        info = receipt(attempt)
        outcome = ('незавершённый запуск - требуется явное восстановление' if attempt.status=='running' else
            'прерывание подтверждено - можно повторить обновление' if attempt.status=='interrupted' else
            {'incomplete':'неполное обновление', 'cancelled':'отмена', 'error':'ошибка'}.get(info['result'] if info else '', 'незавершённая попытка - требуется явное восстановление'))
        rows.append(('Последняя попытка обновления', outcome))
        if info:
            rows.append(('Непроверенные участки', '; '.join(interval_text(p) for p in gaps(RequestedPeriod(attempt.requested_from, attempt.requested_to), info['checked'])) or 'Нет'))
            rows.append(('Подробности последней попытки', '; '.join(info.get('errors', ())) or 'Нет'))
    if attempt:
        info=receipt(attempt)
        rows.append(('Запрошенный период последней попытки',interval_text((attempt.requested_from,attempt.requested_to))))
        counter_text=('Не определены до сверки сохранённых наблюдений' if attempt.status in ('running','interrupted') else
            '; '.join(key+': '+str(n) for key,n in sorted(info['counts'].items())) if info and info['counts'] else '0')
        rows.append(('Подтверждённые счётчики последней попытки',counter_text))
        if backup_state and backup_state['state']!='ready':
            rows.append(('Состояние итоговой резервной копии','Не подтверждена. Сохранённые сообщения и доказанное покрытие действуют; нужен явный retry без повторного сбора.'))
            if info and info['result']=='success' and attempt.id in backup_state.get('unbacked_run_ids',()):
                rows.append(('Последняя попытка обновления','неполное завершение - итоговая резервная копия не подтверждена'))
    return rows


def with_backup_state(store,snapshot):
    """Same managed owning gate as the SQL snapshot; no file creation/recovery."""
    from dataclasses import asdict,replace
    from .collection_workflow import CollectionSession,CollectionError
    attempts=tuple(r for r in snapshot.collection_runs if receipt(r))
    if not attempts:return snapshot
    try:
        state=asdict(CollectionSession(store).backup_status(read_only=True))
    except CollectionError:
        state=dict(state='unknown',unbacked_run_ids=tuple(r.id for r in attempts if r.status=='succeeded'),run_id=None)
    return replace(snapshot,collection_backup=state)
