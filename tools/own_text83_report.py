"""Private, offline reconciliation and shared-projection Excel after own-text reads."""
from pathlib import Path
from dataclasses import replace
from collections import Counter
import argparse,json,shutil,sqlite3
import own_text83 as task
import recheck83 as core
from max_logistics_collector.storage import open_store
from max_logistics_collector.offline_snapshot import read_saved
from max_logistics_collector.offline_excel import prepare_export,write_export


def capture(plan,root):
    """Standalone immutable input image, made only when no reading has been applied."""
    root=Path(root);before=root/'before-reading.sqlite3';source=Path(plan['work'])/'messages.sqlite3'
    if before.exists():raise core.Stop('baseline_already_exists')
    task.sources_unchanged(plan);state=core.file_state(source)
    if any(Path(str(source)+s).exists() for s in ('-wal','-shm','-journal')):raise core.Stop('source_sidecar')
    shutil.copyfile(source,before)
    if core.digest(before)!=state['sha256'] or core.file_state(source)!=state:raise core.Stop('baseline_copy_changed')
    core.Writer(root).write('before-reading.json',state)
    return before


def image(path):
    db=sqlite3.connect(':memory:',autocommit=True);db.deserialize(Path(path).read_bytes());db.execute('PRAGMA query_only=ON');return db


def preservation(before,after):
    left=image(before);right=image(after)
    try:
        if left.execute('SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name').fetchall()!=right.execute('SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name').fetchall():raise core.Stop('schema_changed')
        counts={}
        for (table,) in left.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            old=left.execute('SELECT * FROM '+table).fetchall();new=right.execute('SELECT * FROM '+table).fetchall()
            if table=='messages':
                cols=[r[1] for r in left.execute('PRAGMA table_info(messages)')];indices=[i for i,c in enumerate(cols) if c not in ('last_seen_at','last_present_at')]
                if {tuple(r[i] for i in indices) for r in old}!={tuple(r[i] for i in indices) for r in new}:raise core.Stop('original_message_fields_changed')
            elif table in ('runs','message_versions','observations'):
                if not set(old)<=set(new):raise core.Stop('original_history_changed_'+table)
            elif old!=new:raise core.Stop('unrelated_table_changed_'+table)
            counts[table]=dict(before=len(old),after=len(new))
        if right.execute('PRAGMA quick_check').fetchall()!=[('ok',)] or right.execute('PRAGMA foreign_key_check').fetchall():raise core.Stop('integrity_failed')
        return counts
    finally:left.close();right.close()


def report(plan,ledger,root,*,stop_reason='not_attempted'):
    root=Path(root);task.sources_unchanged(plan);baseline=root/'before-reading.sqlite3'
    if core.digest(baseline)!=task.load(root/'before-reading.json')['sha256']:raise core.Stop('baseline_changed')
    preserved=preservation(baseline,Path(plan['work'])/'messages.sqlite3')
    with open_store(baseline) as store:
        store._connection.execute('PRAGMA query_only=ON');old=store.saved_flight_snapshot()
    first=read_saved(plan['work']);second=read_saved(plan['work'])
    if first!=second:raise core.Stop('public_reopen_changed')
    if first.decisions!=old.decisions or first.directory!=old.directory:raise core.Stop('manual_decisions_or_directory_changed')
    oldbook=prepare_export(old,ui_offset='+03:00');book=prepare_export(second,ui_offset='+03:00')
    if len(first.messages)!=len(old.messages):raise core.Stop('message_set_changed')
    current={task.key_id({f:getattr(m,f) for f in task.FIELDS}):m for m in first.messages}
    accepted={r.key for r in book.projection.accepted};review={r.key:r for r in book.projection.clarification};excluded={r.key for r in book.projection.excluded}
    partial=task.load(root/'progress'/'partial.json') if (root/'progress'/'partial.json').exists() else {}
    interrupted=partial.get('key') if partial.get('stage')=='before_read' and task.token(partial['key']) not in ledger.results else None
    manual={task.key_id(v['key']):v for v in plan['manual']};deferred={task.token(v['key']):v for v in plan.get('deferred',[])};results=[]
    for key in plan['all_keys']:
        ident=task.key_id(key);m=current[ident];tuplekey=tuple(key[f] for f in task.FIELDS);v=ledger.results.get(task.token(key)) or deferred.get(task.token(key))
        if ident in manual:
            proof=manual[ident]
            if m.current_version.revision!=proof['expected_revision'] or m.current_version.text is not None:raise core.Stop('manual_basis_changed')
            item=dict(key=key,category='confirmed_no_text',source='user_manual_statement',verification_time=None,reason=proof['statement'])
        elif v and v['outcome']=='read':
            if m.current_version.text!=v['text']:raise core.Stop('reading_not_visible_after_reopen')
            if tuplekey in excluded:raise core.Stop('automatic_read_must_not_override_manual_exclusion')
            category='confirmed_no_text' if v['text']=='' else 'accepted' if tuplekey in accepted else 'clarification' if tuplekey in review else 'text_without_candidate'
            item=dict(key=key,category=category,source=v['source'],verification_time=v['observed_at'],text=v['text'],structure=v['structure'],reason=review[tuplekey].reason_text if tuplekey in review else '')
        else:
            reason=json.dumps(v.get('error_chain'),ensure_ascii=False) if v and v.get('error_chain') else v['reason'] if v else stop_reason
            item=dict(key=key,category='unresolved',source='previous_unresolved' if task.token(key) in deferred else 'automatic_attempt' if v else 'interrupted_attempt' if interrupted==key else 'not_attempted',verification_time=None,reason=reason)
        results.append(item)
    counts=Counter(v['category'] for v in results)
    if sum(counts.values())!=171 or len({task.key_id(v['key']) for v in results})!=171:raise core.Stop('reconciliation_not_disjoint')
    raw_unknown=sum(m.current_version.text is None for m in first.messages)
    metadata=[]
    for label,value in book.sheets['О выгрузке']:
        if label=='Источник':value='Текущий сохранённый набор. Область адресной проверки — исходная очередь171. Фактически завершённые чтения, попытки и неопределённый остаток указаны отдельно; сверка всей очереди не завершена. Полнота чата неизвестна.'
        elif label=='Собственный текст не подтверждён':value=raw_unknown-len(manual)
        elif label=='Ограничение исходных данных':value='Неопределённые записи нельзя считать пустыми или без рейса. Пять ручных результатов с неизвестным временем хранятся отдельно; их прежнее NULL не переписано как автоматическое чтение.'
        metadata.append((label,value))
    metadata.extend([('Ранее оставлено отдельно',len(deferred)),('Адресная очередь',171),('Ручных подтверждений без текста',len(manual)),('Время ручной проверки','Неизвестно; время фиксации не выдано за время проверки'),('Автоматических подтверждённых чтений',sum(v['outcome']=='read' for v in ledger.results.values())),('Автоматических целей с попыткой чтения',len(ledger.results)+len(deferred)+int(interrupted is not None)),('Автоматических целей без попытки',len(plan['records'])-len(ledger.results)-int(interrupted is not None)),('Неопределённых в очереди',counts['unresolved']),('Прежних NULL в рабочей БД',raw_unknown)])
    labels=dict(confirmed_no_text='Подтверждено отсутствие собственного текста',text_without_candidate='Собственный текст без номера',accepted='Принято',clarification='Требует уточнения',unresolved='Неопределённо')
    detail=[('Полный ключ','Результат','Источник проверки','Время проверки (UTC)','Причина','Собственный текст','Ссылка на сообщение')]
    detail.extend((task.key_id(v['key']),labels[v['category']],v['source'],v['verification_time'] or 'неизвестно',v['reason'],v.get('text'),'https://max.ru/c/'+v['key']['chat_id']+'/'+v['key']['source_message_id']) for v in results)
    sheets={**book.sheets,'О выгрузке':metadata,'Проверка 171':detail};book=replace(book,sheets=sheets)
    target=write_export(book,root/'Результат_адресной_проверки_итог.xlsx')
    def totals(p):return dict(accepted=len(p.accepted),clarification=len(p.clarification),manual_excluded=len(p.excluded),automatically_not_included=p.not_included)
    summary=dict(queue=171,manual=5,automatic_read=sum(v['outcome']=='read' for v in ledger.results.values()),categories={k:counts[k] for k in labels},before=totals(oldbook.projection),after=totals(book.projection),public_reopen=True,preservation=preserved,source_fingerprints_unchanged=True,coverage='unknown',work=str(plan['work']),excel=str(target),manual_time='unknown',raw_unknown=raw_unknown,completed_current=len(ledger.results),interrupted_current=int(interrupted is not None),not_attempted_current=len(plan['records'])-len(ledger.results)-int(interrupted is not None),deferred=len(deferred))
    writer=core.Writer(root);writer.write('reconciliation.json',results);writer.write('remaining.json',[v for v in results if v['category']=='unresolved']);writer.write('summary.json',summary)
    task.sources_unchanged(plan)
    return summary


def main(argv=None):
    p=argparse.ArgumentParser(allow_abbrev=False);p.add_argument('action',choices=('capture','finalize'));p.add_argument('--queue',type=Path,required=True);p.add_argument('--queue-sha256',required=True);p.add_argument('--stop-reason',default='not_attempted')
    a=p.parse_args(argv)
    if core.digest(a.queue)!=a.queue_sha256:raise core.Stop('queue_hash_changed')
    plan=task.load(a.queue);rows=task.validate(plan);root=a.queue.parent
    if a.action=='capture':print(capture(plan,root));return 0
    ledger=task.Ledger(root/'progress',rows,a.queue_sha256)
    imported=task.apply_readings(plan,ledger,root)
    result=report(plan,ledger,root,stop_reason=a.stop_reason);result['import']=imported
    print(json.dumps(result,ensure_ascii=False),flush=True);return 0


if __name__=='__main__':raise SystemExit(main())
