"""Explain bounded history observations without asserting automatic coverage."""
from datetime import datetime
from .max_browser import parse_offset


def assess_reply_context(context,report):
    anchors=sorted(set(report.get('first_anchor_passes',[])))==[1,2]
    anchors=anchors and len(report.get('passes',[]))==2 and all(p.get('stop')=='user_first_message_anchor_reached' for p in report['passes'])
    accepted=report.get('sets_equal') is True
    one=report.get('planned_passes')==1
    if one:
        full_passes=[p for p in report.get('passes',[]) if p.get('scope','full_frozen_period')=='full_frozen_period']
        anchors=len(full_passes)==1 and full_passes[0].get('stop')=='user_first_message_anchor_reached'
        accepted=report.get('continuity_proven') is True and report.get('upper_boundary_proven') is True
    targets_known=all(source in context.get('messages',{}) for source in context.get('edges',{}).values())
    context['complete']=bool(context['complete'] and targets_known and accepted and anchors and report.get('status')=='finished_bounded_unknown' and report.get('reopen_verified') is True)
    if report.get('status')=='stopped':reason='обход или обработка остановлены из-за технической ошибки'
    elif one and not accepted:reason="не подтверждены границы и непрерывный охват истории"
    elif not anchors:reason='начало чата не достигнуто в обоих проходах'
    elif not accepted:reason='перечни сообщений двух проходов не совпали'
    elif not targets_known:reason='исходные сообщения некоторых цитат не вошли в сохранённую историю'
    else:reason='не завершена проверка отдельных цитат'
    context['incomplete_warning']='Ответы проверены не полностью: '+reason+'.'


def annotate_history(business,report):
    rows=business['Сообщения'][1:]
    times=[datetime.combine(row[1],row[2]).replace(tzinfo=parse_offset('+03:00')) for row in rows]
    cutoff=datetime.fromisoformat(report['cutoff']).astimezone(parse_offset('+03:00')).isoformat()
    replacements={
      'Начало периода сообщений (включительно)':min(times).isoformat() if times else 'Не установлено',
      'Конец периода сообщений (исключительно)':cutoff,
      'Границы ручной приёмки':'Ручная сверка всего набора и авторов не выполнялась; отдельно согласовано допущение по совпадению ID двух проходов',
    }
    business['О выгрузке']=[(r[0],replacements.get(r[0],r[1])) for r in business['О выгрузке'] if r[0]!='Повторная проверка в приложении']
    business['О выгрузке'].extend([
      ('Временная граница текущей проверки (исключительно)',cutoff),
      ('Точность границы','Начало минуты запуска; сообщения этой минуты и позднее относятся к следующей проверке'),
      ('Фактический диапазон сохранённых сообщений',min(times).isoformat()+' — '+max(times).isoformat() if times else 'Сообщения не получены'),
      ('Сравнение проходов','Перечни полных ID совпали; по согласованному правилу принимаем отсутствие пропусков как рабочее допущение' if report.get('sets_equal') is True else 'Совпадение полных перечней ID не подтверждено'),
      ('Начало истории','Предоставленное пользователем первое сообщение подтверждено свежими ссылками в обоих проходах' if sorted(set(report.get('first_anchor_passes',[])))==[1,2] else 'Не подтверждено в обоих проходах'),
      ('Автоматическое доказательство непрерывности','Интерфейс не предоставляет проверенный контракт полного перечисления сообщений'),
      ('Смысл отметки «Ответа нет»','«Ответа нет» означает, что на момент окончания текущей проверки ответ не найден. Ответы, появившиеся позднее, будут учтены при следующей проверке.'),
      ('Состояние текущего сбора','Остановлен с сохранением промежуточных данных' if report.get('status')=='stopped' else 'Два обхода выполнены; ограничения доказательств перечислены выше'),
    ])


    if report.get('planned_passes')==1:
        full_passes=[p for p in report.get('passes',[]) if p.get('scope','full_frozen_period')=='full_frozen_period']
        replace_one={
          "Сравнение проходов":"Выполнен один проход. Дополнительный обход не выполнялся только ради проверки дублей.",
          "Границы ручной приёмки":"Ручная сверка нового собранного набора пользователем не выполнялась",
          "Начало истории":("Первое сообщение подтверждено собственной свежей ссылкой в текущем проходе" if any(p.get('scope','full_frozen_period')=='full_frozen_period' and p.get('stop')=='user_first_message_anchor_reached' for p in report.get('passes',[])) else "Не подтверждено в текущем проходе"),
          "Состояние текущего сбора":("Остановлен с сохранением промежуточных данных" if report.get('status')=='stopped' else "Один проход выполнен; незавершённые проверки и ограничения перечислены выше")
        }
        if not full_passes:replace_one['Сравнение проходов']='Обход исходного периода не завершён.'
        elif report.get('resume'):replace_one['Сравнение проходов']='После добора ранней истории выполнен один обход исходного периода. Два полных независимых перечня не сравнивались.'
        sheet="О выгрузке"
        business[sheet]=[(row[0],replace_one.get(row[0],row[1])) for row in business[sheet]]
