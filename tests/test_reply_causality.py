"""Real-shaped panel plus synthetic causal faults; no MAX or private data."""
from dataclasses import replace
from datetime import datetime,UTC
from pathlib import Path
import pytest
from tests.test_copy_dialog import setup,scenario,local
from tests.test_textless_lookup import install_window,window_data
from tests.test_ui_recovery import install
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.storage import MessageKey,MessageTimeReading,MessageObservation,TextReading,open_store
from max_logistics_collector.ui_recovery import UIUnsafe


def prepare(a,mode='normal'):
    data=window_data('same_minute');data['rows']=[r for r in data['rows'] if r['id'] in ('TARGET','NEIGHBOR')]
    markup=(Path(__file__).parent/'fixtures/textless-reply-panel.html').read_text(encoding='utf8')
    install_window(a,'same_minute',data_override=data)
    # The shared older installer expects its reusable hidden baseline panel.
    # Supply it only for setup; the actual causal fixture removes it below.
    a.page.evaluate('''markup=>{const c=document.querySelector('[data-testid=composer]');
      if(!c.querySelector('.action')){const t=document.createElement('div');t.innerHTML=markup;
        const p=t.querySelector('.action');p.style.display='none';c.append(p);}}''',markup)
    install(a);a.contract=replace(a.contract,timeout_ms=3000)
    a.page.evaluate('''({mode,markup})=>{
      const composer=document.querySelector('[data-testid=composer]');composer.querySelector('.action')?.remove();
      const make=()=>{const t=document.createElement('div');t.innerHTML=markup;return t.querySelector('.action');};
      const cards=[...document.querySelectorAll('.history .messageWrapper')];
      for(const card of cards){const button=card.querySelector('[aria-label="Ответить"]');
        button.onclick=()=>{
          window.replyInputs++;
          if(mode==='no_effect')return;
          const panel=make();composer.prepend(panel);
          if(mode==='missing_name')panel.querySelector('.title').textContent='Ответ для ';
          panel.querySelector('button.close').onclick=()=>{
            window.closeInputs++;
            if(mode==='close_error')return;
            panel.remove();
            if(mode==='changed_id'){
              card.dataset.key='WRONG';
              card.querySelector('.messageControls button:not([aria-label])').onclick=()=>{
                const menu=document.createElement('div');menu.role='menu';
                const item=document.createElement('button');item.textContent='Скопировать ссылку на сообщение';
                item.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/WRONG');menu.remove();};
                menu.append(item);document.body.append(menu);
              };
            }
          };
          if(mode==='card_replaced')card.replaceWith(card.cloneNode(true));
          if(mode==='chat_changed')document.querySelector('.chatTitle').textContent='OTHER';
          if(mode==='panel_replaced'){const second=make();panel.replaceWith(second);}
        };
        if(mode==='premature_panel')button.addEventListener('mouseenter',()=>composer.prepend(make()),{once:true});
        if(mode==='button_replaced')button.addEventListener('mouseenter',()=>button.replaceWith(button.cloneNode(true)),{once:true});
      }
      if(mode==='old_panel')composer.prepend(make());
    }''',{'mode':mode,'markup':markup})
    key=MessageKey('max','max_link','TEST-CHAT','TARGET')
    clock=MessageTimeReading('09:00',data['saved_value'],'minute',data['saved_offset'])
    return key,clock


def test_textless_causal_chain_and_fresh_key_after_close(setup):
    with local(setup,recovery=True) as (a,*rest):
        key,clock=prepare(a);saved={};copies=[];native=a._copy_key
        def copy(node):copies.append((node.get_attribute('data-key'),a.page.locator('[data-testid=composer] .action').count()));return native(node)
        a._copy_key=copy
        result=ReplyAuthorResolver(a,save=lambda n,v:saved.update({n:v})).resolve(key,None,expected_time=clock)
        assert result.author.name=='Test Author' and result.author.origin=='reply_panel'
        assert copies[-1]==('TARGET',0) and len(copies)>=3
        assert a.page.evaluate('window.replyInputs')==1 and a.page.evaluate('window.closeInputs')==1
        assert saved['reply-causal-reading.json']['post_close_fresh_full_key']
        assert saved['reply-causal-reading.json']['quote_matches'] is None
        ReplyAuthorResolver(a).safe()


@pytest.mark.parametrize('mode',['old_panel','premature_panel','button_replaced'])
def test_unowned_or_changed_target_is_never_clicked_or_closed(setup,mode):
    with local(setup,recovery=True) as (a,*rest):
        key,clock=prepare(a,mode)
        with pytest.raises(Exception):ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        assert a.page.evaluate('window.replyInputs')==0
        assert a.page.evaluate('window.closeInputs')==0


@pytest.mark.parametrize('mode',['card_replaced','changed_id'])
def test_card_or_full_key_change_rejects_name_after_owned_close(setup,mode):
    with local(setup,recovery=True) as (a,*rest):
        key,clock=prepare(a,mode)
        result=ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        assert result.author is None and not result.target_confirmed
        assert a.page.evaluate('window.closeInputs')==1
        ReplyAuthorResolver(a).safe()


def test_completed_input_without_effect_is_not_replayed(setup):
    with local(setup,recovery=True) as (a,*rest):
        key,clock=prepare(a,'no_effect')
        with pytest.raises(UIUnsafe,match='input_not_replayed'):ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        assert a.page.evaluate('window.replyInputs')==1


def test_no_native_input_never_accepts_a_panel(setup,monkeypatch):
    from playwright.sync_api import TimeoutError
    from max_logistics_collector import reply_causality as causal
    with local(setup,recovery=True) as (a,*rest):
        key,clock=prepare(a);calls=[]
        def fail(*args,**kwargs):calls.append(1);raise TimeoutError('no native input')
        monkeypatch.setattr(causal,'click_quote',fail)
        result=ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        assert result.author is None and len(calls)==3
        assert a.page.evaluate('window.replyInputs')==0
        ReplyAuthorResolver(a).safe()


def test_partial_native_input_is_not_replayed(setup,monkeypatch):
    from playwright.sync_api import TimeoutError
    from max_logistics_collector import reply_causality as causal
    with local(setup,recovery=True) as (a,*rest):
        key,clock=prepare(a);calls=[]
        def partial(adapter,button,**kwargs):
            calls.append(1);button.hover();adapter.page.mouse.down()
            raise TimeoutError('native pointerdown outcome unknown')
        monkeypatch.setattr(causal,'click_quote',partial)
        with pytest.raises(UIUnsafe,match='input_not_replayed'):ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        assert len(calls)==1 and a.page.evaluate('window.replyInputs')==0


@pytest.mark.parametrize('mode',['panel_replaced','chat_changed','close_error'])
def test_unsafe_state_stops_without_returning_name(setup,mode):
    with local(setup,recovery=True) as (a,*rest):
        key,clock=prepare(a,mode)
        if mode=='chat_changed':
            # The fixture contract selector, not an invented application locator.
            a.page.evaluate('s=>{document.querySelector(s).classList.add("chatTitle");}',a.contract.chat_title)
        with pytest.raises(Exception):ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        assert a.page.evaluate('window.replyInputs')==1
        if mode=='close_error':assert a.page.evaluate('window.closeInputs')==1


def test_partial_close_input_is_not_replayed_in_cleanup(setup,monkeypatch):
    from playwright.sync_api import TimeoutError
    from max_logistics_collector import reply_causality as causal
    with local(setup,recovery=True) as (a,*rest):
        key,clock=prepare(a);native=causal.click_quote;calls=[]
        def partial(adapter,button,**kwargs):
            if 'close' in (button.get_attribute('class') or '').split():
                calls.append(1);button.hover();adapter.page.mouse.down()
                raise TimeoutError('native close outcome unknown')
            return native(adapter,button,**kwargs)
        monkeypatch.setattr(causal,'click_quote',partial)
        with pytest.raises(UIUnsafe):ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        assert len(calls)==1
        assert a.page.locator('[data-testid=composer] .action').count()==1


def test_zero_close_input_does_not_reset_three_attempts_in_cleanup(setup,monkeypatch):
    from playwright.sync_api import TimeoutError
    from max_logistics_collector import reply_causality as causal
    with local(setup,recovery=True) as (a,*rest):
        key,clock=prepare(a);native=causal.click_quote;calls=[]
        def absent(adapter,button,**kwargs):
            if 'close' in (button.get_attribute('class') or '').split():
                calls.append(1);raise TimeoutError('no close input')
            return native(adapter,button,**kwargs)
        monkeypatch.setattr(causal,'click_quote',absent)
        with pytest.raises(UIUnsafe):ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        assert len(calls)==3 and a.page.evaluate('window.closeInputs')==0


def test_missing_name_closes_and_next_message_succeeds(setup):
    with local(setup,recovery=True) as (a,*rest):
        key,clock=prepare(a,'missing_name')
        result=ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        assert result.author is None
        ReplyAuthorResolver(a).safe()
        key,clock=prepare(a)
        key=MessageKey('max','max_link','TEST-CHAT','NEIGHBOR')
        result=ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        assert result.author.name=='Test Author'


def test_confirmed_author_store_repeat_and_reopen(setup):
    with local(setup,recovery=True) as (a,handler,store,run,root,progress):
        key,clock=prepare(a)
        store.observe(run,'initial',MessageObservation(key,datetime.now(UTC),TextReading('absent'),message_time=clock))
        old=store.get_message(key).current_version
        result=ReplyAuthorResolver(a).resolve(key,None,expected_time=clock)
        saved=store.observe(run,'author',MessageObservation(key,datetime.now(UTC),TextReading('absent'),result.author))
        repeat=store.observe(run,'repeat',MessageObservation(key,datetime.now(UTC),TextReading('absent'),result.author))
        assert saved.result=='updated' and repeat.result=='no_change'
        record=store.get_message(key);versions=store.list_versions(key)
        assert len(versions)==2 and record.current_version.text is None
        assert record.current_version.message_time_value==old.message_time_value
        path=store.storage_identity()['active']['path']
    with open_store(path) as reopened:
        assert reopened.get_message(key)==record and reopened.list_versions(key)==versions
