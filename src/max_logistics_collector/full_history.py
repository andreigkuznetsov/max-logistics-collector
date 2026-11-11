"""Bounded history traversal using the existing adapter and public Store API."""
from dataclasses import asdict,replace
from datetime import datetime,UTC,timedelta
from pathlib import Path
import argparse,hashlib,json,os,re,time,sys
from uuid import uuid4
from .access import session_gate
from .experiment import ExperimentError

CHECKPOINT_EVERY=100
from .history_probe import _outside,load_probe_config
from .history_reply_probe import ensure_reviewed_source,require_authenticated,AuthRequired
from .max_browser import browser_session,message_key
from .managed import managed_open
from .period_trial import prepare as prepare_trial,snapshot,_json,_storage_uncertain
from .private_files import private_directory,check_private
from .reply_session import SafeReplyAdapter
from .reply_diagnostics import ReplyDiagnostics
from .reply_author import ReplyAuthorResolver
from .reply_author_session import NoTextNavigation
from .chat_navigation import ChatNavigator
from .reply_ui import EDITOR_JS,DEFAULT_SETTINGS,assert_empty
from .history_reply import confirm_relation
from .storage import RequestedPeriod,MessageKey,MessageObservation,TextReading,ReplyReading
from .terminal_catalog import CatalogSource
from .message_register import message_link,_local,export_trial
from .reply_reporting import snapshot_relations
from .preliminary_links import PreliminaryJournal,PreliminaryLinks


class HistoryDiagnostics(ReplyDiagnostics):
    def copy_state(self,*args,**kwargs):
        start=time.monotonic()
        try:return super().copy_state(*args,**kwargs)
        finally:self.capture_seconds=getattr(self,'capture_seconds',0)+time.monotonic()-start

    def flush(self):
        start=time.monotonic()
        try:return super().flush()
        finally:self.write_seconds=getattr(self,'write_seconds',0)+time.monotonic()-start

    def failure(self,stage,error,page=None,timeline=None,node=None):
        # No screenshot/attachment files; keep the full exception and buffered DOM evidence.
        if page is not None:
            try:
                self.history_state('failure_'+stage,page,
                    getattr(error,'history_selector',getattr(self,'history_selector','.history .scrollListScrollable')),
                    count_at_failure=getattr(error,'history_count',None))
            except BaseException as diagnostic_error:
                error.add_note('history_failure_capture_failed: '+type(diagnostic_error).__name__+': '+str(diagnostic_error))
        try:
            if page is not None and node is not None:
                self.copy_state('failure_'+stage,page,node,menu_button=getattr(self,'menu_button',None))
            return super().failure(stage,error)
        except BaseException as diagnostic_error:
            error.add_note('history_failure_log_failed: '+type(diagnostic_error).__name__+': '+str(diagnostic_error))


class HistoryAdapter(SafeReplyAdapter):
    def _fields(self,node,**kwargs):
        text,_,clock=super()._fields(node,**kwargs)
        try:name=ReplyAuthorResolver(self).own_header(node)
        except BaseException as error:
            error.available_fields=(text,None,clock);raise
        return text,name,clock

    def load_older_frontier(self,number,anchor):
        """Bounded preparation using existing field/link/scroll primitives.

        Samples are intermediate observations, not a complete pass. The normal
        read_pass still reads the whole original scope after loading.
        """
        from .storage import AuthorReading
        from .ui_recovery import UIUnsafe
        resolver=ReplyAuthorResolver(self);sampled=set()
        for step in range(self.contract.max_scrolls):
            self._budget();require_authenticated(self.page);resolver.safe()
            timeline=self._timeline();before=timeline.inner_text()
            nodes=timeline.locator(self.contract.message).element_handles()
            if not nodes:raise UIUnsafe('frontier_no_message_cards')
            first_seen=False
            try:
                days=[self._day_for(n) for n in nodes];oldest=min(days)
                choices=[]
                if oldest<=self.period.requested_to.astimezone(self.offset).date():
                    for node,day in zip(nodes,days):
                        if day!=oldest:continue
                        fields,reading,local=self._read_card_recovering(node,day,day.isoformat())
                        choices.append((local,node))
                if choices:
                    earliest=min(value[0] for value in choices)
                    for local,node in choices:
                        if local!=earliest:continue
                        day=self._day_for(node)
                        fields,reading,local=self._read_card_recovering(node,day,day.isoformat())
                        instant=local.replace(tzinfo=self.offset).astimezone(UTC)
                        if not self.period.requested_from<=instant<self.period.requested_to:continue
                        if self.link_handler is not None:self.link_handler.view(node)
                        if self.link_handler is not None and not self.link_handler.before_link(node,fields,reading):continue
                        try:key=self._copy_key(node)
                        except Exception as error:
                            if self.link_handler is None or not self.link_handler.failed(node,fields,reading,error):raise
                            continue
                        fields=self._verify_frontier_reading(node,key,fields,day)
                        if self.link_handler is not None:self.link_handler.accepted(node,key)
                        if key not in sampled:
                            sampled.add(key)
                            name=fields[1]
                            yield MessageObservation(key,self.clock(),fields[0],AuthorReading(name,'message_header') if name and name.strip() else None,reading)
                        if self.window_observer is not None:
                            self.window_observer({'pass_number':number,'number':step,'keys':(key,),
                                'cards':1,'outside_period':0,'stable':False,'sample_only':True})
                        if key==anchor:first_seen=True;break
            finally:
                for node in nodes:node.dispose()
            if first_seen:
                self.pass_stops[number]='user_first_message_anchor_seen_for_loading'
                return
            # Hover may already have loaded an older batch. Do not issue another
            # movement or reread the old full window merely for verification.
            if self._timeline().inner_text()==before:
                self._scroll_window(self._timeline())
        raise UIUnsafe('frontier_loading_step_limit')

    def _verify_frontier_reading(self,node,key,fields,day):
        """Preserve exact comparison evidence before a mismatch closes the browser."""
        from .ui_recovery import UIUnsafe
        def payload(value):
            return {'text':asdict(value[0]),'own_header':value[1],'raw_clock':value[2],
                'raw_clock_ascii':ascii(value[2])}
        evidence={'stage':'frontier_post_copy_comparison','key':asdict(key),
            'before':{'day':day.isoformat(),'fields':payload(fields)}}
        connected=node.evaluate('n=>n.isConnected');after_day=None;after_fields=None
        evidence['connected']=connected
        if connected:
            try:
                after_day=self._day_for(node);after_fields=self._fields(node,day=day)
            except Exception as error:
                evidence['reading_error']={'type':type(error).__name__,'message':str(error)}
        evidence['after']={'day':after_day.isoformat() if after_day is not None else None,
            'fields':payload(after_fields) if after_fields is not None else None}
        evidence['checks']={'connected':connected,'same_day':after_day==day,
            'same_fields':after_fields==fields}
        if all(evidence['checks'].values()):return fields
        # Actual MAX evidence: the same connected card retained text/day/clock
        # but its own header disappeared while older content was loaded.
        # Do not attribute the vanished name or infer an author from neighbours.
        defer_author=bool(connected and after_day==day and after_fields is not None
            and after_fields[0]==fields[0] and after_fields[2]==fields[2]
            and fields[1] and fields[1].strip() and after_fields[1] is None)
        evidence['decision']='defer_author' if defer_author else 'unsafe_stop'
        if self.diagnostics is not None:
            try:evidence['dom']=node.evaluate('n=>({attributes:Object.fromEntries([...n.attributes].map(a=>[a.name,a.value])),html:n.outerHTML.slice(0,12000)})')
            except Exception as error:evidence['dom_error']=type(error).__name__+': '+str(error)
            _json(self.diagnostics.directory/('frontier-comparison-'+str(uuid4())+'.json'),evidence)
        if defer_author:return after_fields
        raise UIUnsafe('frontier_reading_changed_during_link')

    def _copy_key(self,node):
        require_authenticated(self.page)
        capture=node.evaluate_handle('''n=>{
          const events=[];let dropped=0,serial=0;const ids=new WeakMap();
          const take=e=>{const r=n.getBoundingClientRect(),t=e.target;
            const target=t instanceof Element?t.closest('button,[role=menuitem]')||t:null;
            if(target&&!ids.has(target))ids.set(target,++serial);
            events.push({event:e.type,at:performance.now(),connected:n.isConnected,trusted:e.isTrusted,
              button:e.button,pointer_id:e.pointerId??null,input_target_token:target?ids.get(target):null,
              input_target:target?{tag:target.tagName,role:target.getAttribute('role'),aria_controls:target.getAttribute('aria-controls'),aria_expanded:target.getAttribute('aria-expanded'),aria_haspopup:target.getAttribute('aria-haspopup')}:null,
              inside:n.contains(t),tag:t?.tagName,classes:t?.className?.baseVal??t?.className,
              x:e.clientX,y:e.clientY,card:{x:r.x,y:r.y,w:r.width,h:r.height},
              menus:document.querySelectorAll('[role="menu"]').length});
            if(events.length>32){events.shift();dropped++;}};
          for(const type of ['pointerdown','pointerup','click','contextmenu'])document.addEventListener(type,take,true);
          return {events,readDropped:()=>dropped,stop:()=>{for(const type of ['pointerdown','pointerup','click','contextmenu'])document.removeEventListener(type,take,true);}};
        }''')
        failure=None;key=None
        try:key=super()._copy_key(node);return key
        except BaseException as error:
            failure=error;raise
        finally:
            try:
                capture.evaluate('c=>c.stop()')
                events=capture.evaluate('c=>c.events')
                from .copy_evidence import native_summary,error_chain
                self._event('native_copy_events',events=events,summary=native_summary(events,capture.evaluate('c=>c.readDropped()')),
                    returned_full_key=asdict(key) if key is not None else None,error_chain=error_chain(failure),
                    control_guard_on_error={'started':getattr(failure,'copy_owned_input',None),
                        'completed':getattr(failure,'copy_input_completed',None)} if failure is not None else None)
                capture.dispose()
            except BaseException as error:
                if failure is not None:failure.add_note('native_event_diagnostic_failed: '+type(error).__name__)
                else:raise


def prepare(root,browser_root,catalog_root,*,chat_id,chat_title,entry_link,first_link):
    """Fresh empty Store, unchanged approved catalog snapshot; never copies old messages."""
    cutoff=datetime.now(UTC).replace(second=0,microsecond=0)
    period=RequestedPeriod('2000-01-01T00:00:00+00:00',cutoff)
    prepare_trial(root,browser_root,period,chat_id,chat_title,'+03:00')
    root=Path(root);info=json.loads((root/'trial.json').read_text())
    _,contract,scope,_=load_probe_config(Path(browser_root))
    if scope.chat_id!=chat_id:raise ExperimentError('full_history_scope_mismatch')
    message_key(entry_link,contract.link_pattern,scope)
    first=message_key(first_link,contract.link_pattern,scope)
    _json(root/'full-scope.json',{'entry_link':entry_link,'first_key':asdict(first),
        'first_evidence':'user_supplied_first_message','comparison_rule':'equal_stable_ID_sets_assume_no_gaps'})
    source=Path(catalog_root);catalog_info=json.loads((source/'trial.json').read_text())
    with managed_open(catalog_info['storage_id'],profile_dir=source/'control') as store:
        terminals=store.list_terminals()
        origin=store.list_terminal_imports()
    if not terminals:raise ExperimentError('approved_catalog_required')
    data=[asdict(t) for t in terminals];_json(root/'approved-catalog-snapshot.json',data)
    _json(root/'catalog-origin.json',{'source_storage_id':catalog_info['storage_id'],'original_imports':origin})
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        store.enable_reply_authors(root/'before-v2.sqlite3')
        store.enable_terminal_catalog(root/'before-v3.sqlite3')
        digest=hashlib.sha256((root/'approved-catalog-snapshot.json').read_bytes()).hexdigest()
        plan=store.preview_terminal_import(CatalogSource('approved-catalog-snapshot.json',digest),tuple(enumerate(terminals,2)))
        _json(root/'catalog-plan.json',plan.payload())
        store.apply_terminal_import(plan,confirmation=plan.digest)
        if store.list_terminals()!=terminals:raise ExperimentError('catalog_snapshot_mismatch')
        store.enable_reply_relations(root/'before-v4.sqlite3')
        proof=store.backup_to(root/'initial-verified.sqlite3',timeout=30)
        _json(root/'initial-backup.json',asdict(proof))
    return root


def continuation_plan(root,info,offset,period):
    """Public Store snapshot and last COMPLETED window, never the last row alone."""
    marker=root/'continuation-latest.json'
    previous=Path(json.loads(marker.read_text())['report']) if marker.exists() else root/'full-report.json'
    if not previous.resolve().is_relative_to(root.resolve()):raise ExperimentError('continuation_report_outside_dataset')
    check_private(previous)
    prior=json.loads(previous.read_text())
    if prior.get('status') not in ('stopped','finished_bounded_unknown','finished_with_preliminary_unknown'):
        raise ExperimentError('continuation_previous_attempt_not_finished')
    if prior.get('storage_uncertain'):raise ExperimentError('continuation_storage_recovery_required')
    if prior.get('beginning_proven'):raise ExperimentError('continuation_older_gap_already_closed')
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        saved=snapshot(store,info['run_ids'])
    if not saved['messages'] or any(r.status=='running' for r in saved['runs'].values()):
        raise ExperimentError('continuation_finished_saved_messages_required')
    path=previous.parent/'diagnostics/windows.json'
    windows=json.loads(path.read_text()) if path.exists() else []
    completed=next((w for w in reversed(windows) if w.get('keys') and not w.get('sample_only')),None)
    if completed is None:
        end=period.requested_to # Interrupted first window: no newer interval is excluded.
    else:
        keys=[MessageKey(**value) for value in completed['keys']]
        if any(key not in saved['messages'] for key in keys):raise ExperimentError('continuation_window_not_in_store')
        end=min(period.requested_to,min(_local(saved['messages'][key],offset) for key in keys)+timedelta(minutes=1))
    return saved,RequestedPeriod(period.requested_from,end),str(previous)


def execute(root,*,source_sha,budget_s=7200,scroll_limit=200,window_wait_ms=10000,quiet_limit=3,max_messages=10000,recovery_enabled=True,headless=False,pass_count=2,headless_control=None,operation_timeout_ms=None,navigation_budget_s=30,gate_budget_s=300,resume=False):
    if not 30<=budget_s<=7200 or not 1<=scroll_limit<=200 or not 100<=window_wait_ms<=30000 or not 1<=quiet_limit<=3 or not 1<=max_messages<=10000:
        raise ExperimentError('full_history_limits')
    if operation_timeout_ms is not None and (type(operation_timeout_ms) is not int or not 100<=operation_timeout_ms<=30000):raise ExperimentError('full_history_operation_budget')
    if not 10<=navigation_budget_s<=120 or not 30<=gate_budget_s<=900:raise ExperimentError('full_history_check_budgets')
    if type(resume) is not bool or (resume and pass_count!=1):raise ExperimentError('continuation_requires_explicit_single_plan')
    if headless and headless_control is None:raise ExperimentError('headless_control_required')
    if pass_count not in (1,2):raise ExperimentError('full_history_pass_count')
    if headless_control is not None and (not headless or not recovery_enabled):raise ExperimentError('headless_gate_requires_recovery')
    ensure_reviewed_source(source_sha)
    root=_outside(root);info=json.loads((root/'trial.json').read_text())
    settings=json.loads((root/'full-scope.json').read_text())
    for path in (root,root/'trial.json',root/'full-scope.json'):check_private(path)
    if (root/'full-report.json').exists() and not resume:raise ExperimentError('full_history_already_started_no_automatic_repeat')
    if resume and not info['run_ids']:raise ExperimentError('continuation_existing_runs_required')
    browser_root=Path(info['browser_workspace']);config,contract,scope,offset=load_probe_config(browser_root)
    check_private(browser_root/'browser-profile')
    if scope.chat_id!=info['chat_id'] or config['chat_title']!=info['chat_title']:raise ExperimentError('full_history_scope_mismatch')
    if offset.utcoffset(None)!=timedelta(hours=3) or info['ui_offset']!='+03:00':raise ExperimentError('full_history_ui_zone_changed')
    fields=('message','day','text','clock','menu_button','chat_title','context_target','context_media')
    contract=replace(contract,**{f:re.sub(r'\.svelte-[A-Za-z0-9_-]+','',getattr(contract,f)) for f in fields if getattr(contract,f) is not None},
        timeline='.history .scrollListScrollable',author=None,calendar_year=None,max_scrolls=scroll_limit)
    if operation_timeout_ms is not None:contract=replace(contract,timeout_ms=operation_timeout_ms)
    period=RequestedPeriod(info['requested_from'],info['requested_to'])
    before=None;traversal=period;previous_report=None;report_root=root
    if resume:
        before,traversal,previous_report=continuation_plan(root,info,offset,period)
        parent=root/'continuations'
        if not parent.exists():private_directory(parent,exclusive=True)
        report_root=parent/str(uuid4());private_directory(report_root,exclusive=True)
    directory=report_root/'diagnostics';private_directory(directory,exclusive=True)
    save=lambda name,value:_json(directory/name,value)
    report={'source_sha':source_sha,'status':'prepared','stage':'admission','cutoff':period.requested_to.isoformat(),
        'budget_s':budget_s,'operation_timeout_ms':contract.timeout_ms,'navigation_budget_s':navigation_budget_s,'gate_budget_s':gate_budget_s,'scroll_limit':scroll_limit,'quiet_limit':quiet_limit,'window_wait_ms':window_wait_ms,
        'headless':headless,'planned_passes':pass_count,'recovery_enabled':recovery_enabled,'max_messages':max_messages,'collected':len(before['messages']) if before is not None else 0,'enriched':0,'windows':0,'run_ids':[],'coverage':'unknown',
        'beginning_proven':False,'continuity_proven':False,'upper_boundary_proven':False,'browser_closed':False}
    report.update(first_anchor_passes=[],passes=[],comparison_rule=settings['comparison_rule'],sets_equal=None)
    previous_pending=0
    if resume:
        previous_data=json.loads(Path(previous_report).read_text())
        previous_pending=previous_data.get('preliminary_records_all_attempts',previous_data.get('preliminary_records',0))
        report['comparison_rule']='older_gap_completion_then_one_full_frozen_period_reading'
    report.update(previous_preliminary_records=previous_pending,preliminary_records_all_attempts=previous_pending)
    report.update(resume=resume,report_file=str(report_root/'full-report.json'),previous_report=previous_report,
        traversal_to=traversal.requested_to.isoformat(),existing_messages=len(before['messages']) if before is not None else 0)
    persist=lambda:_json(report_root/'full-report.json',report)
    if resume:_json(root/'continuation-latest.json',{'report':str(report_root/'full-report.json')})
    persist();diag=HistoryDiagnostics(directory);diag.menu_button=contract.menu_button
    start=time.monotonic();deadline=start+budget_s;page=None;active=None;quote_key=None;quote_saved=False;writes=0
    windows=[];last_keys={};failure=None;final=None
    try:
      with session_gate(profile_dir=browser_root,mode='maintenance',timeout=0):
       with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        if info['run_ids'] and not resume:raise ExperimentError('fresh_full_history_store_required')
        if resume:
            if json.loads((root/'trial.json').read_text())!=info:raise ExperimentError('continuation_manifest_changed_before_start')
            if snapshot(store,info['run_ids'])!=before:raise ExperimentError('continuation_store_changed_before_start')
            proof=store.backup_to(report_root/'before-continuation.sqlite3',timeout=30)
            _json(report_root/'before-continuation.json',asdict(proof))
        def begin(stage,requested=None):
            nonlocal active
            active=store.start_run(scope,'browser',requested or period);info['run_ids'].append(active);report['run_ids'].append(active)
            report['stage']=stage;_json(root/'trial.json',info);persist()
        def recorded():
            nonlocal writes
            writes+=1;report['observations_saved']=writes
            if writes%CHECKPOINT_EVERY==0:
                remaining=deadline-time.monotonic()
                if remaining<=0:raise ExperimentError('collection_deadline')
                proof=store.backup_to(directory/f'checkpoint-{writes}.sqlite3',timeout=min(30,remaining))
                save(f'checkpoint-{writes}.json',asdict(proof))
        def window(data):
            keys=set(data['keys']);number=data['pass_number'];previous=last_keys.get(number,set());last_keys[number]=keys
            state=adapter._timeline().evaluate('n=>({top:n.scrollTop,height:n.clientHeight,extent:n.scrollHeight,busy:n.getAttribute("aria-busy"),cards:n.querySelectorAll(".messageWrapper").length})')
            windows.append({**data,'keys':[asdict(k) for k in data['keys']],'overlap':len(previous&keys),'layout':state,
                'meaning':'observed_ID_overlap_not_complete_enumeration'})
            report['windows']=len(windows);save('windows.json',windows);persist()
            unknown=adapter._timeline().evaluate('''(root,selector)=>{
                const nodes=[...root.querySelectorAll('.messageWrapper')].filter(n=>!n.matches(selector));
                return {count:nodes.length,matches:nodes.slice(0,5).map(n=>({attributes:Object.fromEntries([...n.attributes].map(a=>[a.name,a.value])),html:n.outerHTML.slice(0,6000)}))};
            }''',adapter.contract.message)
            if unknown['count']:
                if recovery_enabled:
                    save(f'unsupported-cards-{len(windows)}.json',unknown)
                    wrappers=adapter._timeline().locator('.messageWrapper').element_handles()
                    try:
                        for node in wrappers:
                            if not node.evaluate('(n,s)=>n.matches(s)',adapter.contract.message):
                                preliminary.unsupported(node,node.evaluate('n=>({attributes:Object.fromEntries([...n.attributes].map(a=>[a.name,a.value])),html:n.outerHTML.slice(0,6000)})'))
                    finally:
                        for node in wrappers:node.dispose()
                else:
                    save('unsupported-cards.json',unknown)
                    raise ExperimentError('unclassified_message_card')
            if not data['stable']:return
            if any(asdict(k)==settings['first_key'] for k in keys):
                anchor=MessageKey(**settings['first_key']);anchor_time=_local(store.get_message(anchor),offset)
                if any(_local(store.get_message(k),offset)<anchor_time for k in keys):
                    raise ExperimentError('user_first_anchor_time_conflict')
                return 'user_first_message_anchor_reached'
        session_kwargs={'deadline':deadline}
        if headless:session_kwargs['headless']=True
        with browser_session(browser_root/'browser-profile','https://web.max.ru',**session_kwargs) as page:
          try:
            require_authenticated(page)
            state=page.evaluate(EDITOR_JS,DEFAULT_SETTINGS);assert_empty(state,configured=bool(state['global_editor_count']))
            adapter=HistoryAdapter(page,contract,scope,period,offset,expected_title=config['chat_title'],deadline=deadline,
                scroll_limit=scroll_limit,diagnostics=diag,ui_zone='Europe/Moscow',quiet_limit=quiet_limit,
                transition_wait_ms=window_wait_ms,window_observer=window)
            adapter.recovery_enabled=recovery_enabled
            adapter.navigation_budget_s=navigation_budget_s
            adapter.card_limit=max_messages
            def progress(value):
                report.update(value);report['preliminary_records_all_attempts']=previous_pending+value.get('preliminary_records',report.get('preliminary_records',0));persist()
            preliminary=PreliminaryLinks(adapter,PreliminaryJournal(report_root/'preliminary-messages.json'),store,lambda:active,save=progress)
            adapter.link_handler=preliminary
            nav_class=ChatNavigator if recovery_enabled else NoTextNavigation
            nav=nav_class(adapter,deadline=min(deadline,time.monotonic()+navigation_budget_s),initial_transitions=1,save=lambda v:save('navigation.json',v))
            report['stage']='navigation';persist();nav.open(settings['entry_link']);adapter.deadline=deadline
            if headless_control is not None:
                from .headless_gate import check
                report['stage']='headless_gate';persist()
                report['headless_check']=check(adapter,headless_control,save=save,budget_s=gate_budget_s);persist()
                nav=nav_class(adapter,deadline=min(deadline,time.monotonic()+navigation_budget_s))
                nav.open(settings['entry_link']);adapter.deadline=deadline
            pass_sets=[];unique=set(before['messages']) if before is not None else set()
            schedule=[(period,'full_frozen_period') for _ in range(pass_count)]
            if resume:schedule=[(traversal,'older_gap'),(period,'full_frozen_period')]
            for number,(reading_period,purpose) in enumerate(schedule,1):
                adapter.period=reading_period
                if number==2 and not resume:
                    nav=nav_class(adapter,deadline=min(deadline,time.monotonic()+navigation_budget_s),save=lambda v:save('second-navigation.json',v))
                    nav.open(settings['entry_link']);adapter.deadline=deadline
                begin(f'collection_{number}',reading_period);seen=set()
                reader=adapter.load_older_frontier(number,MessageKey(**settings['first_key'])) if resume and purpose=='older_gap' else adapter.read_pass(number)
                for observation in reader:
                    unique.add(observation.key)
                    if len(unique)>max_messages:raise ExperimentError('full_history_message_limit')
                    store.observe(active,observation.key.source_message_id,observation)
                    recorded()
                    seen.add(observation.key);report['collected']=len(unique);report['last_saved_message']=observation.key.source_message_id;persist()
                report['passes'].append({'number':number,'scope':purpose,'requested_to':reading_period.requested_to.isoformat(),'count':len(seen),'stop':adapter.pass_stops.get(number),'newest_stop':getattr(adapter,'newest_stop',None)})
                if adapter.pass_stops.get(number)=='user_first_message_anchor_reached':
                    report['first_anchor_passes'].append(number);report['beginning_proven']=True
                    report['beginning_evidence']='user_first_ID_fresh_link_seen_in_stable_traversal_window'
                store.finish_run(active,'succeeded',coverage_status='unknown');active=None;pass_sets.append(seen);persist()
            report['sets_equal']=pass_sets[0]==pass_sets[1] if pass_count==2 and not resume else None
            save('pass-comparison.json',{'sets_equal':report['sets_equal'],'only_first':[asdict(k) for k in pass_sets[0]-pass_sets[-1]],'only_second':[asdict(k) for k in pass_sets[-1]-pass_sets[0]]})
            adapter.period=period
            saved=snapshot(store,info['run_ids']);begin('authors_and_quotes');outcomes=[]
            loaded_keys=last_keys.get(len(schedule),set())
            report['reuse_loaded_window']=bool(resume and windows and windows[-1]['stable'] and set(saved['messages']).issubset(loaded_keys))
            persist()
            keys=sorted(saved['messages'],key=lambda k:(_local(saved['messages'][k],offset),k.source_message_id),reverse=True)
            for index,key in enumerate(keys,1):
                quote_key=None;quote_saved=False
                adapter._budget();require_authenticated(page);assert_empty(page.evaluate(EDITOR_JS,DEFAULT_SETTINGS))
                if not report['reuse_loaded_window']:
                    nav=nav_class(adapter,deadline=min(deadline,time.monotonic()+navigation_budget_s),save=lambda v:save(f'enrich-navigation-{index}.json',v))
                    nav.open(message_link(key));adapter.deadline=deadline
                current=store.get_message(key).current_version;text=current.text;unknown=None;target_confirmed=True
                from .message_lookup_time import saved_lookup_time
                expected_time=saved_lookup_time(current,confirmed_ui_offset=info['ui_offset'])
                if not current.author_name:
                    result=ReplyAuthorResolver(adapter,save=lambda n,v:save(f'enrich-{index}-{n}',v)).resolve(key,text,expected_time=expected_time)
                    unknown=result.unknown_reason;target_confirmed=result.target_confirmed
                    if result.author:
                        store.observe(active,'author-'+key.source_message_id,MessageObservation(key,datetime.now(UTC),TextReading('absent'),result.author));recorded()
                quote_key=key
                result=confirm_relation(adapter,key,text,guard=lambda:require_authenticated(page),save=lambda n,v:save(f'quote-{index}-{n}',v),expected_time=expected_time) if target_confirmed else {'state':'unresolved','source':None,'reason':'message_identity_not_confirmed_after_author_lookup'}
                assert_empty(page.evaluate(EDITOR_JS,DEFAULT_SETTINGS))
                state='failed' if result['state']=='unresolved' else result['state']
                store.observe_reply(active,key.source_message_id,ReplyReading(key,datetime.now(UTC),state,result['source'],result['reason'] if state=='failed' else None,source_sha))
                quote_saved=True
                recorded()
                outcomes.append({'message':key.source_message_id,'author_unknown_reason':unknown,'reply_state':state})
                report['enriched']=index;save('enrichment.json',outcomes);persist()
            store.finish_run(active,'succeeded',coverage_status='unknown');active=None
            report['unknown_authors']=sum(not store.get_message(k).current_version.author_name for k in keys)
            report['unfinished_quotes']=sum(row['reply_state']=='failed' for row in outcomes)
            report['status']='processing_finished_pending_verification'
          except BaseException as error:
            if not _storage_uncertain(error) and (active is not None or report['stage'] not in ('navigation','headless_gate')):
                if active is None:begin(report['stage'])
                if quote_key is not None and not quote_saved:
                    store.observe_reply(active,'failure-'+quote_key.source_message_id,ReplyReading(quote_key,datetime.now(UTC),'failed',reason=type(error).__name__,source_sha=source_sha))
                store.finish_run(active,'failed',error_code=type(error).__name__,coverage_status='unknown');active=None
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
        failure=error;report.update(status='stopped',failed_stage=report['stage'],error_type=type(error).__name__,error=str(error),storage_uncertain=_storage_uncertain(error),auth_required=isinstance(error,AuthRequired) or str(error)=='manual_auth_required')
        if page is not None:
            try:report['browser_closed']=page.is_closed()
            except BaseException:pass
    finally:
        report['elapsed_s']=time.monotonic()-start
        report['diagnostic_capture_seconds']=getattr(diag,'capture_seconds',0)
        report['diagnostic_copy_write_seconds']=getattr(diag,'write_seconds',0)
        if 'adapter' in locals():report['ui_operations']=getattr(adapter,'ui_operations',{})
        persist()
    try:
      if not report.get('storage_uncertain') and info['run_ids']:
        report['stage']='final_backup_and_reopen';persist()
        with managed_open(info['storage_id'],profile_dir=root/'control') as store:
          saved=snapshot(store,info['run_ids']);limit=max(1000,2*len(saved['messages']))
          final=(saved,snapshot_relations(store,tuple(saved['messages']),max_nodes=limit))
          proof=store.backup_to(report_root/'final-verified.sqlite3',timeout=30);_json(report_root/'final-backup.json',asdict(proof))
        with managed_open(info['storage_id'],profile_dir=root/'control') as store:
          reopened=(snapshot(store,info['run_ids']),snapshot_relations(store,tuple(final[0]['messages']),max_nodes=limit))
          if reopened!=final:raise ExperimentError('full_history_public_reopen_mismatch')
        report['reopen_verified']=True
        if failure is None:report.update(status='finished_with_preliminary_unknown' if report.get('preliminary_records_all_attempts',report.get('preliminary_records')) else 'finished_bounded_unknown',stage='finished')
        else:report['stage']=report['failed_stage']
        persist()
    except BaseException as error:
        report.update(status='stopped',failed_stage='final_backup_and_reopen',error_type=type(error).__name__,error=str(error),storage_uncertain=_storage_uncertain(error))
        diag.failure('final_backup_and_reopen',error);persist()
    return report,final


def main(argv=None):
    parser=argparse.ArgumentParser(allow_abbrev=False);parser.add_argument('--root',type=Path,required=True);parser.add_argument('--source-sha',required=True)
    args=parser.parse_args(argv)
    if os.environ.get('DEBUG') or os.environ.get('PWDEBUG'):raise ExperimentError('debug_logging_forbidden')
    report,_=execute(args.root,source_sha=args.source_sha)
    print(json.dumps({k:report[k] for k in ('status','collected','enriched','coverage','browser_closed')}))
    return 0 if report['status']=='finished_bounded_unknown' else 1

if __name__=='__main__':raise SystemExit(main())
