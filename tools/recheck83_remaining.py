"""A separate one-shot 54-ID attempt; never resumes the unsafe predecessor. Refs #83."""
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import argparse,json,os,shutil,sys,time
import recheck83 as core
from recheck83_queue import (load_json,key_id,Ledger,run_portions,safe_local_failure,
    export_results,resume_admission,validate_queue,QUEUE_HASH as OLD_QUEUE_HASH)

TOTAL_S,RESERVE_S,MIN_START_S=2400,120,45


def verify_runtime(root,expected):
    if root.resolve()!=Path(__file__).resolve().parents[1] or core.git(root,'rev-parse','HEAD')!=expected:
        raise core.Stop('reviewed_runtime_changed')
    if core.git(root,'status','--porcelain','--untracked-files=no'):
        raise core.Stop('reviewed_source_dirty')


def predecessor_must_remain_blocked(root):
    try:resume_admission(root)
    except core.Stop as error:
        if str(error)=='previous_session_unsafe_no_replay':return
        raise
    raise core.Stop('unsafe_predecessor_proof_changed')


def validate_plan(plan):
    source=Path(plan['source_plan_path'])
    if core.digest(source)!=OLD_QUEUE_HASH:raise core.Stop('source_plan_changed')
    original=load_json(source);validate_queue(original)
    remaining_path=Path(plan['remaining_input_path'])
    if core.digest(remaining_path)!=plan['remaining_input_sha256']:raise core.Stop('remaining_input_changed')
    remaining=load_json(remaining_path)
    by_key={key_id(r['key']):r for r in original['records']}
    confirmed={key_id(k) for k in original['excluded_confirmed_keys']}
    for p in sorted((Path(plan['predecessor_state'])/'records').glob('*.json')):
        result=load_json(p)
        if result['outcome'] in ('match','difference'):
            if not result.get('id_confirmed') or not result.get('safe'):raise core.Stop('prior_identity_proof_missing')
            confirmed.add(key_id(result['key']))
    all_keys=set(by_key)|{key_id(k) for k in original['excluded_confirmed_keys']}
    order={'not_started':0,'unverified':1,'interrupted':2}
    if len(remaining)!=54 or sorted([r['status'] for r in remaining]).count('not_started')!=41:
        raise core.Stop('remaining_shape_changed')
    if sum(r['status']=='unverified' for r in remaining)!=12 or sum(r['status']=='interrupted' for r in remaining)!=1:
        raise core.Stop('failure_shape_changed')
    expected=[by_key[key_id(r['key'])] for r in sorted(remaining,key=lambda r:(order[r['status']],r['label']))]
    keys={key_id(r['key']) for r in plan['records']}
    if (plan['records']!=expected or len(keys)!=54 or len(confirmed)!=400
        or keys&confirmed or keys|confirmed!=all_keys or len(all_keys)!=454):
        raise core.Stop('remaining_scope_or_order_changed')
    return plan['records']


class FreshBudget:
    """Never reopen an authorization; creation is part of the one real budget."""
    def __init__(self,root,queue_hash,*,started_epoch=None,wall=time.time,clock=time.monotonic):
        self.wall=wall;self.clock=clock;self.writer=core.Writer(root)
        if (Path(root)/'authorization.json').exists():raise core.Stop('fresh_attempt_only')
        self.last_wall=wall();began=self.last_wall if started_epoch is None else started_epoch
        if not isinstance(began,(int,float)) or not 0<=self.last_wall-began<TOTAL_S:
            raise core.Stop('invalid_parent_authorization_time')
        self.end=clock()+TOTAL_S-(self.last_wall-began)
        self.authorization=dict(queue_sha256=queue_hash,budget_s=TOTAL_S,started_epoch=began,
            expires_epoch=began+TOTAL_S,authorization_id=str(uuid4()))
        self.writer.write('authorization.json',self.authorization)
    def remaining(self):
        now=self.wall()
        if now<self.last_wall-1:raise core.Stop('wall_clock_rollback')
        self.last_wall=max(now,self.last_wall)
        return min(self.end-self.clock(),self.authorization['expires_epoch']-now)
    def action_deadline(self):return self.clock()+max(0,self.remaining()-RESERVE_S)
    def can_start(self):return self.remaining()>RESERVE_S+MIN_START_S


def fresh_admission(adapter,writer):
    from max_logistics_collector.history_reply_probe import require_authenticated
    require_authenticated(adapter.page)
    core.make_resolver(adapter,writer.save).safe()
    adapter._timeline()
    writer.write('fresh-admission.json',dict(authenticated=True,chat_confirmed=True,empty_editor=True,
        unique_history=True,headless=True,monotonic=time.monotonic()))


def main(argv=None):
    parser=argparse.ArgumentParser(allow_abbrev=False)
    for field in ('runtime','queue','history','browsers'):parser.add_argument('--'+field,type=Path,required=True)
    parser.add_argument('--run-max',action='store_true')
    parser.add_argument('--expected-sha',required=True);parser.add_argument('--queue-hash',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--authorized-start',type=float,required=True)
    args=parser.parse_args(argv)
    if not args.run_max:raise core.Stop('explicit_run_flag_required')
    verify_runtime(args.runtime,args.expected_sha)
    if core.digest(args.queue)!=args.queue_hash:raise core.Stop('queue_hash_changed')
    plan=load_json(args.queue);rows=validate_plan(plan)
    sys.dont_write_bytecode=True;sys.path.insert(0,str(args.runtime.resolve()/'src'))
    from max_logistics_collector import full_history as full
    from max_logistics_collector.access import session_gate
    from max_logistics_collector.private_files import private_directory,check_private
    from max_logistics_collector.history_probe import load_probe_config
    from max_logistics_collector.message_lookup_time import saved_lookup_time,lookup_minute
    if Path(full.__file__).resolve().parents[2]!=args.runtime.resolve():raise core.Stop('wrong_runtime_import')
    class AdmissionAdapter(full.HistoryAdapter):
        admitted=False
        def _copy_key(self,node):
            if not self.admitted:
                fresh_admission(self,self.admission_writer)
                self.admitted=True
            return super()._copy_key(node)

    root=full._outside(args.output.resolve())
    check_private(args.queue)
    private_directory(root,exclusive=True)
    for name in ('records','sessions'):private_directory(root/name,exclusive=True)
    with session_gate(profile_dir=root,mode='maintenance',timeout=0):
        budget=FreshBudget(root,args.queue_hash,started_epoch=args.authorized_start)
        predecessor_must_remain_blocked(plan['predecessor_state'])
        ledger=Ledger(root,rows,queue_hash=args.queue_hash)
        if (root/'operator-stop.json').exists():raise core.Stop('operator_stop_pending')
        session_id=str(uuid4());session=root/'sessions'/session_id
        private_directory(session,exclusive=True);private_directory(session/'diagnostics',exclusive=True)
        writer=core.Writer(session);global_writer=core.Writer(root)
        global_writer.write('active.json',dict(session_id=session_id,status='open',queue_sha256=args.queue_hash))
        writer.write('session.json',dict(session_id=session_id,runtime_sha=args.expected_sha,tool_sha=core.git(Path(__file__).resolve().parents[1],'rev-parse','HEAD'),queue_sha256=args.queue_hash,headless=True,authorization=budget.authorization))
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
            for row in rows:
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
            with full.browser_session(session/'browser-profile',rows[0]['link'].replace('https://max.ru/','https://web.max.ru/'),
                                      deadline=budget.action_deadline(),headless=True) as page:
                browser_yielded=True;final_started=None
                try:
                    diag=full.HistoryDiagnostics(session/'diagnostics');diag.history_selector=contract.timeline;diag.menu_button=contract.menu_button
                    adapter=AdmissionAdapter(page,contract,scope,full.RequestedPeriod(info['requested_from'],info['requested_to']),offset,
                        expected_title=config['chat_title'],deadline=budget.action_deadline(),scroll_limit=0,diagnostics=diag,
                        ui_zone='Europe/Moscow',recovery_enabled=True)
                    adapter.card_limit=1000;adapter.navigation_budget_s=90
                    adapter.lookup_attempt_weights=(1,1,4);adapter.admission_writer=writer
                    full.require_authenticated(page)
                    state=page.evaluate(full.EDITOR_JS,full.DEFAULT_SETTINGS)
                    full.assert_empty(state,configured=bool(state['global_editor_count']))
                    def read(row,cycle,deadline):return core.read_target(adapter,row,cycle,deadline,writer)
                    report=run_portions(rows,ledger,read,writer,budget,allow_local_failure=lambda error:safe_local_failure(adapter,error,writer.save),
                        emit=lambda value:print(json.dumps(value),flush=True),operator_stop=lambda:(root/'operator-stop.json').exists(),target_budget_s=None)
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
                verify_runtime(args.runtime,args.expected_sha)
                export_results(session,rows,ledger,report.get('error') or report['status'])
            except BaseException as error:
                report.update(status='stopped',finalization_error=type(error).__name__+': '+str(error));failure=failure or error
            if not report['browser_closed']:failure=failure or core.Stop('browser_close_unconfirmed');report['status']='stopped'
            report['fresh_admission_passed']=getattr(adapter,'admitted',False)
            report['counts']=ledger.counts();report['ui_operations']=getattr(adapter,'ui_operations',{})
            report['headless']=True;report['runtime_sha']=args.expected_sha;report['queue_sha256']=args.queue_hash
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
                safe_to_resume=False,
                error_type=type(failure).__name__ if failure else None,timing_scope='through durable report; stdout transport excluded')
            if remaining<0:completion['status']='budget_overrun';failure=failure or core.Stop('authorization_budget_overrun')
            print(json.dumps(completion),flush=True)
        return 1 if failure else 0


if __name__=='__main__':raise SystemExit(main())
