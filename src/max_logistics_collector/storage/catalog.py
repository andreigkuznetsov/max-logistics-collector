"""Catalog SQL is confined to the guarded Store API and its transaction."""
import re
from ..terminal_catalog import Terminal, CatalogError, make_plan, fingerprint, hierarchy_errors
from .schema import CATALOG_SCHEMA_VERSION
from .errors import RunStateError
from .models import _utc_text


def enabled(store):
    return store._connection.execute('PRAGMA user_version').fetchone()[0] >= CATALOG_SCHEMA_VERSION


def current(store):
    if not enabled(store):return ()
    return tuple(Terminal(*row) for row in store._connection.execute(
        'SELECT code,name,division_code,division,region_code,region FROM terminal_versions v '
        'WHERE revision=(SELECT max(revision) FROM terminal_versions WHERE code=v.code) ORDER BY code'))


def history(store, code=None):
    if not enabled(store):return ()
    sql='SELECT code,revision,name,division_code,division,region_code,region,import_id,source_row FROM terminal_versions'
    rows=store._connection.execute(sql + (' WHERE code=?' if code is not None else '') + ' ORDER BY import_id,code', () if code is None else (code,))
    keys=('code','revision','name','division_code','division','region_code','region','import_id','source_row')
    return tuple(dict(zip(keys,row)) for row in rows)


def imports(store):
    if not enabled(store):return ()
    keys=('id','recorded_at','source_name','source_sha256','worksheet','plan_sha256','row_count','added','changed')
    return tuple(dict(zip(keys,row)) for row in store._connection.execute('SELECT * FROM terminal_imports ORDER BY id'))


def generation(store):
    return fingerprint({'history':history(store),'imports':imports(store)})


def preview(store, source, rows, errors=()):
    with store._read():
        return make_plan(source, rows, current(store), generation(store), errors)


def apply(store, plan, confirmation):
    from ..terminal_catalog import ImportPlan
    if not isinstance(plan,ImportPlan) or confirmation != plan.digest:
        raise CatalogError('explicit_plan_confirmation_required')
    with store._write():
        if not enabled(store):raise CatalogError('explicit_catalog_migration_required')
        if store._connection.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone():
            raise RunStateError('Catalog import requires no active runs')
        if store._connection.execute('PRAGMA user_version').fetchone()[0] in (9,10,11):
            manual={r[0] for r in store._connection.execute('SELECT code FROM directory_terminals')}
            if store._connection.execute('PRAGMA user_version').fetchone()[0] in (10,11):
                from .structure import state_at
                manual.update(k for k,t in state_at(store)[0]['terminals'].items() if t['source']!='import')
            if any(row.code in manual for _,row in plan.rows):
                raise CatalogError('Импорт пересекается с вручную добавленным терминалом; изменение его основания требует отдельной операции.')
        if generation(store)!=plan.base:raise CatalogError('stale_import_plan')
        checked=make_plan(plan.source,plan.rows,current(store),plan.base,plan.errors)
        if checked!=plan or plan.errors:raise CatalogError('invalid_import_plan')
        if not plan.additions and not plan.changes:return None
        stamp=_utc_text(store._service_time())
        cursor=store._connection.execute(
            'INSERT INTO terminal_imports(recorded_at,source_name,source_sha256,worksheet,plan_sha256,row_count,added,changed) VALUES(?,?,?,?,?,?,?,?)',
            (stamp,plan.source.filename,plan.source.sha256,plan.source.worksheet,plan.digest,len(plan.rows),len(plan.additions),len(plan.changes)))
        import_id=cursor.lastrowid
        for number,row in plan.rows:
            if row.code not in (*plan.additions,*plan.changes):continue
            _insert_version(store, row, import_id, number)
        if store._connection.execute('PRAGMA user_version').fetchone()[0] in (10,11):
            from .structure import record_import
            record_import(store,import_id)
        return import_id


def _insert_version(store, row, import_id, number):
    revision=store._connection.execute('SELECT coalesce(max(revision),0)+1 FROM terminal_versions WHERE code=?',(row.code,)).fetchone()[0]
    store._connection.execute('INSERT INTO terminal_versions VALUES(?,?,?,?,?,?,?,?,?)',
        (row.code,revision,row.name,row.division_code,row.division,row.region_code,row.region,import_id,number))


def validate(store):
    """Validate every historical prefix, not merely the current dictionary."""
    from .models import _utc
    previous={}; records=history(store); import_rows=imports(store)
    if records and not import_rows:raise CatalogError('catalog_history_without_import')
    for item in import_rows:
        if any(type(item[k]) is not int for k in ('id','row_count','added','changed')):
            raise CatalogError('invalid_import_integer_metadata')
        if not isinstance(item['plan_sha256'],str) or re.fullmatch('[0-9a-f]{64}',item['plan_sha256']) is None:
            raise CatalogError('invalid_import_plan_sha256')
        if _utc_text(_utc(item['recorded_at']))!=item['recorded_at']:raise CatalogError('invalid_import_time')
        from ..terminal_catalog import CatalogSource
        # Source validation is shared with preview; use a valid nonempty batch below.
        batch=[r for r in records if r['import_id']==item['id']]
        added=changed=0;source_rows=set()
        for r in batch:
            if any(type(r[k]) is not int for k in ('revision','import_id','source_row')):
                raise CatalogError('invalid_catalog_integer_metadata')
            row=Terminal(r['code'],r['name'],r['division_code'],r['division'],r['region_code'],r['region'])
            prior=previous.get(row.code)
            if r['revision'] != (prior[0]+1 if prior else 1):raise CatalogError('invalid_catalog_revision')
            if prior and row==prior[1]:raise CatalogError('redundant_catalog_version')
            if r['source_row'] in source_rows:raise CatalogError('duplicate_import_row')
            source_rows.add(r['source_row'])
            if prior:changed+=1
            else:added+=1
            previous[row.code]=(r['revision'],row)
        if (added,changed)!=(item['added'],item['changed']):raise CatalogError('invalid_import_counts')
        if not batch or item['row_count']<len(batch):raise CatalogError('empty_or_invalid_catalog_import')
        checked=make_plan(CatalogSource(item['source_name'],item['source_sha256'],item['worksheet']),
                  tuple((r['source_row'],previous[r['code']][1]) for r in batch),(), 'validation')
        if checked.errors:raise CatalogError('invalid_catalog_batch_history')
        if hierarchy_errors(row for _,row in previous.values()):raise CatalogError('invalid_catalog_hierarchy_history')
    if any(r['import_id'] not in {i['id'] for i in import_rows} for r in records):raise CatalogError('orphan_catalog_version')
