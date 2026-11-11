"""One bounded, no-Store-write calibration of native history quote navigation.

Only a confirmed saved reply card's own quotation button is clicked. No author
profile or composer Reply action. Source identity is not inferred from text/index.
"""
from dataclasses import replace,asdict
import argparse
import json
from pathlib import Path
import re
import subprocess
import time
from .access import session_gate
from .history_probe import _outside,load_probe_config
from .private_files import private_directory,check_private
from .private_diagnostics import _AUTH_UI_JS
from .reply_diagnostics import ReplyDiagnostics
from .reply_ui import EDITOR_JS,DEFAULT_SETTINGS,assert_empty
from .reply_author import ReplyAuthorResolver
from .reply_author_session import NoTextNavigation
from .author_enrichment import ReplyBrowserAdapter
from .max_browser import browser_session,message_key
from .storage import RequestedPeriod
from .history_reply import recheck_reply,inspect_quote,QUOTE_SELECTOR,confirm_relation
from .experiment import ExperimentError

WINDOW_JS=r"""s=>{const t=document.querySelector(s);return {
 url:location.href,focused_tag:document.activeElement?.tagName,
 cards:t?[...t.querySelectorAll('.messageWrapper')].map(n=>({
 attrs:Object.fromEntries([...n.attributes].filter(a=>a.name!=='style').map(a=>[a.name,a.value])),
 parent_attrs:Object.fromEntries([...n.parentElement.attributes].filter(a=>a.name!=='style').map(a=>[a.name,a.value])),
 animations:n.getAnimations({subtree:true}).map(a=>({name:a.animationName,target:a.effect?.target?.tagName,classes:a.effect?.target?.className})),
 own_text:n.querySelector('.bubble > .bubbleContent > .text')?.innerText,
 own_html:n.outerHTML.slice(0,14000)})):[],
 mutations:window.__historyQuoteMutations||[]};}"""

OBSERVER_JS=r"""s=>{const t=document.querySelector(s);window.__historyQuoteMutations=[];
 window.__historyQuoteObserver=new MutationObserver(ms=>{for(const m of ms){
 if(window.__historyQuoteMutations.length>=500)break;
 const n=m.target.nodeType===1?m.target:m.target.parentElement;
 window.__historyQuoteMutations.push({at:performance.now(),type:m.type,attribute:m.attributeName,
 old:m.oldValue,tag:n?.tagName,classes:n?.className,
 value:m.attributeName?n?.getAttribute(m.attributeName):null,
 html:n?.outerHTML?.slice(0,6000)});}});
 window.__historyQuoteObserver.observe(t,{subtree:true,childList:true,attributes:true,
 attributeOldValue:true,attributeFilter:['class','style','aria-selected','aria-current','id']});}"""


class AuthRequired(ExperimentError):
    pass


def require_authenticated(page):
    if page.evaluate(_AUTH_UI_JS):raise AuthRequired('manual_auth_required_no_capture')


def ensure_reviewed_source(source_sha):
    checkout=Path(__file__).resolve().parents[2]
    actual=subprocess.check_output(['git','rev-parse','HEAD'],cwd=checkout,text=True).strip()
    dirty=subprocess.check_output(['git','status','--porcelain','--','src'],cwd=checkout,text=True)
    if actual!=source_sha or dirty:raise ExperimentError('quote_probe_reviewed_source_changed')


def wait_manual_auth(page,deadline,report,save,directory):
    if report.get('manual_auth_waits',0):raise ExperimentError('manual_auth_returned_after_confirmation')
    report['manual_auth_waits']=1;report['stage_before_auth']=report['stage']
    report['stage']='manual_auth_wait';save('report.json',report)
    print(json.dumps({'manual_auth_required':True,'directory':str(directory)}),flush=True)
    waited=time.monotonic();signal=directory/'auth-ready.json'
    while not signal.exists():
        if time.monotonic()-waited>1800:raise ExperimentError('manual_auth_wait_limit')
        time.sleep(.2)
    if json.loads(signal.read_text(encoding='utf-8'))!={'user_confirmed':True}:raise ExperimentError('manual_auth_signal_invalid')
    require_authenticated(page)
    excluded=time.monotonic()-waited;report['manual_auth_wait_excluded_s']=excluded
    report['stage']=report['stage_before_auth'];save('report.json',report)
    return deadline+excluded


class QuoteProbeAdapter(ReplyBrowserAdapter):
    def _copy_key(self,node):
        require_authenticated(self.page)
        return super()._copy_key(node)


def execute(workspace,browser_root,*,source_sha,budget_s=180,mode="calibration"):
    if mode not in ("calibration","pair"):raise ExperimentError("quote_probe_mode_invalid")
    if not 30<=budget_s<=180:raise ExperimentError('quote_probe_budget_invalid')
    workspace=_outside(workspace);browser_root=_outside(browser_root)
    check_private(workspace);check_private(browser_root/'browser-profile')
    ensure_reviewed_source(source_sha)
    plan=json.loads((workspace/'plan.json').read_text(encoding='utf-8'))
    if plan['max_real_launches']!=3:raise ExperimentError('quote_probe_authorization_scope')
    config,contract,scope,offset=load_probe_config(browser_root)
    if scope.chat_id!=plan['chat_id'] or config['chat_title']!=plan['chat_title']:raise ExperimentError('quote_probe_scope_changed')
    fields=('message','day','text','clock','author','menu_button','chat_title','context_target','context_media')
    contract=replace(contract,**{f:re.sub(r'\.svelte-[A-Za-z0-9_-]+','',getattr(contract,f)) for f in fields if getattr(contract,f) is not None},timeline='.history .scrollListScrollable')
    key=message_key(plan['reply_url'],contract.link_pattern,scope)
    with session_gate(profile_dir=browser_root,mode='maintenance',timeout=0):
        attempts=workspace/'attempts';check_private(attempts)
        number=len(list(attempts.glob('[0-9][0-9][0-9]')))+1
        if number>3:raise ExperimentError('quote_probe_real_launch_budget_exhausted')
        directory=attempts/f'{number:03d}';private_directory(directory,exclusive=True)
        def save(name,value):
            (directory/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        diag=ReplyDiagnostics(directory)
        report={'source_sha':source_sha,'number':number,'stage':'opening','status':'running','budget_s':budget_s,
                'scroll_limit':4,'quote_click_limit':2 if mode=='pair' else 1,'mode':mode,'store_writes':False,'pairs_confirmed':0,'browser_closed':False,'diagnostic_capture_s':0}
        save('report.json',report);start=time.monotonic();deadline=start+budget_s
        try:
          with browser_session(browser_root/'browser-profile','https://web.max.ru',deadline=deadline) as page:
            try:
                if page.evaluate(_AUTH_UI_JS):deadline=wait_manual_auth(page,deadline,report,save,directory)
                require_authenticated(page)
                assert_empty(page.evaluate(EDITOR_JS,DEFAULT_SETTINGS),configured=bool(page.evaluate(EDITOR_JS,DEFAULT_SETTINGS)['global_editor_count']))
                adapter=QuoteProbeAdapter(page,contract,scope,RequestedPeriod(plan['requested_from'],plan['requested_to']),offset,
                    expected_title=plan['chat_title'],deadline=deadline,scroll_limit=4,diagnostics=diag)
                report['stage']='navigation';save('report.json',report)
                nav=NoTextNavigation(adapter,deadline=min(deadline,time.monotonic()+60),save=lambda v:save('navigation.json',v),initial_transitions=1)
                try:nav.open(plan['reply_url'])
                except ExperimentError as error:
                    if str(error)!='manual_auth_required':raise
                    deadline=wait_manual_auth(page,deadline,report,save,directory)
                    adapter.deadline=deadline
                    nav=NoTextNavigation(adapter,deadline=min(deadline,time.monotonic()+60),save=lambda v:save('navigation-after-auth.json',v),initial_transitions=0)
                    nav.open(plan['reply_url'])
                adapter.deadline=deadline
                if mode=='pair':
                    from .message_register import message_link
                    readings=[]
                    for read in (1,2):
                        report['stage']=f'confirm_pair_{read}';save('report.json',report)
                        if read>1:
                            nav=NoTextNavigation(adapter,deadline=min(deadline,time.monotonic()+60),
                                save=lambda v:save(f'navigation-read-{read}.json',v),initial_transitions=0)
                            nav.open(plan['reply_url']);adapter.deadline=deadline
                        result=confirm_relation(adapter,key,plan['reply_text'],guard=lambda:require_authenticated(page),
                            save=lambda name,value:save(f'read-{read}-{name}',value))
                        if result['state']!='confirmed':raise ExperimentError('reply_relation_not_confirmed')
                        readings.append({'reply':asdict(key),'source':asdict(result['source']),
                                         'reply_url':message_link(key),'source_url':message_link(result['source'])})
                        save('pairs.json',readings)
                    if readings[0]!=readings[1]:raise ExperimentError('reply_relation_repeat_mismatch')
                    report.update(status='pair_confirmed_twice',stage='finished',pairs_confirmed=1,reads=2)
                else:
                    resolver=ReplyAuthorResolver(adapter,save=save)
                    report['stage']='confirm_reply';save('report.json',report)
                    node=resolver.find(key,plan['reply_text'])
                    try:
                        if adapter._copy_key(node)!=key:raise ExperimentError('quote_reply_identity_changed')
                        require_authenticated(page);resolver.safe();evidence=inspect_quote(node);save('quote-before.json',evidence)
                        if evidence['state']!='quote_present':raise ExperimentError('quote_not_unique_or_absent')
                        buttons=node.query_selector_all(QUOTE_SELECTOR)
                        try:
                            if len(buttons)!=1:raise ExperimentError('quote_button_not_unique')
                            require_authenticated(page)
                            captured=time.monotonic()
                            save('window-before.json',page.evaluate(WINDOW_JS,contract.timeline))
                            report['diagnostic_capture_s']+=time.monotonic()-captured
                            page.evaluate(OBSERVER_JS,contract.timeline)
                            report['stage']='native_quote_click';save('report.json',report)
                            # One native input, no repeat after an unknown click outcome.
                            if not node.evaluate('n=>n.isConnected') or resolver.text(node)!=plan['reply_text']:
                                raise ExperimentError('quote_reply_target_changed_before_input')
                            require_authenticated(page);resolver.safe()
                            recheck_reply(resolver,node,key,plan['reply_text'],evidence)
                            # Recheck safety after the last native key copy.
                            require_authenticated(page);resolver.safe()
                            buttons[0].click(timeout=adapter._budget())
                        finally:
                            for button in buttons:button.dispose()
                    finally:node.dispose()
                    report['stage']='observe_navigation';save('report.json',report)
                    for index,delay in enumerate((0,100,400,800),1):
                        adapter._budget()
                        if delay:page.wait_for_timeout(min(delay,adapter._budget()))
                        require_authenticated(page);resolver.safe()
                        captured=time.monotonic()
                        save(f'window-after-{index}.json',page.evaluate(WINDOW_JS,contract.timeline))
                        if index in (1,4):
                            require_authenticated(page)
                            html=page.locator(contract.timeline).evaluate('n=>n.outerHTML')
                            (directory/f'page-after-{index}.html').write_text(html,encoding='utf-8')
                            require_authenticated(page)
                            page.screenshot(path=str(directory/f'page-after-{index}.png'),timeout=adapter._budget(),mask=[page.locator('input,iframe')])
                        report['diagnostic_capture_s']+=time.monotonic()-captured
                    page.evaluate('()=>window.__historyQuoteObserver?.disconnect()')
                    report.update(status='observed_only',stage='finished',reply_id=key.source_message_id,
                        limitation='source_identity_not_confirmed_by_this_calibration')
            except AuthRequired:
                # No screenshot/HTML while authentication is displayed. Native
                # quote outcome is not replayed after the manual interruption.
                page.evaluate('()=>window.__historyQuoteObserver?.disconnect()')
                deadline=wait_manual_auth(page,deadline,report,save,directory)
                report.update(status='not_checked',reason='auth_interrupted_quote_navigation',stage='finished')
            except BaseException as error:
                if page.evaluate(_AUTH_UI_JS):
                    diag.failure(report['stage'],error)  # Call log only; no auth DOM/image.
                    deadline=wait_manual_auth(page,deadline,report,save,directory)
                    report.update(status='not_checked',reason='auth_interrupted_input_outcome_unconfirmed',stage='finished')
                else:
                    diag.failure(report['stage'],error,page=page);raise
          report['browser_closed']=True
        except BaseException as error:
            try:report['browser_closed']=page.is_closed()
            except (NameError,AttributeError):pass
            report.update(status='stopped',error_type=type(error).__name__,error=str(error))
            diag.failure(report['stage'],error)
            raise
        finally:
            report['elapsed_s']=time.monotonic()-start;save('report.json',report)
    return directory,report


def main(argv=None):
    from .experiment import _Parser
    parser=_Parser(allow_abbrev=False)
    parser.add_argument('--workspace',type=Path,required=True);parser.add_argument('--browser-root',type=Path,required=True)
    parser.add_argument('--source-sha',required=True)
    parser.add_argument('--mode',choices=('calibration','pair'),default='calibration')
    try:
        args=parser.parse_args(argv)
        if __import__('os').environ.get('DEBUG') or __import__('os').environ.get('PWDEBUG'):raise ExperimentError('debug_logging_forbidden')
        directory,report=execute(args.workspace,args.browser_root,source_sha=args.source_sha,mode=args.mode)
        print(json.dumps({'status':report['status'],'attempt':report['number']}));return 0
    except (Exception,KeyboardInterrupt,BaseExceptionGroup):
        print(json.dumps({'status':'stopped','code':'history_quote_probe_stopped'}));return 1


if __name__=='__main__':raise SystemExit(main())
