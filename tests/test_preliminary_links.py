"""Local dynamic DOM only; no MAX or user profile/database."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime,UTC
from pathlib import Path
import json,time
import pytest
from tests.test_full_history import setup
from tests.test_history_reply import scenario
from max_logistics_collector import full_history as full
from max_logistics_collector.preliminary_links import PreliminaryJournal,PreliminaryLinks
from max_logistics_collector.history_probe import load_probe_config
from max_logistics_collector.reply_author_session import NoTextNavigation
from max_logistics_collector.storage import RequestedPeriod,StorageError,MessageKey
from max_logistics_collector.managed import managed_open
from max_logistics_collector.private_files import private_directory


def install_failure(page,mode,title):
    page.evaluate("""([mode,title])=>{
      window.badMenuCount=0;window.copiedCards=[];
      document.addEventListener('click',e=>{
        const card=e.target.closest('.messageWrapper');
        if(!card||!e.target.closest('.messageControls'))return;
        window.copiedCards.push(card.getAttribute('data-key'));
        if(card===document.querySelectorAll('.history .messageWrapper')[1]&&!window.badMenuCount){
          window.badMenuCount++;e.preventDefault();e.stopImmediatePropagation();
          if(mode==='draft')document.querySelector('[data-lexical-editor]').textContent='USER DRAFT';
          if(mode==='menu'){const m=document.createElement('div');m.role='menu';m.textContent='Unknown menu';document.body.append(m);}
          if(mode==='auth'){const n=document.createElement('input');n.type='password';document.body.append(n);}
          if(mode==='chat')document.querySelector(title).textContent='OTHER CHAT';
        }
      },true);
    }""",[mode,title])


@contextmanager
def local(setup,mode='fail'):
    root,browser,sha,state=setup
    config,contract,scope,offset=load_probe_config(browser)
    contract=replace(contract,calendar_year=None,author=None)
    period=RequestedPeriod('2000-01-01T00:00:00+00:00','2030-01-01T00:00:00+00:00')
    directory=root/'local-diag';private_directory(directory,exclusive=True)
    info=json.loads((root/'trial.json').read_text())
    progress=[]
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:
      run=store.start_run(scope,'browser',period)
      with full.browser_session(browser/'browser-profile','https://web.max.ru') as page:
        adapter=full.HistoryAdapter(page,contract,scope,period,offset,expected_title=config['chat_title'],
            deadline=time.monotonic()+60,diagnostics=full.HistoryDiagnostics(directory),quiet_limit=1,
            transition_wait_ms=100,window_observer=lambda data:'test_window_scanned')
        journal=PreliminaryJournal(root/'preliminary.json')
        handler=PreliminaryLinks(adapter,journal,store,lambda:run,save=progress.append);adapter.link_handler=handler
        try:
          NoTextNavigation(adapter,deadline=time.monotonic()+20).open('https://max.ru/c/TEST-CHAT/REPLY')
          install_failure(page,mode,contract.chat_title)
          adapter.deadline=time.monotonic()+60
          yield adapter,handler,store,run,root,progress
        finally:
          handler.close()
          store.finish_run(run,'succeeded',coverage_status='unknown')


def collect(adapter,store,run):
    result=[]
    for observation in adapter.read_pass(1):
        store.observe(run,observation.key.source_message_id,observation)
        result.append(observation.key)
    return result


def test_failed_middle_menu_continues_and_addressed_retry_resolves_once(setup):
    with local(setup) as (adapter,handler,store,run,root,progress):
        keys=collect(adapter,store,run)
        assert {k.source_message_id for k in keys}=={'REPLY','DUPLICATE'}
        assert handler.progress==dict(cards_viewed=3,confirmed_messages=2,preliminary_records=1,processing_errors=1)
        token,record=next(iter(handler.journal.pending().items()))
        assert 'source_message_id' not in record and record['state']=='pending'
        assert record['failures'][0]['stage']=='copy_action_visible'
        assert len(store.list_run_observations(run))==2
        before=adapter.page.evaluate('window.copiedCards.slice()')
        key=handler.retry(token)
        assert key.source_message_id=='SOURCE' and not handler.journal.pending()
        assert handler.progress['cards_viewed']==3 and handler.progress['confirmed_messages']==3
        after=adapter.page.evaluate('window.copiedCards.slice()')
        assert after[len(before):]==['DUPLICATE','SOURCE'] # guard, then just the pending card
        assert handler.retry(token)==key and adapter.page.evaluate('window.copiedCards')==after
        assert len(store.list_run_observations(run))==3 and len(store.list_versions(key))==1
        reopened=PreliminaryJournal(root/'preliminary.json')
        assert reopened.data['records'][token]['key']['source_message_id']=='SOURCE'
        assert reopened.data['records'][token]['state']=='resolved'
    info=json.loads((root/'trial.json').read_text())
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        observations=store.list_run_observations(run)
        assert len(observations)==3 and len({o.message_id for o in observations})==3
        assert len(store.list_versions(key))==1


@pytest.mark.parametrize('mode,reason',[
 ('draft','user_editor_content'),('menu','input_state_unknown'),('auth','manual_auth_required'),('chat','chat_lost')])
def test_unsafe_or_wrong_chat_state_stops_before_following_input(setup,mode,reason):
    with local(setup,mode) as (adapter,handler,store,run,root,progress):
        with pytest.raises(Exception,match=reason):collect(adapter,store,run)
        assert len(store.list_run_observations(run))==1
        assert len(handler.journal.pending())==1
        assert adapter.page.evaluate('window.copiedCards')==['REPLY','SOURCE']


@pytest.mark.parametrize('replace_card',[False,True])
def test_addressed_retry_never_uses_same_text_neighbor_or_replacement(setup,replace_card):
    with local(setup) as (adapter,handler,store,run,root,progress):
        collect(adapter,store,run);token=next(iter(handler.journal.pending()))
        node=handler.bindings[token]
        if replace_card:node.evaluate('n=>n.replaceWith(n.cloneNode(true))')
        else:node.evaluate('n=>n.remove()')
        before=adapter.page.evaluate('window.copiedCards.slice()')
        assert handler.retry(token) is None
        assert len(handler.journal.pending())==1
        assert handler.journal.pending()[token]['retry_reason']=='live_identity_binding_unavailable'
        assert adapter.page.evaluate('window.copiedCards')==before
        assert len(store.list_run_observations(run))==2


def test_reloaded_pending_journal_does_not_guess_live_identity(setup):
    with local(setup) as (adapter,handler,store,run,root,progress):
        collect(adapter,store,run);token=next(iter(handler.journal.pending()))
        replacement=PreliminaryLinks(adapter,PreliminaryJournal(root/'preliminary.json'),store,lambda:run)
        before=adapter.page.evaluate('window.copiedCards.slice()')
        try:assert replacement.retry(token) is None
        finally:replacement.close()
        assert adapter.page.evaluate('window.copiedCards')==before


def test_store_failure_during_promotion_stops_and_exact_intent_can_reconcile(setup,monkeypatch):
    with local(setup) as (adapter,handler,store,run,root,progress):
        collect(adapter,store,run);token=next(iter(handler.journal.pending()))
        original=store.observe
        def fail_after_commit(*args):
            original(*args)
            raise StorageError('synthetic_commit_result_unknown')
        monkeypatch.setattr(store,'observe',fail_after_commit)
        with pytest.raises(StorageError):handler.retry(token)
        assert handler.journal.data['records'][token]['state']=='promoting'
        count=len(store.list_run_observations(run))
        monkeypatch.setattr(store,'observe',original)
        before=adapter.page.evaluate('window.copiedCards.slice()')
        key=handler.retry(token)
        assert len(store.list_run_observations(run))==count==3
        assert len(store.list_versions(key))==1
        assert adapter.page.evaluate('window.copiedCards')==before


def test_journal_write_failure_stops_before_further_native_input(setup,monkeypatch):
    with local(setup) as (adapter,handler,store,run,root,progress):
        def fail():raise OSError('synthetic_disk_failure')
        monkeypatch.setattr(handler.journal,'flush',fail)
        with pytest.raises(OSError):collect(adapter,store,run)
        assert len(store.list_run_observations(run))==1
        assert adapter.page.evaluate('window.copiedCards')==['REPLY','SOURCE']


def test_retry_merges_preexisting_stable_id_without_duplicate_or_version(setup):
    from max_logistics_collector.storage import MessageObservation,TextReading,AuthorReading,MessageTimeReading
    with local(setup) as (adapter,handler,store,run,root,progress):
        collect(adapter,store,run);token,record=next(iter(handler.journal.pending().items()))
        key=MessageKey('max','max_link','TEST-CHAT','SOURCE')
        prior=MessageObservation(key,datetime.now(UTC),TextReading(**record['text']),
            AuthorReading(**record['author']),MessageTimeReading(**record['message_time']))
        store.observe(run,'already-confirmed-source',prior)
        assert handler.retry(token)==key
        observations=store.list_run_observations(run)
        assert len({o.message_id for o in observations})==3 and len(observations)==4
        assert len(store.list_versions(key))==1


def test_unknown_native_click_outcome_is_not_locally_swallowed(setup,monkeypatch):
    from playwright.sync_api import TimeoutError as BrowserTimeout
    with local(setup) as (adapter,handler,store,run,root,progress):
        original=adapter._copy_key
        def uncertain(node):
            if handler.token(node) is not None:
                error=BrowserTimeout('synthetic_unknown_input');error.copy_failure_stage='controls_click';raise error
            return original(node)
        monkeypatch.setattr(adapter,'_copy_key',uncertain)
        with pytest.raises(BrowserTimeout):collect(adapter,store,run)
        assert not handler.journal.pending() and not store.list_run_observations(run)
