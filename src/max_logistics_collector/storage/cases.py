"""Derived case membership with append-only, replay-validated manual decisions."""
from collections import defaultdict
from dataclasses import asdict
from uuid import UUID, uuid4
import json

from .errors import StorageError
from .models import _utc, _utc_text
from .observations import MessageKey


class CaseError(StorageError):
    pass


class CaseConflict(CaseError):
    pass


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _text(value, name, limit=2000):
    if not isinstance(value, str) or not value.strip() or '\0' in value or len(value)>limit:
        raise CaseError('Заполните '+name+'.')
    return value.strip()


def _uuid(value):
    try:
        if not isinstance(value,str) or str(UUID(value))!=value:raise ValueError()
    except ValueError as e:raise CaseError('Некорректный идентификатор случая.') from e
    return value


def _enabled(store):
    if store._connection.execute('PRAGMA user_version').fetchone()[0] not in (5,6):
        raise CaseError('Слой случаев не включён. Требуется явное расширение v4→v5 с резервной копией.')


def _sources(store):
    return {r[0]:tuple(r[1:]) for r in store._connection.execute(
        'SELECT id,source_system,identity_namespace,chat_id,source_message_id FROM messages')}


def _groups(store):
    result=defaultdict(list)
    for cid,mid in store._connection.execute('SELECT case_id,message_id FROM case_members ORDER BY message_id'):
        result[cid].append(mid)
    return dict(result)


def _history(store):
    cur=store._connection.execute('SELECT * FROM case_decisions ORDER BY id')
    names=[c[0] for c in cur.description];result=[]
    for values in cur:
        item=dict(zip(names,values))
        for f in ('request','before','after','source_versions'):item[f]=json.loads(item.pop(f+'_json'))
        result.append(item)
    return result


def _scope(ids,sources):
    if not ids or any(i not in sources for i in ids):raise CaseError('Сообщение не найдено в сохранённом наборе.')
    if len({sources[i][:3] for i in ids})!=1:raise CaseError('Нельзя объединять сообщения разных чатов.')


def _patch_valid(patch,sources):
    if not isinstance(patch,dict):raise CaseError('Повреждена история состава случая.')
    seen=set()
    for cid,ids in patch.items():
        _uuid(cid)
        if not isinstance(ids,list) or not ids or any(type(i) is not int for i in ids) or ids!=sorted(set(ids)):
            raise CaseError('Повреждена история состава случая.')
        if seen.intersection(ids):raise CaseError('Повторное членство сообщения.')
        seen.update(ids)
    if seen:_scope(seen,sources)


def _members(patch):
    return {i for ids in patch.values() for i in ids}


def _matches(groups,before,after):
    touched=set(before)|set(after)
    if any(groups.get(cid,[])!=before.get(cid,[]) for cid in touched):return False
    owners={i:cid for cid,ids in groups.items() for i in ids}
    return all(owners.get(i) in (None,*before.keys()) for i in _members(after))


def _undoable(target,history,groups):
    if target['kind']=='undo' or any(d['undo_of']==target['id'] for d in history):return False
    if not _matches(groups,target['after'],target['before']):return False
    undone={d['undo_of'] for d in history if d['kind']=='undo'}
    cases=set(target['before'])|set(target['after']);ids=_members(target['before'])|_members(target['after'])
    for d in history:
        if d['id']<=target['id'] or d['kind']=='undo' or d['id'] in undone:continue
        if cases.intersection(set(d['before'])|set(d['after'])) or ids.intersection(_members(d['before'])|_members(d['after'])):
            return False
    return True


def validate(store):
    """Replay only case decisions; never rewrite message/reply application history."""
    _enabled(store);sources=_sources(store);groups={};seen_cases=set();history=[]
    receipts=defaultdict(list)
    for row in store._connection.execute('SELECT operation_key,recorded_at,request_json,case_revision,after_json FROM case_noop_receipts'):
        receipts[row[3]].append(row)
    operation_keys=set()
    for d in _history(store):
        if d['id']<=0 or _utc_text(_utc(d['recorded_at']))!=d['recorded_at']:raise CaseError('Некорректная история решений.')
        _text(d['operation_key'],'ключ операции',128);_text(d['reason'],'причину');_text(d['actor'],'автора решения',200)
        operation_keys.add(d['operation_key'])
        before,after,req=d['before'],d['after'],d['request']
        _patch_valid(before,sources);_patch_valid(after,sources)
        revisions=d['source_versions']
        if not isinstance(revisions,dict) or set(revisions)!={str(i) for i in _members(before)|_members(after)}:
            raise CaseError('Не сохранены версии источников решения.')
        for mid,revision in revisions.items():
            if type(revision) is not int or not store._connection.execute('SELECT 1 FROM message_versions WHERE message_id=? AND revision=?',(int(mid),revision)).fetchone():
                raise CaseError('Версия источника решения не найдена.')
        if not _matches(groups,before,after) or before==after:raise CaseError('Нарушен порядок решений о случаях.')
        if req.get('kind')!=d['kind'] or req.get('reason')!=d['reason'] or req.get('actor')!=d['actor']:
            raise CaseError('Решение не соответствует исходному запросу.')
        if d['kind']=='link':
            keys=[tuple(k) for k in req['keys']];by_key={k:i for i,k in sources.items()}
            if keys!=sorted(set(keys)) or any(k not in by_key for k in keys):raise CaseError('Повреждены ключи решения.')
            ids={by_key[k] for k in keys};_scope(ids,sources)
            if len(before)>1 or len(after)!=1 or _members(after)!=_members(before)|ids or (before and set(before)!=set(after)):
                raise CaseError('Некорректная привязка к случаю.')
            for cid in set(after)-set(before):
                if cid in seen_cases:raise CaseError('Повторное создание идентификатора случая.')
                seen_cases.add(cid)
        elif d['kind']=='merge':
            if len(before)<2 or sorted(before)!=req['case_ids'] or set(after)!={min(before)} or _members(before)!=_members(after):
                raise CaseError('Некорректное объединение случаев.')
        elif d['kind'] in ('split','unlink'):
            if store._connection.execute('PRAGMA user_version').fetchone()[0]!=6:
                raise CaseError('Разделение требует схемы v6.')
            if set(req)!={'kind','reason','actor','keys'} or len(before)!=1:
                raise CaseError('Повреждён запрос изменения состава.')
            keys=req['keys'];by_key={k:i for i,k in sources.items()}
            if (not isinstance(keys,list) or not keys or any(not isinstance(k,list) or len(k)!=4
                or any(not isinstance(v,str) for v in k) for k in keys)):
                raise CaseError('Повреждены ключи изменения состава.')
            keys=[tuple(k) for k in keys]
            if keys!=sorted(set(keys)) or any(k not in by_key for k in keys):
                raise CaseError('Повреждены ключи изменения состава.')
            ids={by_key[k] for k in keys};cid=next(iter(before));remaining=sorted(set(before[cid])-ids)
            if not ids.issubset(before[cid]):raise CaseError('Сообщения не принадлежат исходному случаю.')
            expected={cid:remaining} if remaining else {}
            if d['kind']=='split':
                new=set(after)-set(before)
                if not remaining or len(new)!=1:raise CaseError('Некорректное разделение случая.')
                new_cid=next(iter(new))
                if new_cid in seen_cases:raise CaseError('Повторное создание идентификатора случая.')
                expected[new_cid]=sorted(ids);seen_cases.add(new_cid)
            if after!=expected:raise CaseError('Некорректное изменение состава случая.')
        elif d['kind']=='undo':
            original=next((v for v in history if v['id']==d['undo_of']),None)
            if (original is None or req['decision_id']!=original['id'] or not _undoable(original,history,groups)
                or before!=original['after'] or after!=original['before']):raise CaseError('Некорректная отмена решения.')
        else:raise CaseError('Неизвестный вид решения.')
        for cid in set(before)|set(after):groups.pop(cid,None)
        groups.update(after);history.append(d)
        for key,recorded,request,revision,result in receipts.pop(d['id'],[]):
            _text(key,'ключ операции',128)
            if key in operation_keys or _utc_text(_utc(recorded))!=recorded:
                raise CaseError('Повреждено подтверждение неизменённого состава.')
            operation_keys.add(key)
            req=json.loads(request);patch=json.loads(result);_patch_valid(patch,sources)
            if not isinstance(req,dict) or set(req)!={'kind','actor','reason','keys'} or req['kind']!='link':
                raise CaseError('Повреждён запрос неизменённого состава.')
            _text(req['actor'],'автора решения',200);_text(req['reason'],'причину')
            keys=req['keys'];by_key={k:i for i,k in sources.items()}
            if (not isinstance(keys,list) or not keys or any(not isinstance(k,list) or len(k)!=4 or any(not isinstance(v,str) for v in k) for k in keys)):
                raise CaseError('Повреждены ключи подтверждения.')
            values=[tuple(k) for k in keys]
            if values!=sorted(set(values)) or any(k not in by_key for k in values):
                raise CaseError('Повреждены ключи подтверждения.')
            if len(patch)!=1 or any(groups.get(cid)!=ids for cid,ids in patch.items()) or not {by_key[k] for k in values}.issubset(_members(patch)):
                raise CaseError('Подтверждение не соответствует составу на момент запроса.')
    if receipts:
        raise CaseError('Не найдена версия состава для подтверждения.')
    # A receipt may precede a later decision using its key: check the whole domain.
    if store._connection.execute('SELECT 1 FROM case_noop_receipts n JOIN case_decisions d USING(operation_key) LIMIT 1').fetchone():
        raise CaseError('Ключ операции использован повторно.')
    if groups!=_groups(store) or seen_cases!={r[0] for r in store._connection.execute('SELECT id FROM violation_cases')}:
        raise CaseError('Текущий состав не соответствует истории решений.')


def _eligible(store,ids):
    for mid in ids:
        version=store._connection.execute('SELECT availability FROM message_versions WHERE message_id=? ORDER BY revision DESC LIMIT 1',(mid,)).fetchone()
        reply=store._connection.execute('SELECT state FROM reply_versions WHERE message_id=? ORDER BY revision DESC LIMIT 1',(mid,)).fetchone()
        if version and version[0]!='deleted_confirmed' and (not reply or reply[0]!='confirmed'):return True
    return False


def snapshot(store):
    _enabled(store);validate(store);sources=_sources(store);groups=_groups(store);history=_history(store)
    numbers={r[0]:i for i,r in enumerate(store._connection.execute('SELECT id FROM violation_cases ORDER BY rowid'),1)}
    return dict(revision=history[-1]['id'] if history else 0,
        groups={cid:tuple(MessageKey(*sources[i]) for i in ids) for cid,ids in groups.items()},
        numbers=numbers,eligible_cases=tuple(cid for cid,ids in groups.items() if _eligible(store,ids)),
        decisions=history,undoable=tuple(d['id'] for d in reversed(history) if _undoable(d,history,groups)))


def _begin(store,kind,data,reason,operation_key,actor,expected_revision):
    _enabled(store);validate(store)
    reason=_text(reason,'причину');actor=_text(actor,'автора решения',200);operation_key=_text(operation_key,'ключ операции',128)
    request=dict(kind=kind,reason=reason,actor=actor,**data)
    found=store._connection.execute('SELECT id,request_json,after_json FROM case_decisions WHERE operation_key=?',(operation_key,)).fetchone()
    if found:
        if found[1]!=_json(request):raise CaseConflict('Ключ операции уже использован для другого решения.')
        return request,dict(decision_id=found[0],after=json.loads(found[2]),replayed=True)
    found=store._connection.execute('SELECT request_json,after_json FROM case_noop_receipts WHERE operation_key=?',(operation_key,)).fetchone()
    if found:
        if found[0]!=_json(request):raise CaseConflict('Ключ операции уже использован для другого решения.')
        return request,dict(decision_id=None,after=json.loads(found[1]),replayed=True,no_change=True)
    revision=store._connection.execute('SELECT COALESCE(MAX(id),0) FROM case_decisions').fetchone()[0]
    if expected_revision is not None and (type(expected_revision) is not int or expected_revision!=revision):
        raise CaseConflict('Состав изменился. Обновите список перед новым решением.')
    if store._connection.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone():
        raise CaseConflict('Сначала завершите активный запуск сборщика.')
    return request,None


def _commit(store,request,operation_key,before,after,undo_of=None):
    if not _matches(_groups(store),before,after):raise CaseConflict('Состав изменился; решение не применено.')
    for cid in after:store._connection.execute('INSERT OR IGNORE INTO violation_cases(id) VALUES(?)',(cid,))
    for cid in set(before)|set(after):store._connection.execute('DELETE FROM case_members WHERE case_id=?',(cid,))
    for cid,ids in after.items():
        store._connection.executemany('INSERT INTO case_members(message_id,case_id) VALUES(?,?)',[(i,cid) for i in ids])
    revisions={str(mid):store._connection.execute('SELECT MAX(revision) FROM message_versions WHERE message_id=?',(mid,)).fetchone()[0] for mid in _members(before)|_members(after)}
    cur=store._connection.execute('INSERT INTO case_decisions(operation_key,recorded_at,kind,actor,reason,request_json,before_json,after_json,source_versions_json,undo_of) VALUES(?,?,?,?,?,?,?,?,?,?)',
        (_text(operation_key,'ключ операции',128),_utc_text(store._service_time()),request['kind'],request['actor'],request['reason'],_json(request),_json(before),_json(after),_json(revisions),undo_of))
    validate(store)
    return dict(decision_id=cur.lastrowid,after=after,replayed=False)


def link(store,keys,*,reason,operation_key,actor='local-user',expected_revision=None):
    values=[]
    for key in keys:values.append(store._message_key(key))
    values=sorted(set(values))
    if not values:raise CaseError('Выберите хотя бы одно сообщение.')
    with store._write():
        req,retry=_begin(store,'link',dict(keys=[list(k) for k in values]),reason,operation_key,actor,expected_revision)
        if retry:return retry
        sources=_sources(store);by_key={k:i for i,k in sources.items()}
        if any(k not in by_key for k in values):raise CaseError('Сообщение не найдено в этой БД.')
        ids={by_key[k] for k in values};_scope(ids,sources);groups=_groups(store)
        cids={cid for cid,parts in groups.items() if ids.intersection(parts)}
        if len(cids)>1:raise CaseError('Выбраны разные случаи. Используйте «Объединить случаи».')
        before={cid:groups[cid] for cid in cids}
        cid=next(iter(cids)) if cids else str(uuid4());members=sorted(ids|_members(before))
        if not _eligible(store,members):raise CaseError('Ответы и подтверждённо удалённые источники сами не создают случай.')
        after={cid:members}
        if before==after:
            revision=store._connection.execute('SELECT MAX(id) FROM case_decisions').fetchone()[0]
            store._connection.execute('INSERT INTO case_noop_receipts(operation_key,recorded_at,request_json,case_revision,after_json) VALUES(?,?,?,?,?)',
                (_text(operation_key,'ключ операции',128),_utc_text(store._service_time()),_json(req),revision,_json(after)))
            validate(store)
            return dict(decision_id=None,after=after,replayed=False,no_change=True)
        return _commit(store,req,operation_key,before,after)


def merge(store,case_ids,*,reason,operation_key,actor='local-user',expected_revision=None):
    cids=sorted({_uuid(v) for v in case_ids})
    if len(cids)<2:raise CaseError('Выберите сообщения хотя бы из двух случаев.')
    with store._write():
        req,retry=_begin(store,'merge',dict(case_ids=cids),reason,operation_key,actor,expected_revision)
        if retry:return retry
        groups=_groups(store)
        if any(cid not in groups for cid in cids):raise CaseConflict('Один из случаев уже изменён или объединён.')
        before={cid:groups[cid] for cid in cids};_scope(_members(before),_sources(store))
        return _commit(store,req,operation_key,before,{cids[0]:sorted(_members(before))})


def adjust(store,keys,*,kind,reason,operation_key,actor='local-user',expected_revision=None):
    if kind not in ('split','unlink'):raise CaseError('Неизвестное изменение состава.')
    values=sorted({store._message_key(k) for k in keys})
    if not values:raise CaseError('Выберите сообщения одного случая.')
    with store._write():
        if store._connection.execute('PRAGMA user_version').fetchone()[0]!=6:
            raise CaseError('Для изменения состава явно включите v6 с проверенной резервной копией.')
        req,retry=_begin(store,kind,dict(keys=[list(k) for k in values]),reason,operation_key,actor,expected_revision)
        if retry:return retry
        sources=_sources(store);by_key={k:i for i,k in sources.items()}
        if any(k not in by_key for k in values):raise CaseError('Сообщение не найдено в этой БД.')
        ids={by_key[k] for k in values};_scope(ids,sources);groups=_groups(store)
        owners={mid:cid for cid,parts in groups.items() for mid in parts}
        cids={owners.get(mid) for mid in ids}
        if None in cids:raise CaseError('Выбраны несвязанные сообщения. Выберите сообщения одного случая.')
        if len(cids)!=1:raise CaseError('Выбраны разные случаи. Выберите сообщения только одного случая.')
        cid=next(iter(cids));before={cid:groups[cid]};remaining=sorted(set(groups[cid])-ids)
        after={cid:remaining} if remaining else {}
        if kind=='split':
            if not remaining:raise CaseError('Выбран весь состав. Для выделения оставьте хотя бы одно сообщение в прежнем случае.')
            if not _eligible(store,ids):raise CaseError('Ответы и подтверждённо удалённые источники сами не создают новый случай.')
            after[str(uuid4())]=sorted(ids)
        return _commit(store,req,operation_key,before,after)



def undo(store,decision_id,*,reason,operation_key,actor='local-user',expected_revision=None):
    if type(decision_id) is not int or decision_id<1:raise CaseError('Выберите решение для отмены.')
    with store._write():
        req,retry=_begin(store,'undo',dict(decision_id=decision_id),reason,operation_key,actor,expected_revision)
        if retry:return retry
        history=_history(store);original=next((v for v in history if v['id']==decision_id),None)
        if original is None or not _undoable(original,history,_groups(store)):
            raise CaseConflict('Сначала отмените последующие зависимые решения. Уже отменённое решение не повторяется.')
        return _commit(store,req,operation_key,original['after'],original['before'],decision_id)
