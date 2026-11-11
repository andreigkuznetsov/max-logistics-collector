# Собственные независимые доказательства перепроверки #80

Автор `/root/system_audit79`, exact committed source `7a5ba199123af7ded5d2d3fa447c5806fadac251`, base `fb2be969e86e336bc47312aea504d81412ad686b`. Дополняет [полное независимое заключение](2026-11-11-audit-79-issue-80-verification.md). Исходный общий аудит7f11/его отрицательные результаты сохранены исторически; здесь только новые собственные проверки нового SHA.

Восемь own native cases прошли: оба пути relation/calibration × positive/draft/auth/wrong-chat. Unsafe cases quote_clicks0, draft/auth сохранены; positive1click; calibrationauth not_checked без replay/after-quoteDOMcapture. Ещё6selected identity pytest passed,29deselected,0skips/failures/errors,13.27s. Ни старые78checks, ни reportedauthor17 не объявляются собственными новыми результатами. Браузер/adapter/guard/recheck не подменены; calibration context transport и manual-auth wait — явные synthetic seams.

Все данные новые `%TEMP%`, shape/config только из tracked synthetic fixtures. Без MAX/пользовательских данных/профилей/авторизации, без downloads. Native requests fulfilled locally, existingmatchingChromium; `PYTHONPATH` exactsrc, importsverified, no sys.path changes, no pyc writes. Fixed project paths соответствуют проверенному checkout; можно адаптировать только пути к checkout/artifacts/имеющемусяinterpreter/cache, не runtime/tests.

## Выполненные команды

```powershell
$env:PYTHONPATH='D:/git/max-logistics-collector/build/first-register/build/catalog-import/build/reply-links/src'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
$env:PLAYWRIGHT_BROWSERS_PATH='D:/git/max-logistics-collector/.playwright/browsers'
& D:/git/max-logistics-collector/build/audit-fixes-venv/Scripts/python.exe D:/git/max-logistics-collector/build/fix80-artifacts/reviewer-fix80-probes.py
& D:/git/max-logistics-collector/build/audit-fixes-venv/Scripts/python.exe D:/git/max-logistics-collector/build/fix80-artifacts/reviewer-run-tests.py fixed reviewer-fix80-identity tests/test_history_reply.py -k 'connected_reply_reuse or native_destination_connected_reuse or changed_quote_evidence'
```

Runner copies tracked tests unchanged into new TEMP, disables cache/uses newbasetemp, verifies exactimportsource, sets per-processGIT_DIR/GIT_WORK_TREE/safe.directory and exposes existingbrowsercache via junction. Ownpytest exit0, elapsed13.79s (pytest13.27s). Nativecustom exit0; all8rowsbelow. Все запуски закончены, contexts/browser closed finally, finalsourceclean.

Один документный checker сначала ждал byte identity опубликованных Gitblobов с локальными original report/annex/inventory и получил assertionexit1. Диагностика подтвердила **только нормализацию окончаний строк**; тексты трёхфайлов полностью одинаковы. Исправлен readercheck, bytehashразличия честно сохранены в finalmetadataниже. Это не failure runtime/native/identity и не правка истории. При финальной проверке Markdown упаковщик сначала использовал системный cp1251 reader и получил UnicodeDecodeError на UTF-8; установлен явный UTF-8, frozen файлы не менялись. Новых runtimeharnessfailures/skips не было.

## Полный независимый native probe

Локальный исходный файл `reviewer-fix80-probes.py`, SHA-256 `ef019f524d1048bebb352b682ec4ea76ec2348b0206d3a88d7ee38481fe9f311`. Код полный, не зависит от других локальных audit helpers; использует только checked source/fixtures и существующее окружение.

```python
"""Independent reviewer: actual native UI, only local synthetic transport/UI handlers."""
from pathlib import Path
from hashlib import sha256
from uuid import uuid4
from dataclasses import asdict
from contextlib import contextmanager
from unittest.mock import patch
import os,json,time,tempfile,subprocess
from playwright.sync_api import sync_playwright
from max_logistics_collector import history_reply_probe as probe
from max_logistics_collector.reply_session import SafeReplyAdapter
from max_logistics_collector.history_reply import confirm_relation
from max_logistics_collector.history_reply_probe import require_authenticated
from max_logistics_collector.max_browser import DomContract,parse_offset
from max_logistics_collector.storage import MessageKey,RunScope
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.reply_diagnostics import ReplyDiagnostics
W=Path('D:/git/max-logistics-collector/build/first-register/build/catalog-import/build/reply-links')
E=Path('D:/git/max-logistics-collector/build/fix80-artifacts')
SHA='7a5ba199123af7ded5d2d3fa447c5806fadac251'
assert Path(probe.__file__).resolve().is_relative_to(W/'src')
def git(*args):return subprocess.check_output(['git','-c','safe.directory='+W.as_posix(),'-C',str(W),*args],text=True).strip()
assert git('rev-parse','HEAD')==SHA and not git('status','--porcelain=v1')
os.environ.update(GIT_DIR=git('rev-parse','--absolute-git-dir'),GIT_WORK_TREE=str(W),GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='safe.directory',GIT_CONFIG_VALUE_0=str(W))
root=Path(tempfile.gettempdir())/('reviewer-fix80-native-'+uuid4().hex);private_directory(root,exclusive=True)
raw=(W/'tests/fixtures/history_reply_quote.html').read_text(encoding='utf8').replace('<div class="action">','<div style="display:none" class="action">')
config=json.loads((W/'tests/reply-author-config.json').read_text())['contract'];contract=DomContract(**config)
base='<style>.history .scrollListScrollable{height:600px;overflow:auto}.messageWrapper{min-height:100px}svg{width:15px;height:15px}</style><span class="title"><span class="name"><span class="text">TEST CHAT</span></span></span>'+raw
script=r'''<script>
const mode=MODE,threshold=THRESHOLD,cards=[...document.querySelectorAll('.history .messageWrapper')];
window.quoteClicks=0;window.applied=false;window.unsafeAtQuote=null;
cards.forEach((c,i)=>{
 c.dataset.key=['REPLY','SOURCE','OTHER'][i];c.dataset.copies='0';
 const control=document.createElement('div');control.className='messageControls';
 control.innerHTML='<button><svg><use href="#icon_dots_vertical_mini"></use></svg></button>';c.prepend(control);
 control.querySelector('button').onclick=()=>{
 const menu=document.createElement('div'),b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
 b.onclick=async()=>{
 await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+c.dataset.key);menu.remove();
 c.dataset.copies=String(Number(c.dataset.copies)+1);
 if(i===0&&Number(c.dataset.copies)===threshold){
  window.applied=true;
  if(mode==='draft')document.querySelector('[data-lexical-editor]').textContent='USER DRAFT';
  if(mode==='auth'){let input=document.createElement('input');input.type='password';input.id='audit-auth';document.body.append(input);}
  if(mode==='wrong-chat')document.querySelector('span.title .text').textContent='OTHER CHAT';
 }
 };menu.append(b);document.body.append(menu);
 };
});
cards[2].querySelector('.bubbleContent > .text').textContent='Reply own body';
cards[0].querySelector('.link > button.mark').onclick=()=>{
 window.quoteClicks++;window.unsafeAtQuote={draft:document.querySelector('[data-lexical-editor]').textContent,auth:!!document.querySelector('input[type=password]'),title:document.querySelector('span.title .text').textContent};
 cards[1].querySelector('.bubble').classList.add('bubble--highlighted');
};
</script>'''
results=[]
with sync_playwright() as pw:
 browser=pw.chromium.launch(headless=True)
 try:
  for path in ['relation','calibration']:
   for mode in ['positive','draft','auth','wrong-chat']:
    folder=root/(path+'-'+mode);private_directory(folder,exclusive=True)
    workspace=folder/'diagnostic';browser_root=folder/'synthetic-browser'
    for p in [workspace,browser_root,workspace/'attempts',browser_root/'browser-profile']:private_directory(p,exclusive=True)
    (browser_root/'dom-contract.json').write_text(json.dumps({'format':1,**config}))
    (browser_root/'config.json').write_text(json.dumps({'chat_url':'https://web.max.ru','chat_id':'TEST-CHAT','chat_title':'TEST CHAT','dom_contract':str(browser_root/'dom-contract.json'),'ui_offset':'+03:00'}))
    (workspace/'plan.json').write_text(json.dumps({'max_real_launches':3,'chat_id':'TEST-CHAT','chat_title':'TEST CHAT','reply_url':'https://max.ru/c/TEST-CHAT/REPLY','reply_text':'Reply own body','requested_from':'2026-10-30T00:00:00+03:00','requested_to':'2026-11-03T00:00:00+03:00'}))
    requests=[];final={};waits=[]
    @contextmanager
    def synthetic_browser(profile,url,deadline=None):
     context=browser.new_context(permissions=['clipboard-read','clipboard-write'])
     body=base+script.replace('MODE',json.dumps(mode)).replace('THRESHOLD',str(4 if path=='relation' else 5))
     def fulfill(route):requests.append(route.request.url);route.fulfill(body=body,content_type='text/html; charset=utf-8')
     context.route('**/*',fulfill);page=context.new_page();page.goto(url)
     try:yield page
     finally:
      final.update(page.evaluate('()=>({quote_clicks:quoteClicks,state_applied:applied,unsafe_at_quote:unsafeAtQuote,draft:document.querySelector("[data-lexical-editor]").textContent,auth:!!document.querySelector("#audit-auth"),title:document.querySelector("span.title .text").textContent,copies:[...document.querySelectorAll(".messageWrapper")].map(n=>[n.dataset.key,n.dataset.copies])})'))
      context.close();final['context_closed']=True
    def manual(page,deadline,report,save,directory):
     assert page.locator('#audit-auth').is_visible()
     assert not list(directory.glob('page-after-*')) and not list(directory.glob('window-after-*'))
     waits.append(True);return deadline
    row={'path':path,'mode':mode}
    try:
     if path=='relation':
      diag=workspace/'relation-diagnostics';private_directory(diag,exclusive=True)
      with synthetic_browser(browser_root/'browser-profile','https://web.max.ru/') as page:
       adapter=SafeReplyAdapter(page,contract,RunScope('max','max_link','TEST-CHAT'),None,parse_offset('+03:00'),expected_title='TEST CHAT',deadline=time.monotonic()+15,scroll_limit=0,diagnostics=ReplyDiagnostics(diag))
       relation=confirm_relation(adapter,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:require_authenticated(page))
       row.update(returned=relation['state'],source=asdict(relation['source']) if relation['source'] else None)
     else:
      # Only transport and manual-auth wait are local seams. Source guard,
      # actual calibration execute/recheck/adapter/diagnostics stay unchanged.
      with patch.object(probe,'browser_session',synthetic_browser),patch.object(probe,'wait_manual_auth',manual):
       directory,report=probe.execute(workspace,browser_root,source_sha=SHA,budget_s=30,mode='calibration')
       row.update(returned=report['status'],browser_closed_report=report['browser_closed'])
    except BaseException as error:row.update(error_type=type(error).__name__,error=str(error))
    row.update(final);row.update(manual_waits=len(waits),all_requests_locally_fulfilled=requests)
    assert row['state_applied'] and row['context_closed']
    assert row['quote_clicks']==(1 if mode=='positive' else 0)
    assert row['draft']==('USER DRAFT' if mode=='draft' else '')
    assert row['auth']==(mode=='auth')
    if mode=='positive':assert row['returned']==('confirmed' if path=='relation' else 'observed_only')
    if mode=='draft':assert row['error']=='user_editor_content_present_do_not_touch'
    if mode=='auth':
     assert not list(workspace.rglob('page-after-*')) and not list(workspace.rglob('window-after-*'))
     assert row.get('error')=='manual_auth_required_no_capture' if path=='relation' else row.get('returned')=='not_checked'
     for p in workspace.rglob('*'):
      if p.is_file() and p.suffix in ('.json','.jsonl','.html'):assert '<input' not in p.read_text(encoding='utf8')
    if mode=='wrong-chat':assert row['error']=='reply_target_chat_changed'
    results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
 finally:browser.close()
(E/'reviewer-fix80-native-results.json').write_text(json.dumps({'reviewer':'/root/system_audit79','source_sha':SHA,'imports':str(probe.__file__),'browser_closed':True,'results':results},ensure_ascii=False,indent=2),encoding='utf8')
print('All eight independent native checks passed; actual auth/UI state unchanged; no quote replay.')
```

## Runner выбранных identity pytest

Локальный исходный файл `reviewer-run-tests.py`, SHA-256 `9a9853495c25a6b6841e871464434c80a298e8c2b17a0498a1ea8d62ed574496`. Код полный, не зависит от других локальных audit helpers; использует только checked source/fixtures и существующее окружение.

```python
from pathlib import Path
from hashlib import sha256
from uuid import uuid4
import subprocess,os,json,tempfile,time,sys,xml.etree.ElementTree as ET
R=Path('D:/git/max-logistics-collector');W=R/'build/first-register/build/catalog-import/build/reply-links';S=R/'build/pr59-fix' if sys.argv[1]=='baseline' else W;E=R/'build/fix80-artifacts';E.mkdir(exist_ok=True)
P=R/'build/audit-fixes-venv/Scripts/python.exe'
scratch=Path(tempfile.gettempdir())/('reviewer-fix80-'+uuid4().hex);scratch.mkdir()
for f in subprocess.check_output(['git','-c','safe.directory='+W.as_posix(),'-C',str(W),'ls-files','tests'],text=True).splitlines():
 p=scratch/f;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((W/f).read_bytes())
(scratch/'.playwright').mkdir()
env=dict(os.environ,PYTHONUTF8='1',PYTHONIOENCODING='utf8',PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(S/'src'),PLAYWRIGHT_BROWSERS_PATH=str(R/'.playwright/browsers'),INTEGRATION_LINK=str(scratch/'.playwright/browsers'),INTEGRATION_CACHE=str(R/'.playwright/browsers'))
subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path $env:INTEGRATION_LINK -Target $env:INTEGRATION_CACHE -ErrorAction Stop | Out-Null'],env=env,check=True,capture_output=True)
imports=subprocess.check_output([str(P),'-c','import max_logistics_collector.storage.sqlite as s;print(s.__file__)'],env=env,cwd=scratch,text=True).strip();assert str(S/'src') in imports
env.update(GIT_DIR=subprocess.check_output(['git','-c','safe.directory='+S.as_posix(),'-C',str(S),'rev-parse','--absolute-git-dir'],text=True).strip(),GIT_WORK_TREE=str(S),GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='safe.directory',GIT_CONFIG_VALUE_0=str(S))
label=sys.argv[2];tests=sys.argv[3:]
cmd=[str(P),'-m','pytest',*tests,'-q','--tb=short','-ra','-p','no:cacheprovider','--import-mode=importlib','--basetemp',str(scratch.with_name(scratch.name+'-data')),'--junitxml',str(E/(label+'.xml'))]
start=time.monotonic()
with (E/(label+'.log')).open('wb') as log:r=subprocess.run(cmd,cwd=scratch,env=env,stdout=log,stderr=subprocess.STDOUT)
meta={'exit_code':r.returncode,'elapsed_s':time.monotonic()-start,'command':cmd,'imports':imports,'scratch':str(scratch),'max_started':False,'user_data_used':False,'summary':ET.parse(E/(label+'.xml')).find('testsuite').attrib}
(E/(label+'-meta.json')).write_text(json.dumps(meta,indent=2),encoding='utf8');print(json.dumps(meta));print((E/(label+'.log')).read_text(encoding='utf8')[-10000:]);raise SystemExit(r.returncode)
```

## Фактические native результаты

```json
{
  "reviewer": "/root/system_audit79",
  "source_sha": "7a5ba199123af7ded5d2d3fa447c5806fadac251",
  "imports": "D:\\git\\max-logistics-collector\\build\\first-register\\build\\catalog-import\\build\\reply-links\\src\\max_logistics_collector\\history_reply_probe.py",
  "browser_closed": true,
  "results": [
    {
      "path": "relation",
      "mode": "positive",
      "returned": "confirmed",
      "source": {
        "source_system": "max",
        "identity_namespace": "max_link",
        "chat_id": "TEST-CHAT",
        "source_message_id": "SOURCE"
      },
      "quote_clicks": 1,
      "state_applied": true,
      "unsafe_at_quote": {
        "draft": "",
        "auth": false,
        "title": "TEST CHAT"
      },
      "draft": "",
      "auth": false,
      "title": "TEST CHAT",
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
      "context_closed": true,
      "manual_waits": 0,
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/"
      ]
    },
    {
      "path": "relation",
      "mode": "draft",
      "error_type": "RuntimeError",
      "error": "user_editor_content_present_do_not_touch",
      "quote_clicks": 0,
      "state_applied": true,
      "unsafe_at_quote": null,
      "draft": "USER DRAFT",
      "auth": false,
      "title": "TEST CHAT",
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
      "context_closed": true,
      "manual_waits": 0,
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/"
      ]
    },
    {
      "path": "relation",
      "mode": "auth",
      "error_type": "AuthRequired",
      "error": "manual_auth_required_no_capture",
      "quote_clicks": 0,
      "state_applied": true,
      "unsafe_at_quote": null,
      "draft": "",
      "auth": true,
      "title": "TEST CHAT",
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
      "context_closed": true,
      "manual_waits": 0,
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/"
      ]
    },
    {
      "path": "relation",
      "mode": "wrong-chat",
      "error_type": "ExperimentError",
      "error": "reply_target_chat_changed",
      "quote_clicks": 0,
      "state_applied": true,
      "unsafe_at_quote": null,
      "draft": "",
      "auth": false,
      "title": "OTHER CHAT",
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
      "context_closed": true,
      "manual_waits": 0,
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/"
      ]
    },
    {
      "path": "calibration",
      "mode": "positive",
      "returned": "observed_only",
      "browser_closed_report": true,
      "quote_clicks": 1,
      "state_applied": true,
      "unsafe_at_quote": {
        "draft": "",
        "auth": false,
        "title": "TEST CHAT"
      },
      "draft": "",
      "auth": false,
      "title": "TEST CHAT",
      "copies": [
        [
          "REPLY",
          "5"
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
      "context_closed": true,
      "manual_waits": 0,
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/",
        "https://max.ru/c/TEST-CHAT/REPLY"
      ]
    },
    {
      "path": "calibration",
      "mode": "draft",
      "error_type": "RuntimeError",
      "error": "user_editor_content_present_do_not_touch",
      "quote_clicks": 0,
      "state_applied": true,
      "unsafe_at_quote": null,
      "draft": "USER DRAFT",
      "auth": false,
      "title": "TEST CHAT",
      "copies": [
        [
          "REPLY",
          "5"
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
      "context_closed": true,
      "manual_waits": 0,
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/",
        "https://max.ru/c/TEST-CHAT/REPLY"
      ]
    },
    {
      "path": "calibration",
      "mode": "auth",
      "returned": "not_checked",
      "browser_closed_report": true,
      "quote_clicks": 0,
      "state_applied": true,
      "unsafe_at_quote": null,
      "draft": "",
      "auth": true,
      "title": "TEST CHAT",
      "copies": [
        [
          "REPLY",
          "5"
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
      "context_closed": true,
      "manual_waits": 1,
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/",
        "https://max.ru/c/TEST-CHAT/REPLY"
      ]
    },
    {
      "path": "calibration",
      "mode": "wrong-chat",
      "error_type": "ExperimentError",
      "error": "reply_target_chat_changed",
      "quote_clicks": 0,
      "state_applied": true,
      "unsafe_at_quote": null,
      "draft": "",
      "auth": false,
      "title": "OTHER CHAT",
      "copies": [
        [
          "REPLY",
          "5"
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
      "context_closed": true,
      "manual_waits": 0,
      "all_requests_locally_fulfilled": [
        "https://web.max.ru/",
        "https://max.ru/c/TEST-CHAT/REPLY"
      ]
    }
  ]
}
```

## Конечная source/applicability/publication сверка

```json
{
  "reviewer": "/root/system_audit79",
  "new_head": "7a5ba199123af7ded5d2d3fa447c5806fadac251",
  "tree": "75f5553de44cf85cc9111d3cb52ee9eda4ea394c",
  "full_system_audit_head": "7f11ffe3ab3017e7f1e0613a7fa5678a402b4fae",
  "unchanged_runtime_modules": 46,
  "changed_runtime_modules": [
    "src/max_logistics_collector/history_reply.py",
    "src/max_logistics_collector/history_reply_probe.py"
  ],
  "all157checkedfiles_unchanged_during_review": true,
  "old_frozen_source_unchanged": true,
  "exact_guard_only_delta_verified": true,
  "published_original_audit_text_unchanged_LF_normalized": {
    "2026-11-11-system-audit-79.md": {
      "git_sha256": "d9fe462e675027630c59d2712b07c9ed48638bb9c5affd53f7132b8ec23b3c67",
      "local_sha256": "bb0e0d02467fe398d9cbf462b20ed5892d5fe7b370d5181b978d143955918cb4",
      "same_text_normalized_newlines": true,
      "same_bytes": false
    },
    "2026-11-11-audit-79-evidence.md": {
      "git_sha256": "456d227fe774cf00a886be2ab6d0d6e7a7b85b02b1bcac78d5bd5a23df8ff93f",
      "local_sha256": "82cb026ed5cc11eac9e83c9c529e64207ae65d32eb266c41faf8d3ff664df855",
      "same_text_normalized_newlines": true,
      "same_bytes": false
    },
    "2026-11-11-audit-79-source-inventory.json": {
      "git_sha256": "c1c4a661f7cb54e29e87b9202946247c152b289236b08854b5a6cc3f04965360",
      "local_sha256": "f8f554d97fbf01dc63ab90cb8a3ee52ad66d5ad74b7a6744cd2b72de3ecdb348",
      "same_text_normalized_newlines": true,
      "same_bytes": false
    }
  },
  "git_status": "",
  "source_combined_sha256": "48c5469f975df4c543b10531cc59cea6aa83e869ba53fe31a3dfb78d7355e35f"
}
```
