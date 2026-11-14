"""Addressed own-text evidence for a pinned private queue. Never a chat sweep.

No live invocation without --run-max and exact reviewed SHA/queue digest.
Manual statements with unknown reading time remain separate evidence, not fake
Store observations. Apply durable automatic readings offline after browser close.
"""
from pathlib import Path
from hashlib import sha256
from dataclasses import asdict
from datetime import datetime,UTC
from types import SimpleNamespace
from uuid import uuid4
import argparse,json,os,shutil,sys,time
import recheck83 as core
from recheck83_queue import safe_local_failure

TOTAL_S,RESERVE_S,MIN_START_S=3600,120,45
FIELDS=('source_system','identity_namespace','chat_id','source_message_id')


def load(path):return json.loads(Path(path).read_text('utf8'))
def key_id(key):
    if set(key)!=set(FIELDS) or any(not isinstance(key[f],str) or not key[f] for f in FIELDS):raise core.Stop('invalid_full_key')
    return json.dumps(key,sort_keys=True,separators=(',',':'))
def token(key):return sha256(key_id(key).encode()).hexdigest()
def validate(plan):
    rows=plan['records'];manual=plan['manual'];deferred=plan.get('deferred',[]);all_keys={key_id(k) for k in plan['all_keys']}
    continuation=plan.get('format')==2
    keys=[key_id(r['key']) for r in rows];mk=[key_id(r['key']) for r in manual];dk=[key_id(r['key']) for r in deferred]
    if (len(plan['all_keys'])!=171 or len(all_keys)!=171 or len(keys)!=(165 if continuation else 166)
        or len(set(keys))!=len(keys) or len(mk)!=5 or len(set(mk))!=5
        or len(dk)!=(1 if continuation else 0) or len(set(dk))!=len(dk)
        or set(keys)&set(mk) or set(keys)&set(dk) or set(mk)&set(dk)
        or set(keys)|set(mk)|set(dk)!=all_keys or plan['budget_s']!=TOTAL_S):raise core.Stop('queue_partition_changed')
    scope={tuple(r['key'][f] for f in FIELDS[:3]) for r in [*rows,*manual,*deferred]}
    if len(scope)!=1 or next(iter(scope))[:2]!=('max','max_link'):raise core.Stop('queue_scope_changed')
    if any(r['source']!='user_manual_statement' or r['verification_time'] is not None or r['outcome']!='no_own_text' for r in manual):raise core.Stop('manual_provenance_changed')
    if continuation:validate_parent(plan)
    return rows


def validate_parent(plan):
    parent=plan['parent']
    for name in ('queue','report','record'):
        if core.digest(parent[name+'_path'])!=parent[name+'_sha256']:raise core.Stop('parent_evidence_changed')
    old=load(parent['queue_path']);validate(old)
    record_path=Path(parent['record_path'])
    if sorted(record_path.parent.glob('*.json'))!=[record_path] or list(record_path.parent.glob('*.pending')):raise core.Stop('parent_has_other_or_partial_results')
    report=load(parent['report_path']);record=load(parent['record_path'])
    if (old.get('format')!=1 or parent['queue_sha256']!=record.get('queue_sha256')
        or report.get('queue_sha256')!=parent['queue_sha256']
        or report.get('status')!='pilot_unresolved' or report.get('processed')!=1 or report.get('read')!=0
        or report.get('safe_to_resume') is not False or report.get('error') or report.get('finalization_error') or report.get('error_notes')
        or any(report.get(f) is not True for f in ('browser_closed','sources_unchanged','source_profile_unchanged'))
        or record.get('outcome')!='unresolved' or record.get('attempts')!=3 or record.get('safe_after_failure') is not True
        or record['key']!=old['records'][0]['key'] or plan['deferred']!=[record]
        or plan['records']!=old['records'][1:] or plan['manual']!=old['manual'] or plan['all_keys']!=old['all_keys']
        or Path(plan['work']).resolve()==Path(old['work']).resolve()
        or plan.get('authorization_scope')!='user_authorized_unopened_165'):
        raise core.Stop('continuation_is_not_unopened_remainder')


def local_failure_checkpoint(adapter,error,save):
    from max_logistics_collector.ui_recovery import UIUnsafe,UITargetLost
    from max_logistics_collector.reply_author import ReplyAuthorResolver
    stack=[error];seen=set()
    while stack:
        item=stack.pop()
        if id(item) in seen:continue
        seen.add(id(item))
        if isinstance(item,(UIUnsafe,UITargetLost)) or getattr(item,'__notes__',()):return False
        if isinstance(item,BaseExceptionGroup):stack.extend(item.exceptions)
        stack.extend(v for v in (getattr(item,'cause',None),item.__cause__,item.__context__) if isinstance(v,BaseException))
    if not safe_local_failure(adapter,error,save):return False
    expected=getattr(adapter,'own_expected_key',None);confirmed=getattr(adapter,'own_chat_confirmed',None)
    if expected is None or confirmed is None or any(confirmed.get(f)!=expected.get(f) for f in FIELDS[:3]):
        raise UIUnsafe('fresh_chat_identity_not_confirmed_after_local_failure')
    state=ReplyAuthorResolver(adapter).safe() # auth + actual chat + empty composer/foreign-dialog guards
    menus=adapter.page.locator('[role="menu"]')
    if any(menus.nth(i).is_visible() for i in range(menus.count())):raise UIUnsafe('menu_state_unconfirmed_after_local_failure')
    proof=dict(authenticated=True,chat_confirmed=True,composer_empty=True,no_foreign_dialog=True,no_visible_menu=True,
        confirmed_key=confirmed,editor_count=state['editable_count'],checked_at=datetime.now(UTC).isoformat())
    save('local-failure-checkpoint.json',proof)
    return proof



class Budget:
    def __init__(self,root,queue_hash,*,resume=False,wall=time.time,clock=time.monotonic):
        self.wall,self.clock=wall,clock;self.writer=core.Writer(root);path=Path(root)/'authorization.json'
        if path.exists():
            if not resume:raise core.Stop('resume_flag_required')
            a=load(path)
        else:
            if resume:raise core.Stop('authorization_missing')
            now=wall();a=dict(queue_sha256=queue_hash,budget_s=TOTAL_S,started_epoch=now,expires_epoch=now+TOTAL_S)
            self.writer.write('authorization.json',a)
        if a['queue_sha256']!=queue_hash or a['budget_s']!=TOTAL_S or a['expires_epoch']-a['started_epoch']!=TOTAL_S:raise core.Stop('authorization_changed')
        self.a=a;self.last_wall=load(Path(root)/'budget-last.json')['last_wall'] if (Path(root)/'budget-last.json').exists() else a['started_epoch']
        if wall()<self.last_wall-1:raise core.Stop('clock_rollback')
        self.end=clock()+max(0,a['expires_epoch']-wall())
    def remaining(self):
        now=self.wall()
        if now<self.last_wall-1:raise core.Stop('clock_rollback')
        self.last_wall=max(self.last_wall,now)
        return min(self.end-self.clock(),self.a['expires_epoch']-now)
    def action_deadline(self):return self.clock()+max(0,self.remaining()-RESERVE_S)
    def can_start(self):
        left=self.remaining();self.writer.write('budget-last.json',dict(last_wall=self.last_wall))
        return left>RESERVE_S+MIN_START_S


class Ledger:
    def __init__(self,root,rows,queue_hash):
        self.root=Path(root);self.rows={token(r['key']):r for r in rows};self.queue_hash=queue_hash;self.results={};self.writer=core.Writer(root)
        for path in sorted((self.root/'records').glob('*.json')):
            v=load(path);self.validate(v);ident=token(v['key'])
            if path.name!=ident+'.json' or ident in self.results:raise core.Stop('ledger_duplicate')
            self.results[ident]=v
    def validate(self,v):
        ident=token(v['key'])
        if ident not in self.rows or v.get('queue_sha256')!=self.queue_hash:raise core.Stop('ledger_foreign_key_or_queue')
        if v['outcome']=='read':
            if (v.get('identity_confirmed') is not True or not isinstance(v.get('text'),str)
                or not v.get('structure',{}).get('confirmed') or v.get('source')!='automatic_max_read'
                or datetime.fromisoformat(v['observed_at']).utcoffset() is None):raise core.Stop('reading_evidence_missing')
        elif v['outcome']=='unresolved':
            if not v.get('reason') or v.get('identity_confirmed') is not False or not v.get('safe_after_failure'):raise core.Stop('unresolved_evidence_missing')
        else:raise core.Stop('unknown_outcome')
    def commit(self,v):
        self.validate(v);ident=token(v['key'])
        if ident in self.results or (self.root/'records'/f'{ident}.json').exists():raise core.Stop('completed_key_must_not_repeat')
        self.writer.write('records/'+ident+'.json',v);self.results[ident]=v


def run_queue(rows,ledger,budget,read,*,allow_local_failure,stop=lambda:False,emit=lambda v:None):
    for row in rows:
        if token(row['key']) in ledger.results:continue
        if stop():return 'paused_operator'
        if not budget.can_start():return 'budget_stopped'
        ledger.writer.write('partial.json',dict(stage='before_read',key=row['key']))
        try:
            value=read(row,min(budget.action_deadline(),time.monotonic()+90))
            if value['key']!=row['key']:raise core.Stop('read_returned_foreign_key')
            value.update(outcome='read',queue_sha256=ledger.queue_hash)
        except BaseException as error:
            checkpoint=allow_local_failure(error)
            if not checkpoint:raise
            from max_logistics_collector.copy_evidence import error_chain
            value=dict(safety_checkpoint=checkpoint,error_chain=error_chain(error),attempts=error.attempts,key=row['key'],outcome='unresolved',queue_sha256=ledger.queue_hash,
                identity_confirmed=False,safe_after_failure=True,reason=str(error),error_type=type(error).__name__)
        ledger.commit(value)
        ledger.writer.write('partial.json',dict(stage='durable',key=row['key']))
        emit(dict(event='record_saved',processed=len(ledger.results),read=sum(v['outcome']=='read' for v in ledger.results.values())))
    return 'queue_finished'


def verify_runtime(root,sha):
    if core.git(root,'rev-parse','HEAD')!=sha or core.git(root,'status','--porcelain','--untracked-files=all'):
        raise core.Stop('runtime_head_or_tree_changed')

def sources_unchanged(plan):
    for p,expected in plan['protected_sources'].items():
        actual=core.file_state(p)
        if any(actual[f]!=expected[f] for f in ('sha256','size','mtime_ns')):raise core.Stop('protected_source_changed')


def await_admission(path,nonce):
    """The venv redirector PID can differ from Python's actual process PID."""
    path=Path(path)
    core.Writer(path.parent).write(path.name+'.request.json',dict(pid=os.getpid(),nonce=nonce))
    end=time.monotonic()+30
    while not path.exists():
        if time.monotonic()>=end:raise core.Stop('watchdog_admission_timeout')
        time.sleep(0.05)
    if load(path)!=dict(pid=os.getpid(),nonce=nonce):raise core.Stop('watchdog_admission_changed')


def make_adapter(page,contract,scope,period,offset,*,expected_title,deadline,diagnostics):
    from max_logistics_collector.full_history import HistoryAdapter
    from max_logistics_collector.max_browser import BrowserAdapter
    from max_logistics_collector.reply_diagnostics import ReplyDiagnostics
    if not isinstance(diagnostics,ReplyDiagnostics):raise core.Stop('copy_diagnostics_required')
    class OwnAdapter(HistoryAdapter):
        _fields=BrowserAdapter._fields
        def _copy_key(self,node):
            key=super()._copy_key(node)
            self.own_chat_confirmed=asdict(key)
            return key
    return OwnAdapter(page,contract,scope,period,offset,expected_title=expected_title,deadline=deadline,
        scroll_limit=0,diagnostics=diagnostics,ui_zone='Europe/Moscow',recovery_enabled=True)


def reconcile_preinput(root,previous,ledger,proof_path,new_sha):
    """One independently classified bootstrap failure; never a general unsafe override."""
    import re
    from max_logistics_collector.private_files import check_private
    if proof_path is None:raise core.Stop('previous_session_unsafe_no_replay')
    check_private(proof_path);proof=load(proof_path)
    old_sha='4769afdba177cfea52a5a33137910da741f6fa4c'
    error="'NoneType' object has no attribute 'copy_active' and no __dict__ for setting new attributes"
    sid=previous['session_id']
    if (proof.get('classification')!='diagnostics_missing_before_native' or proof.get('session_id')!=sid
        or proof.get('previous_runtime_sha')!=old_sha or proof.get('approved_runtime_sha')!=new_sha
        or proof.get('queue_sha256')!=ledger.queue_hash or not proof.get('reviewer')
        or not re.fullmatch(r'https://github.com/andreigkuznetsov/max-logistics-collector/pull/[0-9]+#issuecomment-[0-9]+',proof.get('independent_review_url',''))
        or ledger.results):raise core.Stop('preinput_proof_basis_changed')
    out=Path(root)/'sessions'/sid;report_path=out/'report.json';nav_path=out/'diagnostics'/'00001-navigation.json'
    watch_name=proof.get('watch_name','')
    if not re.fullmatch(r'watch-[a-f0-9]{32}\.json',watch_name):raise core.Stop('preinput_watch_identity')
    watch_path=Path(root)/watch_name
    for path,field in ((report_path,'report_sha256'),(nav_path,'navigation_sha256'),(watch_path,'watch_sha256')):
        if core.digest(path)!=proof.get(field):raise core.Stop('preinput_evidence_changed')
    report=load(report_path);nav=load(nav_path);watch=load(watch_path)
    if (report.get('runtime_sha')!=old_sha or report.get('queue_sha256')!=ledger.queue_hash
        or report.get('status')!='stopped' or report.get('safe_to_resume') is not False
        or any(report.get(f) is not True for f in ('browser_closed','sources_unchanged','source_profile_unchanged','headless'))
        or report.get('processed')!=0 or report.get('read')!=0 or report.get('error_notes')!=[]
        or report.get('finalization_error') or report.get('error_type')!='AttributeError' or report.get('error')!=error
        or watch.get('runtime_sha')!=old_sha or watch.get('queue_sha256')!=ledger.queue_hash
        or watch.get('exit_code')!=1 or watch.get('hard_stop')):raise core.Stop('not_proven_preinput_bootstrap')
    candidates=nav.get('candidate_results',[]);first=next(iter(ledger.rows.values()))['key']
    if (nav.get('actions')!=['goto'] or nav.get('confirmed') is not False or nav.get('message_confirmed') is not False
        or nav.get('expected_message_id')!=first['source_message_id'] or nav.get('error_type')!='AttributeError'
        or nav.get('error')!=error or len(candidates)!=1):raise core.Stop('preinput_navigation_changed')
    c=candidates[0]
    if (c.get('expected_key')!=first or c.get('obtained_key') is not None or c.get('identity_checks_passed') is not False
        or c.get('matches_expected') is not False or c.get('error_chain')!=[dict(type='AttributeError',message=error)]):raise core.Stop('preinput_candidate_changed')
    # Original report and safe_to_resume=False remain immutable. New admission is
    # pinned to its independent review and new exact caller SHA, within old budget.
    return dict(proof_sha256=core.digest(proof_path),review_url=proof['independent_review_url'],previous_session=sid)


def live(args,plan,rows,queue_hash):
    from max_logistics_collector import full_history as full
    from max_logistics_collector.own_text_check import read_target
    from max_logistics_collector.access import session_gate
    from max_logistics_collector.private_files import private_directory,check_private
    from max_logistics_collector.history_probe import load_probe_config
    from max_logistics_collector.reply_author import ReplyAuthorResolver
    from max_logistics_collector.message_lookup_time import saved_lookup_time,lookup_minute
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.desktop_workspace import outside
    if not args.run_max:raise core.Stop('explicit_run_flag_required')
    if not args.admission_file:raise core.Stop('watchdog_required')
    await_admission(args.admission_file,args.admission_nonce)
    runtime=Path(__file__).resolve().parents[1];verify_runtime(runtime,args.reviewed_sha)
    if Path(full.__file__).resolve().parents[2]!=runtime:raise core.Stop('wrong_runtime_import')
    root=outside(args.queue.parent/'progress')
    if not root.exists():private_directory(root,exclusive=True)
    check_private(root);check_private(args.queue)
    for name in ('records','sessions'):
        if not (root/name).exists():private_directory(root/name,exclusive=True)
    with session_gate(profile_dir=root,mode='maintenance',timeout=0):
        sources_unchanged(plan)
        ledger=Ledger(root,rows,queue_hash)
        if Path(plan['work']).resolve()!=(args.queue.parent/'work').resolve():raise core.Stop('work_outside_authorized_copy')
        # Validate destination registration/current revisions before any browser input.
        with CorrectionSession(plan['work'],ui_offset='+03:00') as session:
            snapshot=session.saved_snapshot()
            active={mid for mid,state in snapshot.decisions['states'].items() if state['active_id'] is not None}
            bykey={key_id({f:getattr(m,f) for f in FIELDS}):m for m in snapshot.messages}
            for row in rows:
                m=bykey[key_id(row['key'])]
                if m.id in active or m.current_version.revision!=row['expected_revision'] or m.current_version.text is not None:raise core.Stop('work_basis_changed')
        # Incomplete/unsafe previous sessions never receive another browser launch.
        reconciled=None
        if (root/'active.json').exists():
            previous=load(root/'active.json');receipt=root/'sessions'/previous['session_id']/'report.json'
            if not receipt.exists():raise core.Stop('previous_session_unsafe_no_replay')
            if load(receipt).get('safe_to_resume') is not True:reconciled=reconcile_preinput(root,previous,ledger,args.preinput_proof,args.reviewed_sha)
        budget=Budget(root,queue_hash,resume=args.resume)
        if len(ledger.results)==len(rows) or not budget.can_start():return 0
        if (root/'operator-stop.json').exists():raise core.Stop('operator_stop_pending')
        sid=str(uuid4());out=root/'sessions'/sid;private_directory(out,exclusive=True);private_directory(out/'diagnostics',exclusive=True)
        writer=core.Writer(out);core.Writer(root).write('active.json',dict(session_id=sid))
        report=dict(runtime_sha=args.reviewed_sha,queue_sha256=queue_hash,headless=True,status='admission',safe_to_resume=False,browser_closed=False)
        if reconciled is not None:report['preinput_reconciliation']=reconciled
        page=None;adapter=None;failure=None;profile_before=None;profile=None
        try:
            browser=Path(plan['profile_workspace']);config,contract,scope,offset=load_probe_config(browser)
            for row in rows:
                if tuple(row['key'][f] for f in FIELDS[:3])!=(scope.source_system,scope.identity_namespace,scope.chat_id) or row['ui_offset']!=config['ui_offset']:raise core.Stop('browser_scope_changed')
                lookup_minute(SimpleNamespace(offset=offset),saved_lookup_time(SimpleNamespace(**row['clock']),confirmed_ui_offset=row['ui_offset']))
            contract=core.build_contract(contract)
            with session_gate(profile_dir=browser,mode='maintenance',timeout=0):
                profile=browser/'browser-profile';check_private(profile)
                if any(p.is_symlink() or p.is_junction() for p in profile.rglob('*')):raise core.Stop('profile_link')
                profile_before=[core.file_state(p) for p in sorted(profile.rglob('*')) if p.is_file()]
                private_directory(out/'browser-profile',exclusive=True)
                shutil.copytree(profile,out/'browser-profile',dirs_exist_ok=True,ignore=shutil.ignore_patterns('Singleton*','LOCK','lockfile'))
                if profile_before!=[core.file_state(p) for p in sorted(profile.rglob('*')) if p.is_file()]:raise core.Stop('profile_changed_during_copy')
                writer.write('profile-before.json',profile_before)
            if not budget.can_start():raise core.Stop('budget_before_launch')
            first=next(row for row in rows if token(row['key']) not in ledger.results)
            url='https://web.max.ru/c/'+scope.chat_id+'/'+first['key']['source_message_id']
            os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(Path(plan['browsers']).resolve(strict=True))
            writer.write('launch-once.json',dict(started_epoch=time.time(),headless=True))
            diagnostics=full.HistoryDiagnostics(out/'diagnostics');diagnostics.history_selector=contract.timeline;diagnostics.menu_button=contract.menu_button
            with full.browser_session(out/'browser-profile',url,deadline=budget.action_deadline(),headless=True) as page:
                adapter=make_adapter(page,contract,scope,full.RequestedPeriod('2000-01-01T00:00:00+00:00','2026-11-08T14:12:00+00:00'),offset,
                    expected_title=config['chat_title'],deadline=budget.action_deadline(),diagnostics=diagnostics)
                adapter.card_limit=1000;adapter.navigation_budget_s=90
                full.require_authenticated(page)
                report['status']=run_queue(rows,ledger,budget,lambda row,end:read_target(adapter,row,end,writer.save),
                    allow_local_failure=lambda e:local_failure_checkpoint(adapter,e,writer.save),stop=lambda:(root/'operator-stop.json').exists(),
                    emit=lambda v:print(json.dumps(v),flush=True))
                ReplyAuthorResolver(adapter).safe()
                report['ui_operations']=getattr(adapter,'ui_operations',{})
        except BaseException as error:
            from max_logistics_collector.copy_evidence import error_chain
            failure=error;report['error_chain']=error_chain(error);report.update(status='stopped',error=str(error),error_type=type(error).__name__,error_notes=list(getattr(error,'__notes__',[])))
        finally:
            report['ui_operations']=getattr(adapter,'ui_operations',{})
            report['browser_closed']=page is None or page.is_closed()
            try:
                report['partial']=load(root/'partial.json') if (root/'partial.json').exists() else None
                sources_unchanged(plan);report['sources_unchanged']=True
                report['source_profile_unchanged']=profile_before==[core.file_state(p) for p in sorted(profile.rglob('*')) if p.is_file()] if profile_before is not None else None
                if report['source_profile_unchanged'] is False:raise core.Stop('source_profile_changed')
                verify_runtime(runtime,args.reviewed_sha)
            except BaseException as error:failure=failure or error;report['finalization_error']=str(error)
            report.update(processed=len(ledger.results),read=sum(v['outcome']=='read' for v in ledger.results.values()),remaining_s=budget.remaining())
            report['safe_to_resume']=failure is None and report['browser_closed'] and report['status'] in ('queue_finished','paused_operator') and report['remaining_s']>RESERVE_S+MIN_START_S
            writer.write('report.json',report)
            print(json.dumps(dict(event='completion',**report)),flush=True)
        return 1 if failure or not report['browser_closed'] or budget.remaining()<0 else 0



def apply_readings(plan,ledger,root):
    """Offline-only replay of durable timed readings; never fabricate manual times.

    A failed journal barrier stops import. An unfinished run is reconciled using
    its saved ID; exact observation keys are idempotent, never browser rereads.
    """
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.storage import MessageKey,MessageObservation,TextReading,RunScope
    root=Path(root);writer=core.Writer(root);journal=root/'import.json'
    sources_unchanged(plan)
    with CorrectionSession(plan['work'],ui_offset='+03:00') as session:
        store=session.store;snapshot=session.saved_snapshot()
        active={mid for mid,state in snapshot.decisions['states'].items() if state['active_id'] is not None}
        reads=[v for v in ledger.results.values() if v['outcome']=='read']
        if not reads:return dict(imported=0,manual_in_separate_evidence=len(plan['manual']))
        if journal.exists():
            state=load(journal)
            if state['queue_sha256']!=ledger.queue_hash:raise core.Stop('import_queue_changed')
            run=store.get_run(state['run_id'])
        else:
            # An orphan run after a failed initial barrier needs explicit reconciliation.
            if store._connection.execute("SELECT 1 FROM runs WHERE status='running'").fetchone():raise core.Stop('running_run_requires_reconciliation')
            run_id=store.start_run(RunScope(**{f:reads[0]['key'][f] for f in FIELDS[:3]}),'browser')
            state=dict(run_id=run_id,queue_sha256=ledger.queue_hash,imported=[])
            writer.write('import.json',state);run=store.get_run(run_id)
        existing={o.observation_key:o for o in store.list_run_observations(run.id)}
        if set(existing)-{token(v['key']) for v in reads}:raise core.Stop('import_foreign_observation')
        for v in reads:
            ledger.validate(v);key=MessageKey(**v['key']);row=ledger.rows[token(v['key'])];m=store.get_message(key)
            obskey=token(v['key'])
            observation=MessageObservation(key,v['observed_at'],TextReading('complete',v['text']))
            if m.id in active:raise core.Stop('active_manual_decision_must_be_preserved')
            if obskey not in existing:
                if run.status!='running' or m.current_version.revision!=row['expected_revision'] or m.current_version.text is not None:raise core.Stop('import_source_basis_changed')
            # Store exact retry checks payload+timestamp even on a finished run.
            receipt=store.observe(run.id,obskey,observation)
            if receipt.conflicts:raise core.Stop('unexpected_text_merge_conflict')
            if obskey not in state['imported']:state['imported'].append(obskey)
            writer.write('import.json',state)
        if run.status=='running':store.finish_run(run.id,'succeeded',coverage_status='unknown',coverage_reason='Addressed own-text queue only; not chat completeness')
        state['complete']=True;writer.write('import.json',state)
    sources_unchanged(plan)
    return dict(imported=len(reads),run_id=state['run_id'],manual_in_separate_evidence=len(plan['manual']))

def main(argv=None):
    p=argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument('--queue',type=Path,required=True);p.add_argument('--queue-sha256',required=True)
    p.add_argument('--reviewed-sha',required=True);p.add_argument('--run-max',action='store_true');p.add_argument('--resume',action='store_true')
    p.add_argument('--admission-file',type=Path);p.add_argument('--admission-nonce');p.add_argument('--preinput-proof',type=Path)
    a=p.parse_args(argv)
    if core.digest(a.queue)!=a.queue_sha256:raise core.Stop('queue_hash_changed')
    plan=load(a.queue);rows=validate(plan)
    return live(a,plan,rows,a.queue_sha256)


if __name__=='__main__':raise SystemExit(main())
