"""Explicit existing-set enrichment session, with verified backup before writes.

No scheduler, report analytics or profile-based author lookup. All output is
private. Authentication is signalled through a file, never stdin.
"""
import argparse
import os
from dataclasses import asdict,replace
import json
from pathlib import Path
import re
import time
from uuid import uuid4
from .access import session_gate
from .managed import managed_open
from .period_trial import snapshot, _storage_uncertain
from .history_probe import load_probe_config
from .max_browser import browser_session
from .chat_navigation import ChatNavigator
from .reply_diagnostics import ReplyDiagnostics
from .reply_ui import EDITOR_JS,DEFAULT_SETTINGS,assert_empty
from .private_diagnostics import _AUTH_UI_JS
from .private_files import private_directory
from .author_enrichment import ReplyBrowserAdapter,enrich_pass
from .storage import RequestedPeriod,StorageError
from .experiment import ExperimentError


class NoTextNavigation(ChatNavigator):
    def _event(self,name):
        if name=='search_exact_title':raise ExperimentError('navigation_search_requires_text_input')
        return super()._event(name)

    def _goto(self,url):
        before=len(self.report.get('navigation_errors',[]))
        super()._goto(url)
        if len(self.report.get('navigation_errors',[]))!=before:
            raise ExperimentError('navigation_input_result_unknown')


def verified_source(source_sha):
    import subprocess
    repository=Path(__file__).resolve().parents[2]
    actual=subprocess.check_output(['git','-C',str(repository),'rev-parse','HEAD'],text=True).strip()
    if actual!=source_sha or subprocess.run(['git','-C',str(repository),'diff','--quiet','HEAD','--','src']).returncode:
        raise ExperimentError('reviewed_source_sha_mismatch')


def execute(root,browser_root,*,source_sha,budget_s=600,scroll_limit=40):
    verified_source(source_sha)
    root=Path(root);browser_root=Path(browser_root)
    info=json.loads((root/'trial.json').read_text(encoding='utf-8'))
    reports=root/'reply-author-enrichment';private_directory(reports,exclusive=not reports.exists())
    directory=reports/str(uuid4());private_directory(directory,exclusive=True)
    def save(name,value):
        path=directory/name;temp=path.with_suffix(path.suffix+'.tmp')
        temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding='utf-8');temp.replace(path)
    # Shared receipts across changed SHA/retries; no per-commit budget reset.
    for attempt in range(1,4):
        try:receipt=(reports/f'authorization-{attempt}.json').open('x',encoding='utf-8');break
        except FileExistsError:continue
    else:raise ExperimentError('three_author_launch_budget_exhausted')
    with receipt:json.dump({'directory':str(directory),'source_sha':source_sha},receipt)
    plan={'source_sha':source_sha,'attempt':attempt,'budget_s':budget_s,'scroll_limit':scroll_limit,
          'status':'prepared','run_ids':[],'coverage':'unknown','manual_author_review':'pending'}
    save('plan.json',plan)
    config,contract,scope,offset=load_probe_config(browser_root)
    if scope.chat_id!=info['chat_id'] or config['chat_title']!=info['chat_title']:
        raise ExperimentError('enrichment_scope_mismatch')
    fields=('message','day','text','clock','author','menu_button','chat_title','context_target','context_media')
    contract=replace(contract,**{f:re.sub(r'\.svelte-[A-Za-z0-9_-]+','',getattr(contract,f))
        for f in fields if getattr(contract,f) is not None},timeline='.history .scrollListScrollable')
    save('dom-contract.json',asdict(contract))
    period=RequestedPeriod(info['requested_from'],info['requested_to'])
    initial=None;final=None;failure=None;unsafe_store=False
    diagnostics=ReplyDiagnostics(directory)
    def started(run):
        plan['run_ids'].append(run);info['run_ids'].append(run)
        temporary=root/'trial.json.tmp'
        temporary.write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8');temporary.replace(root/'trial.json')
        save('plan.json',plan)
    try:
      with session_gate(profile_dir=browser_root,mode='maintenance',timeout=0):
       with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        initial=snapshot(store,info['run_ids'])
        if any(run.status=='running' for run in initial['runs'].values()):
            raise ExperimentError('unfinished_previous_run_requires_reconciliation')
        keys=sorted(initial['messages'],key=lambda k:k.source_message_id)
        if not keys:raise ExperimentError('no_saved_messages')
        save('baseline.json',{'messages':{k.source_message_id:asdict(v) for k,v in initial['messages'].items()},
            'counts':counts(initial)})
        plan['stage']='verified_backup_and_schema'
        save('plan.json',plan)
        backup=store.enable_reply_authors(directory/'before.sqlite3')
        save('verified-backup.json',asdict(backup))
        # Backup/migration is complete before browser input and run creation.
        deadline=time.monotonic()+budget_s
        plan['stage']='browser';save('plan.json',plan)
        with browser_session(browser_root/'browser-profile','https://web.max.ru',deadline=deadline) as page:
          try:
            if page.evaluate(_AUTH_UI_JS):
                plan['stage']='manual_auth_wait';save('plan.json',plan)
                print(json.dumps({'manual_auth_required':True,'directory':str(directory)}),flush=True)
                start=time.monotonic();signal=directory/'auth-ready.json'
                while not signal.exists():
                    if time.monotonic()-start>1800:raise ExperimentError('manual_auth_wait_limit')
                    time.sleep(.2)
                if json.loads(signal.read_text())!={'user_confirmed':True} or page.evaluate(_AUTH_UI_JS):
                    raise ExperimentError('manual_auth_unconfirmed')
                deadline+=time.monotonic()-start
            state=page.evaluate(EDITOR_JS,DEFAULT_SETTINGS)
            save('editor-before-navigation.json',state)
            assert_empty(state,configured=bool(state['global_editor_count']))
            adapter=ReplyBrowserAdapter(page,contract,scope,period,offset,expected_title=info['chat_title'],
                deadline=deadline,scroll_limit=scroll_limit,diagnostics=diagnostics)
            navigation=NoTextNavigation(adapter,deadline=min(deadline,time.monotonic()+60),
                save=lambda value:save('navigation.json',value),initial_transitions=1)
            plan['stage']='navigation';save('plan.json',plan)
            navigation.open(f'https://max.ru/c/{scope.chat_id}/{keys[0].source_message_id}')
            adapter.deadline=deadline
            for number in (1,2):
                plan['stage']=f'author_pass_{number}';save('plan.json',plan)
                # Existing Store set, independently re-found/read on each pass.
                run,outcomes=enrich_pass(store,adapter,keys,
                    save=lambda name,value:save(f'pass-{number}-{name}',value),run_started=started)
                save(f'pass-{number}-result.json',{'run_id':run,'outcomes':outcomes})
                print(json.dumps({'pass_completed':number,'run_id':run,'messages':len(outcomes)}),flush=True)
            final=snapshot(store,info['run_ids']);plan['status']='passes_finished'
          except BaseException as error:
            diagnostics.failure(plan.get('stage','scenario'),error,page=page)
            raise
        plan['browser_closed']=True;save('plan.json',plan)
    except BaseException as error:
        failure=error;unsafe_store=_storage_uncertain(error)
        diagnostics.failure(plan.get('stage','preparation'),error)
        plan.update(status='failed',error_type=type(error).__name__,error=str(error))
        save('plan.json',plan)
    if not unsafe_store and initial is not None:
        with managed_open(info['storage_id'],profile_dir=root/'control') as reopened:
            after=snapshot(reopened,info['run_ids'])
            if final is not None and final!=after:raise ExperimentError('author_reopen_mismatch')
            for run,record in initial['runs'].items():
                if after['runs'][run]!=record or after['observations'][run]!=initial['observations'][run]:
                    raise ExperimentError('previous_history_changed')
            for key,versions in initial['versions'].items():
                if after['versions'][key][:len(versions)]!=versions:
                    raise ExperimentError('previous_versions_changed')
            plan['public_reopen_verified']=True
            plan['before_counts']=counts(initial);plan['after_counts']=counts(after)
            rows=[]
            outcomes=[]
            for number in (1,2):
                path=directory/f'pass-{number}-author-outcomes.json'
                outcomes.append({r['source_message_id']:r for r in json.loads(path.read_text(encoding='utf-8'))} if path.exists() else {})
            for key,record in initial['messages'].items():
                old=record.current_version;new=after['messages'][key].current_version
                if (old.text,old.message_time_value,old.message_time_raw,old.message_time_zone)!=(new.text,new.message_time_value,new.message_time_raw,new.message_time_zone):
                    raise ExperimentError('author_enrichment_changed_content')
                if old.author_name and old.author_name!=new.author_name:raise ExperimentError('known_author_changed')
                rows.append({'link':f'https://max.ru/c/{key.chat_id}/{key.source_message_id}',
                    'before':old.author_name,'after':new.author_name,'origin':new.author_name_origin,
                    'versions_before':len(initial['versions'][key]),'versions_after':len(after['versions'][key]),
                    'passes':[value.get(key.source_message_id,{'result':'not_reached'}) for value in outcomes]})
            save('comparison.json',rows)
            plan['known_authors']=sum(r['after'] is not None for r in rows)
            plan['unknown_authors']=sum(r['after'] is None for r in rows)
            save('plan.json',plan)
    if failure is not None:raise failure
    return directory,plan


def counts(saved):
    return {'messages':len(saved['messages']),'observations':sum(map(len,saved['observations'].values())),
            'versions':sum(map(len,saved['versions'].values()))}


class _Parser(argparse.ArgumentParser):
    def error(self,message):
        raise ExperimentError('invalid_arguments')


def main(argv=None):
    parser=_Parser(allow_abbrev=False)
    parser.add_argument('--root',required=True,type=Path);parser.add_argument('--browser-root',required=True,type=Path)
    parser.add_argument('--source-sha',required=True)
    try:
        args=parser.parse_args(argv)
        if os.environ.get('DEBUG') or os.environ.get('PWDEBUG'):
            raise ExperimentError('debug_logging_forbidden')
        directory,plan=execute(args.root,args.browser_root,source_sha=args.source_sha)
        print(json.dumps({'directory':str(directory),'status':plan['status'],'known':plan['known_authors'],'unknown':plan['unknown_authors']}))
        return 0
    except (Exception,KeyboardInterrupt,BaseExceptionGroup):
        # Full call logs belong only to the private attempt directory.
        print(json.dumps({'status':'stopped','code':'reply_author_session_failed'}))
        return 1

if __name__=='__main__':raise SystemExit(main())
