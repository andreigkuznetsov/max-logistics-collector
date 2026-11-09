"""Saved-shape clock filtering plus native clipboard identity on synthetic DOM."""
from dataclasses import replace
from pathlib import Path
import hashlib,json
import pytest
from tests.test_copy_dialog import setup,scenario,local
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.storage import MessageKey,MessageTimeReading
from max_logistics_collector.ui_recovery import UIExhausted,UITargetLost

FIXTURES=Path(__file__).parent/'fixtures'


def window_data(case):
    data=json.loads((FIXTURES/'textless-lookup-windows.json').read_text())
    return data[case]


def install_window(a,case,*,data_override=None):
    data=data_override or window_data(case)
    a.contract=replace(a.contract,day='.capsuleSeparator > .capsule',timeout_ms=30000)
    a.link_handler=None
    markup=(FIXTURES/'textless-lookup-card.html').read_text()
    a.page.evaluate(r"""({rows,markup})=>{
      const root=document.querySelector('.history .scrollListContent');root.replaceChildren();
      let previous=null;window.lookupMenuInputs=0;
      for(const row of rows){
        if(row.day!==previous){const day=document.createElement('div');day.className='capsuleSeparator';
          const span=document.createElement('span');span.className='capsule';span.textContent=row.day;day.append(span);root.append(day);previous=row.day;}
        const wrap=document.createElement('div');wrap.innerHTML=markup;
        const card=wrap.querySelector('.messageWrapper');card.dataset.key=row.id;
        card.querySelector('.meta--text > .text').textContent=row.clock;
        const controls=document.createElement('div');controls.className='messageControls';
        controls.innerHTML='<button><svg><use href="#icon_dots_vertical_mini"></use></svg></button>';
        controls.querySelector('button').onclick=()=>{
          window.lookupMenuInputs++;
          const menu=document.createElement('div');menu.role='menu';menu.style='position:fixed;top:5px;left:5px;z-index:999';
          const item=document.createElement('button');item.textContent='Скопировать ссылку на сообщение';
          item.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+row.id);menu.remove();};
          menu.append(item);document.body.append(menu);
        };
        card.prepend(controls);root.append(card);
      }
    }""",{'rows':data['rows'],'markup':markup})
    return data


def measured_lookup(a,case,*,before_find=None):
    data=install_window(a,case);calls=[];original=a._copy_key
    def copy(node):
        calls.append(node.get_attribute('data-key'))
        return original(node)
    a._copy_key=copy
    key=MessageKey('max','max_link','TEST-CHAT',data['target'])
    clock=MessageTimeReading('saved own clock',data['saved_value'],'minute',data['saved_offset'])
    node=None
    try:
        try:
            node=(before_find(ReplyAuthorResolver(a),key,None,allow_scroll=False)
                if before_find else ReplyAuthorResolver(a).find(key,None,allow_scroll=False,expected_time=clock))
            outcome='confirmed'
            assert node.get_attribute('data-key')==data['target']
        except UIExhausted:outcome='unfinished'
    finally:
        if node is not None:node.dispose()
        a._copy_key=original
    return {'case':case,'copy_calls':len(calls),'copied_test_ids':calls,'outcome':outcome,
        'data_sha256':hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()}


@pytest.mark.parametrize('case,count,outcome',[
    ('same_minute',2,'confirmed'),('midnight',1,'confirmed'),('neighbor_other_id',1,'unfinished')])
def test_filter_still_requires_fresh_full_id(setup,tmp_path,case,count,outcome):
    with local(setup,recovery=True) as (a,*rest):
        result=measured_lookup(a,case)
        assert result['copy_calls']==count and result['outcome']==outcome
        assert a.page.evaluate('window.lookupMenuInputs')==count
        (tmp_path/'lookup-metric.json').write_text(json.dumps(result))
        assert a.contract.timeout_ms==30000


def test_duplicate_full_key_in_same_minute_is_unfinished_not_first(setup):
    with local(setup,recovery=True) as (a,*rest):
        data=window_data('same_minute')
        for row in data['rows']:
            if row['id']=='NEIGHBOR':row['id']='TARGET'
        install_window(a,'same_minute',data_override=data)
        # Both physical test cards now natively copy the same full source key.
        original=a._copy_key;calls=[]
        def copy(node):
            key=original(node);calls.append(key)
            return key
        a._copy_key=copy
        with pytest.raises(UITargetLost,match='message_lookup_ambiguous'):
            ReplyAuthorResolver(a).find(MessageKey('max','max_link','TEST-CHAT','TARGET'),None,
                allow_scroll=False,expected_time=MessageTimeReading('saved','2026-11-01T09:00','minute','+03:00'))
        assert len(calls)==2


@pytest.mark.parametrize('clock',[
    None,MessageTimeReading('unknown'),MessageTimeReading('local','2026-11-01T09:00','minute'),
    MessageTimeReading('date','2026-11-01','date')])
def test_unconfirmed_saved_minute_causes_zero_input(setup,clock):
    with local(setup,recovery=True) as (a,*rest):
        install_window(a,'same_minute')
        with pytest.raises(UIExhausted):
            ReplyAuthorResolver(a).find(MessageKey('max','max_link','TEST-CHAT','TARGET'),None,
                allow_scroll=False,expected_time=clock)
        assert a.page.evaluate('window.lookupMenuInputs')==0


@pytest.mark.parametrize('change',['unreadable_clock','replace_card','change_minute'])
def test_unreliable_or_changed_card_is_never_accepted(setup,change):
    with local(setup,recovery=True) as (a,*rest):
        install_window(a,'midnight')
        key=MessageKey('max','max_link','TEST-CHAT','TARGET')
        clock=MessageTimeReading('saved','2026-11-01T21:00','minute','+00:00')
        if change=='unreadable_clock':
            a.page.locator('[data-key=TARGET] .meta--text > .text').evaluate("n=>n.textContent='unknown'")
        else:
            original=a._copy_key
            def copy(node):
                result=original(node)
                node.evaluate("(n,c)=>{if(c==='replace_card')n.replaceWith(n.cloneNode(true));else n.querySelector('.meta--text > .text').textContent='00:01';}",change)
                return result
            a._copy_key=copy
        with pytest.raises(UIExhausted):ReplyAuthorResolver(a).find(key,None,allow_scroll=False,expected_time=clock)
        assert a.page.evaluate('window.lookupMenuInputs')==(0 if change=='unreadable_clock' else 1)


@pytest.mark.parametrize('change',['add_same_minute','reorder'])
def test_candidate_set_stays_physical_across_other_copies(setup,change):
    with local(setup,recovery=True) as (a,*rest):
        install_window(a,'same_minute');original=a._copy_key;changed=[]
        def copy(node):
            result=original(node)
            if not changed:
                changed.append(True)
                a.page.evaluate("""change=>{
                  const n=document.querySelector('[data-key=NEIGHBOR]'),root=n.parentElement;
                  if(change==='add_same_minute')root.append(n.cloneNode(true));
                  else root.append(n);
                }""",change)
            return result
        a._copy_key=copy
        resolver=ReplyAuthorResolver(a);key=MessageKey('max','max_link','TEST-CHAT','TARGET')
        call=lambda:resolver.find(key,None,allow_scroll=False,expected_time=MessageTimeReading('saved','2026-11-01T09:00','minute','+03:00'))
        if change=='add_same_minute':
            with pytest.raises(UIExhausted,match='changed_candidates'):call()
        else:
            node=call()
            try:assert node.get_attribute('data-key')=='TARGET'
            finally:node.dispose()
