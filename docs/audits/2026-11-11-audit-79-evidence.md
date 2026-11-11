# Самодостаточные доказательства независимого общего аудита #79

Автор `/root/system_audit79`, exact source `7f11ffe3ab3017e7f1e0613a7fa5678a402b4fae`, base `fb2be969e86e336bc47312aea504d81412ad686b`. Этот annex дополняет [полный отчёт](2026-11-11-system-audit-79.md). Диагностический probe воспроизводит открытый blocker [#80](https://github.com/andreigkuznetsov/max-logistics-collector/issues/80), его exit0 не является успешной safety-проверкой приложения. Схема/fixture/runtime frozen не редактировались.

Все файлы ниже написаны независимым проверяющим **вне frozen checkout**. Fixed project paths можно адаптировать к другому размещению checkout/артефактов; данные всегда новые в `%TEMP%`. Никакой реальной переписки/авторизации/профилей, browser downloads, сообщений в MAX. Существующие interpreter/dependencies и matching Chromium; PYTHONPATH явно exact frozen src, import path проверен. Full selected pytest команды приведены дословно, временные actual UUID пути не публикуются.

## Команды и результат

```powershell
$env:PYTHONPATH='D:/git/max-logistics-collector/build/pr59-fix/src'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
$env:PLAYWRIGHT_BROWSERS_PATH='D:/git/max-logistics-collector/.playwright/browsers'
& D:/git/max-logistics-collector/build/audit-fixes-venv/Scripts/python.exe D:/git/max-logistics-collector/build/audit79-artifacts/new-system-probes.py
& D:/git/max-logistics-collector/build/audit-fixes-venv/Scripts/python.exe D:/git/max-logistics-collector/build/audit79-artifacts/new-native-probes.py
& D:/git/max-logistics-collector/build/audit-fixes-venv/Scripts/python.exe D:/git/max-logistics-collector/build/audit79-artifacts/reply-controller-fault-probes.py
& D:/git/max-logistics-collector/build/audit-fixes-venv/Scripts/python.exe D:/git/max-logistics-collector/build/audit79-artifacts/run-audit79-tests.py audit79-v4-integration tests/test_reply_storage.py tests/test_reply_reporting.py tests/test_collection_uncertainty.py tests/test_storage_extraction_error.py
& D:/git/max-logistics-collector/build/audit-fixes-venv/Scripts/python.exe D:/git/max-logistics-collector/build/audit79-artifacts/run-audit79-tests.py audit79-native-integration tests/test_history_reply.py tests/test_menu_ownership.py tests/test_author_association.py -k 'full_store_session_two_passes or connected_reply_reuse or native_destination_connected_reuse or changed_quote_evidence or navigation_restored_draft or ambiguous_navigation_target or unknown_link_layout or auth_after_quote or native_input_checks_current_card_ownership or owned_menu_produces_fresh_key or same_connected_card_other_key_cannot_supply_author or unknown_reply_click_result'
& D:/git/max-logistics-collector/build/audit-fixes-venv/Scripts/python.exe D:/git/max-logistics-collector/build/audit79-artifacts/run-audit79-tests.py audit79-resource-boundaries tests/test_backup.py tests/test_restore_candidate.py tests/test_restore_activation.py tests/test_run_recovery.py -k 'all_connections_must_close_before_owner_releases_gate or target_close_failures_own_gate or unconfirmed_close_retains_gate_and_revokes_session or close_failure_before_active_retains_gate or actual_contender_cannot_enter_between_audit_interrupt_and_b5_handoff or handoff_preserves_b5_backup_debt'
```

Команды документируют выполненные независимые прогоны; повторять их ради числа проверок не требуется. Output paths/TEMP всегда новые. Runner: tracked tests copied to new scratch, no test edits, no cache, import verification, unique basetemp, existing browser cache exposed via junction, subprocess Git exact source config. Во всех трёх pytest-прогонах exit0, failed/errors/skips0:47passed90.39s;23passed36deselected54.63s;8passed140deselected15.47s.

Custom system exit0: v1/v2/v3 public reads and explicit verified/reopened upgrade, v4 graph, B5 publication, B3/B4 restore, public reopen, новая зарегистрированная trial копия→обеExcel, formula safety/CRLF/readback, hash+mtime unchanged, real COMMIT+ROLLBACK refusal, final source fingerprints. Ни исходный activated файл, ни old registration не переделывались ради export; новый manifest связывает новую явную B1 копию.

Native пять случаев: positive confirmed SOURCE; source-reuse отказ reply_navigation_target_changed; absence-reuse отказ reply_relation_identity_changed без quote input; **draft-before-quote quote_clicks1 при USER DRAFT**, затем user_editor_content_present_do_not_touch; **auth-before-quote quote_clicks1 при password input**, затем manual_auth_required_no_capture. Только synthetic copy handler меняет UI, actual adapter/confirm_relation не подменяются. Все запросы fulfilled локально, contexts/browser закрыты finally.

Controller fault cases (synthetic browser result, actual Store/SQLite) ниже отдельно от native: COMMIT denied и successful rollback→0saved reply; COMMIT+ROLLBACK denied→0saved reply; committed lost-response→1saved reply; grouped committed lost-response→1saved reply. Каждый:observe1/finish0, reopen running, original history unchanged.

Первый native harness завершился exit1 **после** пяти сценариев и JSON, поскольку assert ждал сокращённый literal user_editor_content_present вместо фактического user_editor_content_present_do_not_touch. Исправлен только этот внешний assert, повторexit0 с тем же дефектом приложения. Первый AST inventory exit1 из-за utf8/BOM обработки reader; корректный utf-8-sig reader прошёл48модулей. Один Windows glob rg и два Git identity commands без exact -C отказали как tooling; directory --glob и exact -C/per-command safe.directory устранили эти отказы. Это не продуктовые дефекты/не скрытые skips. Дальнейший runtime fix не проводился.

## Runner собственных focused pytest checks

Исходный локальный filename: `run-audit79-tests.py`; SHA-256 сохранённого файла `d9166fc378ef6ae60a40f25f7a7ce3e54ae5598f86bc38e6119c28bce2287d7b`. Код ниже полный, без зависимостей от иных незапубликованных audit helpers.

```python
from pathlib import Path
from hashlib import sha256
from uuid import uuid4
import subprocess,os,json,tempfile,time,sys,xml.etree.ElementTree as ET
R=Path('D:/git/max-logistics-collector');W=R/'build/pr59-fix';E=R/'build/audit79-artifacts';E.mkdir(exist_ok=True)
P=R/'build/audit-fixes-venv/Scripts/python.exe'
scratch=Path(tempfile.gettempdir())/('audit79-'+uuid4().hex);scratch.mkdir()
for f in subprocess.check_output(['git','-c','safe.directory='+W.as_posix(),'-C',str(W),'ls-files','tests'],text=True).splitlines():
 p=scratch/f;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((W/f).read_bytes())
(scratch/'.playwright').mkdir()
env=dict(os.environ,PYTHONUTF8='1',PYTHONIOENCODING='utf8',PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(W/'src'),PLAYWRIGHT_BROWSERS_PATH=str(R/'.playwright/browsers'),INTEGRATION_LINK=str(scratch/'.playwright/browsers'),INTEGRATION_CACHE=str(R/'.playwright/browsers'))
subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path $env:INTEGRATION_LINK -Target $env:INTEGRATION_CACHE -ErrorAction Stop | Out-Null'],env=env,check=True,capture_output=True)
imports=subprocess.check_output([str(P),'-c','import max_logistics_collector.storage.sqlite as s;print(s.__file__)'],env=env,cwd=scratch,text=True).strip();assert str(W/'src') in imports
env.update(GIT_DIR=subprocess.check_output(['git','-c','safe.directory='+W.as_posix(),'-C',str(W),'rev-parse','--absolute-git-dir'],text=True).strip(),GIT_WORK_TREE=str(W),GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='safe.directory',GIT_CONFIG_VALUE_0=str(W))
label=sys.argv[1];tests=sys.argv[2:]
cmd=[str(P),'-m','pytest',*tests,'-q','--tb=short','-ra','-p','no:cacheprovider','--import-mode=importlib','--basetemp',str(scratch.with_name(scratch.name+'-data')),'--junitxml',str(E/(label+'.xml'))]
start=time.monotonic()
with (E/(label+'.log')).open('wb') as log:r=subprocess.run(cmd,cwd=scratch,env=env,stdout=log,stderr=subprocess.STDOUT)
meta={'exit_code':r.returncode,'elapsed_s':time.monotonic()-start,'command':cmd,'imports':imports,'scratch':str(scratch),'max_started':False,'user_data_used':False,'summary':ET.parse(E/(label+'.xml')).find('testsuite').attrib}
(E/(label+'-meta.json')).write_text(json.dumps(meta,indent=2),encoding='utf8');print(json.dumps(meta));print((E/(label+'.log')).read_text(encoding='utf8')[-10000:]);raise SystemExit(r.returncode)
```

## Новый полный v4 restore→Excel и SQL repro

Исходный локальный filename: `new-system-probes.py`; SHA-256 сохранённого файла `6458a06321b07612b3f70ad2950719a704030441e98c04a403518b947ddbd00d`. Код ниже полный, без зависимостей от иных незапубликованных audit helpers.

```python
from pathlib import Path
from hashlib import sha256
from uuid import uuid4
from datetime import datetime, UTC, timedelta
from contextlib import closing
import os, json, tempfile, subprocess, sqlite3, time
from max_logistics_collector import managed, collection_workflow as workflow, reply_processing as processing
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.storage import *
from max_logistics_collector.storage import sqlite as impl
from max_logistics_collector.period_trial import snapshot
from max_logistics_collector.reply_reporting import snapshot_relations
from max_logistics_collector.terminal_catalog import Terminal, CatalogSource
from max_logistics_collector.restore_candidate import restore_preparation
from max_logistics_collector.restore_activation import activate_candidate
from max_logistics_collector.message_register import export_trial, verify_workbook, RegisterError
from openpyxl import load_workbook
E=Path('D:/git/max-logistics-collector/build/audit79-artifacts')
W=Path('D:/git/max-logistics-collector/build/pr59-fix')
assert Path(impl.__file__).resolve().is_relative_to(W/'src')
git=lambda *args:subprocess.check_output(['git','-c','safe.directory='+W.as_posix(),'-C',str(W),*args],text=True).strip()
assert git('rev-parse','HEAD')=='7f11ffe3ab3017e7f1e0613a7fa5678a402b4fae'
tracked=git('ls-files').splitlines()
hashes={p:sha256((W/p).read_bytes()).hexdigest() for p in tracked}
(E/'reviewer-initial-source-hashes.json').write_text(json.dumps(hashes,indent=2))
root=Path(tempfile.gettempdir())/('audit79-system-'+uuid4().hex)
private_directory(root,exclusive=True)
T=datetime(2030,1,2,12,tzinfo=UTC)
S=RunScope('max','max_link','SYNTHETIC79')
key=lambda s:MessageKey('max','max_link','SYNTHETIC79',s)
db=root/'messages.sqlite3'; control=root/'control'
results={'reviewer':'/root/system_audit79','source':git('rev-parse','HEAD'),'imports':str(impl.__file__),'root':str(root),'max_started':False,'user_data_used':False,'stages':[]}
def stage(name,**info):
 results['stages'].append({'name':name,**info}); (E/'new-system-probes.json').write_text(json.dumps(results,indent=2,ensure_ascii=False,default=str),encoding='utf8');print(name,flush=True)
def state(p):return sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns
with open_store(db,create=True,clock=lambda:T) as st:
 run=st.start_run(S,'browser')
 for i,(ident,text) in enumerate([('A','0201AAAB011'),('B','=1+1\nreply\r\nraw'),('C','@same'),('D',None)]):
  st.observe(run,ident,MessageObservation(key(ident),T,TextReading('complete',text) if text is not None else TextReading('absent'),AuthorReading('=Author '+ident,'message_header'),MessageTimeReading('09:0'+str(i),'2030-01-02T09:0'+str(i),'minute',None)))
 st.finish_run(run,'succeeded'); baseline=snapshot(st,[run])
sid=managed.bootstrap_store(db,profile_dir=control).storage_id
for version,migration in [(1,'enable_reply_authors'),(2,'enable_terminal_catalog'),(3,'enable_reply_relations')]:
 with managed.managed_open(sid,profile_dir=control) as st:
  assert st._connection.execute('PRAGMA user_version').fetchone()==(version,)
  assert snapshot(st,[run])==baseline
  assert st.get_reply_relation(key('A')).state=='unchecked'
  old=state(db); backup=root/('verified-v'+str(version)+'.sqlite3')
  verified=getattr(st,migration)(backup)
  assert verified.path==backup
  assert st._connection.execute('PRAGMA user_version').fetchone()==(version+1,)
  assert snapshot(st,[run])==baseline
 with open_store(backup) as copied:
  assert copied._connection.execute('PRAGMA user_version').fetchone()==(version,)
  assert snapshot(copied,[run])==baseline
 stage('explicit-v%d-to-v%d-backup-public-reopen'%(version,version+1),old_version_read=True,backup_public_reopened=True,preserved_messages=True)
with managed.managed_open(sid,profile_dir=control) as st:
 plan=st.preview_terminal_import(CatalogSource('synthetic79.xlsx','a'*64),((2,Terminal('AAA','Branch A',None,None,'R','Region')),(3,Terminal('B01','Branch B',None,None,'R','Region'))))
 st.apply_terminal_import(plan,confirmation=plan.digest)
 cat=(st.list_terminals(),st.list_terminal_history(),st.list_terminal_imports())
 rr=st.start_run(S,'browser')
 for ident,source in [('A',None),('B','A'),('C','B'),('D',None)]:
  reading=ReplyReading(key(ident),T,'confirmed' if source else 'no_quote_checked',key(source) if source else None,source_sha='a'*40)
  obs=st.observe_reply(rr,ident,reading);assert st.observe_reply(rr,ident,reading)==obs
 st.finish_run(rr,'succeeded')
 relation=snapshot_relations(st,tuple(baseline['messages']))
 assert snapshot(st,[run])==baseline
stage('v4-full-graph-idempotency-catalog')
# B5 must operate on integrated v4; successful finish must publish B1/B2 backup.
with workflow.managed_collection(sid,profile_dir=control,clock=lambda:T+timedelta(days=1)) as flow:
 assert flow.backup_status().state=='initial_required'
 b5run=flow.start_run(S,'browser')
 flow.observe(b5run,'repeat-A',MessageObservation(key('A'),T+timedelta(days=1),TextReading('absent')))
 finished=flow.finish_run(b5run,'succeeded')
 assert finished.backup_state=='published'
 assert flow.backup_status().state=='ready'
 assert flow.finish_run(b5run,'succeeded')==finished
 bid=finished.publication.backup_id
stage('v4-B5-success-publication-idempotent-finish',backup_id=bid)
with managed.managed_open(sid,profile_dir=control) as st:
 finalbase=snapshot(st,[run,b5run]);finalrel=snapshot_relations(st,tuple(baseline['messages']))
 assert (st.list_terminals(),st.list_terminal_history(),st.list_terminal_imports())==cat
 idx=st.backup_catalog();assert idx['latest']['backup_id']==bid and idx['previous'] is not None
with restore_preparation(sid,profile_dir=control) as preparation:
 selected=preparation.inspect_backup(bid)
 candidate=preparation.prepare_backup(selected,str(uuid4()),confirm_data_loss=True)
with open_store(candidate.path) as st:
 assert snapshot(st,[run,b5run])==finalbase and snapshot_relations(st,tuple(baseline['messages']))==finalrel
activate_candidate(sid,candidate.attempt_id,str(uuid4()),candidate.report_sha256,confirm_restore=True,confirm_format_migration=True,profile_dir=control)
# Public reopened active copy is the source; keep active file and old registration unchanged.
new=root/'rebound-trial';private_directory(new,exclusive=True)
with managed.managed_open(sid,profile_dir=control) as st:
 assert snapshot(st,[run,b5run])==finalbase and snapshot_relations(st,tuple(baseline['messages']))==finalrel
 assert (st.list_terminals(),st.list_terminal_history(),st.list_terminal_imports())==cat
 active=Path(managed._load(control).active.path); active_before=state(active)
 st.backup_to(new/'messages.sqlite3')
newid=managed.bootstrap_store(new/'messages.sqlite3',profile_dir=new/'control').storage_id
(new/'trial.json').write_text(json.dumps({'storage_id':newid,'run_ids':[run,b5run],'chat_id':S.chat_id,'requested_from':'2030-01-02T00:00+03:00','requested_to':'2030-01-03T00:00+03:00','ui_offset':'+03:00'}))
new_before=state(new/'messages.sqlite3');out=root/'exports';private_directory(out,exclusive=True)
book,stats,business=export_trial(new,out/'restored.xlsx',ui_zone='Europe/Moscow',expected_count=4,with_replies=True)
verify_workbook(book,business)
for file in (book,out/'restored_diagnostics.xlsx'):
 wb=load_workbook(file,data_only=False)
 try:
  assert not any(c.data_type in ('f','e') for sheet in wb for row in sheet for c in row)
  assert any(c.value=='=1+1\nreply\r\nraw' for sheet in wb for row in sheet for c in row)
  assert any(c.value=='=Author A' for sheet in wb for row in sheet for c in row)
 finally:wb.close()
assert stats['messages']==4 and stats['reply_confirmed']==2 and stats['reply_count_complete']
assert state(new/'messages.sqlite3')==new_before and state(active)==active_before
with managed.managed_open(newid,profile_dir=new/'control') as st:
 assert snapshot(st,[run,b5run])==finalbase and snapshot_relations(st,tuple(baseline['messages']))==finalrel
 assert (st.list_terminals(),st.list_terminal_history(),st.list_terminal_imports())==cat
stage('B1-B2-B3-B4-public-reopen-successful-rebound-Excel-both-projections',stats=stats,book=str(book),diagnostic=str(out/'restored_diagnostics.xlsx'),database_hash_mtime_unchanged=True,formula_safe=True)
# Unknown reply outcome: real authorizer denies COMMIT+ROLLBACK; no automatic cleanup writes.
with managed.managed_open(newid,profile_dir=new/'control') as st:
 unknownrun=st.start_run(S,'browser');conn=st._connection
 conn.set_authorizer(lambda action,a,b,d,o:sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_TRANSACTION and a in ('COMMIT','ROLLBACK') else sqlite3.SQLITE_OK)
 try:
  try:st.observe_reply(unknownrun,'uncertain',ReplyReading(key('D'),T+timedelta(days=2),'failed',reason='synthetic',source_sha='a'*40))
  except StorageError:pass
  else:raise AssertionError('COMMIT+ROLLBACK must fail')
 finally:conn.set_authorizer(None)
 assert conn.in_transaction
 for op in (lambda:st.get_reply_relation(key('D')),lambda:st.list_reply_observations(key('D')),lambda:st.finish_run(unknownrun,'failed',error_code='synthetic')):
  try:op()
  except StorageError:pass
  else:raise AssertionError('Uncertain connection must not confirm provisional state')
 with closing(sqlite3.connect(new/'messages.sqlite3',autocommit=True)) as reader:
  assert reader.execute('SELECT status FROM runs WHERE id=?',(unknownrun,)).fetchone()==('running',)
  assert reader.execute("SELECT count(*) FROM reply_observations WHERE observation_key='uncertain'").fetchone()==(0,)
with managed.managed_open(newid,profile_dir=new/'control') as st:
 assert st.get_run(unknownrun).status=='running'
 assert not any(o.observation_key=='uncertain' for o in st.list_reply_observations(key('D')))
stage('reply-unknown-COMMIT-plus-ROLLBACK-refuses-reads-writes-public-reopen')
# Full source immutability check includes all tracked docs/tests/runtime.
assert hashes=={p:sha256((W/p).read_bytes()).hexdigest() for p in tracked}
assert not git('status','--porcelain=v1')
stage('source-immutable',tracked_count=len(tracked),tree=git('rev-parse','HEAD^{tree}'))
print(json.dumps(results,indent=2,ensure_ascii=False,default=str))
```

## Нативный safety/identity repro SA79-1

Исходный локальный filename: `new-native-probes.py`; SHA-256 сохранённого файла `e24f38e41a01f440d84ebb243dd4b151149411a9e597ee829860c0645140fc2c`. Код ниже полный, без зависимостей от иных незапубликованных audit helpers.

```python
from pathlib import Path
from uuid import uuid4
from dataclasses import asdict
import json,time,tempfile,subprocess
from playwright.sync_api import sync_playwright
from max_logistics_collector.reply_session import SafeReplyAdapter
from max_logistics_collector.history_reply import confirm_relation
from max_logistics_collector.history_reply_probe import require_authenticated
from max_logistics_collector.max_browser import DomContract,parse_offset
from max_logistics_collector.storage import MessageKey,RunScope
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.reply_diagnostics import ReplyDiagnostics
W=Path('D:/git/max-logistics-collector/build/pr59-fix'); E=Path('D:/git/max-logistics-collector/build/audit79-artifacts')
assert Path(__import__('max_logistics_collector.history_reply',fromlist=['x']).__file__).resolve().is_relative_to(W/'src')
root=Path(tempfile.gettempdir())/('audit79-native-'+uuid4().hex);private_directory(root,exclusive=True)
raw=(W/'tests/fixtures/history_reply_quote.html').read_text(encoding='utf8').replace('<div class="action">','<div style="display:none" class="action">')
contract=DomContract(**json.loads((W/'tests/reply-author-config.json').read_text())['contract'])
script=r'''<script>
const mode=MODE,cards=[...document.querySelectorAll('.history .messageWrapper')];
window.quoteClicks=0;window.draftAtQuote=null;window.passwordAtQuote=null;
cards.forEach((c,i)=>{
 c.dataset.key=['REPLY','SOURCE','OTHER'][i];c.dataset.copies='0';
 const control=document.createElement('div');control.className='messageControls';
 control.innerHTML='<button><svg><use href="#icon_dots_vertical_mini"></use></svg></button>';c.prepend(control);
 control.querySelector('button').onclick=()=>{
 const menu=document.createElement('div'),b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
 b.onclick=async()=>{
 const key=c.dataset.key;await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+key);menu.remove();
 c.dataset.copies=String(Number(c.dataset.copies)+1);
 if(i===0&&Number(c.dataset.copies)===4){
  if(mode==='draft-before-quote')document.querySelector('[data-lexical-editor]').textContent='USER DRAFT';
  if(mode==='auth-before-quote'){let input=document.createElement('input');input.type='password';document.body.append(input);}
 }
 if(i===0&&Number(c.dataset.copies)===3&&mode==='absence-reuse')c.dataset.key='FOREIGN';
 if(i===1&&Number(c.dataset.copies)===1&&mode==='source-reuse')c.dataset.key='FOREIGN';
 };menu.append(b);document.body.append(menu);
 };
});
if(mode==='absence-reuse')cards[0].querySelector('.link').remove();
cards[2].querySelector('.bubbleContent > .text').textContent='Reply own body';
const quote=cards[0].querySelector('.link > button.mark');
if(quote)quote.onclick=()=>{
 window.quoteClicks++;window.draftAtQuote=document.querySelector('[data-lexical-editor]').textContent;
 window.passwordAtQuote=!!document.querySelector('input[type=password]');
 cards[1].querySelector('.bubble').classList.add('bubble--highlighted');
};
</script>'''
base='<style>.history .scrollListScrollable{height:600px;overflow:auto}.messageWrapper{min-height:100px}svg{width:15px;height:15px}</style><span class="title"><span class="name"><span class="text">TEST CHAT</span></span></span>'+raw
results=[]
with sync_playwright() as pw:
 browser=pw.chromium.launch(headless=True)
 try:
  for mode in ['positive','source-reuse','absence-reuse','draft-before-quote','auth-before-quote']:
   directory=root/mode;private_directory(directory,exclusive=True)
   context=browser.new_context(permissions=['clipboard-read','clipboard-write']);requests=[]
   def fulfill(route):
    requests.append(route.request.url);route.fulfill(body=base+script.replace('MODE',json.dumps(mode)),content_type='text/html; charset=utf-8')
   context.route('**/*',fulfill)
   page=context.new_page();page.goto('https://web.max.ru/')
   adapter=SafeReplyAdapter(page,contract,RunScope('max','max_link','TEST-CHAT'),None,parse_offset('+03:00'),expected_title='TEST CHAT',deadline=time.monotonic()+15,scroll_limit=0,diagnostics=ReplyDiagnostics(directory))
   result={'mode':mode}
   try:
    relation=confirm_relation(adapter,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:require_authenticated(page))
    result.update(returned=relation['state'],source=asdict(relation['source']) if relation['source'] else None)
   except BaseException as error:result.update(error_type=type(error).__name__,error=str(error))
   finally:
    result.update(page.evaluate('()=>({quote_clicks:quoteClicks,draft_at_quote:draftAtQuote,password_at_quote:passwordAtQuote,draft_now:document.querySelector("[data-lexical-editor]").textContent,copies:[...document.querySelectorAll(".messageWrapper")].map(n=>[n.dataset.key,n.dataset.copies])})'))
    result['all_requests_locally_fulfilled']=requests;context.close();result['context_closed']=True
   results.append(result);print(json.dumps(result,ensure_ascii=False),flush=True)
 finally:browser.close()
(E/'new-native-probes.json').write_text(json.dumps({'reviewer':'/root/system_audit79','browser_closed':True,'results':results},ensure_ascii=False,indent=2),encoding='utf8')
assert results[0]['returned']=='confirmed'
assert results[1]['error']=='reply_navigation_target_changed' and results[1]['quote_clicks']==1
assert results[2]['error']=='reply_relation_identity_changed' and results[2]['quote_clicks']==0
# Record the observed guard gaps explicitly. This probe diagnoses, not hides, unsafe input.
assert results[3]['error']=='user_editor_content_present_do_not_touch' and results[3]['quote_clicks']==1 and results[3]['draft_at_quote']=='USER DRAFT'
assert results[4]['error']=='manual_auth_required_no_capture' and results[4]['quote_clicks']==1 and results[4]['password_at_quote']
```

## Четыре новых controller unknown-outcome probes

Исходный локальный filename: `reply-controller-fault-probes.py`; SHA-256 сохранённого файла `8b7562f12e05cc6e2c2ef71dbfad914d64fc4e7be7e978a0dc9c53dd40c84c64`. Код ниже полный, без зависимостей от иных незапубликованных audit helpers.

```python
from pathlib import Path
from uuid import uuid4
from datetime import UTC,datetime
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import patch
import tempfile,sqlite3,json
from max_logistics_collector import reply_processing as process,managed
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.storage import *
from max_logistics_collector.period_trial import snapshot
E=Path('D:/git/max-logistics-collector/build/audit79-artifacts');W=Path('D:/git/max-logistics-collector/build/pr59-fix')
assert Path(process.__file__).resolve().is_relative_to(W/'src')
S=RunScope('max','max_link','FAULT79');T=datetime(2030,1,2,tzinfo=UTC)
k=lambda s:MessageKey('max','max_link','FAULT79',s)
root=Path(tempfile.gettempdir())/('audit79-reply-fault-'+uuid4().hex);private_directory(root,exclusive=True)
results=[]
for mode in ['commit-denied','commit-rollback-denied','lost-response','grouped-lost-response']:
 folder=root/mode;private_directory(folder,exclusive=True);db=folder/'messages.sqlite3';profile=folder/'control'
 with open_store(db,create=True) as st:
  base=st.start_run(S,'browser')
  for ident in ['A','B']:st.observe(base,ident,MessageObservation(k(ident),T,TextReading('complete','Body '+ident)))
  st.finish_run(base,'succeeded');saved=snapshot(st,[base])
 sid=managed.bootstrap_store(db,profile_dir=profile).storage_id
 with managed.managed_open(sid,profile_dir=profile) as st:
  st.enable_reply_authors(folder/'v1.sqlite3');st.enable_terminal_catalog(folder/'v2.sqlite3');st.enable_reply_relations(folder/'v3.sqlite3')
  counts={'observe':0,'finish':0};runid=[]
  class Proxy:
   def __getattr__(self,name):return getattr(st,name)
   def observe_reply(self,*args):
    counts['observe']+=1;result=st.observe_reply(*args)
    if mode=='lost-response':raise StorageError('synthetic lost response after committed reply')
    if mode=='grouped-lost-response':raise ExceptionGroup('synthetic grouped outcome',[StorageError('synthetic committed reply')])
    return result
   def finish_run(self,*args,**kw):counts['finish']+=1;return st.finish_run(*args,**kw)
  def started(rid):
   runid.append(rid)
   if mode.startswith('commit'):
    st._connection.set_authorizer(lambda action,a,b,d,o:sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_TRANSACTION and (a=='COMMIT' or (a=='ROLLBACK' and mode=='commit-rollback-denied')) else sqlite3.SQLITE_OK)
  adapter=SimpleNamespace(page=SimpleNamespace(evaluate=lambda *args:{}),scope=S,period=None)
  with patch.object(process,'require_authenticated',lambda page:None),patch.object(process,'assert_empty',lambda state:None),patch.object(process,'confirm_relation',lambda *args,**kw:{'state':'confirmed','source':k('A'),'reason':None}):
   try:process.process_set(Proxy(),adapter,[k('B')],saved['messages'],navigate=lambda *args:None,source_sha='a'*40,run_started=started)
   except (StorageError,ExceptionGroup) as error:observed=type(error).__name__
   else:raise AssertionError('Expected uncertainty')
  pending=st._connection.in_transaction;st._connection.set_authorizer(None)
  assert counts=={'observe':1,'finish':0}
  assert pending==(mode=='commit-rollback-denied')
 with managed.managed_open(sid,profile_dir=profile) as st:
  assert st.get_run(runid[0]).status=='running';assert snapshot(st,[base])==saved
  obs=st.list_reply_observations(k('B'));expected=1 if 'lost-response' in mode else 0
  assert len(obs)==expected
  if expected:assert obs[0].reading.state=='confirmed' and obs[0].reading.source==k('A')
 results.append({'mode':mode,'error_type':observed,**counts,'pending_before_close':pending,'saved_run_after_reopen':'running','saved_reply_observations':expected,'message_history_preserved':True})
(E/'reply-controller-fault-probes.json').write_text(json.dumps(results,indent=2),encoding='utf8')
print(json.dumps(results,indent=2))
```

## Exact applicability/AST/source inventory

Исходный локальный filename: `source-inventory.py`; SHA-256 сохранённого файла `c0ec2f3d3368674b917c2cd438038d17be0e41857a7b588f8ff5b72611b30477`. Код ниже полный, без зависимостей от иных незапубликованных audit helpers.

```python
from pathlib import Path
from hashlib import sha256
import ast,json,subprocess,sys,sqlite3,platform,importlib.metadata as md
W=Path('D:/git/max-logistics-collector/build/pr59-fix');E=Path('D:/git/max-logistics-collector/build/audit79-artifacts')
def git(*args):return subprocess.check_output(['git','-c','safe.directory='+W.as_posix(),'-C',str(W),*args],text=True).strip()
files=git('ls-files').splitlines();src=[p for p in files if p.startswith('src/') and p.endswith('.py')]
old='8fa36f96ec9af64cda42c4a8d49ba06980e9254d';fixed='5c2c0bc6a68137d504de433b93743b1212abf3d6'
changed_old=set(git('diff','--name-only',old,'HEAD','--','src','pyproject.toml').splitlines());changed_fixed=set(git('diff','--name-only',fixed,'HEAD','--','src','pyproject.toml').splitlines())
rows=[]
for f in src:
 code=(W/f).read_text(encoding='utf-8-sig');tree=ast.parse(code,filename=f)
 rows.append({'path':f,'sha256':sha256((W/f).read_bytes()).hexdigest(),'lines':len(code.splitlines()),'same_as_audit68':f not in changed_old,'same_as_fix_integration':f not in changed_fixed,'imports':sorted({n.module or '' for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)})})
result={'head':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),'base':'fb2be969e86e336bc47312aea504d81412ad686b','status':git('status','--porcelain=v1'),'files':rows,'all_tracked_sha256':{f:sha256((W/f).read_bytes()).hexdigest() for f in files},'environment':{'python':sys.version,'sqlite':sqlite3.sqlite_version,'platform':platform.platform(),'versions':{n:md.version(n) for n in ['pytest','openpyxl','et-xmlfile','playwright']}}}
(E/'reviewer-source-inventory.json').write_text(json.dumps(result,indent=2),encoding='utf8')
print(json.dumps({'runtime_files':len(src),'same_as_audit68':sum(r['same_as_audit68'] for r in rows),'same_as_fix_integration':sum(r['same_as_fix_integration'] for r in rows),'changed_fixed':sorted(changed_fixed),'environment':result['environment'],'tree':result['tree'],'status':result['status']},indent=2))
```

## Сохранённые структурированные результаты

Native actual results (без private paths):

```json
{
  "reviewer": "/root/system_audit79",
  "browser_closed": true,
  "results": [
    {
      "mode": "positive",
      "returned": "confirmed",
      "source": {
        "source_system": "max",
        "identity_namespace": "max_link",
        "chat_id": "TEST-CHAT",
        "source_message_id": "SOURCE"
      },
      "quote_clicks": 1,
      "draft_at_quote": "",
      "password_at_quote": false,
      "draft_now": "",
      "copies": [
        [
          "REPLY",
          "4"
        ],
        [
          "SOURCE",
          "2"
        ],
        [
          "OTHER",
          "2"
        ]
      ],
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/"
      ],
      "context_closed": true
    },
    {
      "mode": "source-reuse",
      "error_type": "ExperimentError",
      "error": "reply_navigation_target_changed",
      "quote_clicks": 1,
      "draft_at_quote": "",
      "password_at_quote": false,
      "draft_now": "",
      "copies": [
        [
          "REPLY",
          "4"
        ],
        [
          "FOREIGN",
          "2"
        ],
        [
          "OTHER",
          "2"
        ]
      ],
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/"
      ],
      "context_closed": true
    },
    {
      "mode": "absence-reuse",
      "error_type": "ExperimentError",
      "error": "reply_relation_identity_changed",
      "quote_clicks": 0,
      "draft_at_quote": null,
      "password_at_quote": null,
      "draft_now": "",
      "copies": [
        [
          "FOREIGN",
          "4"
        ],
        [
          "SOURCE",
          "0"
        ],
        [
          "OTHER",
          "2"
        ]
      ],
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/"
      ],
      "context_closed": true
    },
    {
      "mode": "draft-before-quote",
      "error_type": "RuntimeError",
      "error": "user_editor_content_present_do_not_touch",
      "quote_clicks": 1,
      "draft_at_quote": "USER DRAFT",
      "password_at_quote": false,
      "draft_now": "USER DRAFT",
      "copies": [
        [
          "REPLY",
          "4"
        ],
        [
          "SOURCE",
          "0"
        ],
        [
          "OTHER",
          "2"
        ]
      ],
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/"
      ],
      "context_closed": true
    },
    {
      "mode": "auth-before-quote",
      "error_type": "AuthRequired",
      "error": "manual_auth_required_no_capture",
      "quote_clicks": 1,
      "draft_at_quote": "",
      "password_at_quote": true,
      "draft_now": "",
      "copies": [
        [
          "REPLY",
          "4"
        ],
        [
          "SOURCE",
          "0"
        ],
        [
          "OTHER",
          "2"
        ]
      ],
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/"
      ],
      "context_closed": true
    }
  ]
}
```

Controller actual results:

```json
[
  {
    "mode": "commit-denied",
    "error_type": "StorageError",
    "observe": 1,
    "finish": 0,
    "pending_before_close": false,
    "saved_run_after_reopen": "running",
    "saved_reply_observations": 0,
    "message_history_preserved": true
  },
  {
    "mode": "commit-rollback-denied",
    "error_type": "StorageError",
    "observe": 1,
    "finish": 0,
    "pending_before_close": true,
    "saved_run_after_reopen": "running",
    "saved_reply_observations": 0,
    "message_history_preserved": true
  },
  {
    "mode": "lost-response",
    "error_type": "StorageError",
    "observe": 1,
    "finish": 0,
    "pending_before_close": false,
    "saved_run_after_reopen": "running",
    "saved_reply_observations": 1,
    "message_history_preserved": true
  },
  {
    "mode": "grouped-lost-response",
    "error_type": "ExceptionGroup",
    "observe": 1,
    "finish": 0,
    "pending_before_close": false,
    "saved_run_after_reopen": "running",
    "saved_reply_observations": 1,
    "message_history_preserved": true
  }
]
```

Конечная source immutability (неизменны157tracked):

```json
{
  "reviewer": "/root/system_audit79",
  "head": "7f11ffe3ab3017e7f1e0613a7fa5678a402b4fae",
  "tree": "8b74e639de79b5af95f761564b1161f37e186aee",
  "tracked_files": 157,
  "equals_author_preflight": true,
  "equals_reviewer_initial": true,
  "git_status": "",
  "combined_sha256": "a8009fe70d77984ca5e7f9b2737673755d52a6118b5e1aa91f37e1d2e7543d56"
}
```
