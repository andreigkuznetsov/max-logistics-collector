"""Pinned risk73 queue, private durable progress, one headless authorization."""
from pathlib import Path
from hashlib import sha256
from dataclasses import asdict
from collections import Counter
from uuid import uuid4
from types import SimpleNamespace
import argparse
import csv
import json
import os
import shutil
import sys
import time

import recheck83 as core

TOTAL_S, RESERVE_S, PORTION, MIN_START_S = 10800, 120, 20, 45
QUEUE_HASH = 'a18d3531e05078d4b6a072215fd5714d331ea69f925f355a2a58e4f62342017f'


def key_id(key):
    fields=('source_system','identity_namespace','chat_id','source_message_id')
    if set(key)!=set(fields) or any(not isinstance(key[f],str) or not key[f] for f in fields):
        raise core.Stop('invalid_full_key')
    return json.dumps(key,sort_keys=True,ensure_ascii=False,separators=(',',':'))


def token(key):
    return sha256(key_id(key).encode('utf8')).hexdigest()


def select_remaining(candidates, confirmed):
    """Selection by full key only; names/text and bare message IDs never dedupe."""
    known={key_id(k) for k in confirmed}
    seen=set();remaining=[];excluded=[]
    for row in candidates:
        k=key_id(row['key'])
        if k in seen:raise core.Stop('duplicate_risk_full_key')
        seen.add(k)
        if k in known:excluded.append(row['key'])
        else:remaining.append(row)
    return remaining,excluded


def validate_queue(plan):
    rows=plan['records'];control=plan['control']
    if plan['runtime_sha']!=core.RUNTIME or len(rows)!=446 or len({key_id(r['key']) for r in rows})!=446:
        raise core.Stop('queue_scope_or_size_changed')
    if key_id(control['key']) in {key_id(r['key']) for r in rows}:
        raise core.Stop('control_inside_queue')
    if len(plan['excluded_confirmed_keys'])!=8 or len({key_id(k) for k in plan['excluded_confirmed_keys']})!=8:
        raise core.Stop('exclusion_evidence_changed')
    if {key_id(k) for k in plan['excluded_confirmed_keys']} & {key_id(r['key']) for r in rows}:
        raise core.Stop('confirmed_key_reintroduced')
    expected_scope=tuple(control['key'][k] for k in ('source_system','identity_namespace','chat_id'))
    for row in [control,*rows]:
        if tuple(row['key'][k] for k in ('source_system','identity_namespace','chat_id'))!=expected_scope:
            raise core.Stop('foreign_scope')
        old=row['expected_saved_version']
        if not isinstance(old['author_name'],str) or not old['author_name']:
            raise core.Stop('baseline_author_missing')
        for name,field in [('text','text'),('author','author_name')]:
            if sha256(json.dumps(old[field],ensure_ascii=False).encode()).hexdigest()!=row[f'expected_{name}_sha256']:
                raise core.Stop('baseline_hash_changed')
    if any(r['historical_author_origin']!='reply_panel' or not r['author_binding_recheck']
           or r['expected_saved_version']['text'] is None for r in rows):
        raise core.Stop('other_risk_category')
    return rows


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


class Budget:
    """One persisted wall deadline, additionally capped by monotonic time."""
    def __init__(self, root, *, resume=False, wall=None, clock=None):
        self.wall=wall or time.time;self.clock=clock or time.monotonic
        writer=core.Writer(root);path=Path(root)/'authorization.json'
        if path.exists():
            if not resume:raise core.Stop('resume_flag_required')
            self.authorization=load_json(path)
        else:
            if resume:raise core.Stop('authorization_missing')
            now=self.wall()
            self.authorization=dict(queue_sha256=QUEUE_HASH,budget_s=TOTAL_S,started_epoch=now,
                                    expires_epoch=now+TOTAL_S,authorization_id=str(uuid4()))
            writer.write('authorization.json',self.authorization)
        a=self.authorization
        if a['queue_sha256']!=QUEUE_HASH or a['budget_s']!=TOTAL_S or a['expires_epoch']-a['started_epoch']!=TOTAL_S:
            raise core.Stop('authorization_changed')
        if self.wall()<a['started_epoch']-1:raise core.Stop('wall_clock_rollback')
        last=Path(root)/'budget-last.json'
        if last.exists() and self.wall()<load_json(last)['last_wall']-1:raise core.Stop('wall_clock_rollback')
        self.writer=writer
        self.last_wall=self.wall()
        self.end=self.clock()+max(0,a['expires_epoch']-self.wall())

    def remaining(self):
        now=self.wall()
        if now<self.last_wall-1:raise core.Stop('wall_clock_rollback')
        self.last_wall=max(self.last_wall,now)
        return min(self.end-self.clock(),self.authorization['expires_epoch']-now)

    def action_deadline(self):
        return self.clock()+max(0,self.remaining()-RESERVE_S)

    def can_start(self):
        left=self.remaining()
        self.writer.write('budget-last.json',dict(last_wall=self.last_wall))
        return left>RESERVE_S+MIN_START_S


class Ledger:
    def __init__(self, root, rows, *, queue_hash=QUEUE_HASH):
        self.queue_hash=queue_hash
        self.root=Path(root);self.rows={token(r['key']):r for r in rows};self.results={}
        self.writer=core.Writer(root)
        for path in sorted((self.root/'records').glob('*.json')):
            result=load_json(path);self.validate(result)
            ident=token(result['key'])
            if path.name!=ident+'.json' or ident in self.results:raise core.Stop('ledger_duplicate_or_foreign_file')
            self.results[ident]=result

    def validate(self,value):
        ident=token(value['key'])
        if ident not in self.rows or value.get('queue_sha256')!=self.queue_hash:
            raise core.Stop('ledger_queue_changed')
        row=self.rows[ident];old=row['expected_saved_version']
        if value['label']!=row['label'] or value['old_text']!=old['text'] or value['old_author']!=old['author_name']:
            raise core.Stop('ledger_baseline_changed')
        if value['outcome']=='unverified':
            if value.get('id_confirmed') is not False or not value.get('safe_after_failure') or not value.get('reason'):
                raise core.Stop('unverified_evidence_missing')
        elif value['outcome'] in ('match','difference'):
            if not value.get('id_confirmed') or not value.get('safe') or not isinstance(value['current_author'],str) or not value['current_author']:
                raise core.Stop('ledger_identity_evidence_missing')
            text_equal=value['current_text']==old['text'];author_equal=value['current_author']==old['author_name']
            if value['text_equal']!=text_equal or value['author_equal']!=author_equal or value['outcome']!=('match' if text_equal and author_equal else 'difference'):
                raise core.Stop('ledger_comparison_changed')
        else:raise core.Stop('ledger_outcome_invalid')

    def contains(self,row):return token(row['key']) in self.results

    def commit(self,value):
        self.validate(value);ident=token(value['key'])
        if ident in self.results or (self.root/'records'/f'{ident}.json').exists():
            raise core.Stop('completed_key_must_not_repeat')
        self.writer.write('records/'+ident+'.json',value)
        self.results[ident]=value

    def counts(self):
        counts=Counter(v['outcome'] for v in self.results.values())
        return dict(processed=len(self.results),verified=counts['match']+counts['difference'],
                    match=counts['match'],difference=counts['difference'],
                    failed_unverified=counts['unverified'],not_attempted=len(self.rows)-len(self.results),
                    unverified=len(self.rows)-counts['match']-counts['difference'])


def read_controls(control, expected, read, writer, budget):
    values=[];end=min(budget.action_deadline(),time.monotonic()+180)
    for cycle in (1,2):
        if not budget.can_start():raise core.Stop('budget_before_control')
        writer.write('partial.json',dict(stage='headless_control',cycle=cycle,key=control['key']))
        value=read(control,cycle,end)
        if value['key']!=expected['key'] or value['text']!=expected['text'] or value['author']!=expected['author'] or not value.get('safe'):
            writer.write(f'control-{cycle}-difference.json',dict(expected=expected,current=value))
            raise core.Stop('headless_control_mismatch')
        writer.write(f'control-{cycle}.json',value);values.append(value)
    if any(values[0][f]!=values[1][f] for f in ('key','text','author')):
        raise core.Stop('headless_controls_disagree')
    return values


def run_portions(rows, ledger, read, writer, budget, *, allow_local_failure=None, emit=None, operator_stop=lambda:False, target_budget_s=90):
    """Durable per-key result first; checkpoints never grant another UI budget."""
    report=dict(status='running',partial=None,counts=ledger.counts(),batches=[])
    pending=[]
    def checkpoint(partial=False):
        if pending:
            item=dict(number=len(report['batches'])+1,partial=partial,
                      keys=[v['key'] for v in pending],counts=ledger.counts(),wall=time.time())
            writer.write('batch-'+f'{item["number"]:04}'+'.json',item)
            report['batches'].append(item);pending.clear()
        report['counts']=ledger.counts();writer.write('progress.json',report)
        if emit:emit(dict(event='checkpoint',**report['counts']))
    try:
        for row in rows:
            if ledger.contains(row):continue
            if operator_stop():report['status']='paused_operator';break
            if not budget.can_start():report['status']='budget_stopped';break
            end=budget.action_deadline()
            if target_budget_s is not None:end=min(end,time.monotonic()+target_budget_s)
            report['partial']=dict(label=row['label'],key=row['key'],stage='before_read')
            writer.write('progress.json',report)
            try:
                value=read(row,1,end)
                report['partial'].update(stage='read_returned',value=value)
                writer.write('progress.json',report)
                result=core.comparison(row,value,1)
                result.update(queue_sha256=ledger.queue_hash,id_confirmed=True,safe=True)
            except BaseException as error:
                # Fatal classification must precede new durable budget writes.
                if allow_local_failure is None or not allow_local_failure(error):raise
                try:has_budget=budget.can_start()
                except BaseException as secondary:
                    error.add_note('budget_barrier_failed: '+type(secondary).__name__+': '+str(secondary))
                    raise error
                if not has_budget:raise
                from max_logistics_collector.copy_evidence import error_chain
                result=dict(label=row['label'],key=row['key'],queue_sha256=ledger.queue_hash,outcome='unverified',
                            old_text=row['expected_saved_version']['text'],old_author=row['expected_saved_version']['author_name'],
                            id_confirmed=False,safe_after_failure=True,reason=str(error),error_type=type(error).__name__,
                            error_notes=list(getattr(error,'__notes__',[])),error_chain=error_chain(error))
            ledger.commit(result)
            report['partial']=None;pending.append(result)
            # Even a crash before the twentieth checkpoint cannot lose these results.
            report['counts']=ledger.counts();writer.write('progress.json',report)
            if emit:emit(dict(event='record_saved',label=row['label'],**report['counts']))
            if len(pending)==PORTION:checkpoint()
        else:report['status']='queue_finished'
    except BaseException as error:
        report.update(status='stopped',error=str(error),error_type=type(error).__name__,
                      error_notes=list(getattr(error,'__notes__',[])))
        raise
    finally:
        original=sys.exception()
        try:checkpoint(partial=True)
        except BaseException as cleanup:
            if original is None:raise
            original.add_note('checkpoint_failed: '+type(cleanup).__name__+': '+str(cleanup))
    return report


def export_results(root, rows, ledger, stop_reason):
    fields=['label','full_id','outcome','reason','old_text','current_text','old_author','current_author','navigation_s','reading_s']
    with (root/'comparisons.csv').open('x',encoding='utf-8-sig',newline='') as stream:
        out=csv.DictWriter(stream,fieldnames=fields);out.writeheader()
        for row in rows:
            value=ledger.results.get(token(row['key']))
            if value is None:
                value=dict(label=row['label'],key=row['key'],outcome='not_attempted',reason=stop_reason,
                           old_text=row['expected_saved_version']['text'],old_author=row['expected_saved_version']['author_name'])
            out.writerow({f:key_id(value['key']) if f=='full_id' else
                          json.dumps(value.get(f),ensure_ascii=False) if f in ('old_text','current_text') else value.get(f)
                          for f in fields})
        stream.flush();os.fsync(stream.fileno())


def resume_admission(root):
    active=Path(root)/'active.json'
    if not active.exists():return
    state=load_json(active)
    try:
        from uuid import UUID
        if str(UUID(state['session_id']))!=state['session_id'] or state['queue_sha256']!=QUEUE_HASH:raise ValueError()
    except (ValueError,KeyError,TypeError):raise core.Stop('active_session_identity_changed')
    session=Path(root)/'sessions'/state['session_id']
    receipt_path=session/'runner-receipt.json'
    if not receipt_path.exists():raise core.Stop('previous_session_unconfirmed_no_replay')
    receipt=load_json(receipt_path)
    report=load_json(session/'report.json')
    if (receipt.get('child_exit_code')!=0 or not receipt.get('completion',{}).get('safe_to_resume')
        or receipt['completion'].get('budget_overrun') or receipt.get('report_sha256')!=core.digest(session/'report.json')):
        raise core.Stop('previous_session_unsafe_no_replay')
    if (receipt['completion'].get('session_id')!=state['session_id']
        or report.get('queue_sha256')!=QUEUE_HASH or report.get('runtime_sha')!=core.RUNTIME
        or not all(report.get(f) is True for f in ('headless','browser_closed','sources_unchanged','original_profile_unchanged'))
        or report.get('status') not in ('paused_operator','queue_finished')
        or report.get('error') or report.get('finalization_error')):
        raise core.Stop('previous_session_proof_changed')


def safe_local_failure(adapter,error,save):
    from max_logistics_collector.ui_recovery import UIExhausted,UITargetLost,restore_after_error
    from max_logistics_collector.storage import StorageError
    stack=[error];seen=set()
    while stack:
        current=stack.pop()
        if id(current) in seen:continue
        seen.add(id(current))
        # Failed evidence/cleanup writes are preserved by the reader as notes.
        # A later working writer cannot turn them into safe exhaustion.
        if getattr(current,'__notes__',()):return False
        if isinstance(current,(StorageError,OSError)):return False
        if isinstance(current,BaseExceptionGroup):stack.extend(current.exceptions)
        stack.extend(v for v in (getattr(current,'cause',None),current.__cause__,current.__context__) if isinstance(v,BaseException))
    if not isinstance(error,UIExhausted) or isinstance(error,UITargetLost):return False
    restore_after_error(adapter,error);core.make_resolver(adapter,save).safe()
    return True


def main(argv=None):
    parser=argparse.ArgumentParser(allow_abbrev=False)
    for field in ('runtime','queue','history','browsers'):parser.add_argument('--'+field,type=Path,required=True)
    parser.add_argument('--run-max',action='store_true');parser.add_argument('--resume',action='store_true')
    args=parser.parse_args(argv)
    if not args.run_max:raise core.Stop('explicit_run_flag_required')
    core.verify_runtime(args.runtime)
    if core.digest(args.queue)!=QUEUE_HASH:raise core.Stop('queue_hash_changed')
    plan=load_json(args.queue);rows=validate_queue(plan)
    sys.dont_write_bytecode=True;sys.path.insert(0,str(args.runtime.resolve()/'src'))
    from max_logistics_collector import full_history as full
    from max_logistics_collector.access import session_gate
    from max_logistics_collector.private_files import private_directory,check_private
    from max_logistics_collector.history_probe import load_probe_config
    from max_logistics_collector.message_lookup_time import saved_lookup_time,lookup_minute
    if Path(full.__file__).resolve().parents[2]!=args.runtime.resolve():raise core.Stop('wrong_runtime_import')
    root=full._outside(args.queue.resolve().parent/'progress')
    if not root.exists():private_directory(root,exclusive=True)
    check_private(root);check_private(args.queue)
    for name in ('records','sessions'):
        if not (root/name).exists():private_directory(root/name,exclusive=True)
    with session_gate(profile_dir=root,mode='maintenance',timeout=0):
        resume_admission(root)
        budget=Budget(root,resume=args.resume)
        ledger=Ledger(root,rows,queue_hash=QUEUE_HASH)
        if not budget.can_start() or len(ledger.results)==len(rows):
            print(json.dumps(dict(event='no_launch',status='already_processed' if len(ledger.results)==len(rows) else 'budget_exhausted',counts=ledger.counts())),flush=True)
            return 0
        if (root/'operator-stop.json').exists():raise core.Stop('operator_stop_pending')
        session_id=str(uuid4());session=root/'sessions'/session_id
        private_directory(session,exclusive=True);private_directory(session/'diagnostics',exclusive=True)
        writer=core.Writer(session);global_writer=core.Writer(root)
        global_writer.write('active.json',dict(session_id=session_id,status='open',queue_sha256=QUEUE_HASH))
        writer.write('session.json',dict(session_id=session_id,runtime_sha=core.RUNTIME,tool_sha=core.git(Path(__file__).resolve().parents[1],'rev-parse','HEAD'),queue_sha256=QUEUE_HASH,headless=True,authorization=budget.authorization))
        print(json.dumps(dict(event='session_started',session_id=session_id,state=str(root),counts=ledger.counts())),flush=True)
        report=dict(status='admission',counts=ledger.counts(),partial=None)
        page=adapter=diag=None;failure=None;final_started=None;profile_before=None
        start=time.monotonic();browser_yielded=False
        try:
            before=[core.file_state(v['path']) for v in plan['source_states']]
            if before!=plan['source_states']:raise core.Stop('historical_sources_changed')
            writer.write('sources-before.json',before)
            info=load_json(args.history/'trial.json');browser=Path(info['browser_workspace'])
            config,contract,scope,offset=load_probe_config(browser)
            if info['chat_id']!=scope.chat_id or config['chat_title']!=info['chat_title'] or info['ui_offset']!='+03:00':
                raise core.Stop('browser_scope_changed')
            for row in [plan['control'],*rows]:
                if tuple(row['key'][f] for f in ('source_system','identity_namespace','chat_id'))!=(scope.source_system,scope.identity_namespace,scope.chat_id):
                    raise core.Stop('queue_browser_scope_changed')
                lookup_minute(SimpleNamespace(offset=offset),saved_lookup_time(SimpleNamespace(**row['expected_saved_version']),confirmed_ui_offset=row['ui_offset']))
            contract=core.build_contract(contract)
            with session_gate(profile_dir=browser,mode='maintenance',timeout=0):
                profile=browser/'browser-profile';check_private(profile)
                if any(p.is_symlink() or p.is_junction() for p in profile.rglob('*')):raise core.Stop('profile_link')
                profile_before=[core.file_state(p) for p in sorted(profile.rglob('*')) if p.is_file()]
                private_directory(session/'browser-profile',exclusive=True)
                shutil.copytree(profile,session/'browser-profile',dirs_exist_ok=True,ignore=shutil.ignore_patterns('Singleton*','LOCK','lockfile'))
                if profile_before!=[core.file_state(p) for p in sorted(profile.rglob('*')) if p.is_file()]:
                    raise core.Stop('source_profile_changed_during_copy')
                writer.write('profile-before.json',profile_before)
            if not budget.can_start():raise core.Stop('budget_before_browser')
            os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(args.browsers.resolve(strict=True))
            writer.write('launch-once.json',dict(headless=True,started_epoch=time.time()))
            final_started=time.monotonic()
            with full.browser_session(session/'browser-profile',plan['control']['link'].replace('https://max.ru/','https://web.max.ru/'),
                                      deadline=budget.action_deadline(),headless=True) as page:
                browser_yielded=True;final_started=None
                try:
                    diag=full.HistoryDiagnostics(session/'diagnostics');diag.history_selector=contract.timeline;diag.menu_button=contract.menu_button
                    adapter=full.HistoryAdapter(page,contract,scope,full.RequestedPeriod(info['requested_from'],info['requested_to']),offset,
                        expected_title=config['chat_title'],deadline=budget.action_deadline(),scroll_limit=0,diagnostics=diag,
                        ui_zone='Europe/Moscow',recovery_enabled=True)
                    adapter.card_limit=1000;adapter.navigation_budget_s=90
                    full.require_authenticated(page)
                    state=page.evaluate(full.EDITOR_JS,full.DEFAULT_SETTINGS)
                    full.assert_empty(state,configured=bool(state['global_editor_count']))
                    def read(row,cycle,deadline):return core.read_target(adapter,row,cycle,deadline,writer)
                    controls=read_controls(plan['control'],plan['control_confirmed'],read,writer,budget)
                    writer.write('headless-control-passed.json',dict(readings=controls,scope='addressed_ID_text_author_only'))
                    report=run_portions(rows,ledger,read,writer,budget,allow_local_failure=lambda error:safe_local_failure(adapter,error,writer.save),
                        emit=lambda value:print(json.dumps(value),flush=True),operator_stop=lambda:(root/'operator-stop.json').exists())
                except BaseException as error:
                    final_started=time.monotonic()
                    try:
                        if (session/'progress.json').exists():report=load_json(session/'progress.json')
                        if diag is not None:diag.failure('risk73',error,page=page)
                    except BaseException as secondary:error.add_note('diagnostics_failed: '+str(secondary))
                    raise
                finally:
                    if final_started is None:final_started=time.monotonic()
        except BaseException as error:
            failure=error;report.update(status='stopped',error=str(error),error_type=type(error).__name__,error_notes=list(getattr(error,'__notes__',[])))
        finally:
            final_started=final_started or time.monotonic()
            try:report['browser_closed']=page is None or page.is_closed()
            except BaseException:report['browser_closed']=False
            try:
                after=[core.file_state(v['path']) for v in plan['source_states']]
                writer.write('sources-after.json',after)
                report['sources_unchanged']=after==plan['source_states']
                report['original_profile_unchanged']=profile_before==[core.file_state(p) for p in sorted(profile.rglob('*')) if p.is_file()] if profile_before is not None else None
                if not report['sources_unchanged'] or report['original_profile_unchanged'] is False:raise core.Stop('source_changed')
                core.verify_runtime(args.runtime)
                export_results(session,rows,ledger,report.get('error') or report['status'])
            except BaseException as error:
                report.update(status='stopped',finalization_error=type(error).__name__+': '+str(error));failure=failure or error
            if not report['browser_closed']:failure=failure or core.Stop('browser_close_unconfirmed');report['status']='stopped'
            report['counts']=ledger.counts();report['ui_operations']=getattr(adapter,'ui_operations',{})
            report['headless']=True;report['runtime_sha']=core.RUNTIME;report['queue_sha256']=QUEUE_HASH
            report['elapsed_session_before_report_s']=time.monotonic()-start
            report['finalization_s_before_report']=time.monotonic()-final_started
            report['finalization_includes_failed_startup']=not browser_yielded
            report['finalization_verdict']='pending_final_report_write'
            try:writer.write('report.json',report)
            except BaseException as error:
                if failure is not None:
                    failure.add_note('final_report_write_failed: '+str(error));raise failure
                raise
            remaining=budget.remaining()
            completion=dict(event='completion',status=report['status'],counts=ledger.counts(),session_id=session_id,
                state=str(root),session=str(session),headless=True,finalization_s=time.monotonic()-final_started,
                remaining_s=max(0,remaining),elapsed_authorization_s=TOTAL_S-remaining,budget_overrun=remaining<0,
                safe_to_resume=failure is None and report['status'] in ('paused_operator','queue_finished') and report['browser_closed'] and remaining>RESERVE_S+MIN_START_S,
                error_type=type(failure).__name__ if failure else None,timing_scope='through durable report; stdout transport excluded')
            if remaining<0:completion['status']='budget_overrun';failure=failure or core.Stop('authorization_budget_overrun')
            print(json.dumps(completion),flush=True)
        return 1 if failure else 0


if __name__=='__main__':raise SystemExit(main())
