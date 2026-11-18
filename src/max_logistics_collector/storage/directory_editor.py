"""Operations over the existing event-sourced directory, never a second catalog."""
from copy import deepcopy
from .directory import _text, country_key
from ..terminal_catalog import CatalogError

KINDS = {'country': 'countries', 'region': 'regions', 'division': 'divisions', 'terminal': 'terminals'}


def active_assignment(state, country, assignment):
    for plural, code in (('countries', country), ('regions', assignment['region_code']),
                         ('divisions', assignment['division_code'])):
        if code is not None and state[plural][code].get('archived', False):
            raise CatalogError('Архивная запись недоступна для новой связи: ' + str(code))


def dependencies(state, kind, code, as_of, *, historical=False):
    """Historical links may remain archived; current and future active links block archive."""
    from .structure import _period_country,_period_context
    found=set()
    regions={key for key,row in state['regions'].items() if row['country_ref']==code} if kind=='country' else ({code} if kind=='region' else set())
    if kind=='country':
        found.update((0,key) for key in regions if historical or not state['regions'][key].get('archived',False))
    if kind in ('country','region'):
        found.update((1,key) for key,row in state['divisions'].items() if row['region_code'] in regions and (historical or not row.get('archived',False)))
    for key, terminal in state['terminals'].items():
        if not historical and terminal.get('archived', False):
            continue
        for period in terminal['periods']:
            if not historical and period['end'] is not None and period['end'] <= as_of:
                continue
            target = {'country': _period_country(terminal, period), 'region': period['region_code'],
                      'division': period['division_code']}.get(kind)
            context=_period_context(state,terminal,period)
            area=context['regions'].get(period['region_code'])
            indirect=kind=='country' and area is not None and area['country_ref']==code
            if target == code or indirect:
                found.add((2,key))
                break
    return [ ('регион','дивизион','терминал')[rank]+' '+key for rank,key in sorted(found)]


def transition(state, req):
    from .structure import _entity, _code, _date, _terminal_code
    kind, mode, code = req['entity_kind'], req['mode'], req['code']
    if kind not in KINDS:
        raise CatalogError('Неизвестный тип справочника.')
    _text(req['reason'], 'Укажите причину изменения.', 255)
    _date(req['as_of'])
    target = state[KINDS[kind]]
    if mode == 'add':
        if kind == 'terminal':
            raise CatalogError('Терминал добавляется через форму добавления терминала.')
        if code != _code(code) or code in target:
            raise CatalogError('Запись с таким кодом уже существует или код неверен.')
        values = dict(req['values'], code=code)
        if kind == 'country':
            if any(country_key(c['name']) == country_key(values['name']) for c in target.values()):
                raise CatalogError('Страна с таким названием уже существует.')
        else:
            parent_plural, field = ('countries', 'country_ref') if kind == 'region' else ('regions', 'region_code')
            if values.get(field) not in state[parent_plural] or state[parent_plural][values[field]].get('archived', False):
                raise CatalogError('Выберите действующую родительскую запись.')
        _entity(state, kind, values)
    else:
        if code not in target:
            raise CatalogError('Запись не найдена. Обновите справочник.')
        row = target[code]
        if mode == 'edit':
            if row.get('archived', False):
                raise CatalogError('Сначала восстановите архивную запись.')
            values = req['values']
            if set(values) != ({'name'} if kind == 'country' else
                               {'name', 'region_code' if kind == 'division' else 'country_ref'}):
                raise CatalogError('Неверные поля редактирования.')
            name = _text(values['name'], 'Укажите название.', 200 if kind == 'country' else 255)
            if kind == 'terminal' and name != row['name']:row['name_edited'] = True
            row['name'] = name
            if kind != 'country':
                field = 'region_code' if kind == 'division' else 'country_ref'
                parent_plural = 'regions' if kind == 'division' else 'countries'
                parent = values[field]
                from .structure import _period_country
                current_parent = _period_country(row,row['periods'][-1]) if kind=='terminal' else row[field]
                if parent != current_parent:
                    if parent not in state[parent_plural] or state[parent_plural][parent].get('archived', False):
                        raise CatalogError('Выберите действующую родительскую запись.')
                    if kind == 'terminal':
                        if any(p['organization_state'] != 'unknown' for p in row['periods']):
                            raise CatalogError('Страна связана с исторической принадлежностью. Используйте «Исправить ошибку» или «Изменить принадлежность».')
                        for period in row['periods']:
                            if 'country_ref' in period:
                                period['country_ref'] = parent
                    elif dependencies(state, kind, code, req['as_of'], historical=True):
                        raise CatalogError('Родитель используется в сохранённых связях. Перенесите терминалы явным действием принадлежности; история не переписывается.')
                    row[field] = parent
        elif mode in ('archive', 'restore'):
            archived = mode == 'archive'
            if row.get('archived', False) == archived:
                raise CatalogError('Состояние уже изменено. Обновите справочник.')
            _date(req['as_of'])
            if archived:
                used = dependencies(state, kind, code, req['as_of']) if kind != 'terminal' else []
                if used:
                    raise CatalogError('Нельзя архивировать: есть активные зависимости - ' + ', '.join(used))
            elif kind == 'region':
                active_assignment(state, row['country_ref'], dict(region_code=None, division_code=None))
            elif kind == 'division':
                parent = state['regions'][row['region_code']]
                active_assignment(state, parent['country_ref'], dict(region_code=row['region_code'], division_code=None))
            elif kind == 'terminal':
                from .structure import _period_country
                for period in row['periods']:
                    if period['end'] is None or period['end'] > req['as_of']:
                        active_assignment(state, _period_country(row, period), period)
            row['archived'] = archived
        else:
            raise CatalogError('Неизвестное действие справочника.')
    return dict(entity_kind=kind, mode=mode, code=code)


def manage(store, *, operation_key, entity_kind, mode, code, values=None, reason,
           expected_revision, actor='local-user'):
    from .structure import _append, _code, _terminal_code
    if entity_kind not in KINDS:
        raise CatalogError('Неизвестный тип справочника.')
    code = (_terminal_code(code) if entity_kind == 'terminal' else
            _text(code, 'Укажите код.') if entity_kind == 'country' and mode != 'add' and str(code).startswith('legacy:') else _code(code))
    with store._write():
        if store._connection.execute('PRAGMA user_version').fetchone()[0] not in (10,11):
            raise CatalogError('Редактор требует явно подготовленную отдельную копию v10.')
        req = dict(kind='directory_edit', entity_kind=entity_kind, mode=mode, code=code,
                   values=deepcopy(values or {}), reason=_text(reason, 'Укажите причину изменения.', 255),
                   as_of=store._service_time().date().isoformat())
        # Timestamp-independent retries retain the original request day, inside the lifetime guard.
        import json
        prior = store._connection.execute('SELECT request_json FROM catalog_structure_events WHERE operation_key=?', (operation_key,)).fetchone()
        if prior:
            req['as_of'] = json.loads(prior[0]).get('as_of', req['as_of'])
        return _append(store, req, operation_key, actor, expected_revision=expected_revision)
