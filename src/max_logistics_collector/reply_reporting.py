"""Derived reply detail and counts from public Store snapshots, never inference."""
from collections import Counter,deque
from .flight_candidates import parse_candidates,REASONS
from .message_register import message_link,_local,RegisterError

EXTRA_REASONS={
 'linked_without_unique_flight':'Связь подтверждена, но у исходного сообщения нет однозначно установленного рейса',
 'reply_unchecked':'Связь ответа ещё не проверена',
 'reply_failed':'Не удалось завершить проверку связи ответа',
 'reply_conflict':'Противоречивые результаты связи — требуется проверка',
 'reply_cycle':'Цикл в подтверждённой цепочке — требуется проверка',
}
REASONS.update(EXTRA_REASONS)

INCOMPLETE_REPLIES='Ответы проверены не полностью. Повторите проверку в приложении'


def snapshot_relations(store,keys,*,max_nodes=1000):
    if type(max_nodes) is not int or max_nodes<1:raise RegisterError('reply_graph_limit')
    keys=set(keys)
    if len(keys)>max_nodes:raise RegisterError('reply_graph_limit')
    queue=deque(keys);queued=set(keys);records={};observations={};versions={};contexts={};runs={}
    while queue:
        key=queue.popleft()
        if key in records:continue
        if len(records)>=max_nodes:raise RegisterError('reply_graph_limit')
        record=store.get_reply_relation(key);records[key]=record
        observations[key]=store.list_reply_observations(key)
        versions[key]=store.list_reply_versions(key)
        for observation in observations[key]:
            if observation.run_id not in runs:runs[observation.run_id]=store.get_run(observation.run_id)
        if record and record.current and record.current.source:
            source=record.current.source
            if source not in keys:
                contexts[source]=store.get_message(source)
            if source not in queued:queue.append(source);queued.add(source)
    return {'records':records,'observations':observations,'versions':versions,'contexts':contexts,'runs':runs}


def graph(bundle):
    edges={k:r.current.source for k,r in bundle['records'].items()
           if r and r.current and r.current.state=='confirmed' and not r.conflicted}
    roots={};cycles=set()
    for start in edges:
        path=[];current=start
        while current in edges:
            if current in path:
                cycles.update(path);current=None;break
            path.append(current);current=edges[current]
        terminal=bundle['records'].get(current)
        roots[start]=current if terminal and terminal.state=='no_quote_checked' and not terminal.conflicted and terminal.latest and terminal.latest.reading.state=='no_quote_checked' else None
    return edges,roots,cycles


def project_replies(diagnostic,saved,bundle,*,offset,period,terminal_codes):
    from .business_register import business_register
    rows=diagnostic['Сообщения'];by_link={message_link(k):k for k in saved['messages']}
    keys=[by_link[row[7]] for row in rows[1:]]
    number_to_key={row[0]:by_link[row[7]] for row in rows[1:]}
    edges,roots,cycles=graph(bundle)
    records=bundle['records'];all_messages={**saved['messages'],**{k:v for k,v in bundle['contexts'].items() if v is not None}}
    def unique_flight(key):
        record=all_messages.get(key)
        if record is None or record.current_version.text is None:return None
        try:day=_local(record,offset).date()
        except RegisterError:return None
        candidates=parse_candidates(record.current_version.text,day,terminal_codes)
        if len(candidates)==1 and candidates[0].normalized and candidates[0].flight_date and not candidates[0].reasons:
            return candidates[0].normalized
        return None
    def checked(record):
        return bool(record and record.latest and record.latest.reading.state in ('confirmed','no_quote_checked') and not record.conflicted)
    complete=all(checked(records.get(k)) for k in keys) and not cycles and all(r.status!='running' for r in bundle['runs'].values())
    review=[]
    for row in diagnostic['Требуют проверки'][1:]:
        key=number_to_key[row[0]]
        if row[3]=='no_flight_unlinked' and key in edges:
            if unique_flight(edges[key]):continue
            row=(*row[:3],'linked_without_unique_flight',EXTRA_REASONS['linked_without_unique_flight'],row[5])
        review.append(row)
    counts=Counter();states={}
    for number,key in number_to_key.items():
        record=records.get(key)
        if record and record.conflicted:state='conflict';label='Противоречие — требуется проверка';reason='reply_conflict'
        elif record is None or record.latest is None:state='unchecked';label='Не проверено';reason='reply_unchecked'
        elif record.latest.reading.state=='failed':state='failed';label='Не удалось определить; прежняя связь сохранена' if key in edges else 'Не удалось определить';reason='reply_failed'
        elif record.state=='confirmed':state='confirmed';label='Подтверждена';reason=None
        else:state='no_quote_checked';label='Цитата отсутствует; смысловая независимость не установлена';reason=None
        if key in cycles:reason='reply_cycle';label='Цикл — требуется проверка'
        states[key]=label;counts[state]+=1
        if reason:review.append((number,message_link(key),None,reason,REASONS[reason],None))
    diagnostic['Требуют проверки']=[diagnostic['Требуют проверки'][0],*review]
    labels={n:list(dict.fromkeys(r[4] for r in review if r[0]==n)) for n in number_to_key}
    diagnostic['Сообщения']=[rows[0],*(tuple('; '.join(labels[row[0]]) if i==9 else value for i,value in enumerate(row)) for row in rows[1:])]
    diagnostic['Связи']=[('Ссылка на ответ','Состояние','Сохранённый источник','Последнее чтение','Время наблюдения UTC','Происхождение','SHA чтения','Наблюдений связи','Версий связи','Противоречие','Причина отказа','Корневое сообщение')]
    for key in keys:
        r=records.get(key);latest=r.latest if r else None
        diagnostic['Связи'].append((message_link(key),r.state if r else 'unchecked',message_link(r.current.source) if r and r.current and r.current.source else None,
            latest.reading.state if latest else None,latest.observed_at.isoformat() if latest else None,latest.reading.origin if latest else None,
            latest.reading.source_sha if latest else None,len(bundle['observations'].get(key,())),len(bundle['versions'].get(key,())),bool(r and r.conflicted),
            latest.reading.reason if latest else None,message_link(roots[key]) if roots.get(key) else None))
    stats={'reply_checked':sum(checked(records.get(k)) for k in keys),'reply_confirmed':sum(k in edges for k in keys),
           'reply_no_quote':counts['no_quote_checked'],'reply_failed':counts['failed']+counts['conflict'],
           'reply_unchecked':counts['unchecked'],'reply_count_complete':complete,
           'review_entries':len(review),'review_messages':len({r[0] for r in review}),
           'reasons':dict(sorted(Counter(r[3] for r in review).items()))}
    replacements={'Сообщений требуют проверки':stats['review_messages'],'Записей очереди проверки':stats['review_entries'],
        'Связи ответов':'Явные непосредственные связи из Store; отсутствие цитаты не доказывает смысловую независимость'}
    diagnostic['О выгрузке']=[(r[0],replacements.get(r[0],r[1])) for r in diagnostic['О выгрузке'] if not str(r[0]).startswith('Причина: ')]
    diagnostic['О выгрузке'].extend(('Причина: '+REASONS[code],count) for code,count in stats['reasons'].items())
    diagnostic['О выгрузке'].extend((('Проверено связей',stats['reply_checked']),('Подтверждённых связей',stats['reply_confirmed']),
        ('Карточек без цитаты',stats['reply_no_quote']),('Неразрешённых проверок связей',stats['reply_failed']),('Непроверенных связей',stats['reply_unchecked']),
        ('Область подсчёта ответов',f'В проверенном наборе из {len(keys)} сообщений; ответы вне него не проверялись'),
        ('Смысл отсутствия цитаты','Только отсутствие явной ссылки ответа в проверенной карточке, не смысловая независимость'),
        ('Ответы и нарушения','Ответ не создаёт нарушение автоматически; самостоятельное нарушение требует будущей классификации')))
    return diagnostic,stats,{'keys':keys,'messages':all_messages,'edges':edges,'roots':roots,'complete':complete,'states':states,'unique_flight':unique_flight}


def add_business_replies(business,context,*,offset,period):
    edges=context['edges'];roots=context['roots'];keys=context['keys'];messages=context['messages']
    incoming={}
    for key in keys:
        if key in edges:incoming.setdefault(edges[key],[]).append(key)
    inherited=Counter()
    for key in keys:
        current=key;visited={key}
        while current in edges and edges[current] not in visited:
            current=edges[current];visited.add(current);inherited[current]+=1
    def replies_for(key):
        replies=incoming.get(key,[])
        texts=[messages[k].current_version.text for k in replies]
        texts=[text if text is not None else 'Текст ответа недоступен' for text in texts]
        links=[message_link(k) for k in replies]
        def blocks(values):
            return values[0] if len(values)==1 else '\n\n'.join(f'{i}. {value}' for i,value in enumerate(values,1))
        text=blocks(texts) if replies else 'Ответа нет'
        if not context['complete']:
            warning=context.get('incomplete_warning',INCOMPLETE_REPLIES)
            text=text+'\n\n'+warning if replies else warning
        return text,blocks(links) if replies else '—'
    retained=(0,1,2,3,4,5,7)
    business['Сообщения']=[(*(business['Сообщения'][0][i] for i in retained),'Ответы на сообщение','Ссылка на ответ'),
       *(tuple(row[i] for i in retained)+replies_for(key)
         for key,row in zip(keys,business['Сообщения'][1:]))]
    business['Рейсы']=[(*business['Рейсы'][0],'Ответы в проверенном наборе (цепочка)'),
        *(tuple(row)+(inherited[keys[row[0]-1]] if context['complete'] else 'Проверка не завершена',) for row in business['Рейсы'][1:])]
    business['Ответы']=[('Дата исходного сообщения','Автор исходного сообщения','Текст исходного сообщения','Ссылка на исходное сообщение','Номер рейса',
       'Дата ответа','Время ответа','Автор ответа','Текст ответа','Ссылка на ответ','Корневой рейс (подтверждённая цепочка)','Область исходного сообщения')]
    for key in keys:
        if key not in edges:continue
        target=edges[key];source=messages.get(target);reply=messages[key].current_version
        source_day=None;label='Вне проверенного набора; дата не установлена'
        if source:
            try:
                local=_local(source,offset);source_day=local.date()
                label='Вне периода' if not period.requested_from<=local<period.requested_to else 'В проверенном наборе' if target in keys else 'Вне проверенного набора'
            except RegisterError:pass
        local=_local(messages[key],offset)
        business['Ответы'].append((source_day,source.current_version.author_name if source else None,source.current_version.text if source else 'Контекст не получен; недоступность не означает удаление',
            message_link(target),context['unique_flight'](target),local.date(),local.time().replace(tzinfo=None),reply.author_name,reply.text,message_link(key),
            context['unique_flight'](roots[key]) if roots.get(key) else None,label))
    business['О выгрузке']=[('Сообщений с завершённой проверкой связи' if r[0]=='Проверено связей' else r[0],
        'Классификация нарушений, редактор и регулярные отчёты; связи ограничены проверенным набором' if r[0]=='Не реализовано' else
        f'Наличие ответов оценивается в пределах выбранного набора из {len(keys)} сообщений; ответы вне него не проверялись' if r[0]=='Область подсчёта ответов' else r[1]) for r in business['О выгрузке']]
    business['О выгрузке'].append(('Повторная проверка в приложении','Кнопка повторной проверки в приложении пока не реализована и недоступна'))
    return business
