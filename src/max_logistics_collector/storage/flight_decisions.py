"""Message-scoped append-only flight corrections; no case membership semantics."""
from hashlib import sha256
from types import SimpleNamespace
from uuid import UUID
import json

from .errors import StorageError
from .models import _utc, _utc_text
from ..saved_flights import classify, STRICT, REASONS, candidate_fragments, forwarded_caption


class DecisionError(StorageError):
    pass


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _text(value, limit, label):
    if not isinstance(value, str) or not value.strip() or '\0' in value or len(value) > limit:
        raise DecisionError(label)
    return value


def _operation(value):
    try:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError()
    except (ValueError, AttributeError) as error:
        raise DecisionError('Некорректный ключ запроса.') from error
    return value


def _record(store, mid, revision=None):
    identity = store._connection.execute('SELECT source_system,identity_namespace,chat_id,source_message_id FROM messages WHERE id=?', (mid,)).fetchone()
    if identity is None:
        raise DecisionError('Сообщение не найдено.')
    sql = 'SELECT * FROM message_versions WHERE message_id=?'
    args = (mid,)
    if revision is not None:
        sql += ' AND revision=?'; args += (revision,)
    versions = store._version_records(store._connection.execute(sql+' ORDER BY revision DESC LIMIT 1', args))
    if not versions:
        raise DecisionError('Версия сообщения не найдена.')
    return SimpleNamespace(id=mid, source_system=identity[0], identity_namespace=identity[1],
                           chat_id=identity[2], source_message_id=identity[3], current_version=versions[0])


_CURRENT = object()
_LEGACY = object()


def _codes(store, import_id=_CURRENT, addition_id=_CURRENT, structure_revision=_CURRENT):
    from .directory import known_codes
    kwargs={}
    if import_id is not _CURRENT:kwargs['import_id']=import_id
    if addition_id is not _CURRENT:kwargs['addition_id']=addition_id
    if structure_revision is not _CURRENT:kwargs['structure_revision']=structure_revision
    return known_codes(store,**kwargs)


def checked_number(record, number, codes, ui_offset=None):
    if not isinstance(number, str) or STRICT.fullmatch(number) is None:
        raise DecisionError(REASONS['format'])
    match = STRICT.fullmatch(number)
    unknown = [match[name] for name in ('departure', 'arrival') if match[name] not in codes]
    if codes and unknown:
        raise DecisionError('Неизвестный терминал в справочнике: '+', '.join(dict.fromkeys(unknown)))
    probe = SimpleNamespace(**vars(record))
    probe.current_version = SimpleNamespace(**vars(record.current_version))
    probe.current_version.text = number
    result = classify([probe], codes, ui_offset=ui_offset)
    if not result.accepted:
        row = result.clarification[0] if result.clarification else None
        raise DecisionError(row.reason_text if row else 'Сообщение недоступно для допуска.')
    return result.accepted[0]


def _basis(store, record, ui_offset, import_id=_CURRENT, addition_id=_CURRENT, structure_revision=_CURRENT,
           *, include_forwarded=True):
    v = record.current_version
    caption = forwarded_caption(v) if include_forwarded else None
    if import_id is _CURRENT:
        import_id = store._connection.execute('SELECT MAX(id) FROM terminal_imports').fetchone()[0]
    result = dict(key=[record.source_system, record.identity_namespace, record.chat_id, record.source_message_id],
                source_revision=v.revision, text_is_none=v.text is None,
                text_sha256=sha256((v.text or '').encode('utf8')).hexdigest(),
                raw_fragments=list(candidate_fragments(caption or v.text or '')),
                message_time_value=v.message_time_value, message_time_precision=v.message_time_precision,
                message_time_zone=v.message_time_zone, ui_offset=ui_offset, catalog_import_id=import_id)
    if caption:
        result['forwarded_text_sha256'] = sha256(caption.encode('utf8')).hexdigest()
    if addition_id is not _LEGACY and store._connection.execute('PRAGMA user_version').fetchone()[0] in (9,10,11):
        if addition_id is _CURRENT:
            addition_id=store._connection.execute('SELECT MAX(id) FROM directory_operations').fetchone()[0]
        result['catalog_addition_id']=addition_id
    if structure_revision is not _LEGACY and store._connection.execute('PRAGMA user_version').fetchone()[0] in (10,11):
        if structure_revision is _CURRENT:
            structure_revision=store._connection.execute('SELECT MAX(id) FROM catalog_structure_events').fetchone()[0]
        result['structure_revision']=structure_revision
    return result


def _history(store):
    cur = store._connection.execute('SELECT * FROM flight_decisions ORDER BY id')
    names = [c[0] for c in cur.description]
    rows = []
    for values in cur:
        item = dict(zip(names, values))
        for field in ('request', 'basis', 'before', 'after'):
            item[field] = json.loads(item.pop(field+'_json'))
        rows.append(item)
    return rows


def _enabled(store):
    return store._connection.execute('PRAGMA user_version').fetchone()[0] in (7, 8, 9, 10,11)


def decision_kind(value):
    if value is None:
        return None
    return 'exclude' if value.get('kind') == 'exclude' else 'apply'


def author_only_revisions(store, mid):
    """A narrow derived proof, never rewrite a decision or accept a text revert.

    Only the last adjacent transition NULL author -> confirmed author qualifies.
    Every source/time/availability/edit field must remain exactly equal.
    """
    rows = store._version_records(store._connection.execute(
        'SELECT * FROM message_versions WHERE message_id=? ORDER BY revision DESC LIMIT 2', (mid,)))
    if len(rows) != 2:
        return ()
    after, before = rows
    ignored = {'revision', 'created_by_observation_id', 'recorded_at', 'author_name', 'author_name_origin'}
    if (before.author_name is not None or not after.author_name or
            after.revision != before.revision + 1 or
            {k:v for k,v in vars(before).items() if k not in ignored} !=
            {k:v for k,v in vars(after).items() if k not in ignored}):
        return ()
    return (before.revision, after.revision)


def same_source_revision(store, mid, source, current):
    return source == current or (source, current) == author_only_revisions(store, mid)


def _exclude_eligible(record, previous, codes, ui_offset):
    original = classify([record], codes, ui_offset=ui_offset)
    if original.not_included:
        raise DecisionError('В текущем собственном тексте нет кандидата для ручного исключения.')
    if previous and previous['source_revision'] == record.current_version.revision:
        if decision_kind(previous) == 'exclude':
            raise DecisionError('Сообщение уже исключено. Сначала отмените исключение.')
    # Exclusion is a message decision, independent of whether its flight number
    # is valid. _append keeps the previous correction in before; undo restores
    # that same decision and the projection revalidates its current basis.


def validate(store):
    if not _enabled(store):
        return
    active, revisions, history = {}, {}, []
    for row in _history(store):
        mid = row['message_id']; previous = active.get(mid)
        _operation(row['operation_key']); _text(row['reason'], 255, 'Укажите причину до 255 символов.')
        _text(row['actor'], 200, 'Не указан автор решения.')
        if row['id'] != len(history)+1 or _utc_text(_utc(row['recorded_at'])) != row['recorded_at'] or row['before'] != previous:
            raise DecisionError('Нарушен порядок истории исправлений.')
        record = _record(store, mid, row['source_revision'])
        basis = row['basis']
        catalog = basis['catalog_import_id']
        if catalog is not None and (type(catalog) is not int or not store._connection.execute(
                'SELECT 1 FROM terminal_imports WHERE id=?', (catalog,)).fetchone()):
            raise DecisionError('Не подтверждён справочник решения.')
        addition=basis.get('catalog_addition_id')
        if 'catalog_addition_id' in basis:
            if store._connection.execute('PRAGMA user_version').fetchone()[0] not in (9,10,11) or (addition is not None and
                    (type(addition) is not int or not store._connection.execute('SELECT 1 FROM directory_operations WHERE id=?',(addition,)).fetchone())):
                raise DecisionError('Не подтверждено основание добавленного терминала.')
        structure=basis.get('structure_revision')
        if 'structure_revision' in basis and (store._connection.execute('PRAGMA user_version').fetchone()[0] not in (10,11) or type(structure) is not int or not store._connection.execute('SELECT 1 FROM catalog_structure_events WHERE id=?',(structure,)).fetchone()):
            raise DecisionError('Не подтверждена версия структуры справочника.')
        # An old undo may refer to an empty version that acquired its first caption later.
        include_forwarded = row['kind'] != 'undo' or 'forwarded_text_sha256' in basis
        if basis != _basis(store, record, basis['ui_offset'], catalog,
                           basis.get('catalog_addition_id', _LEGACY), basis.get('structure_revision', _LEGACY),
                           include_forwarded=include_forwarded):
            raise DecisionError('Повреждено основание исправления.')
        req = row['request']
        expected = dict(kind=row['kind'], key=basis['key'], number=row['number'], reason=row['reason'],
                        actor=row['actor'], source_revision=row['source_revision'],
                        expected_decision=previous['decision_id'] if previous else None,
                        ui_offset=basis['ui_offset'])
        target = next((d for d in history if d['id'] == row['undo_of']), None) if row['kind'] == 'undo' else None
        if target and target['kind'] == 'exclude':
            expected['target_kind'] = 'exclude'
        if req != expected:
            raise DecisionError('История не соответствует запросу.')
        if row['kind'] == 'apply':
            if row['undo_of'] is not None or (catalog is None and addition is None and structure is None):
                raise DecisionError('Не подтверждён справочник решения.')
            checked_number(record, row['number'], _codes(store, basis['catalog_import_id'],addition,structure), basis['ui_offset'])
            result = dict(decision_id=row['id'], number=row['number'], source_revision=row['source_revision'])
        elif row['kind'] == 'exclude':
            if store._connection.execute('PRAGMA user_version').fetchone()[0] not in (8,9,10,11) or row['number'] is not None or row['undo_of'] is not None:
                raise DecisionError('Повреждено ручное исключение.')
            _exclude_eligible(record, previous, _codes(store, basis['catalog_import_id'],addition,structure), basis['ui_offset'])
            result = dict(decision_id=row['id'], kind='exclude', source_revision=row['source_revision'])
        else:
            if not previous or target is None or target['kind'] not in ('apply', 'exclude') or target['message_id'] != mid or target['id'] != previous['decision_id']:
                raise DecisionError('Неверная отмена исправления.')
            if row['number'] is not None:
                raise DecisionError('Отмена не может изменять номер.')
            result = target['before']
        if row['after'] != result:
            raise DecisionError('Повреждён результат исправления.')
        active[mid] = result; revisions[mid] = row['id']; history.append(row)
    expected = {mid:(revision, active[mid]['decision_id'] if active[mid] else None) for mid,revision in revisions.items()}
    actual = {r[0]:tuple(r[1:]) for r in store._connection.execute('SELECT message_id,revision,active_id FROM flight_decision_state')}
    if actual != expected:
        raise DecisionError('Текущее решение не соответствует истории.')


def snapshot(store):
    if not _enabled(store):
        return dict(history=[], states={})
    validate(store)
    states = {r[0]:dict(revision=r[1], active_id=r[2]) for r in store._connection.execute('SELECT message_id,revision,active_id FROM flight_decision_state')}
    for mid, state in states.items():
        compatible = author_only_revisions(store, mid)
        if compatible:
            state['author_only_revisions'] = compatible
    return dict(history=_history(store), states=states)


def _begin(store, key, number, reason, operation_key, source_revision, expected_decision, ui_offset, actor, kind, target_kind=None):
    if not _enabled(store):
        raise DecisionError('Исправления не включены. Подготовьте отдельную копию v7.')
    validate(store); _operation(operation_key); _text(reason,255,'Причина обязательна, максимум 255 символов.')
    _text(actor,200,'Не указан автор решения.')
    if type(source_revision) is not int or source_revision < 1 or (expected_decision is not None and (type(expected_decision) is not int or expected_decision < 1)):
        raise DecisionError('Некорректное основание запроса.')
    identity = store._message_key(key)
    req = dict(kind=kind,key=list(identity),number=number,reason=reason,actor=actor,source_revision=source_revision,
               expected_decision=expected_decision,ui_offset=ui_offset)
    if target_kind == 'exclude':
        req['target_kind'] = 'exclude'
    found = store._connection.execute('SELECT id,request_json FROM flight_decisions WHERE operation_key=?',(operation_key,)).fetchone()
    if found:
        if found[1] != _json(req):
            raise DecisionError('Ключ запроса уже использован для другого решения.')
        return None,None,req,dict(decision_id=found[0],replayed=True)
    if store._connection.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone():
        raise DecisionError('Сначала завершите активный запуск.')
    row = store._connection.execute('SELECT id FROM messages WHERE source_system=? AND identity_namespace=? AND chat_id=? AND source_message_id=?',identity).fetchone()
    if row is None:
        raise DecisionError('Сообщение не найдено.')
    record = _record(store,row[0]); state = snapshot(store)['states'].get(record.id, {})
    if record.current_version.revision != source_revision or state.get('active_id') != expected_decision:
        raise DecisionError('Сообщение или решение изменилось. Обновите список и откройте диалог заново.')
    previous = next((d['after'] for d in _history(store) if d['id']==expected_decision),None)
    return record,previous,req,None


def _append(store, record, req, operation_key, before, after, basis, undo_of=None):
    did = store._connection.execute('SELECT COALESCE(MAX(id),0)+1 FROM flight_decisions').fetchone()[0]
    if req['kind']=='apply':
        after = dict(decision_id=did,number=req['number'],source_revision=req['source_revision'])
    elif req['kind']=='exclude':
        after = dict(decision_id=did,kind='exclude',source_revision=req['source_revision'])
    store._connection.execute('INSERT INTO flight_decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (did,operation_key,record.id,req['source_revision'],_utc_text(store._service_time()),req['kind'],req['actor'],req['reason'],req['number'],undo_of,_json(req),_json(basis),_json(before),_json(after)))
    store._connection.execute('INSERT INTO flight_decision_state VALUES(?,?,?) ON CONFLICT(message_id) DO UPDATE SET revision=excluded.revision,active_id=excluded.active_id',
        (record.id,did,after['decision_id'] if after else None))
    validate(store)
    return dict(decision_id=did,replayed=False)


def apply(store,key,number,*,reason,operation_key,source_revision,expected_decision,ui_offset=None,actor='local-user'):
    with store._write():
        record,before,req,retry = _begin(store,key,number,reason,operation_key,source_revision,expected_decision,ui_offset,actor,'apply')
        if retry:
            return retry
        original = classify([record],_codes(store),ui_offset=ui_offset)
        if original.not_included:
            raise DecisionError('В собственном тексте текущей версии нет кандидата для исправления.')
        if before is None and original.accepted:
            raise DecisionError('Запись уже принята. Исправляйте запись из уточнения.')
        compatible = before and same_source_revision(store, record.id, before['source_revision'], source_revision)
        if compatible and decision_kind(before)=='exclude':
            raise DecisionError('Сначала отмените действующее исключение.')
        if compatible:
            try:
                checked_number(record,before['number'],_codes(store),ui_offset)
            except DecisionError:
                pass
            else:
                raise DecisionError('Сначала отмените действующее исправление.')
        checked_number(record,number,_codes(store),ui_offset)
        return _append(store,record,req,operation_key,before,None,_basis(store,record,ui_offset))


def undo(store,key,*,reason,operation_key,source_revision,expected_decision,actor='local-user',target_kind='apply'):
    with store._write():
        record,before,req,retry = _begin(store,key,None,reason,operation_key,source_revision,expected_decision,None,actor,'undo',target_kind)
        if retry:
            return retry
        if before is None or decision_kind(before) != target_kind:
            raise DecisionError('Нет действующего исключения для отмены.' if target_kind=='exclude' else 'Нет действующего исправления для отмены.')
        target = next(d for d in _history(store) if d['id']==before['decision_id'])
        return _append(store,record,req,operation_key,before,target['before'],_basis(store,record,None),target['id'])


def exclude(store,key,*,reason,operation_key,source_revision,expected_decision,ui_offset=None,actor='local-user'):
    with store._write():
        if store._connection.execute('PRAGMA user_version').fetchone()[0] not in (8,9,10,11):
            raise DecisionError('Для ручных исключений явно подготовьте отдельную копию v8.')
        record,before,req,retry = _begin(store,key,None,reason,operation_key,source_revision,expected_decision,ui_offset,actor,'exclude')
        if retry:
            return retry
        if (before and decision_kind(before)=='exclude' and
                same_source_revision(store,record.id,before['source_revision'],source_revision)):
            raise DecisionError('Сообщение уже исключено. Сначала отмените исключение.')
        _exclude_eligible(record,before,_codes(store),ui_offset)
        return _append(store,record,req,operation_key,before,None,_basis(store,record,ui_offset))
