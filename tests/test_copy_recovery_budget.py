"""Attempt-expiry cleanup on the observed owned popover, synthetic input only."""
import time
import pytest
from tests.test_copy_dialog import setup,scenario,local,owned_menu,copy_source
from max_logistics_collector import ui_recovery as ui
from max_logistics_collector.experiment import ExperimentError
from max_logistics_collector.reply_author import ReplyAuthorResolver


def expire_during_copy(adapter,monkeypatch,*,every=False,session=False,foreign=False):
    original=adapter._event;expired=[]
    def event(stage,**values):
        original(stage,**values)
        if stage=='copy_action_visible' and (every or not expired):
            if adapter.page.locator('[role=dialog][popover=manual]').count()!=1:return
            expired.append(True)
            if foreign:
                adapter.page.evaluate("()=>{const d=document.createElement('div');d.role='dialog';d.textContent='Unrelated prompt';document.body.append(d);}")
            if session:adapter.deadline=time.monotonic()-0.01
            ui._active.get()['slice']=time.monotonic()-0.01
    monkeypatch.setattr(adapter,'_event',event)
    return expired


def logical_lookup(adapter):
    result={}
    def action():result['key']=copy_source(adapter)
    return ui.run_ui(adapter,'message_lookup',action,lambda wait:result.get('key'),
        lambda error:ReplyAuthorResolver(adapter).safe())


def test_expired_attempt_closes_owned_menu_and_retries_same_operation(setup,monkeypatch):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);expired=expire_during_copy(a,monkeypatch)
        assert logical_lookup(a).source_message_id=='SOURCE'
        assert expired==[True]
        assert a.ui_operations['message_lookup']['attempts']==2
        assert a.page.evaluate('window.sourceInputs')==2
        assert a.page.evaluate('window.copyItemInputs')==1
        assert a.page.evaluate('window.ownedDialogCloses')==1
        assert a.page.locator('[role=dialog]').count()==0
        ReplyAuthorResolver(a).safe()


def test_all_three_attempts_clean_up_then_next_message_continues(setup,monkeypatch):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);expired=expire_during_copy(a,monkeypatch,every=True)
        with pytest.raises(ui.UIExhausted,match='message_lookup') as caught:logical_lookup(a)
        assert caught.value.attempts==3 and len(expired)==3
        assert a.page.evaluate('window.sourceInputs')==3
        assert a.page.evaluate('window.copyItemInputs')==0
        assert a.page.evaluate('window.ownedDialogCloses')==3
        assert a.page.locator('[role=dialog]').count()==0
        ReplyAuthorResolver(a).safe()
        node=a.page.locator('.history .messageWrapper').nth(0).element_handle()
        try:assert a._copy_key(node).source_message_id=='REPLY'
        finally:node.dispose()


def test_failed_owned_close_stops_without_repeating_input(setup,monkeypatch):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);expire_during_copy(a,monkeypatch)
        a.page.evaluate("()=>document.addEventListener('keydown',e=>{if(e.key==='Escape')e.stopImmediatePropagation();},true)")
        with pytest.raises(ui.UIUnsafe,match='copy_.*(budget_exhausted|close_unconfirmed)'):logical_lookup(a)
        assert a.page.evaluate('window.sourceInputs')==1
        assert a.page.evaluate('window.copyItemInputs')==0
        assert a.page.locator('[role=dialog]').count()==1


def test_foreign_dialog_is_not_closed_by_recovery(setup,monkeypatch):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);expire_during_copy(a,monkeypatch,foreign=True)
        with pytest.raises(RuntimeError,match='foreign_dialog'):logical_lookup(a)
        assert a.page.evaluate('window.sourceInputs')==1
        assert a.page.evaluate('window.ownedDialogCloses')==0
        assert a.page.locator('[role=dialog]').count()==2


def test_session_expiry_prevents_escape_and_any_next_operation(setup,monkeypatch):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);expire_during_copy(a,monkeypatch,session=True)
        with pytest.raises(ExperimentError,match='collection_deadline'):logical_lookup(a)
        assert a.page.evaluate('window.sourceInputs')==1
        assert a.page.evaluate('window.copyItemInputs')==0
        assert a.page.evaluate('window.ownedDialogCloses')==0
        with pytest.raises(ExperimentError,match='collection_deadline'):
            ui.run_ui(a,'next_message',lambda:pytest.fail('no new action'),lambda wait:None)
        assert a.page.evaluate('window.sourceInputs')==1
        # Only fixture teardown reads remain; production collection is stopped.
        a.page.set_default_timeout(5000)


def test_shared_recovery_pool_is_not_refilled_by_next_attempt(monkeypatch):
    class Adapter:
        deadline=100.0
        def _budget(self):return ui.limit_ms(5000)
    clock=[10.0];monkeypatch.setattr(ui.time,'monotonic',lambda:clock[0])
    state={'deadline':11.,'slice':9.};token=ui._active.set(state)
    try:
        a=Adapter();pool=ui.copy_recovery_budget(a)
        with pool.use():
            assert ui.limit_ms(5000)==2000
            clock[0]+=1.25
        assert pool.left==pytest.approx(.75)
        state['slice']=10.
        assert ui.copy_recovery_budget(a) is pool
        with pool.use():
            assert ui.limit_ms(5000)==750
            clock[0]+=.75
        with pytest.raises(ui.UIUnsafe,match='copy_recovery_budget_exhausted'):
            with pool.use():pytest.fail('no reset')
    finally:ui._active.reset(token)


def test_recovery_is_capped_by_original_session_deadline(monkeypatch):
    class Adapter:
        deadline=10.5
        def _budget(self):return ui.limit_ms(5000)
    clock=[10.];monkeypatch.setattr(ui.time,'monotonic',lambda:clock[0])
    a=Adapter();pool=ui.copy_recovery_budget(a)
    a.deadline=200. # Even a later widened caller cannot widen this cleanup.
    with pool.use():assert ui.limit_ms(5000)==500
    clock[0]=10.6
    with pytest.raises(ExperimentError,match='collection_deadline'):
        with pool.use():pytest.fail('no input after session deadline')


@pytest.mark.parametrize('completed',[False,True])
def test_escape_transport_error_never_replays_uncertain_input(setup,monkeypatch,completed):
    # Regression identified independently by /root/copy_recovery_review.
    from playwright.sync_api import Keyboard,Error
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a,'keep_open' if completed else 'missing_item')
        original=Keyboard.press;presses=[]
        def press(self,key,*args,**kwargs):
            if key=='Escape':
                presses.append(key)
                if completed:original(self,key,*args,**kwargs)
                raise Error('synthetic unknown native close result')
            return original(self,key,*args,**kwargs)
        monkeypatch.setattr(Keyboard,'press',press)
        if completed:assert copy_source(a).source_message_id=='SOURCE'
        else:
            with pytest.raises(ui.UIUnsafe,match='copy_owned_dialog_close_unconfirmed'):copy_source(a)
        assert presses==['Escape']
        assert a.page.evaluate('window.sourceInputs')==1
        assert a.page.evaluate('window.ownedDialogCloses')==int(completed)


def test_expired_operation_with_live_session_recovers_then_next_card(setup,monkeypatch):
    # This waits for the real operation end, not just a modified attempt slice.
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);original=a._event;waited=[]
        def event(stage,**values):
            original(stage,**values)
            if stage=='copy_action_visible' and not waited:
                end=ui._active.get()['deadline']
                assert end<a.deadline
                time.sleep(max(0,end-time.monotonic())+.02)
                waited.append(True)
        monkeypatch.setattr(a,'_event',event)
        with pytest.raises(ui.UIExhausted) as caught:
            ui.run_ui(a,'message_lookup',lambda:copy_source(a),lambda wait:None,
                lambda error:ReplyAuthorResolver(a).safe(),budget_ms=2500)
        assert waited and caught.value.attempts==1
        assert a.page.evaluate('window.sourceInputs')==1
        assert a.page.evaluate('window.copyItemInputs')==0
        assert a.page.evaluate('window.ownedDialogCloses')==1
        assert a.page.locator('[role=dialog]').count()==0
        ReplyAuthorResolver(a).safe()
        node=a.page.locator('.history .messageWrapper').nth(0).element_handle()
        try:assert a._copy_key(node).source_message_id=='REPLY'
        finally:node.dispose()
