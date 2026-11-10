"""Offline exact-runtime probe. No Store/profile/browser_session or MAX requests.

Run in a child process with PYTHONPATH=<archived runtime>/src and existing
Playwright binaries. --source must contain the unmodified historical src and
the anonymized reply-author-page.html / reply-author-config.json fixtures.
data-key is only the fixture's native clipboard oracle, never runtime identity.
"""
from dataclasses import asdict, replace
from datetime import datetime, UTC
from hashlib import sha256
from pathlib import Path
import argparse
import inspect
import json
import time

from playwright.sync_api import sync_playwright
from max_logistics_collector import max_browser, reply_author
from max_logistics_collector.max_browser import BrowserAdapter, DomContract, parse_offset
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.storage import MessageKey, RunScope, RequestedPeriod, MessageTimeReading
from max_logistics_collector.private_files import private_directory

parser = argparse.ArgumentParser()
parser.add_argument('--source', type=Path, required=True)
parser.add_argument('--sha', required=True)
parser.add_argument('--out', type=Path, required=True)
parser.add_argument('--cases', nargs='+', required=True)
args = parser.parse_args()
source = args.source.resolve(strict=True)
for module in (max_browser, reply_author):
    assert Path(module.__file__).resolve().is_relative_to(source/'src'), module.__file__
source_proof=json.loads((source/'source-proof.json').read_text())
assert source_proof['sha'] == args.sha
for file,expected in source_proof['files'].items():
    assert sha256((source/file).read_bytes()).hexdigest()==expected,file
SCOPE = RunScope('max', 'max_link', 'TEST-CHAT')
KEY = MessageKey('max', 'max_link', 'TEST-CHAT', 'A')
COPY = "await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+key);menu.remove();"
raw = (source/'tests/reply-author-page.html').read_text(encoding='utf8')
base_contract = DomContract(**json.loads((source/'tests/reply-author-config.json').read_text())['contract'])
results = []
with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    try:
        for case in args.cases:
            output = {'case':case, 'runtime_sha':args.sha}
            phase = 2 if case in ('panel_text_last', 'panel_empty_last') else 1
            html = raw
            assert html.count(COPY) == 1
            change = 'copy' not in case and 'before_menu' not in case
            html = html.replace(COPY, """
              await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+key);
              window.copyCalls=(window.copyCalls||0)+1;
              if(%s && copyCalls===%s){
                window.rebound=true;card.dataset.key='B';
                const h=card.querySelector('.bubble > .bubbleContent > .header .name');
                if(h)h.textContent='Bob';
              }
              menu.remove();
            """ % ('true' if change else 'false', phase))
            # The media-only Reply preview uses the same observed composer shape.
            html = html.replace("card.querySelector('.bubble > .bubbleContent > .text').textContent;",
                "(card.querySelector('.bubble > .bubbleContent > .text')?.textContent ?? '1 фото');")
            if case == 'panel_empty_last':
                # The saved successful causal path retains the composer root;
                # the old generic fixture deliberately replaces it on close.
                assert html.count('root.replaceWith(fresh);') == 1
                html=html.replace('root.replaceWith(fresh);','root.innerHTML=fresh.innerHTML;')
            context = browser.new_context(permissions=['clipboard-read','clipboard-write'])
            requests = []
            def intercept(route):
                requests.append(route.request.url)
                route.fulfill(body=html, content_type='text/html')
            context.route('**/*', intercept)
            page = context.new_page()
            began = time.monotonic()
            try:
                page.goto('https://web.max.ru/')
                page.locator('.history .scrollListScrollable').evaluate('n=>n.scrollTop=0')
                page.locator('[data-key=B]').wait_for()
                page.locator('[data-key=B], [data-key=C]').evaluate_all('ns=>ns.forEach(n=>n.remove())')
                page.locator('[data-key=A]').evaluate('n=>window.originalCard=n')
                if case.startswith('panel'):
                    page.locator('[data-key=A] > .bubble > .bubbleContent > .header').evaluate('n=>n.remove()')
                text = 'SAME BODY'
                if case == 'panel_empty_last' or 'history_empty' in case:
                    text = None
                    page.locator('[data-key=A] > .bubble > .bubbleContent > .text').evaluate('n=>n.remove()')
                    page.locator('[data-key=A] > .bubble > .bubbleContent').evaluate('''n=>n.insertAdjacentHTML('beforeend',
                      '<div class="media"><div class="grid" aria-label="Прикрепленные фото"><button class="tile"><img alt="" src="data:,"></button></div></div>')''')
                page.evaluate('''()=>{window.native=[];window.outsideClicks=0;
                  for(const type of ['pointerdown','click'])document.addEventListener(type,e=>{
                    window.native.push({event:type,trusted:e.isTrusted,inside:originalCard.contains(e.target)});
                  },true);
                }''')
                if 'before_menu' in case:
                    page.evaluate('''()=>document.addEventListener('pointerdown',e=>{
                      if(!window.rebound&&originalCard.contains(e.target)&&e.target.closest('.messageControls button')){
                        window.rebound=true;originalCard.dataset.key='B';
                        originalCard.querySelector('.header .name').textContent='Bob';
                      }
                    },true)''')
                # Historical full-history/enrichment launchers set author=None:
                # HistoryAdapter owns its direct-header extraction.
                contract = replace(base_contract, calendar_year=2030, author=None)
                logs = {}
                def save(name,value):logs[name] = value
                if case.startswith('history'):
                    from max_logistics_collector.full_history import HistoryAdapter, HistoryDiagnostics
                    diag_path = args.out.parent/(args.out.stem+'-'+case+'-diagnostics')
                    private_directory(diag_path,exclusive=True)
                    diagnostics = HistoryDiagnostics(diag_path)
                    adapter = HistoryAdapter(page,contract,SCOPE,RequestedPeriod('2030-01-02T00:00:00+03:00','2030-01-03T00:00:00+03:00'),
                        parse_offset('+03:00'),expected_title='TEST CHAT',deadline=time.monotonic()+12,
                        clock=lambda:datetime(2030,1,3,tzinfo=UTC),scroll_limit=4,quiet_limit=1,
                        diagnostics=diagnostics,recovery_enabled=True)
                    if 'frontier' in case:
                        values = adapter.load_older_frontier(1,KEY)
                    else:
                        options = {'prepare_newest':False} if 'prepare_newest' in inspect.signature(adapter.read_pass).parameters else {}
                        values = adapter.read_pass(1,**options)
                    value = next(values)
                    output['accepted'] = {'key':asdict(value.key),'author':asdict(value.author) if value.author else None}
                    values.close()
                elif 'copy' in case:
                    page.evaluate('''()=>{
                      const outer=document.createElement('div');outer.className='messageControls';
                      outer.innerHTML='<button id="outside"><svg><use href="#icon_dots_vertical_mini"></use></svg></button>';
                      originalCard.parentElement.prepend(outer);
                      outer.querySelector('button').onclick=e=>{e.stopPropagation();outsideClicks++;
                        const copy=document.createElement('button');copy.textContent='Скопировать ссылку на сообщение';
                        copy.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/B');copy.remove();};
                        document.body.append(copy);};
                    }''')
                    if case == 'copy_css_absent':
                        page.locator('[data-key=A] .messageControls').evaluate('n=>n.remove()')
                        output['local_css_matches'] = page.locator('[data-key=A]').locator(contract.menu_button).count()
                        output['global_css_matches'] = page.locator(contract.menu_button).count()
                        adapter = BrowserAdapter(page,contract,SCOPE,None,parse_offset('+03:00'),
                            expected_title='TEST CHAT',deadline=time.monotonic()+8,scroll_limit=2)
                        node=page.locator('[data-key=A]').element_handle()
                        try:output['returned_full_key']=asdict(adapter._copy_key(node))
                        finally:node.dispose()
                    else:
                        if case == 'copy_xpath_control':contract=replace(contract,menu_button='xpath=../div[@class="messageControls"]/button')
                        adapter = BrowserAdapter(page,contract,SCOPE,None,parse_offset('+03:00'),
                            expected_title='TEST CHAT',deadline=time.monotonic()+8,scroll_limit=2)
                        node=page.locator('[data-key=A]').element_handle()
                        try:output['returned_full_key']=asdict(adapter._copy_key(node))
                        finally:node.dispose()
                else:
                    from max_logistics_collector.full_history import HistoryAdapter, HistoryDiagnostics
                    diag_path = args.out.parent/(args.out.stem+'-'+case+'-diagnostics');private_directory(diag_path,exclusive=True)
                    adapter = HistoryAdapter(page,contract,SCOPE,None,parse_offset('+03:00'),
                        expected_title='TEST CHAT',deadline=time.monotonic()+12,
                        clock=lambda:datetime(2030,1,3,tzinfo=UTC),scroll_limit=2,
                        diagnostics=HistoryDiagnostics(diag_path),recovery_enabled=True)
                    resolver = ReplyAuthorResolver(adapter,save=save)
                    options = {}
                    if 'expected_time' in inspect.signature(resolver.resolve).parameters:
                        options['expected_time']=MessageTimeReading('09:01','2030-01-02T09:01','minute','+03:00')
                    value = resolver.resolve(KEY,text,**options)
                    output['accepted_author'] = asdict(value.author) if value.author else None
                    output['unknown_reason'] = value.unknown_reason
            except Exception as error:
                output['error']={'type':type(error).__name__,'message':str(error)}
            finally:
                output.update(page.evaluate('''()=>({rebound:window.rebound||false,
                  same_connected_node:originalCard.isConnected,current_oracle_key:originalCard.dataset.key,
                  copy_calls:window.copyCalls||0,native:window.native||[],outside_clicks:outsideClicks,
                  panels:document.querySelectorAll('[data-testid=composer] .action').length})'''))
                output['all_requests_locally_fulfilled']=True
                output['elapsed_s']=time.monotonic()-began
                output['logs']=logs
                results.append(output)
                context.close()
    finally:browser.close()
args.out.write_text(json.dumps({'source_sha':args.sha,'imported_from':str(Path(reply_author.__file__).resolve()),
    'module_sha256':sha256(Path(reply_author.__file__).read_bytes()).hexdigest(),
    'cases':results},ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps([{k:v for k,v in x.items() if k not in ['logs','native']} for x in results],ensure_ascii=False))
