"""Opt-in exact-message route: local HTTP/DOM only, never MAX or real profiles."""
from dataclasses import replace
from contextlib import contextmanager
from datetime import timedelta
import json,time
import pytest
from tests.test_addressed_history import seeded,setup,scenario
from max_logistics_collector import addressed_history as addressed,full_history as full
from max_logistics_collector.chat_navigation import ChatNavigator
from max_logistics_collector.history_probe import load_probe_config
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.ui_recovery import UIExhausted
from max_logistics_collector.message_register import message_link

@contextmanager
def client(seeded,monkeypatch,script=''):
    root,sha,state,plan,before,keys=seeded
    info=json.loads((root/'trial.json').read_text());browser=full.Path(info['browser_workspace'])
    config,contract,scope,offset=load_probe_config(browser)
    contract=replace(contract,timeout_ms=3000,author=None)
    from max_logistics_collector.private_files import private_directory
    directory=root/'navigation-unit-diagnostics';private_directory(directory,exclusive=True)
    diag=full.HistoryDiagnostics(directory);diag.menu_button=contract.menu_button
    end=time.monotonic()+30
    with full.browser_session(browser/'browser-profile','https://web.max.ru',deadline=end,headless=True) as page:
        page.route('https://max.ru/c/**',lambda route:route.fulfill(status=404,body='<h1>Public link landing</h1>'))
        # Match the existing native menu contract in this synthetic navigation page.
        page.context.add_init_script("""document.addEventListener('DOMContentLoaded',()=>{
          document.addEventListener('click',()=>{for(const b of document.querySelectorAll('body > div > button'))
            if(b.textContent==='Скопировать ссылку на сообщение')b.parentElement.role='menu';});
          document.addEventListener('keydown',e=>{if(e.key==='Escape')document.querySelectorAll('[role=menu]').forEach(n=>n.remove());});
        });""")
        if script:page.context.add_init_script(script)
        a=addressed.AddressedAdapter(page,contract,scope,full.RequestedPeriod(info['requested_from'],info['requested_to']),offset,
            expected_title=config['chat_title'],deadline=end,scroll_limit=12,diagnostics=diag)
        a.recovery_enabled=True;a.copy_calls=0;a.copy_limit=80
        def forbidden(*args,**kwargs):raise RuntimeError('old_full_scan_forbidden')
        monkeypatch.setattr(a,'_scroll_window',forbidden)
        yield page,a,keys


def test_old_chat_only_fallback_would_scan_but_client_message_route_does_not(seeded,monkeypatch):
    # Same behavior as the observed failed navigation: public route is not the
    # client, root opens a valid chat at a different window.
    script="""document.addEventListener('DOMContentLoaded',()=>{
      if(location.pathname==='/')for(const n of document.querySelectorAll('.history .messageWrapper'))
        if(n.dataset.key!=='REPLY')n.remove();
    });"""
    with client(seeded,monkeypatch,script) as (page,a,keys):
        old=ChatNavigator(a,deadline=time.monotonic()+15)
        result=old.open(message_link(keys['SOURCE']))
        assert result['confirmed'] and result['fresh_message_id']=='REPLY'
        assert result['transport'][0]['status']==404
        with pytest.raises(RuntimeError,match='old_full_scan_forbidden'):
            ReplyAuthorResolver(a).find(keys['SOURCE'],'Forwarded own body')
        new=ChatNavigator(a,deadline=time.monotonic()+10)
        result=new.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        assert result['confirmed'] and result['message_confirmed'] and result['fresh_message_id']=='SOURCE'
        assert result['transitions']==1 and result['transport'][0]['requested_url']=='https://web.max.ru/c/TEST-CHAT/SOURCE'
        assert 'open_unique_exact_title' not in result['actions'] and a.scrolls==0


def test_missing_target_stops_three_attempts_without_root_fallback_or_scroll(seeded,monkeypatch):
    script="""document.addEventListener('DOMContentLoaded',()=>{
      document.querySelectorAll('.history .messageWrapper')[1].remove();
    });"""
    with client(seeded,monkeypatch,script) as (page,a,keys):
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        with pytest.raises(UIExhausted) as caught:nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        assert caught.value.operation=='message_lookup' and caught.value.attempts==3
        assert not nav.report['confirmed'] and nav.report['transitions']==1 and a.scrolls==0
        evidence=nav.report['lookup']
        assert evidence['card_count']==2 and evidence['matched_key_count']==0 and evidence['text_candidate_count']==0
        assert 'scrollListScrollable' in evidence['context'] and evidence['text_candidates']==[]
        assert a.copy_calls==0


def test_delayed_target_reuses_same_deadline_and_retries_without_scroll(seeded,monkeypatch):
    script="""document.addEventListener('DOMContentLoaded',()=>{
      const n=document.querySelectorAll('.history .messageWrapper')[1],p=n.parentElement,next=n.nextSibling;
      n.remove();setTimeout(()=>p.insertBefore(n,next),600);
    });"""
    with client(seeded,monkeypatch,script) as (page,a,keys):
        events=[];a._event=lambda stage,**values:events.append((stage,values))
        nav=ChatNavigator(a,deadline=time.monotonic()+10);end=nav.deadline
        result=nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        assert result['message_confirmed'] and result['fresh_message_id']=='SOURCE'
        assert nav.deadline==end and a.scrolls==0
        attempts=[v for stage,v in events if stage=='ui_attempt' and v['operation']=='message_lookup']
        assert 2<=len(attempts)<=3 and len({v['operation_id'] for v in attempts})==1


def test_equal_text_different_keys_never_selects_first_card(seeded,monkeypatch):
    with client(seeded,monkeypatch) as (page,a,keys):
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        result=nav.open_message(message_link(keys['DUPLICATE']),'Reply own body')
        assert result['fresh_message_id']=='DUPLICATE' and result['message_confirmed']
        assert nav.report['lookup']['text_candidate_count']==2 and nav.report['lookup']['matched_key_count']==1
        assert len(nav.report['lookup']['text_candidates'])==2 and a.copy_calls==2 and a.scrolls==0


def test_wrong_chat_fresh_link_is_fatal_without_second_attempt(seeded,monkeypatch):
    script="""document.addEventListener('DOMContentLoaded',()=>{
      const old=navigator.clipboard.writeText.bind(navigator.clipboard);
      navigator.clipboard.writeText=v=>old(v.replace('/TEST-CHAT/','/OTHER-CHAT/'));
    });"""
    with client(seeded,monkeypatch,script) as (page,a,keys):
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        with pytest.raises(full.ExperimentError,match='link_identity_mismatch'):
            nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        assert not nav.report['confirmed'] and a.copy_calls==1 and a.scrolls==0


def test_unavailable_entry_keeps_window_unconfirmed_then_next_window_succeeds(seeded,monkeypatch):
    root,sha,state,plan,before,keys=seeded;native=ChatNavigator.open_message;calls=[]
    plan['windows'].append({**plan['windows'][0],'name':'second'})
    def missing_once(self,link,text):
        calls.append(link)
        if len(calls)==1:raise UIExhausted('message_lookup',3)
        return native(self,link,text)
    monkeypatch.setattr(ChatNavigator,'open_message',missing_once)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    assert report['status']=='finished_addressed_unknown' and report['reopen_verified']
    assert report['windows'][0]['status']=='unconfirmed' and report['windows'][0]['stop']=='entry_not_confirmed'
    assert report['windows'][1]['status']=='checked_local_window' and len(report['run_ids'])==2
    assert len(after['messages'])==3 and all(after['versions'][k]==v for k,v in before['versions'].items())

@pytest.mark.parametrize('stage',['controls_always','controls_first','copy_item'])
def test_nested_lookup_partial_input_is_global_and_never_replayed(seeded,monkeypatch,stage):
    from playwright.sync_api import Locator,TimeoutError
    from max_logistics_collector.ui_recovery import UIUnsafe
    with client(seeded,monkeypatch) as (page,a,keys):
        native=Locator.click;calls=[]
        def click(locator,*args,**kwargs):
            match=locator.evaluate('n=>n.matches(".messageControls button:not([aria-label])")') if stage.startswith('controls') else locator.inner_text()=='Скопировать ссылку на сообщение'
            if match:
                calls.append(1)
                if stage!='controls_first' or len(calls)==1:
                    locator.dispatch_event('pointerdown');raise TimeoutError('partial native input')
            return native(locator,*args,**kwargs)
        monkeypatch.setattr(Locator,'click',click)
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        expected='native_input_completion_unconfirmed' if stage=='copy_item' else 'copy_native_input_state_unconfirmed'
        with pytest.raises(UIUnsafe,match=expected):nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        assert len(calls)==1 and a.copy_calls==1 and not nav.report['message_confirmed']
        assert a.ui_operations['message_lookup']['attempts']==1


@pytest.mark.parametrize('kind',['unsafe','target_lost','journal'])
def test_fatal_lookup_is_not_masked_by_later_context_timeout(seeded,monkeypatch,kind):
    from playwright.sync_api import TimeoutError
    from max_logistics_collector.ui_recovery import UIUnsafe,UITargetLost
    with client(seeded,monkeypatch) as (page,a,keys):
        failure=UIUnsafe('original_unsafe') if kind=='unsafe' else UITargetLost('original_target_lost',1) if kind=='target_lost' else OSError('original_journal_failure')
        native_find=ReplyAuthorResolver.find;native_timeline=a._timeline;calls=[];armed=[];captures=[]
        def find(self,*args,**kwargs):
            calls.append(1)
            if len(calls)==1:armed.append(True);raise failure
            return native_find(self,*args,**kwargs)
        def timeline():
            if armed:
                armed.clear();captures.append(1);raise TimeoutError('later context read failed')
            return native_timeline()
        monkeypatch.setattr(ReplyAuthorResolver,'find',find);monkeypatch.setattr(a,'_timeline',timeline)
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        with pytest.raises(type(failure)) as caught:nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        assert caught.value is failure and len(calls)==1 and not captures
        assert not nav.report['message_confirmed'] and a.copy_calls==0


def test_nested_lookup_before_native_deadline_can_retry_safely(seeded,monkeypatch):
    from max_logistics_collector.ui_recovery import UIFieldUnavailable
    with client(seeded,monkeypatch) as (page,a,keys):
        native=a._event;failed=[]
        def event(stage,**values):
            native(stage,**values)
            if stage=='controls_click' and not failed:
                failed.append(1);raise UIFieldUnavailable('before_native_input')
        monkeypatch.setattr(a,'_event',event)
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        assert nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')['message_confirmed']
        assert failed and a.copy_calls==2 and page.evaluate('window.menuClicks')==1
        assert a.ui_operations['message_lookup']['attempts']==2
def test_nested_copy_timeout_after_fresh_effect_is_not_replayed(seeded,monkeypatch):
    from playwright.sync_api import Locator,TimeoutError
    with client(seeded,monkeypatch) as (page,a,keys):
        native=Locator.click;copies=[]
        def click(locator,*args,**kwargs):
            is_copy=locator.inner_text()=='Скопировать ссылку на сообщение'
            result=native(locator,*args,**kwargs)
            if is_copy:
                copies.append(1)
                if len(copies)==1:raise TimeoutError('after completed fresh clipboard effect')
            return result
        monkeypatch.setattr(Locator,'click',click)
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        assert nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')['message_confirmed']
        assert copies==[1] and a.copy_calls==1 and page.evaluate('window.menuClicks')==1
def test_fresh_effect_does_not_hide_partial_copy_item_input(seeded,monkeypatch):
    from playwright.sync_api import Locator,TimeoutError
    from max_logistics_collector.ui_recovery import UIUnsafe
    with client(seeded,monkeypatch) as (page,a,keys):
        native=Locator.click;calls=[]
        def click(locator,*args,**kwargs):
            if locator.inner_text()=='Скопировать ссылку на сообщение':
                calls.append(1);locator.dispatch_event('pointerdown')
                page.evaluate("async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/SOURCE');document.querySelectorAll('body > div').forEach(n=>{if(n.textContent==='Скопировать ссылку на сообщение')n.remove()});}")
                raise TimeoutError('fresh copy effect but input not completed')
            return native(locator,*args,**kwargs)
        monkeypatch.setattr(Locator,'click',click)
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        with pytest.raises(UIUnsafe,match='native_input_completion_unconfirmed'):
            nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        assert calls==[1] and a.copy_calls==1 and a.ui_operations['message_lookup']['attempts']==1
        assert not nav.report['message_confirmed']


@pytest.mark.parametrize('initial',['fatal','recoverable','success'])
def test_copy_marker_cleanup_cannot_authorize_replay(seeded,monkeypatch,initial):
    import sys
    from playwright.sync_api import Locator,ElementHandle,TimeoutError
    from max_logistics_collector.ui_recovery import UIUnsafe,UIFieldUnavailable
    with client(seeded,monkeypatch) as (page,a,keys):
        click_native=Locator.click;evaluate_native=ElementHandle.evaluate;event_native=a._event
        inputs=[];cleanups=[];before_failed=[]
        def click(locator,*args,**kwargs):
            if initial=='fatal' and locator.inner_text()=='Скопировать ссылку на сообщение':
                inputs.append(1);locator.dispatch_event('pointerdown');raise TimeoutError('partial input')
            return click_native(locator,*args,**kwargs)
        def evaluate(node,expression,*args,**kwargs):
            original=sys.exception();result=evaluate_native(node,expression,*args,**kwargs)
            if "node.getAttribute('data-e1-copy-target') === token" in expression and not cleanups:
                cleanups.append(original);raise TimeoutError('after actual pin removal')
            return result
        def event(stage,**values):
            event_native(stage,**values)
            if initial=='recoverable' and stage=='controls_click' and not before_failed:
                before_failed.append(1);raise UIFieldUnavailable('before input')
        monkeypatch.setattr(Locator,'click',click);monkeypatch.setattr(ElementHandle,'evaluate',evaluate);monkeypatch.setattr(a,'_event',event)
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        expected='native_input_completion_unconfirmed' if initial=='fatal' else 'copy_cleanup_unconfirmed'
        with pytest.raises(UIUnsafe,match=expected) as caught:
            nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        assert len(cleanups)==1 and a.copy_calls==1 and a.ui_operations['message_lookup']['attempts']==1
        if initial=='fatal':
            assert isinstance(cleanups[0],UIUnsafe) and inputs==[1]
            assert any('copy_cleanup_failed' in n and 'after actual pin removal' in n for n in caught.value.__notes__)
        elif initial=='success':assert cleanups==[None]
        else:assert cleanups[0] is not None and before_failed
        assert not nav.report['message_confirmed']

def test_lookup_handle_cleanup_preserves_partial_input_stop(seeded,monkeypatch):
    import sys
    from playwright.sync_api import Locator,ElementHandle,TimeoutError
    from max_logistics_collector.ui_recovery import UIUnsafe
    with client(seeded,monkeypatch) as (page,a,keys):
        click_native=Locator.click;dispose_native=ElementHandle.dispose;clicks=[];failed=[]
        def click(locator,*args,**kwargs):
            if locator.evaluate('n=>n.matches(".messageControls button:not([aria-label])")'):
                clicks.append(1)
                if len(clicks)==1:locator.dispatch_event('pointerdown');raise TimeoutError('partial first input')
            return click_native(locator,*args,**kwargs)
        def dispose(node):
            original=sys.exception();result=dispose_native(node)
            if isinstance(original,UIUnsafe) and not failed:
                failed.append(1);raise TimeoutError('after lookup handle disposal')
            return result
        monkeypatch.setattr(Locator,'click',click);monkeypatch.setattr(ElementHandle,'dispose',dispose)
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        with pytest.raises(UIUnsafe,match='copy_native_input_state_unconfirmed'):
            nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        assert failed and clicks==[1] and a.copy_calls==1 and not nav.report['message_confirmed']


def test_lookup_persists_only_after_the_bounded_ui_operation(seeded,monkeypatch):
    from pathlib import Path
    from max_logistics_collector.ui_recovery import budget_snapshot
    with client(seeded,monkeypatch) as (page,a,keys):
        diag=a.diagnostics;opened=[];original=Path.open
        def observed(path,*args,**kwargs):
            mode=args[0] if args else kwargs.get('mode','r')
            if any(v in mode for v in 'wax') and path.is_relative_to(diag.directory):
                assert budget_snapshot(a)['operation_id'] is None
                opened.append(path.name)
            return original(path,*args,**kwargs)
        monkeypatch.setattr(Path,'open',observed)
        nav=ChatNavigator(a,deadline=time.monotonic()+10);deadline=nav.deadline
        result=nav.open_message(message_link(keys['DUPLICATE']),'Reply own body')
        assert result['fresh_message_id']=='DUPLICATE' and a.copy_calls==2
        assert opened and (diag.directory/('navigation-'+nav.report['navigation_id']+'.json')).exists()
        events=[json.loads(row) for row in (diag.directory/'events.jsonl').read_text().splitlines()]
        copies=[row['returned_full_key']['source_message_id'] for row in events if row['stage']=='native_copy_events' and row['returned_full_key']]
        assert copies==['REPLY','DUPLICATE']
        assert nav.deadline==deadline and a.deadline==deadline
        assert not diag.pending and not diag.events


def test_lookup_diagnostic_flush_failure_stops_without_replaying_input(seeded,monkeypatch):
    from max_logistics_collector.ui_recovery import UIUnsafe
    with client(seeded,monkeypatch) as (page,a,keys):
        diag=a.diagnostics;native=diag.flush;at_fault={}
        def failure():
            if diag._defer_depth:return native()
            at_fault.update(copies=a.copy_calls,inputs=page.evaluate('window.menuClicks'),attempts=a.ui_operations['message_lookup']['attempts'])
            raise OSError('synthetic diagnostic persistence failure')
        monkeypatch.setattr(diag,'flush',failure)
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        with pytest.raises(UIUnsafe,match='diagnostic_persistence_unconfirmed'):
            nav.open_message(message_link(keys['DUPLICATE']),'Reply own body')
        # Bounded safe rescans may occur BEFORE the injected IO failure.
        # The nominal lookup separately requires exactly two fresh copies.
        assert 2<=at_fault['copies']<=6 and 1<=at_fault['attempts']<=3
        assert a.copy_calls==at_fault['copies']
        assert page.evaluate('window.menuClicks')==at_fault['inputs']
        assert a.ui_operations['message_lookup']['attempts']==at_fault['attempts']
        assert diag.pending and not nav.report['message_confirmed']
        assert nav.report['diagnostic_persistence_failed']
        # Explicitly restore diagnostic IO; no browser input is repeated.
        monkeypatch.setattr(diag,'flush',native);native()
        assert not diag.pending and (diag.directory/'events.jsonl').exists()


def test_lookup_failure_evidence_is_saved_before_browser_close(seeded,monkeypatch):
    script="""document.addEventListener('DOMContentLoaded',()=>{
      document.querySelectorAll('.history .messageWrapper')[1].remove();});"""
    with client(seeded,monkeypatch,script) as (page,a,keys):
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        with pytest.raises(UIExhausted):nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        saved=json.loads((a.diagnostics.directory/('navigation-'+nav.report['navigation_id']+'.json')).read_text())
        assert saved['stage']=='message_unconfirmed' and saved['lookup']['text_candidate_count']==0
        assert 'scrollListScrollable' in saved['lookup']['context']
        assert not page.is_closed() and not a.diagnostics.events and not a.diagnostics.pending


def test_lookup_primary_storage_error_survives_diagnostic_flush_error(seeded,monkeypatch,tmp_path):
    from max_logistics_collector.storage import StorageError
    from tests.test_support_export import assert_exported_diagnostic_errors
    with client(seeded,monkeypatch) as (page,a,keys):
        diag=a.diagnostics;native_flush=diag.flush;native_copy=a._copy_key;calls=[]
        primary=StorageError('PRIVATE_DIAGNOSTIC_CANARY original storage failure')
        secondary=OSError('PRIVATE_DIAGNOSTIC_CANARY secondary flush failure')
        def copy(node):
            calls.append(1);native_copy(node);raise primary
        def flush():
            if diag._defer_depth:return native_flush()
            raise secondary
        monkeypatch.setattr(a,'_copy_key',copy);monkeypatch.setattr(diag,'flush',flush)
        nav=ChatNavigator(a,deadline=time.monotonic()+10)
        with pytest.raises(StorageError) as caught:
            nav.open_message(message_link(keys['SOURCE']),'Forwarded own body')
        assert caught.value is primary and calls==[1]
        assert primary.diagnostic_failures==(secondary,)
        monkeypatch.setattr(diag,'flush',native_flush);native_flush()
    assert_exported_diagnostic_errors(tmp_path, primary, secondary)
