"""User-facing refresh summaries; exact receipts remain in refresh_state/diagnostics."""
from datetime import time, timedelta

from .refresh_state import ZONE, confirmed, gaps, receipt, summarize

RED = 'color:#b42318'
OUTCOMES = dict(success='Обновление завершено', incomplete='Обновление выполнено частично',
                cancelled='Обновление отменено', error='Обновление завершилось с ошибкой')


def dates(interval):
    """Inclusive touched dates of a precise half-open interval."""
    a,b=interval
    return a.astimezone(ZONE).date(), (b-timedelta(microseconds=1)).astimezone(ZONE).date()


def date_text(interval):
    a,b=dates(interval)
    return a.strftime('%d.%m.%Y')+' - '+b.strftime('%d.%m.%Y')


def gap_text(interval):
    a,b=(v.astimezone(ZONE) for v in interval)
    text='Не проверены сообщения за '+date_text(interval)
    if a.time()!=time.min or b.time()!=time.min:
        text+=' (часть указанного периода; для повторной проверки можно выбрать затронутые даты целиком)'
    return text


def backup_notice(backup_state=None,*,stage=None,reading_complete=False,saved=True):
    """Describe the failed operation, never infer a low-level IO cause."""
    state=backup_state.get('state') if backup_state else None
    if state=='ready' and stage is None:return ''
    if stage=='verification' or state=='unknown':
        text='Не удалось проверить резервную копию.'
    elif state=='initial_required' and stage is None:
        return 'Перед обновлением нужно создать резервную копию.'
    elif state=='backup_required' or stage=='creation':
        text='Не удалось завершить создание резервной копии.'
    else:return ''
    prefix=('Сообщения проверены и сохранены. История сохранена. ' if reading_complete else
            'Сообщения и история сохранены. ') if saved else ''
    return prefix+text+' Повторите резервное копирование.'


def history(runs,scope=None,*,backup_state=None):
    runs=tuple(runs)
    state=summarize(runs,scope,backup_state=backup_state)
    unbacked=set(backup_state.get('unbacked_run_ids',())) if backup_state else set()
    scoped=tuple(r for r in runs if scope is None or
                 (r.source_system,r.identity_namespace,r.chat_id,str(r.adapter))==
                 (scope.source_system,scope.identity_namespace,scope.chat_id,'browser'))
    # summarize deliberately refuses to combine unrelated source scopes.
    successes=sorted((r for r in scoped if r.id not in unbacked and
        (info:=receipt(r)) and info['result']=='success' and confirmed(r)),key=lambda r:r.id,reverse=True)
    if len({(r.source_system,r.identity_namespace,r.chat_id,str(r.adapter)) for r in scoped})>1:
        successes=[]
        return dict(lines=['Сохранены проверки нескольких областей сбора. Общий проверенный период не определяется.'],status='',gaps=(),checked=(),backup_reading_complete=False,last_attempt_id=None)
    lines=[]
    if successes:
        latest=successes[0]
        lines.extend(('Последнее успешное обновление: '+latest.finished_at.astimezone(ZONE).strftime('%d.%m.%Y %H:%M'),
                      'Проверенный период: '+date_text((latest.requested_from,latest.requested_to))))
        if len(successes)>1:
            previous=successes[1]
            lines.append('Предыдущий проверенный период: '+date_text((previous.requested_from,previous.requested_to)))
    else:lines.append('Сообщения ещё не обновлялись успешно')
    attempt=state['last_attempt'];status='';backup_reading_complete=False
    if attempt and (not successes or attempt.id>successes[0].id):
        info=receipt(attempt)
        status={'error':'Последняя попытка завершилась с ошибкой','cancelled':'Обновление отменено',
                'incomplete':'Обновление выполнено частично',
                'running':'Предыдущее обновление не завершено - требуется явное восстановление'}.get(info['result'],'') if info else ''
        if attempt.status=='interrupted':status='Предыдущее обновление прервано - можно повторить проверку'
        if attempt.id in unbacked and info['result']=='success':
            # The source was read fully; backup debt is a separate outcome.
            backup_reading_complete=True;status=''
    checked=state['checked']
    holes=tuple((left[1],right[0]) for left,right in zip(checked,checked[1:]) if left[1]<right[0])
    return dict(lines=lines,status=status,gaps=holes,checked=checked,
                backup_reading_complete=backup_reading_complete,last_attempt_id=attempt.id if attempt else None)


def counter_lines(counts,read_errors=None):
    lines=[label+': '+str(counts[key]) for key,label in
           (('inserted','Новых сообщений'),('updated','Изменённых сообщений'),('no_change','Сообщений без изменений'))
           if counts.get(key,0)]
    if read_errors:lines.append('Сообщений с ошибкой чтения: '+str(read_errors))
    return lines


def result_lines(result,*,backup_state=None,runs=(),saved=True):
    current_counts=result.message_counts if result.message_counts is not None else result.counts
    comparison=counter_lines(current_counts)
    stats=[]
    if result.requested is not None:
        stats.append('Прочитано сообщений: '+(str(result.messages_read) if result.messages_read is not None else 'не подтверждено'))
        if result.categories is not None:
            stats.append('Из них:')
            stats.extend('- '+label+': '+str(result.categories[key]) for key,label in (
                ('accepted','Принятые'),('clarification','Требуют уточнения'),
                ('excluded','Исключённые вручную'),('not_included','Не включённые автоматически')))
    if comparison:stats.extend(('', 'Сравнение с базой:', *comparison))
    if result.read_errors:stats.extend(('', 'Сообщений с ошибкой чтения: '+str(result.read_errors)))
    run=next((r for r in runs if r.id==result.run_id),None)
    info=receipt(run) if run else None
    complete=bool(info and info['result']=='success' and confirmed(run))
    notice=backup_notice(backup_state,stage=result.backup_failure,saved=False)
    if complete and notice:
        lines=['Сообщения проверены и сохранены. История сохранена.']
        lines.extend(stats)
        lines.extend(('Проверенный период: '+date_text((run.requested_from,run.requested_to)),notice))
        return lines
    if result.requested is None and result.backup_failure:
        return [backup_notice(backup_state,stage=result.backup_failure,saved=saved)]
    if result.requested is not None and result.backup_failure and result.run_id is None:
        return [backup_notice(backup_state,stage=result.backup_failure,saved=saved),*stats,'Обновление сообщений не запускалось.']
    lines=[OUTCOMES[result.status]]
    if result.source_notice:lines.append(result.source_notice)
    if result.coverage_basis=='available_ui_history':
        lines.append('Проверяется доступная через интерфейс история MAX. Сообщения, которые MAX не предоставил интерфейсу, не гарантируются.')
    lines.extend(stats)
    if result.requested is None:
        lines.append('Служебная операция завершена. Сведения о сохранённых проверках обновлены.' if result.status=='success'
                     else 'Служебная операция не подтверждена. Проверьте состояние хранилища.')
        if notice:lines.append(notice)
        return lines
    requested=(result.requested.requested_from,result.requested.requested_to)
    if result.status=='success':
        lines.append('Проверенный период: '+date_text(requested))
        if result.messages_read==0 or (result.messages_read is None and not result.counts):lines.append('Сообщений за выбранный период не найдено')
    else:
        if result.counts:lines.append('Успешно прочитанные сообщения и история сохранены.' if result.messages_read else 'Прежние сообщения и история сохранены.')
        else:lines.append('Новые сохранённые сообщения не подтверждены. Прежние данные и история сохраняются.')
        if result.checked:
            parts=[]
            for p in result.checked:
                a,b=(v.astimezone(ZONE) for v in p)
                parts.append(date_text(p)+(' (проверена часть указанного периода)' if a.time()!=time.min or b.time()!=time.min else ''))
            lines.append('Подтверждённые участки: '+'; '.join(parts))
        missing=gaps(result.requested,result.checked)
        if missing:lines.extend(gap_text(p) for p in missing)
        elif result.status=='incomplete':lines.append('Проверенные сообщения сохранены. Завершение операции не подтверждено.')
        if result.read_errors is None and result.errors:
            lines.append('Точное число сообщений с ошибкой чтения не установлено. Отсутствие сообщений не подтверждено.')
        if result.diagnostics_saved is not False:
            lines.append('Подробная диагностика сохранена в материалах операции. '+
                ('Дальнейшие автоматические попытки не выполняются.' if result.coverage_basis=='available_ui_history' else 'Автоматического повтора нет.'))
    if notice:lines.append(notice)
    return lines
