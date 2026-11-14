"""Saved forwarded DOM -> safe unresolved -> next actual native card, no MAX."""
from pathlib import Path
from types import SimpleNamespace
from dataclasses import asdict
import json,time
import pytest
import own_text83 as task
from max_logistics_collector.own_text_check import own_reading,read_target
from max_logistics_collector.history_probe import load_probe_config
from max_logistics_collector.full_history import HistoryDiagnostics
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.storage import RequestedPeriod
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.ui_recovery import UIExhausted,UIFieldUnavailable,UIUnsafe
from tests.test_history_reply import scenario
from tests.test_ui_recovery import install


def test_saved_unsupported_forward_then_ordinary_card_native_success(scenario):
    probe,workspace,browser,sha,state=scenario
    config,c,scope,offset=load_probe_config(browser);c=task.core.build_contract(c)
    fixture=Path(__file__).parent/'fixtures/own_text83'
    bodies=[(fixture/'forwarded-unsupported.html').read_text('utf8'),(fixture/'photo.html').read_text('utf8')]
    directory=workspace/'own-diag';private_directory(directory,exclusive=True)
    ledgerroot=workspace/'queue';private_directory(ledgerroot,exclusive=True);private_directory(ledgerroot/'records',exclusive=True)
    rows=[dict(key=dict(source_system='max',identity_namespace='max_link',chat_id='TEST-CHAT',source_message_id=k),clock=dict(message_time_raw='saved',message_time_value='2026-11-01T09:01',message_time_precision='minute',message_time_zone='+03:00'),ui_offset='+03:00') for k in ('REPLY','SOURCE')]
    ledger=task.Ledger(ledgerroot,rows,'hash');writer=task.core.Writer(ledgerroot);private_directory(ledgerroot/'diagnostics',exclusive=True)
    with probe.browser_session(browser/'browser-profile','https://web.max.ru') as page:
        # All transport is fulfilled with local HTML by scenario; no MAX requests.
        script="document.addEventListener('DOMContentLoaded',()=>{const html="+json.dumps(bodies)+";for(let i=0;i<2;i++){const box=document.createElement('div');box.innerHTML=html[i];const body=document.querySelectorAll('.history .messageWrapper')[i].querySelector('.bubbleContent');body.innerHTML=box.querySelector('.bubbleContent').innerHTML;for(const clock of body.querySelectorAll('.meta > .text'))clock.textContent='09:01';}})"
        page.context.add_init_script(script);page.reload()
        adapter=task.make_adapter(page,c,scope,RequestedPeriod('2026-01-01T00:00:00+00:00','2027-01-01T00:00:00+00:00'),offset,expected_title=config['chat_title'],deadline=time.monotonic()+120,diagnostics=HistoryDiagnostics(directory))
        # The native fixture's menu needs its existing role/native Escape wiring
        # after EVERY navigation. It does not alter message fields.
        page.context.add_init_script("document.addEventListener('click',()=>{for(const b of document.querySelectorAll('body > div > button'))if(b.textContent==='Скопировать ссылку на сообщение')b.parentElement.role='menu';});document.addEventListener('keydown',e=>{if(e.key==='Escape')document.querySelectorAll('[role=menu]').forEach(n=>n.remove())});")
        budget=SimpleNamespace(can_start=lambda:True,action_deadline=lambda:time.monotonic()+120)
        status=task.run_queue(rows,ledger,budget,lambda row,end:read_target(adapter,row,end,writer.save),allow_local_failure=lambda e:task.local_failure_checkpoint(adapter,e,writer.save))
        assert status=='queue_finished'
        bad=ledger.results[task.token(rows[0]['key'])];good=ledger.results[task.token(rows[1]['key'])]
        assert bad['outcome']=='unresolved' and bad['attempts']==3 and 'text' not in bad
        assert bad['safety_checkpoint']['authenticated'] and bad['safety_checkpoint']['chat_confirmed']
        assert good['outcome']=='read' and good['text']=='Example own caption' and good['identity_confirmed']
        assert adapter.ui_operations['own_text_read']==dict(operations=2,attempts=4)
        ReplyAuthorResolver(adapter).safe()
        task.run_queue(rows,ledger,budget,lambda *a:pytest.fail('completed record repeated'),allow_local_failure=lambda e:False)


def test_observed_bubbled_footer_is_supported_but_forward_stays_unknown():
    from playwright.sync_api import sync_playwright
    fixture=Path(__file__).parent/'fixtures/own_text83'
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True);page=browser.new_page();page.route('**/*',lambda r:r.abort())
        html=(fixture/'photo.html').read_text('utf8').replace('meta--text','meta--bubbled-inside').replace('<span class="text">Example own caption</span>','')
        page.set_content('<style>.bubbleContent{min-height:30px}</style>'+html)
        node=page.query_selector('.messageWrapper');assert own_reading(node)[0]=='';node.dispose()
        page.set_content('<style>.bubbleContent{min-height:30px}</style>'+(fixture/'forwarded-unsupported.html').read_text('utf8'))
        node=page.query_selector('.messageWrapper')
        with pytest.raises(UIFieldUnavailable,match='unsupported_quote_structure'):own_reading(node)
        node.dispose();browser.close()


@pytest.mark.parametrize('error',[UIUnsafe('native_unknown'),UIExhausted('own',3,UIUnsafe('native_unknown'))])
def test_unsafe_never_becomes_local(error):
    assert task.local_failure_checkpoint(None,error,lambda *a:pytest.fail('unsafe evidence written')) is False


@pytest.mark.parametrize('change,reason',[
 ('auth','auth'),('chat','chat'),('draft','editor_content'),('dialog','foreign_dialog'),('menu','unowned_menu')])
def test_global_safety_failure_stops_before_next_id(scenario,change,reason):
    probe,workspace,browser,sha,state=scenario;config,c,scope,offset=load_probe_config(browser)
    directory=workspace/'guard-diag';private_directory(directory,exclusive=True)
    root=workspace/'guard-results';private_directory(root,exclusive=True);private_directory(root/'records',exclusive=True)
    rows=[dict(key=dict(source_system='max',identity_namespace='max_link',chat_id='TEST-CHAT',source_message_id=k)) for k in ('REPLY','SOURCE')]
    ledger=task.Ledger(root,rows,'hash');calls=[]
    with probe.browser_session(browser/'browser-profile','https://web.max.ru') as page:
        adapter=task.make_adapter(page,c,scope,RequestedPeriod('2026-01-01T00:00:00+00:00','2027-01-01T00:00:00+00:00'),offset,expected_title=config['chat_title'],deadline=time.monotonic()+30,diagnostics=HistoryDiagnostics(directory))
        adapter.own_expected_key=rows[0]['key'];adapter.own_target_confirmed=rows[0]['key'];adapter.own_chat_confirmed=rows[0]['key']
        page.evaluate("change=>{if(change==='auth'){const n=document.createElement('input');n.type='password';document.body.append(n)}if(change==='chat')document.querySelector('span.title .name .text').textContent='OTHER CHAT';if(change==='draft')document.querySelector('[data-lexical-editor]').textContent='USER DRAFT';if(change==='dialog'||change==='menu'){const n=document.createElement('div');n.role=change==='dialog'?'dialog':'menu';n.textContent='Unowned';document.body.append(n)}}",change)
        def read(row,end):calls.append(row['key']);raise UIExhausted('own_text_read',3,UIFieldUnavailable('unsupported_quote_structure'))
        with pytest.raises(Exception,match=reason):
            task.run_queue(rows,ledger,SimpleNamespace(can_start=lambda:True,action_deadline=lambda:time.monotonic()+30),read,allow_local_failure=lambda e:task.local_failure_checkpoint(adapter,e,lambda *args:None))
        assert calls==[rows[0]['key']] and not ledger.results


def continuation_fixture(root):
    from tests.test_own_text83 import rows,key
    old=dict(format=1,work=str(root/'old-work'),records=rows(166),manual=[dict(key=key(i),source='user_manual_statement',verification_time=None,outcome='no_own_text') for i in range(166,171)],all_keys=[key(i) for i in range(171)],budget_s=3600)
    record=dict(key=old['records'][0]['key'],queue_sha256='pending',outcome='unresolved',attempts=3,safe_after_failure=True)
    task.core.Writer(root).write('old.json',old);oldhash=task.core.digest(root/'old.json');record['queue_sha256']=oldhash
    report=dict(queue_sha256=oldhash,status='pilot_unresolved',processed=1,read=0,safe_to_resume=False,browser_closed=True,sources_unchanged=True,source_profile_unchanged=True)
    task.core.Writer(root).write('report.json',report);(root/'records').mkdir();task.core.Writer(root/'records').write('record.json',record)
    plan=dict(old,format=2,work=str(root/'new-work'),records=old['records'][1:],deferred=[record],authorization_scope='user_authorized_unopened_165')
    plan['parent']={}
    for name,filename in [('queue','old.json'),('report','report.json'),('record','records/record.json')]:
        plan['parent'][name+'_path']=str(root/filename);plan['parent'][name+'_sha256']=task.core.digest(root/filename)
    return plan


def test_continuation_has_exact_unopened165_and_preserves_old_stop(tmp_path):
    plan=continuation_fixture(tmp_path);before=(tmp_path/'report.json').read_bytes()
    assert len(task.validate(plan))==165
    assert (tmp_path/'report.json').read_bytes()==before


@pytest.mark.parametrize('change',['manual','deferred','records','scope','source_work','hash','unsafe'])
def test_continuation_cannot_repeat_or_replace_exclusions(tmp_path,change):
    plan=continuation_fixture(tmp_path)
    if change=='manual':plan['manual'].pop()
    elif change=='deferred':plan['deferred']=[]
    elif change=='records':plan['records'][0]=task.load(tmp_path/'old.json')['records'][0]
    elif change=='scope':plan['authorization_scope']='not_authorized'
    elif change=='source_work':plan['work']=str(tmp_path/'old-work')
    elif change=='hash':plan['parent']['record_sha256']='wrong'
    elif change=='unsafe':
        report=task.load(tmp_path/'report.json');report['sources_unchanged']=False;task.core.Writer(tmp_path).write('report.json',report);plan['parent']['report_sha256']=task.core.digest(tmp_path/'report.json')
    with pytest.raises(task.core.Stop):task.validate(plan)
