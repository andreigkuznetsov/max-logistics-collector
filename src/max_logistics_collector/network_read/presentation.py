"""User outcome for the passive stand."""
from .observer import ZONE

from ..message_refresh import UPPER_BOUNDARY_UNCONFIRMED
from ..refresh_presentation import journal_warning

REASONS = {
    'network_page_origin_unconfirmed':'Не подтверждён адрес веб-клиента MAX.',
    'network_wss_origin_unconfirmed':'Не подтверждён источник сетевых данных MAX.',
    'network_wss_origin_unconfigured':'Для сетевого чтения ещё не подтверждён адрес транспорта MAX.',
    'authorization_required':'Сеанс MAX завершён. Откройте «Войти в MAX», затем повторите наблюдение.',
    'network_upper_boundary_not_observed':'Не удалось подтвердить загрузку актуального конца чата.',
    'network_lower_boundary_not_observed':'История не дошла до начала выбранного периода.',
    'network_request_unanswered':'От MAX не получен ответ с историей.',
    'network_equal_time_boundary':'Не удалось сопоставить порции истории с одинаковым временем.',
    'network_no_progress':'MAX вернул прежнюю порцию. Чтение не продвинулось.',
    'network_version_conflict':'Получены конфликтующие версии сообщения.',
    'network_context_close_failed':'Не удалось штатно закрыть браузер.',
    'network_reconnected':'Соединение с MAX прервалось во время чтения.',
    'network_chat_not_confirmed':'Не удалось подтвердить нужный чат.',
    'network_chat_lost':'Во время чтения нужный чат перестал быть доступен.',
    'network_request_unconfirmed':'Не удалось сопоставить запрос с нужным чатом.',
    'network_response_unpaired':'Не удалось связать ответ истории с запросом.',
    'network_response_chat_mismatch':'Ответ истории не соответствует нужному чату.',
    'network_boundary_unconfirmed':'Не удалось сопоставить соседние порции истории.',
    'network_sequence_ambiguous':'Не удалось различить запросы истории.',
    'network_overlap_conflict':'На стыке порций получены разные данные об одном сообщении.',
    'network_no_history_pages':'MAX не предоставил порцию истории.',
    'network_frame_decode_error':'MAX вернул данные истории в непонятном формате.',
    'network_page_unconfirmed':'Не удалось прочитать данные одной из порций.',
    'network_timeline_missing':'Область истории чата недоступна.',
    'network_browser_interrupted':'Браузер прервал чтение истории.',
    'network_metadata_save_failed':'Не удалось записать технические сведения о прочитанных сообщениях.',
    'final_backup_failed':'Не удалось подтвердить итоговую резервную копию.',
}


def format_period(period):
    left=period.requested_from.astimezone(ZONE)
    right=period.requested_to.astimezone(ZONE)
    fmt='%d.%m.%Y %H:%M:%S' if left.second or right.second else '%d.%m.%Y %H:%M'
    return f'[{left.strftime(fmt)}, {right.strftime(fmt)}) МСК'


def show_result(result, *, saved=True):
    """Return the visible result, attention color flag, and report availability."""
    normal=(saved and result.status=='incomplete'
            and result.stop_reason in ('coverage_not_confirmed', UPPER_BOUNDARY_UNCONFIRMED)
            and not result.checked and result.read_errors==0 and not result.skipped_cards and not result.backup_failure)
    cancelled=result.status=='cancelled'
    lines=['Чтение завершено' if normal else 'Чтение отменено' if cancelled else 'Чтение остановлено']
    if result.requested is not None:
        lines.append('Выбранный период: '+format_period(result.requested))
    if not normal and not cancelled:
        detail=None
        if result.stop_reason=='network_upper_boundary_not_observed':
            evidence=result.source_details or {}
            if evidence.get('upper_update_code'):
                detail='История изменилась во время чтения. Актуальный конец чата не подтверждён.'
            elif evidence.get('upper_chat_reply_conflict') or (evidence.get('upper_witness_registered') and
                    (not evidence.get('upper_id_matches') or not evidence.get('upper_time_matches'))):
                detail='Последняя порция не совпала с актуальным концом чата.'
            elif not evidence.get('upper_chat_reply_confirmed') and evidence.get('upper_login_end_delta_ms',0)<0:
                detail='MAX не подтвердил актуальный конец чата на момент начала чтения.'
        lines.append((detail or REASONS.get(result.stop_reason,'Сохраните диагностику для разбора причины.'))
                     if saved else 'Не удалось проверить сохранённый результат.')
    if normal:
        lines.append('Прочитано сообщений: '+str(result.messages_read if result.messages_read is not None else 'не подтверждено'))
    elif saved and result.message_counts is not None:
        lines.append('Сохранено сообщений: '+str(sum(result.message_counts.values())))
    if saved and result.categories is not None:
        categories=(('accepted','Принятые'),('clarification','Требуют уточнения'),
                    ('not_included','Не включены в отчёт'),('excluded','Исключённые вручную'))
        for key,label in categories:
            if key!='excluded' or result.categories.get(key):
                lines.append(f'{label}: {result.categories.get(key,0)}')
    if saved:
        counts=result.message_counts if result.message_counts is not None else result.counts
        for key,label in (('inserted','Новых сообщений'),('updated','Изменённых сообщений'),('no_change','Сообщений без изменений')):
            if counts.get(key):
                lines.append(f'{label}: {counts[key]}')
    journal_failed=result.technical_journal_saved is False
    if journal_failed:
        lines.append(journal_warning(result))
    return '\n'.join(lines), not saved or journal_failed or not (normal or cancelled), not normal or journal_failed


def present_result(result, text, *, saved=True):
    return text if result.requested is None and result.status=='success' else show_result(result,saved=saved)[0]
