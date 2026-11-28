"""Bounded experimental orchestration of existing E1 adapter and public Store API."""
from collections import Counter
from dataclasses import asdict
from datetime import datetime
import html
import json
import os
from pathlib import Path
import time
from urllib.parse import quote

from .access import session_gate
from .experiment import ExperimentError, _Parser, collect_two_passes
from .history_probe import _outside, workspace_path, probe
from .history_probe_session import manual_session
from .managed import bootstrap_store, managed_open
from .max_browser import BrowserAdapter, browser_session, parse_offset
from .private_diagnostics import PrivateDiagnostics
from .private_files import private_directory, check_private
from .storage import MessageKey, RequestedPeriod, RunScope, StorageError, open_store


def _json(path,value):
    pending=path.with_suffix('.pending')
    from .diagnostic_file import annotate, diagnostic_output, path_metrics
    with diagnostic_output(pending, 'w') as stream:
        json.dump(value,stream,ensure_ascii=True,indent=2,default=lambda v:v.isoformat() if isinstance(v,datetime) else str(v))
        stream.flush();os.fsync(stream.fileno())
    try:
        os.replace(pending,path)
    except OSError as error:
        annotate(error, path_metrics(pending, 'after_error'))
        raise


def _storage_uncertain(error):
    return isinstance(error,StorageError) or (isinstance(error,BaseExceptionGroup)
        and any(_storage_uncertain(item) for item in error.exceptions))


def _hard_stop_error(error):
    if _storage_uncertain(error):return True
    if isinstance(error,BaseExceptionGroup):return any(_hard_stop_error(item) for item in error.exceptions)
    return isinstance(error,ExperimentError) and str(error) in {
        'wrong_chat','link_identity_mismatch','selected_chat_title_mismatch',
        'trial_scope_mismatch','session_title_config_mismatch'}


def prepare(root,browser_workspace,period,chat_id,chat_title,ui_offset):
    RunScope('max','max_link',chat_id)
    parse_offset(ui_offset)
    if not isinstance(period,RequestedPeriod) or not isinstance(chat_title,str) or not chat_title.strip():
        raise ExperimentError('explicit_trial_scope_required')
    root=_outside(root)
    browser=workspace_path(browser_workspace)
    private_directory(root,exclusive=True)
    private_directory(root/'control',exclusive=True)
    private_directory(root/'attempts',exclusive=True)
    database=root/'messages.sqlite3'
    with database.open('xb'):
        with open_store(database,create=True):pass
    descriptor=bootstrap_store(database,profile_dir=root/'control')
    _json(root/'trial.json',{'format':1,'storage_id':descriptor.storage_id,
                           'browser_workspace':str(browser),'run_ids':[],
                           'requested_from':period.requested_from.isoformat(),
                           'requested_to':period.requested_to.isoformat(),
                           'chat_id':chat_id,'chat_title':chat_title,'ui_offset':ui_offset})


def _load(root):
    root=_outside(root)
    for path in (root,root/'control',root/'attempts'):check_private(path)
    check_private(root/'trial.json')
    info=json.loads((root/'trial.json').read_text(encoding='utf-8'))
    if set(info)!={'format','storage_id','browser_workspace','run_ids','requested_from','requested_to',
                  'chat_id','chat_title','ui_offset'} or info['format']!=1:
        raise ExperimentError('invalid_trial_manifest')
    return root,info,workspace_path(info['browser_workspace'])


def reserve_attempt(root, *, budget_s=300, scroll_limit=40, source_sha, change_reason=None):
    if budget_s!=300 or scroll_limit!=40:
        raise ExperimentError('trial_budget_requires_new_plan')
    existing=list((root/'attempts').iterdir())
    if any(not p.is_dir() or not p.name.isdigit() or p.name != f'{i:03d}'
           for i,p in enumerate(sorted(existing),1)):
        raise ExperimentError('trial_attempt_limit')
    consumed=0
    for path in existing:
        prior=json.loads((path/'attempt.json').read_text(encoding='utf-8'))
        if prior.get('hard_stop'):
            raise ExperimentError('retry_requires_analysis_and_safe_change')
        # Only positive evidence of no Run command exempts a manual session.
        session=path/'session.json'
        setup=json.loads(session.read_text(encoding='utf-8')) if session.exists() else {}
        if (type(prior.get('run_ids')) is not list or prior['run_ids'] != []
                or type(setup.get('probe_attempts')) is not int or setup['probe_attempts'] != 0):
            consumed+=1
    if consumed>=3:
        raise ExperimentError('trial_attempt_limit')
    number=len(existing)+1
    if number>1:
        previous=json.loads((root/'attempts'/f'{number-1:03d}'/'attempt.json').read_text(encoding='utf-8'))
        if previous.get('hard_stop') or not change_reason or not change_reason.strip():
            raise ExperimentError('retry_requires_analysis_and_safe_change')
    directory=root/'attempts'/f'{number:03d}'
    private_directory(directory,exclusive=True)
    plan={'number':number,'source_sha':source_sha,'budget_s':budget_s,'scroll_limit':scroll_limit,
          'manual_wait_excluded':True,'status':'reserved','run_ids':[],'coverage':'unknown'}
    plan['change_reason']=change_reason
    _json(directory/'attempt.json',plan)
    return directory,plan


def snapshot(store,run_ids):
    observations={run:store.list_run_observations(run) for run in run_ids}
    keys={MessageKey(o.source_system,o.identity_namespace,o.chat_id,o.source_message_id)
          for items in observations.values() for o in items}
    messages={key:store.get_message(key) for key in keys}
    versions={key:store.list_versions(key) for key in keys}
    if any(m is None for m in messages.values()) or len({m.id for m in messages.values()})!=len(keys):
        raise ExperimentError('public_message_identity_mismatch')
    return {'runs':{run:store.get_run(run) for run in run_ids},'observations':observations,
            'messages':messages,'versions':versions}


def export_table(saved,run_ids,directory,attempt=None,*,baseline=None,author_details=None):
    """Render actual per-run observations, never pretend retained versions were reread."""
    selected=run_ids[-2:] if len(run_ids)>=2 else run_ids
    by_pass=[]
    for run in selected:
        by_pass.append({(o.source_system,o.identity_namespace,o.chat_id,o.source_message_id):o
                        for o in saved['observations'][run]})
    while len(by_pass)<2:by_pass.append({})
    rows=[]
    for key in sorted(set(by_pass[0])|set(by_pass[1])):
        a,b=(p.get(key) for p in by_pass)
        payloads=[o.payload if o else None for o in (a,b)]
        issues=[]
        def values(field,transform):
            out=[]
            for number,payload in enumerate(payloads,1):
                if payload is None:out.append('не наблюдалось');continue
                value=payload.get(field)
                out.append(transform(value))
                if field=='author' and value is None:issues.append(f'проход {number}: автор неизвестен/не отображён')
                if field=='text' and value['state']!='complete':issues.append(f"проход {number}: текст {value['state']}")
            return out[0] if out[0]==out[1] else 'Проход 1: '+out[0]+'\nПроход 2: '+out[1]
        timestamp=values('message_time',lambda v:(v.get('value') or v.get('raw')) if v else 'время неизвестно')
        author=values('author',lambda v:v['name'] if v else 'неизвестен/не отображён')
        text=values('text',lambda v:v['value'] if v['value'] is not None else '[текст не извлечён]')
        if a is None:issues.append('нет наблюдения в первом проходе')
        if b is None:issues.append('нет наблюдения во втором проходе; удаление не подтверждено')
        if a is not None and b is not None and a.payload!=b.payload:issues.append('содержимое/метаданные изменились между проходами')
        link='https://max.ru/c/'+quote(key[2],safe='')+'/'+quote(key[3],safe='')
        previous=(baseline or {}).get('messages',{}).get(MessageKey(*key))
        change='новое сообщение' if baseline is not None and previous is None else 'не классифицировано'
        if previous is not None and payloads[0] is not None:
            prior=previous.current_version;payload=payloads[0]
            if payload['text']['state']=='complete' and prior.text!=payload['text']['value']:
                change='наблюдалось изменение текста; редактирование автором требует отдельного свидетельства'
            elif (prior.author_name is None and payload.get('author') is not None
                    and prior.text==payload['text'].get('value') and payload.get('source_edit') is None
                    and prior.message_time_value==(payload.get('message_time') or {}).get('value')):
                change='обогащение: подтверждён ранее неизвестный автор; само по себе не свидетельствует о редактировании'
            else:change='нет обогащения неизвестного автора'
        origins=[]
        for number,payload in enumerate(payloads,1):
            detail=(author_details or {}).get((number,MessageKey(*key)),{})
            if payload is not None and payload.get('author') is None and detail.get('unknown_reason'):
                reasons={'profile_unavailable_confirmed':'MAX подтвердил недоступность профиля',
                    'no_visible_own_avatar_and_group_unconfirmed':'нет видимого аватара этой карточки; продолжение группы не подтверждено',
                    'group_sequence_not_confirmed':'границы и целостность видимой группы не подтверждены',
                    'group_day_context_not_confirmed':'одинаковый контекст даты группы не подтверждён',
                    'group_owner_author_not_confirmed_in_pass':'автор начала группы не подтверждён профилем в этом проходе'}
                issues.append(f"проход {number}: {reasons.get(detail['unknown_reason'],detail['unknown_reason'])}")
            origins.append(payload['author']['origin'] if payload and payload.get('author') else 'unknown')
        rows.append({'datetime':timestamp,'author':author,'text':text,'link':link,
                     'first_result':a.result if a else 'не наблюдалось',
                     'second_result':b.result if b else 'не наблюдалось','issues':issues,
                     'author_origins':origins,'change_classification':change,
                     'first_payload':payloads[0],'second_payload':payloads[1]})
    _json(directory/'comparison.json',{'manual_review':'pending','run_ids':selected,'rows':rows,'attempt':attempt})
    cells=[]
    for row in rows:
        plain=[row['datetime'],row['author'],row['text']]
        content=''.join('<td>'+html.escape(str(value))+'</td>' for value in plain)
        content+='<td><a rel="noopener noreferrer" target="_blank" href="'+html.escape(row['link'],quote=True)+'">ссылка</a></td>'
        content+=''.join('<td>'+html.escape(str(row[field]))+'</td>' for field in ('first_result','second_result'))
        labels={'message_header':'Заголовок','profile':'Профиль','group_continuation':'Подтверждённая группа','unknown':'Неизвестно'}
        content+='<td>'+html.escape(' / '.join(labels.get(v,v) for v in row['author_origins']))+'</td><td>'+html.escape(row['change_classification'])+'</td>'
        content+='<td>'+html.escape('; '.join(row['issues']))+'</td>'
        cells.append('<tr>'+content+'</tr>')
    banner=html.escape(json.dumps(attempt or {},ensure_ascii=False))
    document='''<!doctype html><meta charset="utf-8"><title>Ручная сверка периода</title>
<style>body{font:14px sans-serif}table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:6px;vertical-align:top}td{white-space:pre-wrap;max-width:650px}</style>
<h1>Ручная сверка — ещё не выполнена</h1><p>Coverage unknown. Отсутствие во втором проходе не означает удаления. Фото не распознавались. Таблица содержит переписку: не публиковать.</p>
'''+ '<p>Состояние попытки/ошибки: '+banner+'</p>'+'''<table><tr><th>Дата/время UI</th><th>Автор</th><th>Текст</th><th>Ссылка</th><th>Первый проход</th><th>Второй проход</th><th>Источники авторов</th><th>Классификация изменения</th><th>Ошибки/расхождения</th></tr>'''+''.join(cells)+'</table>'
    (directory/'comparison.html').write_text(document,encoding='utf-8')
    return rows


def execute(root,info,directory,plan,page,config,contract,scope,offset,*,sample_check=True,author_contract=None):
    diagnostics=PrivateDiagnostics(directory)
    period=RequestedPeriod(info['requested_from'],info['requested_to'])
    if (scope.chat_id!=info['chat_id'] or config['ui_offset']!=info['ui_offset']
            or config['chat_title']!=info['chat_title']):
        raise ExperimentError('trial_scope_mismatch')
    deadline=time.monotonic()+max(0,plan['budget_s']-plan.get('startup_ms',0)/1000)
    adapter=BrowserAdapter(page,contract,scope,period,offset,expected_title=config['chat_title'],
        deadline=deadline,scroll_limit=plan['scroll_limit'],diagnostics=diagnostics,require_period_guide=True,
        author_contract=author_contract,ui_zone=config.get('ui_zone'))
    before=None; failure=None;initial=None
    def started(run):
        plan['run_ids'].append(run);info['run_ids'].append(run)
        _json(root/'trial.json',info);_json(directory/'attempt.json',plan)
    try:
        with managed_open(info['storage_id'],profile_dir=root/'control') as store:
            if author_contract is not None:initial=snapshot(store,info['run_ids'])
            if sample_check:
                plan['stage']='initial_sample_diagnostic';_json(directory/'attempt.json',plan)
                probe(adapter,sample_only=True,budget_s=30,save=lambda value:_json(directory/'sample.json',value))
            else:
                adapter.preflight()
            plan['stage']='two_independent_passes';_json(directory/'attempt.json',plan)
            result=collect_two_passes(store,adapter,scope,period,allow_empty=True,require_common=False,run_started=started)
            plan['result']=asdict(result)
            before=snapshot(store,info['run_ids'])
            plan['status']='passes_finished'
    except BaseException as error:
        failure=error
        diagnostics.failure(plan.get('stage','preflight'),error,page)
        plan['status']='failed';plan['error_type']=type(error).__name__
        if _hard_stop_error(error):
            plan['hard_stop']=True
    finally:
        plan['scrolls']=adapter.scrolls;plan['pass_stops']=adapter.pass_stops
        plan['elapsed_ms']=int((time.monotonic()-(deadline-plan['budget_s']))*1000)
        _json(directory/'attempt.json',plan)
    # A storage exception is an uncertain outcome, never a reason to force reopen/recovery.
    if failure is not None and _storage_uncertain(failure):raise failure
    with managed_open(info['storage_id'],profile_dir=root/'control') as reopened:
        after=snapshot(reopened,info['run_ids'])
        if before is not None and before!=after:raise ExperimentError('reopen_verification_failed')
        table_context={key:plan[key] for key in ('status','stage','error_type','pass_stops') if key in plan}
        table_context.update({key:info[key] for key in ('requested_from','requested_to','ui_offset')})
        table_context['coverage']='unknown'
        rows=export_table(after,plan['run_ids'],directory,table_context,baseline=initial,
                          author_details=adapter.author_outcomes)
        if author_contract is not None:
            details=[{'pass':number,'run_id':plan['run_ids'][number-1] if len(plan['run_ids'])>=number else None,
                      'source_message_id':key.source_message_id,**value}
                     for (number,key),value in adapter.author_outcomes.items()]
            _json(directory/'author-results.json',details)
            plan['author_profile_opens']=adapter.author_profile_opens
            plan['author_copy_operations']=adapter.author_copy_count
        counts={str(run):dict(Counter(o.result for o in after['observations'][run])) for run in plan['run_ids']}
        plan['public_reopen_verified']=before is not None
        plan['public_api_read_after_reopen']=True
        plan['unique_messages_all_attempts']=len(after['messages'])
        plan['observations_all_attempts']=sum(map(len,after['observations'].values()))
        plan['versions_all_attempts']=sum(map(len,after['versions'].values()))
        plan['results_by_run']=counts;plan['manual_review']='pending';plan['comparison_rows']=len(rows)
        _json(directory/'attempt.json',plan)
    if failure is not None:raise failure
    return {'stop':'two_passes_reopened','command_outcome':'not_completed','coverage':'unknown'}


def main(argv=None):
    parser=_Parser(description='One bounded period trial using the existing E1 adapter/Store.',allow_abbrev=False,color=False)
    parser.add_argument('command',choices=('prepare','session'))
    parser.add_argument('--root',required=True)
    parser.add_argument('--browser-workspace')
    parser.add_argument('--browsers')
    parser.add_argument('--source-sha')
    parser.add_argument('--skip-sample',action='store_true')
    parser.add_argument('--from',dest='start')
    parser.add_argument('--to',dest='end')
    parser.add_argument('--chat-id')
    parser.add_argument('--chat-title')
    parser.add_argument('--ui-offset')
    parser.add_argument('--change-reason')
    args=parser.parse_args(argv)
    try:
        if args.command=='prepare':
            prepare(args.root,args.browser_workspace,RequestedPeriod(args.start,args.end),
                    args.chat_id,args.chat_title,args.ui_offset)
            print('{"code":"trial_prepared"}');return 0
        if os.environ.get('DEBUG') or os.environ.get('PWDEBUG'):raise ExperimentError('debug_logging_forbidden')
        root,info,browser= _load(args.root)
        if not args.source_sha or len(args.source_sha)!=40 or any(c not in '0123456789abcdef' for c in args.source_sha):
            raise ExperimentError('source_sha_required')
        os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(Path(args.browsers).resolve(strict=True))
        with session_gate(profile_dir=browser,mode='maintenance',timeout=0):
            directory,plan=reserve_attempt(root,source_sha=args.source_sha,change_reason=args.change_reason)
            def save(value):_json(directory/'session-report.json',value)
            started=time.monotonic()
            try:
                with browser_session(browser/'browser-profile','https://web.max.ru') as page:
                    plan['startup_ms']=int((time.monotonic()-started)*1000)
                    def operation(page,config,contract,scope,offset):
                        session=json.loads((directory/'session.json').read_text(encoding='utf-8'))
                        plan['startup_ms']+=session.get('setup_action_ms',0)
                        _json(directory/'active-config.json',config)
                        _json(directory/'active-dom-contract.json',{'format':1,**asdict(contract)})
                        return execute(root,info,directory,plan,page,config,contract,scope,offset,sample_check=not args.skip_sample)
                    manual_session(page,browser,directory,save,info['chat_title'],
                                   startup_s=plan['startup_ms']/1000,operation=operation)
            except BaseException as error:
                PrivateDiagnostics(directory).failure('session_or_cleanup',error)
                if plan['status']=='passes_finished' or _hard_stop_error(error):plan['hard_stop']=True
                plan['status']='session_failed';plan['session_error_type']=type(error).__name__
                _json(directory/'attempt.json',plan)
                raise
        print('{"code":"trial_session_closed"}');return 0
    except KeyboardInterrupt:print('{"code":"trial_cancelled_preserve_files"}');return 130
    except BaseException:print('{"code":"trial_stopped_preserve_files"}');return 1


if __name__=='__main__':raise SystemExit(main())
