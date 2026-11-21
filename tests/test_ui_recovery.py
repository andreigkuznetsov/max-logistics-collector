"""Unified recovery: real-shaped sanitized fixtures and dynamic failures, no MAX."""
import json,time
from types import SimpleNamespace
import pytest
from tests.test_full_history import setup
from tests.test_history_reply import scenario
from tests.test_preliminary_links import local,collect
from max_logistics_collector.ui_recovery import run_ui,UIExhausted,UIFieldUnavailable,UIUnsafe
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.history_reply import confirm_relation
from max_logistics_collector.storage import MessageKey,ReplyReading,StorageError
from datetime import datetime,UTC

class Fake:
    deadline=None
    def _budget(self):return 1000
    def _event(self,*args,**kwargs):pass

@pytest.mark.parametrize('failures',[1,2,3])
def test_shared_three_attempts(failures):
    calls=[];state={}
    def action():
        calls.append(1)
        if len(calls)<=failures:raise UIFieldUnavailable('absent')
        state['done']=True
    if failures==3:
        with pytest.raises(UIExhausted) as caught:run_ui(Fake(),'test',action,lambda wait:state.get('done'))
        assert caught.value.attempts==3
    else:assert run_ui(Fake(),'test',action,lambda wait:state.get('done')) is True
    assert len(calls)==min(3,failures+1)

def test_nested_helpers_do_not_multiply_attempts():
    calls=[]
    def inner():calls.append(1);raise UIFieldUnavailable('absent')
    def outer():run_ui(Fake(),'inner',inner,lambda wait:None)
    with pytest.raises(UIExhausted):run_ui(Fake(),'outer',outer,lambda wait:None)
    assert len(calls)==3

def test_timeout_after_effect_does_not_replay():
    from playwright.sync_api import TimeoutError
    state={};calls=[]
    def action():calls.append(1);state['done']=True;raise TimeoutError('after effect')
    assert run_ui(Fake(),'test',action,lambda wait:state.get('done')) is True
    assert len(calls)==1

def test_storage_exception_is_not_local():
    def action():raise StorageError('disk')
    with pytest.raises(StorageError):run_ui(Fake(),'test',action,lambda wait:None)

def install(adapter,failures=0,*,quote_fail=False,empty_name=False,replace=False,auth=False):
    adapter.recovery_enabled=True
    adapter.page.evaluate(r"""c=>{
      window.badMenuCount=1;window.sourceInputs=0;window.replyInputs=0;window.closeInputs=0;
      const cards=[...document.querySelectorAll('.history .messageWrapper')];
      // Native ownership is captured before the selected trigger's handler.
      const source=cards[1].querySelector('.messageControls button:not([aria-label])');
      const openSource=source.onclick;
      source.onclick=e=>{
        window.sourceInputs++;
        if(window.sourceInputs<=c.failures){
          e.preventDefault();
          if(c.auth){const p=document.createElement('input');p.type='password';document.body.append(p);}
          return;
        }
        return openSource.call(source,e);
      };
      // Actual MAX evidence has role=menu; add that contract to this synthetic
      // menu and native Escape behavior, not a synthetic locator alternative.
      document.addEventListener('click',()=>{
        for(const button of document.querySelectorAll('body > div > button'))
          if(button.textContent==='\u0421\u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u0441\u0441\u044b\u043b\u043a\u0443 \u043d\u0430 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435')button.parentElement.role='menu';
      });
      document.addEventListener('keydown',e=>{if(e.key==='Escape')document.querySelectorAll('[role=menu]').forEach(n=>n.remove());});
      const panel=document.querySelector('[data-testid=composer] .action');
      const cross=panel.querySelector('button.close');
      cross.onclick=()=>{window.closeInputs++;panel.style.display='none';};
      for(const card of cards){
        const b=document.createElement('button');b.setAttribute('aria-label','\u041e\u0442\u0432\u0435\u0442\u0438\u0442\u044c');
        b.innerHTML='<svg><use href="#icon_reply_fill"></use></svg>';
        b.onclick=()=>{
          window.replyInputs++;
          panel.querySelector('.title').innerHTML='<span class="name"><span class="name"><span class="text">\u041e\u0442\u0432\u0435\u0442 \u0434\u043b\u044f '+(c.empty_name?'':(c.panel_author||'Panel author'))+'</span></span></span>';
          panel.querySelector('.content').textContent=card.querySelector('.bubble > .bubbleContent > .text').textContent;
          panel.style.display='';
        };card.querySelector('.messageControls').prepend(b);
      }
      if(c.quote_fail)document.querySelector('.history button.mark').onclick=()=>{window.quoteClicks=(window.quoteClicks||0)+1;};
      if(c.replace){
        const button=cards[1].querySelector('.messageControls button:not([aria-label])'),old=button.onclick;
        button.onclick=()=>{old();cards[1].replaceWith(cards[1].cloneNode(true));};
      }
    }""",{'failures':failures,'quote_fail':quote_fail,'empty_name':empty_name,'replace':replace,'auth':auth})

@pytest.mark.parametrize('failures',[1,2,3])
def test_menu_attempts_continue_other_cards(setup,failures):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter,failures)
        keys=collect(adapter,store,run)
        assert adapter.page.evaluate('window.sourceInputs')==min(3,failures+1)
        assert {k.source_message_id for k in keys}==({'REPLY','DUPLICATE'} if failures==3 else {'REPLY','SOURCE','DUPLICATE'})
        assert len(handler.journal.pending())==(failures==3)
        if failures==3:
            record=next(iter(handler.journal.pending().values()))
            assert record['failures'][0]['type']=='UIExhausted'
            assert record['scope']['chat_id']=='TEST-CHAT' and 'source_message_id' not in record

@pytest.mark.parametrize('where',['controls','copy'])
def test_native_timeout_after_performed_click_is_reconciled(setup,monkeypatch,where):
    from playwright.sync_api import Locator,TimeoutError
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter)
        node=adapter.page.locator('.history .messageWrapper').nth(1).element_handle()
        original=Locator.click;failed=[]
        def click(self,*args,**kwargs):
            is_controls=self.evaluate('n=>!!n.closest(".messageControls")')
            match=is_controls if where=='controls' else not is_controls
            result=original(self,*args,**kwargs)
            if match and not failed:failed.append(1);raise TimeoutError('synthetic timeout after native effect')
            return result
        monkeypatch.setattr(Locator,'click',click)
        try:key=adapter._copy_key(node)
        finally:node.dispose()
        assert key.source_message_id=='SOURCE' and failed
        assert adapter.page.evaluate('window.sourceInputs')==1

def test_author_failure_preserves_message_then_quote_is_independent(setup):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter,empty_name=True)
        node=adapter.page.locator('.history .messageWrapper').first
        node.locator('.bubble > .bubbleContent > .header').first.evaluate('n=>n.remove()')
        keys=collect(adapter,store,run);key=next(k for k in keys if k.source_message_id=='REPLY')
        record=store.get_message(key);before=record.current_version
        result=ReplyAuthorResolver(adapter).resolve(key,before.text)
        assert result.author is None and result.unknown_reason == 'reply_name_absent'
        assert store.get_message(key).current_version==before
        assert adapter.page.evaluate('window.replyInputs')==1 and adapter.page.evaluate('window.closeInputs')==1
        relation=confirm_relation(adapter,key,before.text,guard=lambda:None)
        assert relation['state']=='confirmed' and relation['source'].source_message_id=='SOURCE'

def test_quote_exhaustion_is_failed_not_no_quote(setup):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter,quote_fail=True)
        keys=collect(adapter,store,run);key=next(k for k in keys if k.source_message_id=='REPLY')
        result=confirm_relation(adapter,key,'Reply own body',guard=lambda:None)
        assert result['state']=='unresolved' and adapter.page.evaluate('window.quoteClicks')==3
        store.observe_reply(run,'quote',ReplyReading(key,datetime.now(UTC),'failed',reason=result['reason']))
        assert store.get_reply_relation(key).latest.reading.state=='failed'

def test_replaced_target_is_not_substituted(setup):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter,replace=True)
        keys=collect(adapter,store,run)
        assert {k.source_message_id for k in keys}=={'REPLY','DUPLICATE'}
        assert len(handler.journal.pending())==2 and adapter.page.evaluate('window.sourceInputs')==1
        assert any(r['failures'][0]['stage']=='target_lost_quarantine' for r in handler.journal.pending().values())

def test_auth_stops_globally_without_repeating(setup):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter,failures=3,auth=True)
        with pytest.raises(Exception,match='auth'):collect(adapter,store,run)
        assert adapter.page.evaluate('window.sourceInputs')==1
        assert len(store.list_run_observations(run))==1

@pytest.mark.parametrize('load_history',[True,False])
def test_headless_gate_controls_full_collection_and_single_pass(setup,monkeypatch,load_history):
    from contextlib import contextmanager
    from max_logistics_collector import full_history as full
    root,browser,sha,state=setup;native=full.browser_session;flags=[]
    script=next(c for c in install.__code__.co_consts if isinstance(c,str) and 'window.badMenuCount' in c)
    config=dict(failures=0,quote_fail=False,empty_name=False,replace=False,auth=False,panel_author='Reply author')
    @contextmanager
    def session(*args,**kwargs):
        flags.append(kwargs.pop('headless',False))
        with native(*args,**kwargs) as page:
            page.context.add_init_script("document.addEventListener('DOMContentLoaded',()=>("+script+")("+json.dumps(config)+"));")
            page.reload();yield page
    monkeypatch.setattr(full,'browser_session',session)
    original=full.HistoryAdapter._scroll
    def scroll(self,timeline,*,newest=False):
        original(self,timeline,newest=newest)
        if not newest and load_history:
            self.page.evaluate(r"""()=>{
              if(window.olderScheduled)return;window.olderScheduled=true;
              setTimeout(()=>{
                const root=document.querySelector('.history .scrollListContent');
                const day=document.createElement('div');day.className='day';day.textContent='2026-10-31';
                const old=document.querySelectorAll('.history .messageWrapper')[1].cloneNode(true);
                old.querySelector('.bubbleContent > .text').textContent='Older body';
                old.querySelector('.messageControls button:not([aria-label])').onclick=()=>{
                  const menu=document.createElement('div');menu.role='menu';
                  const b=document.createElement('button');b.textContent='\u0421\u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u0441\u0441\u044b\u043b\u043a\u0443 \u043d\u0430 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435';
                  b.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/OLDER');menu.remove();};
                  menu.append(b);document.body.append(menu);
                };
                root.prepend(old);root.prepend(day);
              },30);
            }""")
    monkeypatch.setattr(full.HistoryAdapter,'_scroll',scroll)
    control={'reply_link':'https://max.ru/c/TEST-CHAT/REPLY','source_link':'https://max.ru/c/TEST-CHAT/SOURCE',
             'text':'Reply own body','author':'Reply author','message_time':'2026-11-01T09:01'}
    p=root/'full-scope.json';scope=json.loads(p.read_text());scope['first_key']['source_message_id']='OLDER';p.write_text(json.dumps(scope))
    report,data=full.execute(root,source_sha=sha,budget_s=90,scroll_limit=24,window_wait_ms=500,headless=True,
          recovery_enabled=True,pass_count=1,headless_control=control)
    assert flags==[True] and report['browser_closed']
    if load_history:
        assert report['headless_check']['status']=='passed'
        assert len(report['passes'])==1 and report['sets_equal'] is None
        assert report['collected']==4 and report['reopen_verified'] and report['coverage']=='unknown'
        path,stats,sheets=full.export_trial(root,root/'single-pass.xlsx',ui_zone='Europe/Moscow',expected_count=4,with_replies=True,history_report=report)
        assert stats['reply_count_complete'] is False
        from openpyxl import load_workbook
        book=load_workbook(path,read_only=True)
        try:assert len(list(book.worksheets[0].values))==5 and len(book.worksheets)==5
        finally:book.close()
    else:
        assert report['status']=='stopped' and report['stage']=='headless_gate'
        assert report['collected']==0 and not report['run_ids'] and not report['passes']
        evidence=json.loads((root/'diagnostics'/'headless-check.json').read_text())
        assert evidence['stage']=='headless_history_load'

def test_reply_open_and_close_timeouts_after_effect_are_not_replayed(setup,monkeypatch):
    from playwright.sync_api import Locator,ElementHandle,TimeoutError
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter)
        original_handle=ElementHandle.click;original_locator=Locator.click;opened=[];closed=[]
        def handle_click(self,*args,**kwargs):
            match=self.evaluate('n=>!!n.closest(".messageControls")')
            result=original_handle(self,*args,**kwargs)
            if match and not opened:opened.append(1);raise TimeoutError('after Reply effect')
            return result
        def locator_click(self,*args,**kwargs):
            match=self.evaluate('n=>n.matches("button.close")')
            result=original_locator(self,*args,**kwargs)
            if match and not closed:closed.append(1);raise TimeoutError('after close effect')
            return result
        monkeypatch.setattr(ElementHandle,'click',handle_click);monkeypatch.setattr(Locator,'click',locator_click)
        key=MessageKey('max','max_link','TEST-CHAT','REPLY')
        result=ReplyAuthorResolver(adapter).resolve(key,'Reply own body',force_panel=True)
        assert result.author.name=='Panel author' and opened and closed
        assert adapter.page.evaluate('window.replyInputs')==1 and adapter.page.evaluate('window.closeInputs')==1

def test_three_close_failures_stop_with_preserved_message(setup):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter)
        keys=collect(adapter,store,run)
        adapter.page.evaluate("()=>{document.querySelector('[data-testid=composer] button.close').onclick=()=>{window.closeInputs++;};}")
        assert adapter.page.evaluate('window.closeInputs')==0
        key=next(k for k in keys if k.source_message_id=='REPLY');before=store.get_message(key)
        with pytest.raises(UIUnsafe,match='reply_close_recovery_exhausted'):
            ReplyAuthorResolver(adapter).resolve(key,'Reply own body',force_panel=True)
        assert store.get_message(key)==before and adapter.page.evaluate('window.closeInputs')==3

def test_clock_field_failure_keeps_own_text_as_preliminary_and_continues(setup):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter)
        adapter.page.locator('.history .messageWrapper').nth(1).locator('.meta > .text').evaluate("n=>n.textContent='not-a-time'")
        keys=collect(adapter,store,run)
        assert {k.source_message_id for k in keys}=={'REPLY','DUPLICATE'}
        record=next(iter(handler.journal.pending().values()))
        assert record['text']['value']=='Forwarded own body' and record['message_time'] is None
        assert record['raw_clock']=='not-a-time' and record['failures'][0]['attempts']==3
        assert adapter.page.evaluate('window.sourceInputs')==0

def test_unsupported_card_is_preserved_without_aborting_independent_messages(setup):
    from max_logistics_collector import full_history as full
    root,browser,sha,state=setup;state['unknown_wrapper']=True
    report,data=full.execute(root,source_sha=sha,budget_s=90,scroll_limit=12,window_wait_ms=100,pass_count=1)
    assert report['status']=='finished_with_preliminary_unknown'
    assert report['collected']==3 and report['preliminary_records']==1
    records=json.loads((root/'preliminary-messages.json').read_text())['records']
    assert len(records)==1 and next(iter(records.values()))['failures'][0]['stage']=='unsupported_card'
    assert len(data[0]['messages'])==3 and report['coverage']=='unknown'

def test_recovery_never_accepts_old_clipboard_link(setup):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter)
        adapter.page.evaluate(r"""()=>{
          navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/STALE');
          document.querySelectorAll('.history .messageWrapper')[1].querySelector('.messageControls button:not([aria-label])').onclick=()=>{
            window.sourceInputs++;const m=document.createElement('div');m.role='menu';
            const b=document.createElement('button');b.textContent='\u0421\u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u0441\u0441\u044b\u043b\u043a\u0443 \u043d\u0430 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435';
            b.onclick=()=>m.remove();m.append(b);document.body.append(m);
          };
        }""")
        keys=collect(adapter,store,run)
        assert {k.source_message_id for k in keys}=={'REPLY','DUPLICATE'}
        assert len(handler.journal.pending())==1 and adapter.page.evaluate('window.sourceInputs')==3

def test_clipboard_seed_timeout_after_effect_does_not_write_again(setup,monkeypatch):
    from playwright.sync_api import Page,TimeoutError
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter);original=Page.evaluate;seeds=[]
        def evaluate(self,expression,*args,**kwargs):
            result=original(self,expression,*args,**kwargs)
            if 'navigator.clipboard.writeText(value)' in expression:
                seeds.append(1)
                if len(seeds)==1:raise TimeoutError('seed completed before timeout')
            return result
        monkeypatch.setattr(Page,'evaluate',evaluate)
        node=adapter.page.locator('.history .messageWrapper').nth(1).element_handle()
        try:key=adapter._copy_key(node)
        finally:node.dispose()
        assert key.source_message_id=='SOURCE' and len(seeds)==1
        assert adapter.page.evaluate('window.sourceInputs')==1

def test_matching_foreign_reply_panel_without_native_input_is_not_adopted(setup,monkeypatch):
    from playwright.sync_api import ElementHandle,TimeoutError
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter);original=ElementHandle.click
        def click(self,*args,**kwargs):
            if self.evaluate('n=>!!n.closest(".messageControls")'):
                adapter.page.evaluate(r"""()=>{
                  const p=document.querySelector('[data-testid=composer] .action');
                  p.querySelector('.title').textContent='\u041e\u0442\u0432\u0435\u0442 \u0434\u043b\u044f Foreign author';
                  p.querySelector('.content').textContent='Reply own body';p.style.display='';
                }""")
                raise TimeoutError('before any native input')
            return original(self,*args,**kwargs)
        monkeypatch.setattr(ElementHandle,'click',click)
        with pytest.raises(UIUnsafe,match='native_input_completion_unconfirmed'):
            ReplyAuthorResolver(adapter).resolve(MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',force_panel=True)
        assert adapter.page.evaluate('window.replyInputs')==0 and adapter.page.evaluate('window.closeInputs')==0
        assert adapter.page.locator('[data-testid=composer] .action').is_visible()

def test_auth_appearing_during_reply_blocks_the_next_attempt(setup):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter)
        adapter.page.evaluate(r"""()=>{
          window.blockedReplies=0;
          document.addEventListener('click',e=>{
            if(!e.target.closest('.messageControls button[aria-label]'))return;
            e.stopImmediatePropagation();window.blockedReplies++;
            const p=document.createElement('input');p.type='password';document.body.append(p);
          },true);
        }""")
        with pytest.raises(UIUnsafe,match='native_input_completion_unconfirmed'):
            ReplyAuthorResolver(adapter).resolve(MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',force_panel=True)
        assert adapter.page.evaluate('window.blockedReplies')==1
        assert adapter.page.evaluate('window.replyInputs')==0 and adapter.page.evaluate('window.closeInputs')==0
        assert adapter.page.locator('input[type=password]').is_visible()


def test_unavailable_lookup_is_local_and_does_not_claim_confirmation(setup,monkeypatch):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter)
        def unavailable(*args,**kwargs):raise UIExhausted('history_scroll',3)
        monkeypatch.setattr(adapter,'_scroll_window',unavailable)
        reading=ReplyAuthorResolver(adapter).resolve(MessageKey('max','max_link','TEST-CHAT','MISSING'),'Missing body')
        assert reading.author is None and not reading.target_confirmed
        assert reading.unknown_reason=='message_lookup_attempts_exhausted'
        assert adapter.page.evaluate('window.replyInputs')==0
        reading=ReplyAuthorResolver(adapter).resolve(MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',force_panel=True)
        assert reading.author.name=='Panel author' and reading.target_confirmed
        assert adapter.page.evaluate('window.closeInputs')==1


def test_unconfirmed_author_lookup_does_not_add_store_observation(setup,monkeypatch):
    from max_logistics_collector.author_enrichment import enrich_pass
    from max_logistics_collector.reply_author import AuthorResult
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter);keys=collect(adapter,store,run)
        before={key:store.get_message(key) for key in keys}
        monkeypatch.setattr(ReplyAuthorResolver,'resolve',lambda *args,**kwargs:AuthorResult(None,'lookup_unconfirmed',False))
        enriched,outcomes=enrich_pass(store,adapter,keys)
        assert not store.list_run_observations(enriched)
        assert all(value['result']=='unconfirmed' for value in outcomes)
        assert before=={key:store.get_message(key) for key in keys}


def test_auth_appearing_with_open_menu_blocks_copy_item_input(setup):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter)
        adapter.page.evaluate("""()=>{
          window.copiedAfterAuth=0;
          document.addEventListener('click',e=>{
            if(e.target.closest('.messageControls button:not([aria-label])')){
              const p=document.createElement('input');p.type='password';document.body.append(p);
            }
            if(e.target.closest('[role=menu] button'))window.copiedAfterAuth++;
          },true);
        }""")
        node=adapter.page.locator('.history .messageWrapper').nth(1).element_handle()
        try:
            with pytest.raises(Exception,match='manual_auth'):adapter._copy_key(node)
        finally:node.dispose()
        assert adapter.page.evaluate('window.copiedAfterAuth')==0
        assert adapter.page.evaluate('window.sourceInputs')==1


def test_foreign_quote_highlight_after_pre_input_timeout_is_rejected(setup,monkeypatch):
    from playwright.sync_api import ElementHandle,TimeoutError
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter);original=ElementHandle.click
        adapter.page.evaluate("()=>{window.nativeQuoteInputs=0;document.querySelector('.history button.mark').onclick=()=>window.nativeQuoteInputs++;}")
        def click(self,*args,**kwargs):
            if self.evaluate('n=>n.matches("button.mark")'):
                adapter.page.evaluate("()=>{document.querySelectorAll('.history .messageWrapper')[2].querySelector('.bubble').classList.add('bubble--highlighted');}")
                raise TimeoutError('before native quote input')
            return original(self,*args,**kwargs)
        monkeypatch.setattr(ElementHandle,'click',click)
        with pytest.raises(UIUnsafe,match='quote_input_evidence_unconfirmed'):
            confirm_relation(adapter,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:None)
        assert adapter.page.evaluate('window.nativeQuoteInputs')==0
        assert adapter.page.locator('.bubble--highlighted').count()==1


def test_quote_timeout_after_native_effect_is_not_replayed(setup,monkeypatch):
    from playwright.sync_api import ElementHandle,TimeoutError
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter);original=ElementHandle.click;calls=[]
        def click(self,*args,**kwargs):
            quote=self.evaluate('n=>n.matches("button.mark")')
            result=original(self,*args,**kwargs)
            if quote:calls.append(1);raise TimeoutError('after native quote effect')
            return result
        monkeypatch.setattr(ElementHandle,'click',click)
        reading=confirm_relation(adapter,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:None)
        assert reading['state']=='confirmed' and reading['source'].source_message_id=='SOURCE'
        assert len(calls)==1


def test_pre_native_deadline_does_not_mark_click_started_or_block_retry(setup,monkeypatch):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter);original=adapter._event;failed=[]
        def event(stage,**data):
            original(stage,**data)
            if stage=='controls_click' and not failed:
                assert adapter.page.evaluate('window.sourceInputs')==0
                failed.append(True)
                raise UIFieldUnavailable('ui_attempt_deadline')
        monkeypatch.setattr(adapter,'_event',event)
        node=adapter.page.locator('.history .messageWrapper').nth(1).element_handle()
        try:key=adapter._copy_key(node)
        finally:node.dispose()
        assert key.source_message_id=='SOURCE' and failed
        assert adapter.page.evaluate('window.sourceInputs')==1
        assert 2<=adapter.ui_operations['copy_link']['attempts']<=3


def test_actual_partial_native_input_still_stops_before_retry(setup,monkeypatch):
    from playwright.sync_api import Locator,TimeoutError
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter);original=Locator.click;partial=[]
        def click(self,*args,**kwargs):
            if self.evaluate('n=>n.matches(".messageControls button:not([aria-label])")'):
                partial.append(True);self.hover();adapter.page.mouse.down()
                raise TimeoutError('after pointerdown, before completion')
            return original(self,*args,**kwargs)
        monkeypatch.setattr(Locator,'click',click)
        node=adapter.page.locator('.history .messageWrapper').nth(1).element_handle()
        try:
            with pytest.raises(UIUnsafe,match='copy_native_input_state_unconfirmed'):adapter._copy_key(node)
        finally:node.dispose()
        assert len(partial)==1 and adapter.page.evaluate('window.sourceInputs')==0


@pytest.mark.parametrize('when',['before','after'])
def test_context_input_uses_native_evidence_for_retry_and_resume(setup,monkeypatch,when):
    from dataclasses import replace
    from playwright.sync_api import Locator,TimeoutError
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter)
        adapter.contract=replace(adapter.contract,menu_button=None,context_target=None,context_media=None)
        adapter.page.evaluate(r"""()=>{
          window.contextInputs=0;
          document.querySelectorAll('.history .messageWrapper')[1].oncontextmenu=e=>{
            e.preventDefault();window.contextInputs++;
            const m=document.createElement('div');m.role='menu';
            const b=document.createElement('button');
            b.textContent='\u0421\u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u0441\u0441\u044b\u043b\u043a\u0443 \u043d\u0430 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435';
            b.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/SOURCE');m.remove();};
            m.append(b);document.body.append(m);
          };
        }""")
        original=Locator.click;failed=[]
        before_attempts=adapter.ui_operations.get('copy_link',{}).get('attempts',0)
        def click(self,*args,**kwargs):
            if kwargs.get('button')=='right' and not failed:
                failed.append(True)
                if when=='after':original(self,*args,**kwargs)
                raise TimeoutError('injected '+when+' native context input')
            return original(self,*args,**kwargs)
        monkeypatch.setattr(Locator,'click',click)
        node=adapter.page.locator('.history .messageWrapper').nth(1).element_handle()
        try:
            if when=='before':
                with pytest.raises(UIUnsafe,match='copy_native_input_state_unconfirmed'):adapter._copy_key(node)
                assert adapter.page.evaluate('window.contextInputs')==0
                assert adapter.ui_operations['copy_link']['attempts']-before_attempts==1
                return
            key=adapter._copy_key(node)
        finally:node.dispose()
        assert key.source_message_id=='SOURCE' and failed
        assert adapter.page.evaluate('window.contextInputs')==1
        assert adapter.ui_operations['copy_link']['attempts']-before_attempts==2


@pytest.mark.parametrize('partial_attempt',[2,3])
def test_prior_completed_input_cannot_mask_later_partial_input(setup,monkeypatch,partial_attempt):
    from playwright.sync_api import Locator,TimeoutError
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter,failures=partial_attempt-1);original=Locator.click;calls=[]
        def click(self,*args,**kwargs):
            if self.evaluate('n=>n.matches(".messageControls button:not([aria-label])")'):
                calls.append(1)
                if len(calls)==partial_attempt:
                    self.hover();adapter.page.mouse.down()
                    raise TimeoutError('partial later controls input')
            return original(self,*args,**kwargs)
        monkeypatch.setattr(Locator,'click',click)
        node=adapter.page.locator('.history .messageWrapper').nth(1).element_handle()
        try:
            with pytest.raises(UIUnsafe,match='copy_native_input_state_unconfirmed'):adapter._copy_key(node)
        finally:node.dispose()
        assert len(calls)==partial_attempt
        assert adapter.page.evaluate('window.sourceInputs')==partial_attempt-1


def test_partial_copy_item_input_is_not_replayed(setup,monkeypatch):
    from playwright.sync_api import Locator,TimeoutError
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter);original=Locator.click;calls=[]
        def click(self,*args,**kwargs):
            if self.evaluate('n=>!!n.closest("[role=menu]")'):
                calls.append(1);self.dispatch_event('pointerdown')
                raise TimeoutError('partial copy item input')
            return original(self,*args,**kwargs)
        monkeypatch.setattr(Locator,'click',click)
        node=adapter.page.locator('.history .messageWrapper').nth(1).element_handle()
        try:
            with pytest.raises(UIUnsafe,match='native_input_completion_unconfirmed'):adapter._copy_key(node)
        finally:node.dispose()
        assert len(calls)==1 and adapter.page.evaluate('window.sourceInputs')==1


def test_measured_guard_latency_fits_explicit_operation_budget(setup,monkeypatch):
    from dataclasses import replace
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        install(adapter);adapter.contract=replace(adapter.contract,timeout_ms=12000)
        original=adapter._event;delayed=[];click_timeouts=[]
        def event(stage,**data):
            original(stage,**data)
            if stage=='controls_click' and not delayed:
                delayed.append(True);time.sleep(.65)
        monkeypatch.setattr(adapter,'_event',event)
        from playwright.sync_api import Locator
        click=Locator.click
        def measured(self,*args,**kwargs):
            if self.evaluate('n=>n.matches(".messageControls button:not([aria-label])")'):click_timeouts.append(kwargs['timeout'])
            return click(self,*args,**kwargs)
        monkeypatch.setattr(Locator,'click',measured)
        node=adapter.page.locator('.history .messageWrapper').nth(1).element_handle()
        before_attempts=adapter.ui_operations.get('copy_link',{}).get('attempts',0)
        started=time.monotonic()
        try:key=adapter._copy_key(node)
        finally:node.dispose()
        assert key.source_message_id=='SOURCE' and delayed
        assert click_timeouts and click_timeouts[0]>1000
        assert adapter.ui_operations['copy_link']['attempts']-before_attempts==1
        assert time.monotonic()-started<12


def test_large_operation_budget_never_resets_shared_session_deadline(monkeypatch):
    from max_logistics_collector import ui_recovery
    now=[100.0];monkeypatch.setattr(ui_recovery,'time',SimpleNamespace(monotonic=lambda:now[0]))
    adapter=Fake();adapter.deadline=100.15;calls=[]
    def action():calls.append(1);now[0]+=.051;raise UIFieldUnavailable('delayed')
    with pytest.raises(UIExhausted) as caught:
        run_ui(adapter,'bounded',action,lambda wait:None,budget_ms=12000)
    assert caught.value.attempts==3 and len(calls)==3
    assert now[0]<100.16


def test_explicit_check_budgets_propagate_to_gate_and_operations(setup,monkeypatch):
    from max_logistics_collector import full_history as full
    root,browser,sha,state=setup
    from contextlib import contextmanager
    native=full.browser_session;flags=[]
    @contextmanager
    def session(*args,**kwargs):
        flags.append(kwargs.pop('headless',False))
        with native(*args,**kwargs) as page:yield page
    monkeypatch.setattr(full,'browser_session',session)
    control={'reply_link':'https://max.ru/c/TEST-CHAT/REPLY','source_link':'https://max.ru/c/TEST-CHAT/SOURCE',
             'text':'Reply own body','author':'Reply author','message_time':'2026-11-01T09:01'}
    report,_=full.execute(root,source_sha=sha,budget_s=90,scroll_limit=12,window_wait_ms=15000,
        headless=True,pass_count=1,headless_control=control,operation_timeout_ms=12000,navigation_budget_s=90,gate_budget_s=600)
    assert report['operation_timeout_ms']==12000 and report['navigation_budget_s']==90 and report['gate_budget_s']==600
    assert report['status']=='stopped' and not report['run_ids'] and report['browser_closed']
    assert report['headless'] and report['failed_stage']=='headless_gate' and flags==[True]


def test_extended_transition_budget_is_admitted_and_session_bounded():
    from max_logistics_collector.max_browser import BrowserAdapter
    a=BrowserAdapter(None,SimpleNamespace(timeout_ms=12000),None,None,None,transition_wait_ms=15000)
    assert a._transition_budget()==15000
    a.deadline=time.monotonic()+.05
    assert 0<a._transition_budget()<=50
