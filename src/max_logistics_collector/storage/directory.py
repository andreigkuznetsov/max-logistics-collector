"""Add-only terminal directory. Countries are geography, not organization parents."""
from datetime import date
from uuid import UUID
import json
import re
import unicodedata
from ..terminal_catalog import CatalogError
from .models import _utc, _utc_text

_CURRENT = object()
FIELDS = ('code','name','country','organization_state','region_code','division_code','effective_from')


def _json(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))


def _text(value,label,limit=255):
    if not isinstance(value,str) or not value.strip() or len(value.strip())>limit or any(ord(c)<32 for c in value):
        raise CatalogError(label)
    return value.strip()


def country_key(name):
    return unicodedata.normalize('NFC',name).casefold()


def request(code,name,country,organization_state='unknown',region_code=None,division_code=None,effective_from=None):
    code=_text(code,'Укажите код терминала.')
    if re.fullmatch(r'(?:[A-Za-z]{3}|[A-Za-z][0-9]{2})',code,re.ASCII) is None:
        raise CatalogError('Код: три латинские буквы или латинская буква и две цифры.')
    name=_text(name,'Укажите название терминала.')
    country=_text(country,'Укажите страну.',200)
    if organization_state not in ('unknown','region_direct','division'):
        raise CatalogError('Выберите состояние организационной принадлежности.')
    if organization_state=='unknown':
        if any(v is not None for v in (region_code,division_code,effective_from)):
            raise CatalogError('Неизвестная принадлежность не содержит региона, дивизиона или даты.')
    else:
        region_code=_text(region_code,'Выберите существующий регион.')
        if organization_state=='division':
            division_code=_text(division_code,'Выберите существующий дивизион.')
        elif division_code is not None:
            raise CatalogError('Прямое вхождение в регион не содержит дивизиона.')
        if effective_from is not None:
            try:
                if not isinstance(effective_from,str) or date.fromisoformat(effective_from).isoformat()!=effective_from:
                    raise ValueError()
            except ValueError as error:
                raise CatalogError('Укажите подтверждённую дату начала действия в формате ГГГГ-ММ-ДД.') from error
    return dict(zip(FIELDS,(code.upper(),name,country,organization_state,region_code,division_code,effective_from)))


def enabled(store):
    return store._connection.execute('PRAGMA user_version').fetchone()[0] in (9,10,11)


def legacy_at(store,import_id=_CURRENT):
    if store._connection.execute('PRAGMA user_version').fetchone()[0]<3:return ()
    if import_id is _CURRENT:
        import_id=store._connection.execute('SELECT MAX(id) FROM terminal_imports').fetchone()[0]
    sql=('SELECT code,name,region_code,region,division_code,division FROM terminal_versions v '
         'WHERE import_id<=? AND revision=(SELECT MAX(revision) FROM terminal_versions '
         'WHERE code=v.code AND import_id<=?) ORDER BY code')
    keys=('code','name','region_code','region','division_code','division')
    return tuple(dict(zip(keys,row)) for row in store._connection.execute(sql,(import_id,import_id)))


def hierarchy(store,import_id=_CURRENT):
    regions={};divisions={}
    for row in legacy_at(store,import_id):
        regions[row['region_code']]=row['region']
        if row['division_code'] is not None:
            divisions[row['division_code']]=dict(name=row['division'],region_code=row['region_code'])
    return regions,divisions


def _hierarchy_check(store,req,import_id):
    regions,divisions=hierarchy(store,import_id)
    if req['organization_state']!='unknown':
        if req['region_code'] not in regions:
            raise CatalogError('Регион отсутствует в существующем справочнике.')
        if req['organization_state']=='division' and (req['division_code'] not in divisions or
                divisions[req['division_code']]['region_code']!=req['region_code']):
            raise CatalogError('Дивизион не принадлежит выбранному региону.')
    return regions,divisions


def known_codes(store,import_id=_CURRENT,addition_id=_CURRENT,structure_revision=_CURRENT):
    if store._connection.execute('PRAGMA user_version').fetchone()[0]<3:return frozenset()
    if import_id is _CURRENT:
        import_id=store._connection.execute('SELECT MAX(id) FROM terminal_imports').fetchone()[0]
    codes={r[0] for r in store._connection.execute('SELECT DISTINCT code FROM terminal_versions WHERE import_id<=?',(import_id,))}
    if enabled(store):
        if addition_id is _CURRENT:
            addition_id=store._connection.execute('SELECT MAX(id) FROM directory_operations').fetchone()[0]
        codes.update(r[0] for r in store._connection.execute('SELECT code FROM directory_terminals WHERE operation_id<=?',(addition_id,)))
    if store._connection.execute('PRAGMA user_version').fetchone()[0] in (10,11) and structure_revision is not None:
        from .structure import state_at
        revision=None if structure_revision is _CURRENT else structure_revision
        codes.update(state_at(store,revision)[0]['terminals'])
    return frozenset(codes)


def legacy_snapshot(store,*,import_id=_CURRENT,addition_id=_CURRENT):
    entries=[]
    for row in legacy_at(store,import_id):
        entries.append(dict(row,country=None,organization_state='division' if row['division_code'] else 'region_direct',
                            effective_from=None,source='import'))
    countries=();operations=()
    if addition_id is _CURRENT and enabled(store):addition_id=store._connection.execute('SELECT MAX(id) FROM directory_operations').fetchone()[0]
    if enabled(store):
        countries=tuple(dict(id=r[0],name=r[1]) for r in store._connection.execute('SELECT id,name FROM directory_countries ORDER BY name_key'))
        sql=('SELECT t.code,t.name,c.name,t.organization_state,t.region_code,t.division_code,t.effective_from,o.source_import_id '
             'FROM directory_terminals t JOIN directory_countries c ON c.id=t.country_id '
             'JOIN directory_operations o ON o.id=t.operation_id WHERE o.id<=? ORDER BY t.code')
        for code,name,country,state,region,division,effective,row_import_id in store._connection.execute(sql,(addition_id,)):
            regions,divisions=hierarchy(store,row_import_id)
            entries.append(dict(code=code,name=name,country=country,organization_state=state,
                region_code=region,region=regions.get(region),division_code=division,
                division=divisions.get(division,{}).get('name'),effective_from=effective,source='manual',source_import_id=row_import_id))
        operations=tuple(dict(id=r[0],operation_key=r[1],recorded_at=r[2],actor=r[3],request=json.loads(r[4]),
            source_import_id=r[5],result=json.loads(r[6])) for r in store._connection.execute('SELECT * FROM directory_operations WHERE id<=? ORDER BY id',(addition_id,)))
    regions,divisions=hierarchy(store,import_id)
    return dict(entries=tuple(sorted(entries,key=lambda r:r['code'])),countries=countries,
                regions=regions,divisions=divisions,operations=operations)


def snapshot(store):
    if store._connection.execute('PRAGMA user_version').fetchone()[0] in (10,11):
        from .structure import snapshot as current
        return current(store)
    return legacy_snapshot(store)


def membership(entry,flight_date):
    """No import timestamp or present membership is substituted for a historical fact."""
    if entry and 'periods' in entry and flight_date is not None:
        from .structure import _period_at
        period=_period_at(entry,flight_date)
        return bool(period and period['organization_state']!='unknown')
    if entry is None or entry['organization_state']=='unknown' or entry['effective_from'] is None or flight_date is None:
        return False
    day=flight_date.isoformat() if isinstance(flight_date,date) else flight_date
    return entry['effective_from']<=day


def terminal_at(directory,code,flight_date):
    """Resolve display metadata using the same historical admission as the UI."""
    from ..saved_flights import TerminalAtDate
    entry=next((r for r in directory['entries'] if r['code']==code),None)
    if entry is None:return TerminalAtDate(code,None,None,None,None,None,False)
    confirmed=membership(entry,flight_date);region=division=region_code=country_ref=basis=country_name=None
    if confirmed:
        if 'periods' in entry:
            from .structure import _period_at,_period_context
            period=_period_at(entry,flight_date);context=_period_context(directory,entry,period)
            region_code=period['region_code'];area=context['regions'][region_code]
            region=area['name'];country_ref=area.get('country_ref')
            if period.get('legacy_basis'):basis='legacy:'+str(entry['legacy_basis'].get('source_import_id','unknown'))
            if period['division_code'] is not None:division=context['divisions'][period['division_code']]['name']
        else:
            region=entry['region'];division=entry['division'];region_code=entry.get('region_code')
        if country_ref is not None:
            country_name=next((c['name'] for c in directory.get('countries',()) if c.get('ref')==country_ref),None)
            if country_name is None and country_ref in (entry.get('country_ref'),entry.get('country_code')):country_name=entry['country']
    country=entry['country'];country_code=entry.get('country_code')
    if 'periods' in entry and flight_date is not None:
        from .structure import _period_at,_period_country
        period=_period_at(entry,flight_date)
        if period is not None:
            geographic_ref=_period_country(entry,period)
            geographic=next((c for c in directory.get('countries',()) if c.get('ref')==geographic_ref),None)
            country=geographic['name'] if geographic else None
            country_code=geographic.get('code') if geographic else None
    return TerminalAtDate(code,entry['name'],country,country_code,region,division,confirmed,region_code,country_ref,basis,country_name)


def add(store,*,operation_key,actor='local-user',**values):
    req=request(**values);actor=_text(actor,'Не указан автор операции.',200)
    try:
        if not isinstance(operation_key,str) or str(UUID(operation_key))!=operation_key:raise ValueError()
    except (ValueError,AttributeError) as error:
        raise CatalogError('Некорректный ключ запроса.') from error
    with store._write():
        if not enabled(store):raise CatalogError('Для добавления явно подготовьте отдельную копию v9.')
        validate(store)
        old=store._connection.execute('SELECT id,actor,request_json,result_json FROM directory_operations WHERE operation_key=?',(operation_key,)).fetchone()
        if old:
            if (old[1],old[2])!=(actor,_json(req)):raise CatalogError('Ключ запроса уже использован с другими данными.')
            return dict(json.loads(old[3]),operation_id=old[0],replayed=True)
        if store._connection.execute("SELECT 1 FROM runs WHERE status='running'").fetchone():
            raise CatalogError('Сначала завершите активный запуск.')
        if req['code'] in known_codes(store):raise CatalogError('Терминал с кодом '+req['code']+' уже существует.')
        import_id=store._connection.execute('SELECT MAX(id) FROM terminal_imports').fetchone()[0]
        _hierarchy_check(store,req,import_id)
        country=store._connection.execute('SELECT id FROM directory_countries WHERE name_key=?',(country_key(req['country']),)).fetchone()
        created=country is None
        if created:
            country_id=store._connection.execute('INSERT INTO directory_countries(name,name_key) VALUES(?,?)',
                (req['country'],country_key(req['country']))).lastrowid
        else:country_id=country[0]
        oid=store._connection.execute('SELECT COALESCE(MAX(id),0)+1 FROM directory_operations').fetchone()[0]
        result=dict(code=req['code'],country_id=country_id,country_created=created)
        store._connection.execute('INSERT INTO directory_operations VALUES(?,?,?,?,?,?,?)',
            (oid,operation_key,_utc_text(store._service_time()),actor,_json(req),import_id,_json(result)))
        store._connection.execute('INSERT INTO directory_terminals VALUES(?,?,?,?,?,?,?,?)',
            (req['code'],req['name'],country_id,req['organization_state'],req['region_code'],req['division_code'],req['effective_from'],oid))
        validate(store)
        return dict(result,operation_id=oid,replayed=False)


def validate(store):
    if not enabled(store):return
    countries={r[0]:(r[1],r[2]) for r in store._connection.execute('SELECT * FROM directory_countries')}
    if sorted(countries)!=list(range(1,len(countries)+1)):
        raise CatalogError('Повреждён справочник стран.')
    used=set();seen=set();country_keys={};operations=list(store._connection.execute('SELECT * FROM directory_operations ORDER BY id'))
    actual={r[0]:r for r in store._connection.execute('SELECT * FROM directory_terminals')}
    for position,(oid,key,stamp,actor,raw,import_id,result_raw) in enumerate(operations,1):
        try:
            if str(UUID(key))!=key or oid!=position or _utc_text(_utc(stamp))!=stamp:raise ValueError()
            _text(actor,'author',200);req=json.loads(raw)
            if set(req)!=set(FIELDS) or request(**req)!=req:raise ValueError()
            if import_id is not None and not store._connection.execute('SELECT 1 FROM terminal_imports WHERE id=?',(import_id,)).fetchone():raise ValueError()
            _hierarchy_check(store,req,import_id)
            if req['code'] in seen or store._connection.execute('SELECT 1 FROM terminal_versions WHERE code=?',(req['code'],)).fetchone():raise ValueError()
            seen.add(req['code']);result=json.loads(result_raw);cid=result['country_id']
            if type(cid) is not int or cid<1 or type(result.get('country_created')) is not bool:raise ValueError()
            name,name_key=countries[cid]
            if name_key!=country_key(name) or country_key(req['country'])!=name_key or _text(name,'country',200)!=name:raise ValueError()
            created=name_key not in country_keys
            if created and name!=req['country']:raise ValueError()
            if name_key in country_keys and country_keys[name_key]!=cid:raise ValueError()
            country_keys[name_key]=cid;used.add(cid)
            if result!=dict(code=req['code'],country_id=cid,country_created=created):raise ValueError()
            expected=(req['code'],req['name'],cid,req['organization_state'],req['region_code'],req['division_code'],req['effective_from'],oid)
            if actual.get(req['code'])!=expected:raise ValueError()
        except (ValueError,TypeError,KeyError,AttributeError) as error:
            raise CatalogError('Повреждены история или основание справочника терминалов.') from error
    if set(actual)!=seen or set(countries)!=used:
        raise CatalogError('Справочник не соответствует истории добавлений.')
