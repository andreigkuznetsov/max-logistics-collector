"""Small anchor-bounded completion using the existing history adapter and Store."""
from dataclasses import asdict, replace
from datetime import timedelta
from pathlib import Path
from collections import Counter
from uuid import uuid4
import json, re, time, sys

from . import full_history as full
from .access import session_gate
from .experiment import ExperimentError
from .history_probe import load_probe_config
from .history_reply_probe import require_authenticated
from .managed import managed_open
from .period_trial import snapshot, _json, _storage_uncertain
from .private_files import private_directory, check_private
from .storage import MessageKey, MessageObservation, RequestedPeriod
from .message_register import message_link, _local
from .preliminary_links import PreliminaryJournal, PreliminaryLinks
from .reply_author import ReplyAuthorResolver
from .chat_navigation import ChatNavigator
from .service_events import classify_control
from .reply_ui import EDITOR_JS, DEFAULT_SETTINGS, assert_empty


class AddressedLimit(ExperimentError):
    pass


class AddressedAdapter(full.HistoryAdapter):
    def _copy_key(self, node):
        if self.copy_calls >= self.copy_limit:
            raise AddressedLimit('addressed_copy_limit')
        self.copy_calls += 1
        return super()._copy_key(node)

    def _confirm_message_reading(self, node, key, fields, day, day_raw):
        return self._verify_frontier_reading(node, key, fields, day)


def historical_controls(root):
    """Separate observations, never deduplicated service-event/message identities."""
    root = Path(root); result = []
    expected_chat=json.loads((root/'trial.json').read_text(encoding='utf-8'))['chat_id']
    paths = [root/'preliminary-messages.json', *sorted((root/'continuations').glob('*/preliminary-messages.json'))]
    for path in paths:
        if not path.exists(): continue
        check_private(path)
        for record in json.loads(path.read_text(encoding='utf-8'))['records'].values():
            if record.get('scope',{}).get('chat_id')!=expected_chat:raise ExperimentError('historical_preliminary_chat_mismatch')
            for index, failure in enumerate(record['failures']):
                if failure.get('stage') != 'unsupported_card': continue
                markup = failure.get('dom', {}).get('html', '')
                result.append({'journal': str(path), 'journal_id': record['journal_id'],
                    'failure_number': index, 'legacy_state': record['state'],
                    'classification': classify_control(markup)})
    return result


def validate_plan(plan, saved, scope, period, offset):
    if type(plan.get('expected_before')) is not int or len(saved['messages']) != plan['expected_before']:
        raise ExperimentError('addressed_baseline_changed')
    windows = plan.get('windows'); candidates = plan.get('candidates', [])
    if not isinstance(windows, list) or not 1 <= len(windows) <= 3 or not isinstance(candidates, list) or len(candidates) > 6:
        raise ExperimentError('addressed_plan_size')
    names = []; prepared = []
    def key(value):
        k = MessageKey(**value)
        if k not in saved['messages'] or (k.source_system, k.identity_namespace, k.chat_id) != (scope.source_system, scope.identity_namespace, scope.chat_id):
            raise ExperimentError('addressed_unknown_or_foreign_key')
        return k
    for value in windows:
        name = value.get('name', '')
        if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,40}', name): raise ExperimentError('addressed_window_name')
        names.append(name)
        requested = RequestedPeriod(value['from'], value['to'])
        if requested.requested_from < period.requested_from or requested.requested_to > period.requested_to or requested.requested_to-requested.requested_from > timedelta(days=1):
            raise ExperimentError('addressed_period_outside_plan')
        anchors = tuple(key(v) for v in value['anchors'])
        if len(anchors) != 2 or len(set(anchors)) != 2: raise ExperimentError('addressed_two_distinct_anchors_required')
        if any(not requested.requested_from <= _local(saved['messages'][k], offset) < requested.requested_to for k in anchors):
            raise ExperimentError('addressed_anchor_outside_period')
        entry = key(value['entry'])
        if entry not in anchors: raise ExperimentError('addressed_entry_not_anchor')
        prepared.append((name, requested, anchors, entry))
    if len(names) != len(set(names)): raise ExperimentError('addressed_window_names_not_unique')
    checks = [(key(v['key']), v['legacy_ref']) for v in candidates]
    if len({k for k, _ in checks}) != len(checks): raise ExperimentError('addressed_candidates_not_unique')
    return prepared, checks


def execute(root, plan, *, source_sha, headless_control, budget_s=1800,
            copy_limit=80, scroll_limit=12, operation_ms=30000):
    if type(budget_s) is not int or not 60 <= budget_s <= 1800 or type(copy_limit) is not int or not 1 <= copy_limit <= 80:
        raise ExperimentError('addressed_limits')
    if type(scroll_limit) is not int or not 1 <= scroll_limit <= 12 or type(operation_ms) is not int or not 100 <= operation_ms <= 30000:
        raise ExperimentError('addressed_limits')
    if headless_control is None: raise ExperimentError('headless_control_required')
    full.ensure_reviewed_source(source_sha)
    root = full._outside(root); check_private(root)
    info = json.loads((root/'trial.json').read_text(encoding='utf-8'))
    recovery_file = root/'addressed-recovery-required.json'
    if recovery_file.exists(): raise ExperimentError('addressed_manifest_recovery_required')
    browser = Path(info['browser_workspace']); check_private(browser/'browser-profile')
    config, contract, scope, offset = load_probe_config(browser)
    if scope.chat_id != info['chat_id'] or config['chat_title'] != info['chat_title'] or info['ui_offset'] != '+03:00' or offset.utcoffset(None) != timedelta(hours=3):
        raise ExperimentError('addressed_scope_mismatch')
    fields = ('message','day','text','clock','menu_button','chat_title','context_target','context_media')
    contract = replace(contract, **{f:re.sub(r'\.svelte-[A-Za-z0-9_-]+','',getattr(contract,f)) for f in fields if getattr(contract,f) is not None},
        timeline='.history .scrollListScrollable', author=None, calendar_year=None,
        timeout_ms=operation_ms, max_scrolls=3)
    period = RequestedPeriod(info['requested_from'], info['requested_to'])
    parent = root/'addressed'
    if not parent.exists(): private_directory(parent, exclusive=True)
    folder = parent/str(uuid4()); private_directory(folder, exclusive=True)
    private_directory(folder/'diagnostics', exclusive=True)
    report = {'source_sha':source_sha, 'status':'prepared', 'stage':'admission',
        'budget_s':budget_s, 'copy_limit':copy_limit, 'scroll_limit':scroll_limit,
        'operation_ms':operation_ms, 'cutoff':period.requested_to.isoformat(),
        'coverage':'unknown', 'run_ids':[], 'windows':[], 'candidate_checks':[],
        'browser_closed':False, 'reopen_verified':False, 'report_file':str(folder/'report.json')}
    persist = lambda:_json(folder/'report.json', report)
    persist(); _json(root/'addressed-latest.json', {'report':str(folder/'report.json')})
    save = lambda name,value:_json(folder/'diagnostics'/name,value)
    diag = full.HistoryDiagnostics(folder/'diagnostics'); diag.menu_button=contract.menu_button
    start=time.monotonic(); deadline=start+budget_s; active=None; page=None; final=None; before=None
    local_windows=[]; service_live={}; failure=None
    try:
      with session_gate(profile_dir=browser, mode='maintenance', timeout=0):
       with managed_open(info['storage_id'], profile_dir=root/'control') as store:
        # The initial read is only for admission/configuration. Never overwrite a
        # manifest changed before these exclusive locks were acquired.
        if json.loads((root/'trial.json').read_text(encoding='utf-8')) != info:
            raise ExperimentError('addressed_manifest_changed_before_lock')
        if recovery_file.exists(): raise ExperimentError('addressed_manifest_recovery_required')
        if Path(store.storage_identity()['active']['path']).resolve() != (root/'messages.sqlite3').resolve(): raise ExperimentError('addressed_active_path_mismatch')
        before=snapshot(store, info['run_ids'])
        if any(r.status=='running' for r in before['runs'].values()): raise ExperimentError('addressed_running_run')
        windows, candidates=validate_plan(plan,before,scope,period,offset)
        backup=store.backup_to(folder/'before-verified.sqlite3',timeout=30)
        _json(folder/'before-backup.json',asdict(backup));_json(folder/'plan.json',plan)
        controls=historical_controls(root);_json(folder/'historical-service-observations.json',controls)
        report['historical_structure_counts']=dict(Counter(v['classification'].get('event_type','unknown') for v in controls));persist()
        def begin(stage, requested):
            nonlocal active
            if json.loads((root/'trial.json').read_text(encoding='utf-8')) != info:
                raise ExperimentError('addressed_manifest_changed_before_run')
            active=store.start_run(scope,'browser',requested);info['run_ids'].append(active);report['run_ids'].append(active)
            # Keep the committed ID as recovery evidence before a manifest write
            # can fail. No automatic repair or blind second write is attempted.
            report['stage']=stage;persist();_json(root/'trial.json',info)
        def observed(observation):
            result=store.observe(active,observation.key.source_message_id,observation)
            report['saved_observations']=report.get('saved_observations',0)+1
            counts=report.setdefault('observation_results',{});counts[result.result]=counts.get(result.result,0)+1
            persist()
        def window(data):
            local_windows.append({**data,'keys':[asdict(k) for k in data['keys']]});save('windows.json',local_windows)
            wrappers=adapter._timeline().locator('.messageWrapper').element_handles()
            try:
                for node in wrappers:
                    if node.evaluate('(n,s)=>n.matches(s)',adapter.contract.message):continue
                    token=preliminary.token(node,create=True)
                    if token in service_live:continue
                    markup=node.evaluate('n=>n.outerHTML.slice(0,12000)')
                    classification=classify_control(markup)
                    service_live[token]={'classification':classification,'html':markup,'scope':'visible_loaded_window_not_filtered_to_message_period'}
                    if classification['kind']=='unknown':preliminary.unsupported(node,{'html':markup})
            finally:
                for node in wrappers:node.dispose()
            _json(folder/'live-service-observations.json',service_live)
            report['live_structure_counts']=dict(Counter(v['classification'].get('event_type','unknown') for v in service_live.values()))
            report['service_count_unit']='observations_not_unique_events';persist()
            if data['stable']:
                report['current_anchors_seen']=all(k in data['keys'] for k in required)
                return 'addressed_anchors_checked' if report['current_anchors_seen'] else 'addressed_anchors_not_all_seen'
        with full.browser_session(browser/'browser-profile','https://web.max.ru',deadline=deadline,headless=True) as page:
          try:
            require_authenticated(page)
            initial=page.evaluate(EDITOR_JS,DEFAULT_SETTINGS)
            assert_empty(initial,configured=bool(initial['global_editor_count']))
            adapter=AddressedAdapter(page,contract,scope,period,offset,expected_title=config['chat_title'],deadline=deadline,
                scroll_limit=scroll_limit,diagnostics=diag,ui_zone='Europe/Moscow',quiet_limit=3,transition_wait_ms=15000,window_observer=window)
            adapter.recovery_enabled=True;adapter.navigation_budget_s=90;adapter.card_limit=1000
            adapter.copy_limit=copy_limit;adapter.copy_calls=0
            preliminary=PreliminaryLinks(adapter,PreliminaryJournal(folder/'preliminary-messages.json'),store,lambda:active,
                save=lambda values:(report.update(values),persist()))
            adapter.link_handler=preliminary
            from .headless_gate import check
            report['stage']='headless_gate';persist()
            report['headless_check']=check(adapter,headless_control,save=save,budget_s=min(600,budget_s));persist()
            resolver=ReplyAuthorResolver(adapter,save=save)
            for number,(name,requested,required,entry) in enumerate(windows,1):
                report['stage']='navigate_'+name;persist()
                adapter.period=requested
                nav=ChatNavigator(adapter,deadline=min(deadline,time.monotonic()+90),save=lambda v:save('navigation-'+name+'.json',v))
                try:nav.open_message(message_link(entry),store.get_message(entry).current_version.text)
                except Exception as error:
                    from .ui_recovery import UIExhausted,UITargetLost,restore_after_error
                    if not isinstance(error,UIExhausted) or isinstance(error,UITargetLost) or error.operation!='message_lookup':raise
                    adapter.deadline=deadline;restore_after_error(adapter,error);resolver.safe();nav._confirm();preliminary.guard(None)
                    report['windows'].append({'name':name,'status':'unconfirmed','stop':'entry_not_confirmed','reason':str(error),'anchors_confirmed':False});persist();continue
                adapter.deadline=deadline
                pending_before=set(preliminary.journal.pending())
                begin('window_'+name,requested)
                for observation in adapter.read_pass(number,prepare_newest=False):observed(observation)
                stop=adapter.pass_stops.get(number)
                new_pending=set(preliminary.journal.pending())-pending_before
                checked=stop=='addressed_anchors_checked' and not new_pending
                store.finish_run(active,'succeeded' if checked else 'failed',coverage_status='unknown',error_code=None if checked else 'AddressedAnchorsMissing');active=None
                report['windows'].append({'name':name,'status':'checked_local_window' if checked else 'unconfirmed','stop':stop,'anchors_confirmed':stop=='addressed_anchors_checked','new_preliminary_count':len(new_pending),'anchors':[asdict(k) for k in required]});persist()
            if candidates:begin('known_candidates',period)
            for key,legacy_ref in candidates:
                report['stage']='navigate_known_candidate';persist()
                adapter.period=period
                nav=ChatNavigator(adapter,deadline=min(deadline,time.monotonic()+90),save=lambda v:save('candidate-navigation.json',v))
                node=None
                try:
                    nav.open_message(message_link(key),store.get_message(key).current_version.text);adapter.deadline=deadline
                    node=resolver.find(key,store.get_message(key).current_version.text,allow_scroll=False)
                    day=adapter._day_for(node);fields,reading,local=adapter._read_card_recovering(node,day,day.isoformat())
                    try:fresh=adapter._copy_key(node)
                    except Exception as error:
                        if not preliminary.failed(node,fields,reading,error):raise
                        report['candidate_checks'].append({'key':asdict(key),'legacy_ref':legacy_ref,'status':'local_unfinished','legacy_association':'unconfirmed'});persist();continue
                    if fresh!=key:raise ExperimentError('addressed_candidate_identity_changed')
                    fields=adapter._verify_frontier_reading(node,key,fields,day)
                    observed(MessageObservation(key,adapter.clock(),fields[0],None,reading))
                    report['candidate_checks'].append({'key':asdict(key),'legacy_ref':legacy_ref,'status':'confirmed_current_message','legacy_association':'unconfirmed'});persist()
                except Exception as error:
                    from .ui_recovery import UIExhausted, UITargetLost, restore_after_error
                    if not isinstance(error,UIExhausted) or isinstance(error,UITargetLost):raise
                    if error.operation!='message_lookup' and not error.operation.startswith('copy_link'):raise
                    adapter.deadline=deadline
                    restore_after_error(adapter,error);resolver.safe();nav._confirm();preliminary.guard(None)
                    report['candidate_checks'].append({'key':asdict(key),'legacy_ref':legacy_ref,'status':'current_target_not_confirmed','reason':str(error),'legacy_association':'unconfirmed'});persist()
                finally:
                    if node is not None:node.dispose()
            if active is not None:store.finish_run(active,'succeeded',coverage_status='unknown');active=None
            report['status']='processing_finished_pending_verification'
          except BaseException as error:
            if active is not None and not _storage_uncertain(error):store.finish_run(active,'failed',error_code=type(error).__name__,coverage_status='unknown');active=None
            diag.failure(report['stage'],error);raise
          finally:
            if 'preliminary' in locals():
                original=sys.exception()
                try:preliminary.close()
                except BaseException as cleanup:
                    if original is None:raise
                    original.add_note('preliminary_cleanup_failed: '+type(cleanup).__name__)
        report['browser_closed']=True
    except BaseException as error:
        failure=error;report.update(status='stopped',error_type=type(error).__name__,error=str(error),error_notes=list(getattr(error,'__notes__',[])),storage_uncertain=_storage_uncertain(error))
        if page is not None:
            try:report['browser_closed']=page.is_closed()
            except Exception:pass
    finally:
        report['action_phase_elapsed_s']=time.monotonic()-start
        report['stop_reason']='overall_deadline' if time.monotonic()>=deadline else report.get('error')
        if 'adapter' in locals():report.update(copy_calls=adapter.copy_calls,ui_operations=getattr(adapter,'ui_operations',{}))
        persist()
    try:
        if before is not None and not report.get('storage_uncertain'):
            with managed_open(info['storage_id'],profile_dir=root/'control') as store:
                final=snapshot(store,info['run_ids']);proof=store.backup_to(folder/'final-verified.sqlite3',timeout=30);_json(folder/'final-backup.json',asdict(proof))
                if json.loads((root/'trial.json').read_text(encoding='utf-8')) != info:
                    raise ExperimentError('addressed_manifest_verification_mismatch')
            with managed_open(info['storage_id'],profile_dir=root/'control') as store:
                if snapshot(store,info['run_ids'])!=final:raise ExperimentError('addressed_public_reopen_mismatch')
                if json.loads((root/'trial.json').read_text(encoding='utf-8')) != info:
                    raise ExperimentError('addressed_manifest_verification_mismatch')
            report.update(reopen_verified=True,before_count=len(before['messages']),after_count=len(final['messages']),added_messages=len(set(final['messages'])-set(before['messages'])))
            if failure is None:report.update(status='finished_addressed_unknown',stage='finished')
            persist()
    except BaseException as error:
        report.update(status='stopped',stage='final_backup_and_reopen',reopen_verified=False,error_type=type(error).__name__,error=str(error),storage_uncertain=_storage_uncertain(error))
        if report['run_ids']:
            _json(recovery_file,{'reason':str(error),'report':str(folder/'report.json'),
                'expected_manifest':info,'created_run_ids':report['run_ids']})
        diag.failure('final_backup_and_reopen',error);persist()
    finally:
        report['elapsed_s']=time.monotonic()-start
        report['finalization_elapsed_s']=report['elapsed_s']-report['action_phase_elapsed_s']
        persist()
    return report,final
