"""Versioned catalog state and membership periods. No business parser exceptions."""
from copy import deepcopy
from datetime import date
from uuid import UUID,uuid4,uuid5,NAMESPACE_URL
from hashlib import sha256
import json,re
from ..terminal_catalog import CatalogError
from .directory import _text,country_key,_json
from .models import _utc,_utc_text


def _code(value):return _text(value,'Укажите код.',64).upper()

def _terminal_code(value):
    value=_text(value,'Укажите код терминала.')
    if re.fullmatch(r'(?:[A-Za-z]{3}|[A-Za-z][0-9]{2})',value,re.ASCII) is None:
        raise CatalogError('Код терминала: AAA или A00.')
    return value.upper()


def _date(value):
    if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:raise CatalogError('Неверная дата.')
    return value


def _foundation(store,import_id,addition_id):
    from .directory import legacy_snapshot,hierarchy
    for table,value in (('terminal_imports',import_id),('directory_operations',addition_id)):
        if value is not None and (type(value) is not int or not store._connection.execute('SELECT 1 FROM '+table+' WHERE id=?',(value,)).fetchone()):raise CatalogError('Неизвестное историческое основание структуры.')
    old=legacy_snapshot(store,import_id=import_id,addition_id=addition_id)
    s=dict(countries={},regions={},divisions={},terminals={})
    for c in old['countries']:s['countries']['legacy:'+str(c['id'])]=dict(code=None,name=c['name'])
    for code,name in old['regions'].items():s['regions'][code]=dict(code=code,name=name,country_ref=None)
    for code,row in old['divisions'].items():s['divisions'][code]=dict(code=code,name=row['name'],region_code=row['region_code'])
    for row in old['entries']:
        country=next((k for k,c in s['countries'].items() if country_key(c['name'])==country_key(row['country'])),None) if row['country'] else None
        s['terminals'][row['code']]=dict(code=row['code'],name=row['name'],country_ref=country,source=row['source'],
            periods=[dict(id=1,start=None,end=None,organization_state=row['organization_state'],region_code=row['region_code'],division_code=row['division_code'])],
            legacy_effective_from=row['effective_from'])
        if row['source']=='manual':
            regions,divisions=hierarchy(store,row['source_import_id'])
            operation=next(e for e in old['operations'] if e['request']['code']==row['code'])
            s['terminals'][row['code']]['legacy_basis']=dict(source_import_id=row['source_import_id'],operation=deepcopy(operation),
                regions={key:dict(code=key,name=name,country_ref=None) for key,name in regions.items()},
                divisions={key:dict(code=key,**value) for key,value in divisions.items()})
            s['terminals'][row['code']]['periods'][0]['legacy_basis']=True
    return s


def _period_context(state,terminal,period):
    """Only migrated v9 periods retain that version's independent geography contract."""
    if not period.get('legacy_basis'):return state
    legacy=terminal.get('legacy_basis')
    if terminal['source']!='manual' or not isinstance(legacy,dict):raise CatalogError('Отсутствует историческое основание карточки.')
    return dict(state,regions=legacy['regions'],divisions=legacy['divisions'])


def _country(s,entity):
    code=_code(entity['code']);name=_text(entity['name'],'Укажите название страны.',200)
    if not re.fullmatch('[A-Z]{2}',code):raise CatalogError('Код страны: две латинские буквы, например BY.')
    by_name=next((k for k,v in s['countries'].items() if country_key(v['name'])==country_key(name)),None)
    if any(s['countries'][key].get('archived',False) for key in {code,by_name} if key in s['countries']):
        raise CatalogError('Страна в архиве. Сначала выполните явное восстановление.')
    if code in s['countries']:
        if any(s['countries'][code][key]!=value for key,value in dict(code=code,name=name).items()):raise CatalogError('Конфликт кода страны '+code)
        return code
    previous={}
    if by_name:
        if s['countries'][by_name]['code'] is not None:raise CatalogError('Название страны уже связано с другим кодом.')
        previous=s['countries'].pop(by_name)
        for row in (*s['regions'].values(),*s['terminals'].values()):
            if row['country_ref']==by_name:row['country_ref']=code
        for terminal in s['terminals'].values():
            for period in terminal['periods']:
                if period.get('country_ref')==by_name:period['country_ref']=code
    s['countries'][code]=dict(previous,code=code,name=name);return code


def _entity(s,kind,entity):
    if kind=='country':return _country(s,entity)
    code=_code(entity['code']);name=_text(entity['name'],'Укажите название.')
    if kind=='region':
        parent=entity['country_ref']
        if parent not in s['countries']:raise CatalogError('Выберите страну региона.')
        if s['countries'][parent].get('archived',False):raise CatalogError('Страна региона в архиве. Сначала восстановите её.')
        value=dict(code=code,name=name,country_ref=parent);target=s['regions']
    elif kind=='division':
        parent=entity['region_code']
        if parent not in s['regions']:raise CatalogError('Выберите регион дивизиона.')
        if s['regions'][parent].get('archived',False):raise CatalogError('Регион дивизиона в архиве. Сначала восстановите его.')
        value=dict(code=code,name=name,region_code=parent);target=s['divisions']
    else:raise CatalogError('Неизвестная сущность.')
    if code in target:
        prior=target[code]
        if prior.get('archived',False):raise CatalogError('Запись '+code+' в архиве. Сначала выполните явное восстановление.')
        # Initial confirmation can fill an absent country, never change a known parent/name.
        if kind=='region' and prior['name']==name and prior['country_ref'] is None:target[code]=dict(prior,**value)
        elif any(prior[key]!=v for key,v in value.items()):raise CatalogError('Конфликт '+{'region':'региона','division':'дивизиона'}[kind]+' '+code)
    else:target[code]=value
    return code


def _assignment(s,country,state,region,division):
    if state=='unknown':
        if region is not None or division is not None:raise CatalogError('Неизвестная принадлежность не содержит региона/дивизиона.')
    else:
        if state not in ('region_direct','division') or region not in s['regions']:raise CatalogError('Выберите существующий регион.')
        parent=s['regions'][region]['country_ref']
        if country is not None and parent is not None and country!=parent:raise CatalogError('Регион относится к другой стране.')
        if state=='region_direct' and division is not None:raise CatalogError('Прямой регион не содержит дивизиона.')
        if state=='division' and (division not in s['divisions'] or s['divisions'][division]['region_code']!=region):raise CatalogError('Дивизион относится к другому региону.')
    return dict(organization_state=state,region_code=region,division_code=division)


def _period_at(terminal,day):
    if isinstance(day,date):day=day.isoformat()
    return next((p for p in terminal['periods'] if (p['start'] is None or day>=p['start']) and (p['end'] is None or day<p['end'])),None)


def _period_country(terminal, period):
    return period.get('country_ref', terminal.get('base_country_ref', terminal['country_ref']))


def _add(s,req):
    for kind in ('country','region','division'):
        for entity in req.get('drafts',{}).get(kind,[]):_entity(s,kind,entity)
    code=_terminal_code(req['code']);name=_text(req['name'],'Укажите название терминала.')
    if code in s['terminals']:raise CatalogError('Терминал с кодом '+code+' уже существует.')
    country=req['country_ref']
    if country not in s['countries']:raise CatalogError('Выберите страну.')
    a=_assignment(s,country,req['organization_state'],req['region_code'],req['division_code'])
    from .directory_editor import active_assignment
    active_assignment(s,country,a)
    s['terminals'][code]=dict(code=code,name=name,country_ref=country,source='manual',legacy_effective_from=None,
        periods=[dict(id=1,start=None,end=None,**a)])
    return dict(code=code,entities_created={k:len(req.get('drafts',{}).get(k,[])) for k in ('country','region','division')})


def _change(s,req):
    t=s['terminals'][req['code']]
    if t.get('archived',False):raise CatalogError('Сначала восстановите терминал из архива.')
    selected=next((p for p in t['periods'] if p['id']==req.get('period_id')),t['periods'][-1])
    country=req.get('country_ref',_period_country(t,selected))
    a=_assignment(s,country,req['organization_state'],req['region_code'],req['division_code'])
    from .directory_editor import active_assignment
    active_assignment(s,country,a)
    if 'country_ref' in req:a['country_ref']=country
    mode=req['mode'];periods=t['periods']
    if mode=='establish':
        if a['organization_state']=='unknown':raise CatalogError('Первая устанавливаемая принадлежность должна быть подтверждена.')
        if any(p['organization_state']!='unknown' for p in periods):raise CatalogError('Первая принадлежность уже установлена.')
        t['periods']=[dict(id=1,start=None,end=None,**a)]
    elif mode=='correct':
        target=next((p for p in periods if p['id']==req['period_id']),None)
        if target is None:raise CatalogError('Период исправления не найден.')
        target.pop('legacy_basis',None);target.update(a)
    elif mode=='transfer':
        start=_date(req['from_date']);last=periods[-1]
        if all(p['organization_state']=='unknown' for p in periods):raise CatalogError('Сначала установите первую принадлежность.')
        if last['start'] is not None and start<=last['start']:raise CatalogError('Дата перевода должна следовать за началом последнего периода.')
        last['end']=start;periods.append(dict(id=max(p['id'] for p in periods)+1,start=start,end=None,**a))
    else:raise CatalogError('Неизвестный режим изменения принадлежности.')
    return dict(code=req['code'],mode=mode)


def _baseline(s,req):
    result=dict(added=[],matched=[],established=[],conflicts=[],russian_assigned=[])
    def attempt(action):
        before=deepcopy(s)
        try:action();return True
        except (CatalogError,KeyError) as error:
            s.clear();s.update(before);result['conflicts'].append(str(error));return False
    attempt(lambda:_country(s,dict(code='RU',name='Россия')))
    for code in req['russian_codes']:
        def russian():
            t=s['terminals'][code]
            if t['source']!='import':raise CatalogError('RU применяется только к исходному импорту: '+code)
            if t['country_ref'] not in (None,'RU'):raise CatalogError('Конфликт страны исходного терминала '+code)
            t['country_ref']='RU'
            for period in t['periods']:
                region=period['region_code']
                if region:
                    r=s['regions'][region];_entity(s,'region',dict(code=region,name=r['name'],country_ref='RU'))
        if attempt(russian):result['russian_assigned'].append(code)
    seen=set()
    for group in req['bundle']['groups']:
        country=group['country']['code'];region=group['region']['code']
        ready=attempt(lambda:_country(s,group['country']))
        ready=attempt(lambda:_entity(s,'region',dict(**group['region'],country_ref=country))) and ready
        for row in group['terminals']:
            code=_terminal_code(row['code'])
            if code in seen:result['conflicts'].append('Повтор кода в наборе '+code);continue
            seen.add(code)
            def terminal():
                if not ready:raise CatalogError('Не подтверждена страна/регион для '+code)
                desired=_assignment(s,country,'region_direct',region,None)
                if code not in s['terminals']:
                    _add(s,dict(code=code,name=row['name'],country_ref=country,**desired));s['terminals'][code]['source']='confirmed_bundle'
                    result['added'].append(code)
                else:
                    t=s['terminals'][code]
                    if t['name']!=row['name'] or t['country_ref'] not in (None,country):raise CatalogError('Конфликт терминала '+code)
                    t['country_ref']=country
                    if all(p['organization_state']=='unknown' for p in t['periods']):
                        _change(s,dict(code=code,mode='establish',**desired));result['established'].append(code)
                    elif len(t['periods'])!=1 or any(t['periods'][0][key]!=value for key,value in desired.items()):raise CatalogError('Конфликт принадлежности '+code)
                    result['matched'].append(code)
            attempt(terminal)
    return result


def _transition(store,before,req):
    kind=req['kind'];s=deepcopy(before)
    if kind=='initialize':
        if before is not None:raise CatalogError('Повторная инициализация.')
        return _foundation(store,req['import_id'],req['addition_id']),dict(initialized=True)
    if kind=='add_terminal':receipt=_add(s,req)
    elif kind=='membership':
        _text(req['reason'],'Укажите причину изменения.',255);receipt=_change(s,req)
    elif kind=='directory_edit':
        from .directory_editor import transition
        receipt=transition(s,req)
    elif kind=='baseline':
        receipt=_baseline(s,req)
        if receipt['conflicts']:raise CatalogError('; '.join(receipt['conflicts']))
    elif kind=='import_snapshot':
        from .directory import legacy_at
        if type(req['import_id']) is not int or not store._connection.execute('SELECT 1 FROM terminal_imports WHERE id=?',(req['import_id'],)).fetchone():raise CatalogError('Неизвестный импорт структуры.')
        changed={r[0] for r in store._connection.execute('SELECT code FROM terminal_versions WHERE import_id=?',(req['import_id'],))} if req.get('only_changed') else None
        for row in legacy_at(store,req['import_id']):
            if changed is not None and row['code'] not in changed:continue
            code=row['code'];r=row['region_code'];div=row['division_code']
            if r in s['regions'] and s['regions'][r]['name']!=row['region']:raise CatalogError('Изменение имени региона требует отдельного исправления.')
            s['regions'].setdefault(r,dict(code=r,name=row['region'],country_ref=None))
            if div:
                value=dict(code=div,name=row['division'],region_code=r)
                if div in s['divisions'] and any(s['divisions'][div][key]!=v for key,v in value.items()):raise CatalogError('Изменение дивизиона требует явного режима.')
                s['divisions'].setdefault(div,value)
            assignment=_assignment(s,None,'division' if div else 'region_direct',r,div)
            if code not in s['terminals']:
                s['terminals'][code]=dict(code=code,name=row['name'],country_ref=None,source='import',legacy_effective_from=None,periods=[dict(id=1,start=None,end=None,**assignment)])
            else:
                t=s['terminals'][code]
                if t['source']!='import':raise CatalogError('Импорт пересекается с ручным/согласованным терминалом '+code)
                if t.get('name_edited',False) and t['name']!=row['name']:raise CatalogError('Импорт не перезаписывает вручную исправленное название терминала '+code)
                if any(t['periods'][-1][key]!=value for key,value in assignment.items()):raise CatalogError('Изменение принадлежности требует явного режима и причины.')
                t['name']=row['name']
        receipt=dict(import_id=req['import_id'])
    else:raise CatalogError('Неизвестная операция справочника.')
    _validate_state(s);return s,receipt


def _validate_state(s):
    if set(s)!=set(('countries','regions','divisions','terminals')):raise CatalogError('Неверная структура каталога.')
    for rows in s.values():
        for row in rows.values():
            if 'archived' in row and type(row['archived']) is not bool:raise CatalogError('Неверный признак архива.')
            if 'name_edited' in row and type(row['name_edited']) is not bool:raise CatalogError('Неверное основание исправления названия.')
    names=set()
    for key,c in s['countries'].items():
        _text(c['name'],'country',200)
        if country_key(c['name']) in names:raise CatalogError('Повтор страны.')
        names.add(country_key(c['name']))
        if c['code'] is not None and (key!=c['code'] or not re.fullmatch('[A-Z]{2}',key)):raise CatalogError('Неверный код страны.')
    for key,r in s['regions'].items():
        if key!=_code(r['code']) or (r['country_ref'] is not None and r['country_ref'] not in s['countries']):raise CatalogError('Неверный регион.')
        _text(r['name'],'region')
    for key,d in s['divisions'].items():
        if key!=_code(d['code']) or d['region_code'] not in s['regions']:raise CatalogError('Неверный дивизион.')
        _text(d['name'],'division')
    for key,t in s['terminals'].items():
        if key!=_terminal_code(t['code']) or (t['country_ref'] is not None and t['country_ref'] not in s['countries']):raise CatalogError('Неверный терминал.')
        _text(t['name'],'terminal');periods=t['periods']
        if not periods or periods[0]['start'] is not None or periods[-1]['end'] is not None:raise CatalogError('Разрыв исторических периодов.')
        for i,p in enumerate(periods):
            if p['id']!=i+1 or (i and p['start']!=periods[i-1]['end']):raise CatalogError('Неверный порядок периодов.')
            for bound in ('start','end'):
                if p[bound] is not None:_date(p[bound])
            if p['start'] is not None and p['end'] is not None and p['start']>=p['end']:raise CatalogError('Пустой исторический период.')
            if 'legacy_basis' in p and type(p['legacy_basis']) is not bool:raise CatalogError('Неверная отметка исторического основания.')
            context=_period_context(s,t,p)
            country=_period_country(t,p)
            if country is not None and country not in s['countries']:raise CatalogError('Неизвестная страна периода.')
            _assignment(context,country,p['organization_state'],p['region_code'],p['division_code'])


def _history_value(state, kind, code):
    if state is None:
        return None
    group = {'terminal':'terminals','region':'regions','division':'divisions','country':'countries'}[kind]
    row = state[group].get(code)
    if row is None:
        return None

    def label(group, key, context=state):
        return context[group].get(key, {}).get('name', key)

    value = dict(name=row['name'], archived=row.get('archived', False))
    if kind == 'region':
        value['country'] = label('countries', row.get('country_ref'))
    if kind == 'division':
        value['region'] = label('regions', row.get('region_code'))
    if kind == 'terminal':
        value['country'] = label('countries', row.get('country_ref'))
        value['periods'] = []
        for period in row['periods']:
            context = _period_context(state, row, period)
            value['periods'].append(dict(start=period['start'], end=period['end'],
                country=label('countries', _period_country(row, period), context),
                region=label('regions', period['region_code'], context),
                division=label('divisions', period['division_code'], context),
                organization=period['organization_state']))
    return value


def state_at(store,revision=None,*,display_history=False):
    sql='SELECT * FROM catalog_structure_events'+(' WHERE id<=?' if revision is not None else '')+' ORDER BY id'
    rows=store._connection.execute(sql,() if revision is None else (revision,)).fetchall()
    state=None;events=[]
    for pos,row in enumerate(rows,1):
        oid,key,stamp,actor,raw,before_raw,after_raw,receipt_raw=row
        try:
            if oid!=pos or str(UUID(key))!=key or _utc_text(_utc(stamp))!=stamp:raise ValueError()
            _text(actor,'actor',200);req=json.loads(raw);before=json.loads(before_raw)
            if _json(before)!=_json(state):raise ValueError()
            after,receipt=_transition(store,state,req)
            _validate_state(after)
            persisted=json.loads(after_raw);_validate_state(persisted)
            if _json(after)!=_json(persisted) or _json(receipt)!=_json(json.loads(receipt_raw)):raise ValueError()
        except (ValueError,KeyError,TypeError,AttributeError) as error:
            raise CatalogError('Повреждена история структуры справочника.') from error
        event = dict(id=oid, operation_key=key, recorded_at=stamp, actor=actor, request=req, receipt=receipt)
        if display_history and req['kind'] in ('add_terminal','membership','directory_edit'):
            kind, code = req.get('entity_kind','terminal'), req['code']
            event['display_change'] = (
                _history_value(before, kind, code), _history_value(after, kind, code)
            )
        state = after
        events.append(event)
    if state is None:raise CatalogError('Справочник v10 не инициализирован.')
    if revision is not None and (type(revision) is not int or revision!=len(events)):raise CatalogError('Неизвестная версия структуры.')
    return state,events


def _append(store,req,operation_key,actor='local-user',initial=False,expected_revision=None):
    _text(actor,'actor',200)
    try:
        if not isinstance(operation_key,str) or str(UUID(operation_key))!=operation_key:raise ValueError()
    except (ValueError,AttributeError) as error:raise CatalogError('Некорректный ключ запроса.') from error
    found=store._connection.execute('SELECT id,actor,request_json,receipt_json FROM catalog_structure_events WHERE operation_key=?',(operation_key,)).fetchone()
    if found:
        if (found[1],found[2])!=(actor,_json(req)):raise CatalogError('Ключ запроса уже использован с другими данными.')
        return dict(json.loads(found[3]),revision=found[0],replayed=True)
    if store._connection.execute("SELECT 1 FROM runs WHERE status='running'").fetchone():raise CatalogError('Сначала завершите активный запуск.')
    before=None if initial else state_at(store)[0]
    if expected_revision is not None and (type(expected_revision) is not int or
            expected_revision!=store._connection.execute('SELECT COUNT(*) FROM catalog_structure_events').fetchone()[0]):
        raise CatalogError('Справочник изменился. Закройте диалог и откройте его заново.')
    after,receipt=_transition(store,before,req);_validate_state(after)
    oid=store._connection.execute('SELECT COALESCE(MAX(id),0)+1 FROM catalog_structure_events').fetchone()[0]
    store._connection.execute('INSERT INTO catalog_structure_events VALUES(?,?,?,?,?,?,?,?)',
        (oid,operation_key,_utc_text(store._service_time()),actor,_json(req),_json(before),_json(after),_json(receipt)))
    state_at(store)
    return dict(receipt,revision=oid,replayed=False)


def initialize(store):
    req=dict(kind='initialize',import_id=store._connection.execute('SELECT MAX(id) FROM terminal_imports').fetchone()[0],addition_id=store._connection.execute('SELECT MAX(id) FROM directory_operations').fetchone()[0])
    return _append(store,req,str(uuid4()),initial=True)


def add_terminal(store,*,operation_key,code,name,country_ref,organization_state='unknown',region_code=None,division_code=None,drafts=None,actor='local-user'):
    req=dict(kind='add_terminal',code=_terminal_code(code),name=_text(name,'Укажите название терминала.'),country_ref=country_ref,organization_state=organization_state,region_code=region_code,division_code=division_code,drafts=drafts or {})
    with store._write():return _append(store,req,operation_key,actor)


def change_membership(store,*,operation_key,code,mode,organization_state,region_code=None,division_code=None,reason,period_id=None,from_date=None,actor='local-user',country_ref=None,expected_revision=None):
    req=dict(kind='membership',code=_terminal_code(code),mode=mode,organization_state=organization_state,region_code=region_code,division_code=division_code,reason=_text(reason,'Укажите причину.',255),period_id=period_id,from_date=from_date)
    if country_ref is not None:req['country_ref']=country_ref
    with store._write():return _append(store,req,operation_key,actor,expected_revision=expected_revision)


def record_import(store,import_id):return _append(store,dict(kind='import_snapshot',import_id=import_id,only_changed=True),str(uuid4()))


def baseline_plan(store,bundle):
    state,events=state_at(store)
    first=store._connection.execute('SELECT MIN(id) FROM terminal_imports').fetchone()[0]
    codes=[r[0] for r in store._connection.execute('SELECT code FROM terminal_versions WHERE import_id=? ORDER BY code',(first,))]
    req=dict(kind='baseline',bundle=bundle,russian_codes=codes)
    trial=deepcopy(state);receipt=_baseline(trial,req)
    try:_validate_state(trial)
    except (CatalogError,KeyError,TypeError) as error:receipt['conflicts'].append('Итоговая проверка структуры: '+str(error))
    digest=sha256(_json(dict(base=len(events),request=req,receipt=receipt)).encode('utf8')).hexdigest()
    return dict(base=len(events),request=req,receipt=receipt,digest=digest)


def apply_baseline(store,plan,confirmation):
    if confirmation!=plan.get('digest'):raise CatalogError('Требуется явное подтверждение плана.')
    op=str(uuid5(NAMESPACE_URL,'catalog-baseline:'+_json(plan['request'])))
    with store._write():
        found=store._connection.execute('SELECT 1 FROM catalog_structure_events WHERE operation_key=?',(op,)).fetchone()
        if found:return _append(store,plan['request'],op)
        current=baseline_plan(store,plan['request']['bundle'])
        if current!=plan:raise CatalogError('Справочник изменился; повторите сверку.')
        if plan['receipt']['conflicts']:raise CatalogError('; '.join(plan['receipt']['conflicts']))
        return _append(store,plan['request'],op)


def snapshot(store):
    state,events=state_at(store,display_history=True);entries=[]
    for code,t in sorted(state['terminals'].items()):
        p=t['periods'][-1];context=_period_context(state,t,p)
        r=context['regions'].get(p['region_code']);d=context['divisions'].get(p['division_code']);country=_period_country(t,p);c=state['countries'].get(country)
        entries.append(dict(code=code,name=t['name'],country=c['name'] if c else None,country_code=c['code'] if c else None,country_ref=country,base_country_ref=t['country_ref'],archived=t.get('archived',False),
            organization_state=p['organization_state'],region_code=p['region_code'],region=r['name'] if r else None,division_code=p['division_code'],division=d['name'] if d else None,effective_from=p['start'],
            source=t['source'],periods=deepcopy(t['periods']),legacy_effective_from=t['legacy_effective_from'],legacy_basis=deepcopy(t.get('legacy_basis')),history=[e for e in events if (e['request'].get('code')==code and e['request'].get('entity_kind','terminal')=='terminal') or e['request']['kind'] in ('initialize','baseline','import_snapshot')]))
    return dict(entries=tuple(entries),countries=tuple(dict(ref=k,**v) for k,v in sorted(state['countries'].items())),
        regions=deepcopy(state['regions']),divisions=deepcopy(state['divisions']),operations=events,revision=len(events))
