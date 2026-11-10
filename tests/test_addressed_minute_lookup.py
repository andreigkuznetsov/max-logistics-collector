"""Existing saved-shape window, native full keys; no MAX or Store writes."""
import pytest
from tests.test_textless_lookup import setup,scenario,local,install_window,window_data
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.storage import MessageKey,MessageTimeReading
from max_logistics_collector.ui_recovery import UIExhausted

KEY=MessageKey('max','max_link','TEST-CHAT','TARGET')
CLOCK=MessageTimeReading('saved','2026-11-01T09:00','minute','+03:00')

def text_window(a):
    data=window_data('same_minute')
    # The target and unrelated copies share a caption, as in the saved failure.
    # Only TARGET is in this minute; other same captions must not consume input.
    for r in data['rows']:
        if r['id']=='NEIGHBOR':r['clock']='08:03'
    install_window(a,'same_minute',data_override=data)
    a.page.evaluate("""()=>{for(const n of document.querySelectorAll('.history .bubbleContent')){
      const t=document.createElement('span');t.className='text';t.textContent='Repeated caption';n.prepend(t);
    }}""")


def test_same_caption_other_minutes_do_not_consume_copy_budget(setup):
    with local(setup,recovery=True) as (a,*rest):
        text_window(a)
        node=ReplyAuthorResolver(a).find(KEY,'Repeated caption',allow_scroll=False,expected_time=CLOCK)
        try:assert node.get_attribute('data-key')=='TARGET'
        finally:node.dispose()
        assert a.page.evaluate('window.lookupMenuInputs')==1


def test_time_hint_accepts_changed_caption_only_after_fresh_full_key(setup):
    with local(setup,recovery=True) as (a,*rest):
        text_window(a);r=ReplyAuthorResolver(a)
        node=r.find(KEY,'Old preserved caption',allow_scroll=False,expected_time=CLOCK,match_saved_text=False)
        try:assert r.current_text(node)=='Repeated caption'
        finally:node.dispose()
        assert a.page.evaluate('window.lookupMenuInputs')==1


@pytest.mark.parametrize('mode',['wrong_id','duplicate_key','text_changed','unconfirmed_clock'])
def test_time_hint_never_replaces_id_or_live_card_guards(setup,mode):
    with local(setup,recovery=True) as (a,*rest):
        text_window(a);r=ReplyAuthorResolver(a);clock=CLOCK;original=a._copy_key
        if mode=='wrong_id':
            def copy(node):
                original(node);return MessageKey('max','max_link','TEST-CHAT','OTHER')
            a._copy_key=copy
        elif mode=='duplicate_key':
            a.page.evaluate("()=>{const n=document.querySelector('[data-key=TARGET]');n.parentElement.append(n.cloneNode(true));}")
            a._copy_key=lambda node:KEY # Adversarial duplicate physical cards, not a production input strategy.
        elif mode=='text_changed':
            def copy(node):
                key=original(node);node.query_selector('.bubbleContent > .text').evaluate("n=>n.textContent='Actual edit'");return key
            a._copy_key=copy
        else:clock=None
        with pytest.raises(UIExhausted):r.find(KEY,'Old caption',allow_scroll=False,expected_time=clock,match_saved_text=False)
        if mode=='unconfirmed_clock':assert a.page.evaluate('window.lookupMenuInputs')==0


def test_default_text_mismatch_is_still_unfinished(setup):
    with local(setup,recovery=True) as (a,*rest):
        text_window(a)
        with pytest.raises(UIExhausted):ReplyAuthorResolver(a).find(KEY,'Old caption',allow_scroll=False,expected_time=CLOCK)
        assert a.page.evaluate('window.lookupMenuInputs')==0


def test_addressed_navigation_returns_current_text_only_after_full_key(setup,monkeypatch):
    import time
    from max_logistics_collector.chat_navigation import ChatNavigator
    with local(setup,recovery=True) as (a,*rest):
        text_window(a)
        navigation=ChatNavigator(a,deadline=time.monotonic()+30)
        monkeypatch.setattr(navigation,'_goto',lambda url:None) # Local transport only; real lookup/input unchanged.
        result=navigation.open_message('https://max.ru/c/TEST-CHAT/TARGET','Old caption',expected_time=CLOCK,match_saved_text=False)
        assert result['message_confirmed'] and result['fresh_message_id']=='TARGET'
        assert result['current_own_text']=='Repeated caption'
        assert a.page.evaluate('window.lookupMenuInputs')==1
