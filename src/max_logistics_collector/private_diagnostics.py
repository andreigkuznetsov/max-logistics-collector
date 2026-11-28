"""Explicit private post-login diagnostics, never a public or credential log."""
import json
import os
from pathlib import Path
import time
import traceback
from uuid import uuid4

from .private_files import check_private


_AUTH_UI_JS='''()=>{
    const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
        return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none';};
    return [...document.querySelectorAll('input[type="tel"],input[type="password"],input[autocomplete="one-time-code"],iframe[src*="captcha"],iframe[title*="captcha" i]')].some(visible) ||
        [...document.querySelectorAll('button')].some(e=>visible(e)&&/^(Войти|Войти по номеру телефона)$/.test(e.textContent.trim()));
}'''

class PrivateDiagnostics:
    def __init__(self, directory):
        self.directory = Path(directory)
        if os.name == 'nt' and self.directory.is_absolute() and len(self.directory.drive) == 2:
            # Evidence filenames add UUIDs and stage names to the report path.
            # Bypass MAX_PATH without resolving links before the ACL check.
            self.directory = Path('\\\\?\\' + os.path.normpath(self.directory))
        check_private(self.directory)
        numbers=[int(p.stem.split('-')[-1]) for p in self.directory.glob('failure-*.txt')
                 if p.stem.split('-')[-1].isdigit()]
        self.failures=max(numbers,default=0)

    def event(self, stage, **details):
        with (self.directory/'events.jsonl').open('a',encoding='utf-8') as stream:
            stream.write(json.dumps({'monotonic':time.monotonic(),'stage':stage,**details})+'\n')

    def history_state(self, stage, page, selector, *, count_at_failure=None):
        """Fresh private evidence, independent of a pinned message handle.

        Counts/descriptors come from one synchronous DOM read. The earlier guard
        count remains separate because the UI can change between protocol calls.
        No screenshot, credential field, input value or network request.
        """
        started=time.monotonic()
        value={'stage':stage,'selector':selector,'count_at_failure':count_at_failure,
               'monotonic':started,'capture_status':'pending'}
        try:
            value.update(page.evaluate('''(selector)=>{
                const auth=('''+_AUTH_UI_JS+''')();
                if(auth)return {capture_status:'skipped_auth'};
                const attributes=n=>Object.fromEntries([...n.attributes].filter(a=>
                    ['class','role','data-testid','hidden','aria-hidden'].includes(a.name)).map(a=>[a.name,a.value]));
                const fragment=(n,limit)=>{
                    const clone=n.cloneNode(true);
                    clone.querySelectorAll('input,textarea,script,style,iframe').forEach(e=>e.remove());
                    for(const e of [clone,...clone.querySelectorAll('*')])
                        for(const a of [...e.attributes])if(!['class','role','data-testid','hidden','aria-hidden'].includes(a.name))e.removeAttribute(a.name);
                    const html=clone.outerHTML;
                    return {html:html.slice(0,limit),truncated:html.length>limit};
                };
                const describe=n=>{
                    const r=n.getBoundingClientRect(),s=getComputedStyle(n),ancestry=[];
                    for(let p=n.parentElement;p&&ancestry.length<12;p=p.parentElement){
                        const ps=getComputedStyle(p);
                        ancestry.push({tag:p.tagName,attributes:attributes(p),display:ps.display,visibility:ps.visibility});
                    }
                    return {tag:n.tagName,attributes:attributes(n),connected:n.isConnected,
                        display:s.display,visibility:s.visibility,
                        rect:{x:r.x,y:r.y,width:r.width,height:r.height},
                        in_opened_chat:!!n.closest('.openedChat'),in_aside:!!n.closest('aside'),
                        in_history:!!n.closest('.history'),message_count:n.querySelectorAll('.messageWrapper').length,
                        highlighted_count:n.querySelectorAll('.bubble.bubble--highlighted').length,
                        ancestry,dom:fragment(n,8192)};
                };
                const roots=[...document.querySelectorAll(selector)];
                return {capture_status:'captured',count:roots.length,matches:roots.map(describe),
                    global_scroll_count:document.querySelectorAll('.scrollListScrollable').length,
                    body_dom:roots.length||!document.body?null:fragment(document.body,32768),
                    regions:[...document.querySelectorAll('main,aside,.openedChat,[role="dialog"]')].map(describe)};
            }''',selector))
        except Exception as error:
            value.update(capture_status='unavailable',capture_error_type=type(error).__name__,
                         capture_error=str(error))
        value['capture_elapsed_s']=time.monotonic()-started
        path=self.directory/('history-state-'+str(uuid4())+'.json')
        write_started=time.monotonic()
        with path.open('x',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=True,indent=2);stream.flush();os.fsync(stream.fileno())
        # The event measures persistence separately; no operation deadline reset.
        self.event('history_state_saved',diagnostic_stage=stage,selector=selector,
                   capture_elapsed_s=value['capture_elapsed_s'],write_elapsed_s=time.monotonic()-write_started,
                   file=path.name)
        return value

    def clock_failure(self, *, stage, selector, raw, count, context, rule, node):
        """Persist the original parser input BEFORE auxiliary live DOM queries.

        Separate exclusive files survive the outer failure logger and browser close.
        Only the configured clock nodes are serialized, never the whole card.
        """
        numbers=[int(p.stem.split('-')[-1]) for p in self.directory.glob('clock-*.json')
                 if p.stem.split('-')[-1].isdigit()]
        path=self.directory/f'clock-{max(numbers,default=0)+1}.json'
        value={'stage':stage,'selector':selector,'match_count_at_read':count,
               'raw':raw,'raw_ascii':ascii(raw),
               'unicode_code_points':None if raw is None else [f'U+{ord(c):04X}' for c in raw],
               'context':context,'failed_rule':rule,'dom_status':'not_captured'}
        with path.open('x',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=True,indent=2);stream.flush();os.fsync(stream.fileno())
        try:
            # Native CSS query stays inside the original pinned card. A detached
            # card is reported; a replacement/neighbor is never substituted.
            value['dom']=node.evaluate('''(node,selector)=>{
                const elements=[...node.querySelectorAll(selector)];
                return {card_connected:node.isConnected,match_count_at_capture:elements.length,
                    elements:elements.slice(0,4).map(n=>{
                        const clone=n.cloneNode(true);
                        clone.querySelectorAll('input,textarea,script,style,iframe').forEach(x=>x.remove());
                        for(const x of [clone,...clone.querySelectorAll('*')])
                            for(const a of [...x.attributes])if(!['class','role','datetime'].includes(a.name))x.removeAttribute(a.name);
                        const html=clone.outerHTML;
                        return {tag:n.tagName,html:html.slice(0,8192),html_truncated:html.length>8192};
                    })};
            }''',selector)
            value['dom_status']='captured'
        except BaseException as error:
            value['dom_status']='unavailable';value['dom_error_type']=type(error).__name__
        pending=path.with_suffix('.pending')
        with pending.open('x',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=True,indent=2);stream.flush();os.fsync(stream.fileno())
        os.replace(pending,path)

    def copy_input_state(self,*args,**kwargs):
        from .copy_evidence import capture
        return capture(self,*args,**kwargs)

    def copy_state(self, stage, page, node, *, token=None, menu_button=None):
        """Bounded post-login UI evidence, private only; never masks a source error."""
        try:
            if page.evaluate(_AUTH_UI_JS):
                self.event('copy_diagnostic_skipped_auth',diagnostic_stage=stage);return
            state=node.evaluate('''(n,c)=>{
                const visible=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);
                    return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none';};
                const describe=e=>({tag:e.tagName,classes:[...e.classList],role:e.getAttribute('role'),
                    raw:e.textContent.slice(0,256),rect:(()=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};})(),
                    icons:[...e.querySelectorAll('use')].slice(0,8).map(x=>x.getAttribute('href')).filter(x=>/^#[a-z0-9_-]+$/i.test(x||''))});
                const leaves=[...document.querySelectorAll('*')].slice(0,10000).filter(e=>!e.children.length && visible(e) && /копир|ссылк/iu.test(e.textContent)).slice(0,24);
                const exact=leaves.filter(e=>e.textContent==='Скопировать ссылку на сообщение');
                return {target_connected:n.isConnected,controls:c.menu_button?[...n.querySelectorAll(c.menu_button)].map(describe):[],
                    copy_texts:leaves.map(e=>({element:describe(e),parent:e.parentElement?describe(e.parentElement):null})),
                    exact_visible_leaves:exact.length,
                    visible_actions:[...document.querySelectorAll('button,[role="menuitem"],[role="menu"]')].filter(visible).slice(0,120).map(describe)};
            }''',{'menu_button':menu_button})
            state.update({'stage':stage,'token':token,'monotonic':time.monotonic()})
            for candidate in state['copy_texts']:
                raw=candidate['element']['raw'];candidate['raw_ascii']=ascii(raw)
                candidate['unicode_code_points']=[f'U+{ord(x):04X}' for x in raw]
            self._copy_snapshot_serial=getattr(self,'_copy_snapshot_serial',0)+1
            name='copy-state-'+(token or str(self.failures))+'-'+stage+'-'+str(self._copy_snapshot_serial)+'.json'
            with (self.directory/name).open('x',encoding='utf-8') as stream:
                json.dump(state,stream,ensure_ascii=True,indent=2)
        except BaseException as error:
            try:self.event('copy_diagnostic_unavailable',diagnostic_stage=stage,error_type=type(error).__name__)
            except BaseException:pass

    def failure(self, stage, error, page=None, timeline=None, node=None):
        """Call only after manual authentication. Full exception may contain chat data."""
        self.failures+=1
        prefix=self.directory/f'failure-{self.failures}'
        with prefix.with_suffix('.txt').open('x',encoding='utf-8') as stream:
            stream.write(f'stage={stage}\n'+''.join(traceback.format_exception(error)))
        self.event('failure',failed_stage=stage,error_type=type(error).__name__)
        context={'stage':stage,'error_type':type(error).__name__}
        # Never capture a login/CAPTCHA/2FA screen, including a surviving timeline.
        if page is not None:
            try:auth=page.evaluate(_AUTH_UI_JS)
            except BaseException:auth=True
            if auth:
                context['page_screenshot']='skipped_auth'
                prefix.with_suffix('.json').write_text(json.dumps(context,indent=2),encoding='utf-8')
                return
        # Auxiliary reads must not replace the original exception.
        if page is not None and node is not None:self.copy_state('failure_'+stage,page,node)
        try:
            if timeline is not None:
                context['timeline']=timeline.evaluate('n=>({top:n.scrollTop,height:n.clientHeight,extent:n.scrollHeight})')
            if node is not None:
                context['target']=node.evaluate('''n=>{const r=n.getBoundingClientRect();
                    const x=r.left+r.width/2,y=r.top+r.height/2,hit=document.elementFromPoint(x,y);
                    return {connected:n.isConnected,top:r.top,left:r.left,width:r.width,height:r.height,
                        viewport_width:innerWidth,viewport_height:innerHeight,
                        center_hit:hit?{tag:hit.tagName,classes:[...hit.classList],inside_target:n.contains(hit)}:null};}''')
            if timeline is not None:
                timeline.screenshot(path=str(prefix.with_suffix('.png')),timeout=1000)
        except BaseException as diagnostic_error:
            context['auxiliary_error_type']=type(diagnostic_error).__name__
        if page is not None:
            try:
                page.screenshot(path=str(prefix.with_name(prefix.name+'-page').with_suffix('.png')),timeout=1000)
                context['page_screenshot']='captured'
            except BaseException as diagnostic_error:context['page_screenshot_error_type']=type(diagnostic_error).__name__
        prefix.with_suffix('.json').write_text(json.dumps(context,indent=2),encoding='utf-8')
