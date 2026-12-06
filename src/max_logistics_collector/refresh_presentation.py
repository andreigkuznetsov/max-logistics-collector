"""User-facing refresh summaries; exact receipts remain in refresh_state/diagnostics."""
from datetime import time, timedelta

from .refresh_state import ZONE, confirmed, gaps, receipt, summarize

RED = 'color:#b42318'
OUTCOMES = dict(success='Обновление завершено', incomplete='Обновление выполнено частично',
                cancelled='Обновление отменено', error='Обновление завершилось с ошибкой')

MAX_HISTORY_HELP=('Проверяется доступная через интерфейс история MAX. Сообщения, которые MAX не предоставил интерфейсу, не гарантируются. '
                  'При ошибке чтения отдельного сообщения сбор продолжится, если переход безопасен. '
                  'Результат будет частичным. Прочитанные сообщения сохраняются, полнота периода не подтверждается. '
                  'Сообщение без номера рейса считается прочитанным, когда его текст прочитан достоверно. '
                  'После частичного результата нажмите «Отправить отчёт о проблеме».')


def stop_text(result):
    if result.stop_reason in ('UIUnsafe', 'card_read_target_unconfirmed', 'copy_native_input_state_unconfirmed',
                              'native_input_completion_unconfirmed', 'native_input_evidence_unavailable'):
        stage = ' при уточнении автора' if result.stop_stage == 'author_enrichment' else ''
        return ('Не удалось подтвердить безопасность действия в MAX' + stage +
                '. Автоматический повтор не выполнялся; прочитанные сообщения сохранены.')
    return {
        'unsupported_quote_structure':'Не удалось прочитать структуру цитаты в сообщении.',
        'unsupported_media_structure':'Не удалось прочитать структуру вложения.',
        'unsupported_meta_structure':'Не удалось достоверно прочитать время сообщения.',
        'unsupported_reactions_structure':'Не удалось обработать блок реакций.',
        'unsupported_attachment_structure':'Не удалось прочитать файловое вложение.',
        'unrecognized_body_child':'Не удалось обработать содержимое карточки сообщения.',
        'authorization_required':'Нужен вход в MAX.',
        'UIExhausted':'Не удалось достоверно прочитать карточку сообщения.',
        'time_limit':'Истекло время чтения.',
        'refresh_deadline':'Истекло время чтения.',
        'scroll_limit':'Достигнут предел прокруток.',
        'copy_limit':'Достигнут предел копирования ссылок.',
        'unique_limit':'Достигнут предел сообщений.',
        'unknown_history_item':'В истории MAX найден нераспознанный элемент. Чтение остановлено, чтобы не пропустить сообщение.',
        'history_item_gap':'Не подтверждена непрерывность истории.',
        'window_overlap_missing':'Не подтверждено перекрытие участков истории.',
        'period_boundary_not_observed':'Не достигнута подтверждённая граница периода.',
        'reading_not_advancing':'Не удалось продолжить чтение истории.',
        'window_changed_during_reading':'История менялась во время чтения. Не удалось подтвердить стабильный участок.',
        'UITargetLost':'Не удалось повторно подтвердить карточку сообщения.',
    }.get(result.stop_reason,'Не удалось подтвердить завершение чтения.')


def journal_warning(result):
    reason = result.technical_journal_failure
    return {
        'timeout': 'Не удалось сохранить технический журнал. Истекло время записи.',
        'writer_error': 'Не удалось сохранить технический журнал. Ошибка процесса записи.',
    }.get(reason, 'Не удалось сохранить технический журнал.')


def technical_lines(result):
    lines=[]
    if result.stop_reason:lines.append('Код остановки: '+result.stop_reason)
    if result.source_notice and not any(result.source_notice in e for e in result.errors):lines.append(result.source_notice)
    lines.extend(result.errors)
    if result.checked:lines.append('Подтверждённые непрерывные участки: '+'; '.join(date_text(p) for p in result.checked))
    if result.technical_journal_saved is False:lines.append(journal_warning(result))
    if result.diagnostics_saved is False:lines.append('Сохранение диагностических материалов не подтверждено.')
    elif result.diagnostics_saved:lines.append('Диагностические материалы операции сохранены.')
    return list(dict.fromkeys(lines))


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
        copies=backup_state.get('verified_copies',0)
        if copies==1:return 'Проверена одна резервная копия из двух. Повторите резервное копирование.'
        if copies==2:return 'Для текущей рабочей БД требуется начальное резервное копирование.'
        return 'Перед обновлением нужно создать две проверенные резервные копии.'
    elif state=='backup_required' or stage=='creation':
        text='Не удалось завершить создание резервной копии.'
        if backup_state and backup_state.get('verified_copies')==2:
            text+=' Две прежние проверенные копии доступны.'
        elif backup_state and backup_state.get('verified_copies')==1:
            text+=' Проверена одна резервная копия из двух.'
    else:return ''
    prefix=('Сообщения проверены и сохранены. История сохранена. ' if reading_complete else
            'Сообщения и история сохранены. ') if saved else ''
    return prefix+text+' Повторите резервное копирование.'


def history(runs,scope=None,*,backup_state=None,limited=False):
    from .message_refresh import UPPER_BOUNDARY_UNCONFIRMED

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
        return dict(lines=['Сохранены проверки нескольких областей сбора. Общий проверенный период не определяется.'],status='',gaps=(),checked=(),backup_reading_complete=False,last_attempt_id=None,status_error=False)
    if limited:
        attempt=state['last_attempt']
        info=receipt(attempt) if attempt else None
        lines=['Сетевых чтений пока нет']
        if attempt:
            finished=attempt.finished_at
            lines=['Последнее чтение: '+finished.astimezone(ZONE).strftime('%d.%m.%Y %H:%M') if finished else 'Предыдущее чтение прервано']
        status=''
        error=False
        if info:
            kind=info['result']
            if attempt.id in unbacked:
                status='Чтение остановлено'
                error=True
            elif kind=='cancelled':
                status='Чтение отменено'
            elif (kind == 'incomplete' and not info.get('checked') and
                  info.get('stop_reason') in ('coverage_not_confirmed', UPPER_BOUNDARY_UNCONFIRMED)):
                status='Чтение завершено'
            elif kind in ('error','incomplete'):
                status='Чтение остановлено'
                error=True
            elif kind=='running':
                status='Предыдущее чтение прервано'
                error=True
        return dict(lines=lines,status=status,status_error=error,gaps=(),checked=(),
                    backup_reading_complete=False,last_attempt_id=attempt.id if attempt else None)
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
    if result.read_errors:stats.extend(('', 'Не удалось прочитать сообщений: '+str(result.read_errors)))
    elif getattr(result,'skipped_cards',False):stats.append('Есть непрочитанные сообщения. Точное число не установлено.')
    if getattr(result,'skipped_cards',False):stats.append('Сохраните отчёт о проблеме и передайте его в поддержку.')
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
    if result.status=='incomplete' and result.requested is not None:
        lines=[OUTCOMES['incomplete'],'Выбранный период: '+date_text((result.requested.requested_from,result.requested.requested_to)),
            'Проверены не все сообщения. Прочитанные сообщения сохранены.' if saved else
            'Проверены не все сообщения. Сохранение результата не подтверждено.',*stats,
            *(['Причина остановки: '+stop_text(result)] if result.stop_reason!='unreadable_cards' else [])]
        if notice:lines.append(notice)
        return lines
    lines=[OUTCOMES[result.status]]
    if result.source_notice:lines.append(result.source_notice)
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
        if result.status == 'error' and result.stop_reason:
            lines.append('Причина остановки: '+stop_text(result))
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
