"""Explicit two-pass reply linking on a verified copy; never a scheduler."""
from dataclasses import asdict,replace
from datetime import datetime,UTC
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import time
from uuid import uuid4
from .access import session_gate
from .history_probe import _outside,load_probe_config
from .history_reply_probe import ensure_reviewed_source,require_authenticated,wait_manual_auth,QuoteProbeAdapter,AuthRequired
from .reply_author_session import NoTextNavigation
from .max_browser import browser_session
from .private_files import private_directory,check_private
from .private_diagnostics import _AUTH_UI_JS
from .reply_diagnostics import ReplyDiagnostics
from .reply_ui import EDITOR_JS,DEFAULT_SETTINGS,assert_empty
from .managed import managed_open,_load
from .period_trial import snapshot,_json,_storage_uncertain
from .storage import RequestedPeriod,StorageError
from .message_register import _local,message_link
from .reply_processing import process_set
from .reply_reporting import snapshot_relations
from .experiment import ExperimentError


class SafeReplyAdapter(QuoteProbeAdapter):
    def _copy_key(self,node):
        # Navigation may restore a draft that was absent on the previous screen.
        # Guard the destination composer before the first native menu input.
        require_authenticated(self.page)
        assert_empty(self.page.evaluate(EDITOR_JS,DEFAULT_SETTINGS))
        return super()._copy_key(node)


def execute(root,browser_root,*,source_sha,expected_count=14,budget_s=600,scroll_limit=28,priority_ids=()):
    if not 30<=budget_s<=600 or not 0<=scroll_limit<=28:raise ExperimentError('reply_session_limits')
    root=_outside(root);browser_root=_outside(browser_root)
    check_private(root);check_private(browser_root/'browser-profile');ensure_reviewed_source(source_sha)
    info=json.loads((root/'trial.json').read_text(encoding='utf-8'))
    config,contract,scope,offset=load_probe_config(browser_root)
    if scope.chat_id!=info['chat_id']:raise ExperimentError('reply_session_scope_mismatch')
    fields=('message','day','text','clock','author','menu_button','chat_title','context_target','context_media')
    contract=replace(contract,**{f:re.sub(r'\.svelte-[A-Za-z0-9_-]+','',getattr(contract,f)) for f in fields if getattr(contract,f) is not None},timeline='.history .scrollListScrollable')
    attempts=root/'reply-attempts';private_directory(attempts)
    past=[json.loads(p.read_text(encoding='utf-8')) for p in attempts.glob('*/report.json')]
    used=sum(bool(p.get('browser_launch_invoked')) for p in past)
    if used>=3:raise ExperimentError('reply_session_launch_budget_exhausted')
    directory=attempts/str(uuid4());private_directory(directory,exclusive=True)
    save=lambda name,value:_json(directory/name,value)
    report={'source_sha':source_sha,'status':'preparing','stage':'admission','browser_launch_invoked':False,'browser_closed':False,
        'max_launches':3,'budget_s':budget_s,'scroll_limit':scroll_limit,'run_ids':[],'passes':[],
        'coverage':'unknown','expected_count':expected_count}
    save('report.json',report);diag=ReplyDiagnostics(directory);page=None
    start=time.monotonic();deadline=start+budget_s
    try:
      with session_gate(profile_dir=browser_root,mode='maintenance',timeout=0):
       with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        if Path(_load(root/'control').active.path).resolve()!=(root/'messages.sqlite3').resolve():raise ExperimentError('reply_source_path_mismatch')
        baseline=snapshot(store,info['run_ids'])
        previous=json.loads((root/'reply-runs.json').read_text()) if (root/'reply-runs.json').exists() else []
        if any(store.get_run(r).status=='running' for r in (*info['run_ids'],*previous)):raise ExperimentError('running_run_requires_reconciliation')
        period=RequestedPeriod(info['requested_from'],info['requested_to'])
        keys=sorted((k for k,m in baseline['messages'].items() if period.requested_from<=_local(m,offset)<period.requested_to),
                    key=lambda k:(_local(baseline['messages'][k],offset),k.source_message_id))
        if len(keys)!=expected_count:raise ExperimentError('reply_expected_set_count_changed')
        if (not isinstance(priority_ids,(tuple,list)) or any(not isinstance(v,str) for v in priority_ids) or
            len(priority_ids)!=len(set(priority_ids)) or
            any(v not in {k.source_message_id for k in keys} for v in priority_ids)):
            raise ExperimentError('reply_priority_not_existing_unique_set')
        rank={value:index for index,value in enumerate(priority_ids)}
        keys.sort(key=lambda k:rank.get(k.source_message_id,len(rank)))
        if any(baseline['messages'][k].current_version.text is None for k in keys):raise ExperimentError('reply_saved_text_unavailable')
        before=snapshot_relations(store,keys)
        save('baseline.json',{'keys':[asdict(k) for k in keys],'main_counts':{'messages':len(baseline['messages']),'observations':sum(map(len,baseline['observations'].values())),'versions':sum(map(len,baseline['versions'].values()))},
             'relation_observations':sum(map(len,before['observations'].values())),'relation_versions':sum(map(len,before['versions'].values()))})
        report['stage']='verified_backup_and_migration';save('report.json',report)
        backup=store.enable_reply_relations(directory/'before.sqlite3',timeout=30);save('verified-backup.json',asdict(backup))
        if snapshot(store,info['run_ids'])!=baseline:raise ExperimentError('reply_migration_changed_messages')
        report.update(stage='browser',status='running',browser_launch_invoked=True,launch_number=used+1);save('report.json',report)
        with browser_session(browser_root/'browser-profile','https://web.max.ru',deadline=deadline) as page:
          try:
            if page.evaluate(_AUTH_UI_JS):deadline=wait_manual_auth(page,deadline,report,save,directory)
            require_authenticated(page)
            state=page.evaluate(EDITOR_JS,DEFAULT_SETTINGS);assert_empty(state,configured=bool(state['global_editor_count']))
            adapter=SafeReplyAdapter(page,contract,scope,period,offset,expected_title=config['chat_title'],
                deadline=deadline,scroll_limit=scroll_limit,diagnostics=diag)
            report['stage']='open_target_chat';save('report.json',report)
            nav=NoTextNavigation(adapter,deadline=min(deadline,time.monotonic()+30),save=lambda v:save('initial-navigation.json',v),initial_transitions=1)
            try:nav.open(message_link(keys[0]))
            except ExperimentError as error:
                if str(error)!='manual_auth_required':raise
                deadline=wait_manual_auth(page,deadline,report,save,directory);adapter.deadline=deadline
                nav=NoTextNavigation(adapter,deadline=min(deadline,time.monotonic()+30),save=lambda v:save('initial-after-auth.json',v),initial_transitions=0)
                nav.open(message_link(keys[0]))
            for number in (1,2):
                report['stage']=f'pass_{number}';save('report.json',report)
                def started(run):
                    report['run_ids'].append(run);previous.append(run)
                    _json(root/'reply-runs.json',previous);save('report.json',report)
                def navigate(key,index):
                    adapter._budget();require_authenticated(page)
                    navigation=NoTextNavigation(adapter,deadline=min(deadline,time.monotonic()+30),
                        save=lambda v:save(f'pass-{number}-navigation-{index}.json',v),initial_transitions=0)
                    navigation.open(message_link(key));adapter.deadline=deadline
                run,outcomes=process_set(store,adapter,keys,baseline['messages'],navigate=navigate,source_sha=source_sha,
                    confirmed_ui_offset=info['ui_offset'],
                    save=lambda name,value:save(f'pass-{number}-{name}',value),run_started=started)
                state=snapshot_relations(store,keys)
                report['passes'].append({'number':number,'run_id':run,'checked':len(outcomes),'results':{s:sum(o['state']==s for o in outcomes) for s in ('confirmed','no_quote_checked','failed')},
                    'relation_observations':sum(map(len,state['observations'].values())),'relation_versions':sum(map(len,state['versions'].values()))})
                save(f'pass-{number}-snapshot.json',{'records':{message_link(k):asdict(r) if r else None for k,r in state['records'].items()}})
                saved=store.backup_to(directory/f'after-pass-{number}.sqlite3',timeout=30);save(f'after-pass-{number}-backup.json',asdict(saved));save('report.json',report)
            report['status']='passes_finished';report['stage']='public_snapshot'
            if snapshot(store,info['run_ids'])!=baseline:raise ExperimentError('reply_pass_changed_message_history')
            final=snapshot_relations(store,keys)
          except BaseException as error:
            if page.evaluate(_AUTH_UI_JS):
                diag.failure(report['stage'],error)
                deadline=wait_manual_auth(page,deadline,report,save,directory)
            else:diag.failure(report['stage'],error,page=page)
            raise
        report['browser_closed']=True
       # Public API reopen is independent of the browser and uses the same scope.
       with managed_open(info['storage_id'],profile_dir=root/'control') as reopened:
        if snapshot(reopened,info['run_ids'])!=baseline or snapshot_relations(reopened,keys)!=final:
            raise ExperimentError('reply_reopen_mismatch')
       report.update(status='completed',stage='finished',reopen_verified=True)
    except BaseException as error:
        if page is not None:
            try:report['browser_closed']=page.is_closed()
            except BaseException:pass
        report.update(status='stopped',error_type=type(error).__name__,error=str(error),storage_uncertain=_storage_uncertain(error))
        diag.failure(report['stage'],error)
        raise
    finally:
        report['elapsed_s']=time.monotonic()-start;save('report.json',report)
    return directory,report


def main(argv=None):
    from .message_register import _Parser
    parser=_Parser(allow_abbrev=False)
    parser.add_argument('--root',type=Path,required=True);parser.add_argument('--browser-root',type=Path,required=True)
    parser.add_argument('--source-sha',required=True)
    parser.add_argument('--prioritize-message',action='append',default=[])
    try:
        args=parser.parse_args(argv)
        if os.environ.get('DEBUG') or os.environ.get('PWDEBUG'):raise ExperimentError('debug_logging_forbidden')
        directory,report=execute(args.root,args.browser_root,source_sha=args.source_sha,priority_ids=tuple(args.prioritize_message))
        print(json.dumps({'status':report['status'],'passes':len(report['passes']),'reopen':report.get('reopen_verified',False)}));return 0
    except (Exception,KeyboardInterrupt,BaseExceptionGroup):
        print(json.dumps({'status':'stopped','code':'reply_session_stopped'}));return 1


if __name__=='__main__':raise SystemExit(main())
