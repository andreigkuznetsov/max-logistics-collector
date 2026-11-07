"""Manual authentication/setup and exactly one reviewed history probe, same browser."""
import json
import os
from pathlib import Path
import time

from .access import session_gate
from .experiment import ExperimentError, _Parser
from .history_probe import workspace_path, load_probe_config, report_writer, probe
from .max_browser import BrowserAdapter, browser_session, validate_chat_url


def structure(page, expected_title):
    """No text, input values, links, clipboard, attributes with user IDs, or auth state."""
    validate_chat_url(page.url)
    result = page.evaluate('''() => {
        const descriptor = n => ({tag:n.tagName.toLowerCase(),
            classes:[...n.classList].filter(s=>/^[a-zA-Z_][a-zA-Z_0-9-]*$/.test(s)).slice(0,12),
            role:n.getAttribute('role')});
        const nodes=[...document.querySelectorAll('*')].slice(0,5000);
        const scrollers=nodes.filter(n => n.clientHeight>40 && n.clientWidth>40 &&
            n.scrollHeight>n.clientHeight+1 && n.getClientRects().length &&
            /auto|scroll/.test(getComputedStyle(n).overflowY)).slice(0,8);
        return {controls:[...document.querySelectorAll('.messageControls')].slice(0,100).map(n=>({
            node:descriptor(n),in_message_wrapper:!!n.closest('.messageWrapper'),
            children:[...n.querySelectorAll('*')].slice(0,30).map(x=>({...descriptor(x),
                icon:x.tagName.toLowerCase()==='use' && /^#[a-zA-Z0-9_-]+$/.test(x.getAttribute('href')||'')?x.getAttribute('href'):null}))})),
            scroll_containers:scrollers.map(n=>({node:descriptor(n),
            height:n.clientHeight,scroll_height:n.scrollHeight,top:n.scrollTop,
            descendants:[...new Set([...n.querySelectorAll('*')]
                .filter(x=>!['INPUT','TEXTAREA','IFRAME'].includes(x.tagName))
                .slice(0,400).map(x=>JSON.stringify(descriptor(x))))].slice(0,60).map(s=>JSON.parse(s))}))};
    }''')
    titles = page.get_by_text(expected_title, exact=True)
    result['expected_title_matches'] = titles.count()
    result['title_nodes'] = titles.evaluate_all('''nodes => nodes.slice(0,5).map(n=>{
        const chain=[];for(let i=0;n && i<4;i++,n=n.parentElement)
            chain.push({tag:n.tagName.toLowerCase(),classes:[...n.classList].slice(0,12)});
        return chain;
    })''')
    return result


def selector_counts(page,contract):
    """Validate configured structure without reading message fields or identities."""
    roots=page.locator(contract.timeline)
    if roots.count()!=1:return {'timeline_count':roots.count()}
    return roots.evaluate('''(root,c)=>({timeline_count:1,
        day_nodes:root.querySelectorAll(c.day).length,
        cards:[...root.querySelectorAll(c.message)].slice(0,100).map((n,index)=>({index,
            clock:n.querySelectorAll(c.clock).length,text:n.querySelectorAll(c.text).length,
            author:c.author===null?null:n.querySelectorAll(c.author).length,
            menu:c.menu===null?null:n.querySelectorAll(c.menu).length,
            context:c.context===null?null:n.querySelectorAll(c.context).length}))})''',
        {'day':contract.day,'message':contract.message,'clock':contract.clock,
         'text':contract.text,'author':contract.author,'menu':contract.menu_button,
         'context':contract.context_target})


def manual_session(page, root, directory, save, expected_title, *, startup_s=0,
                   command=input, emit=print, clock=time.monotonic, operation=None):
    """Input commands contain no credentials. All failures terminate; run is consumed once."""
    ready = False
    inspections = 0
    state = {'format': 1, 'stage': 'manual_login_wait', 'probe_attempts': 0,
             'manual_wait_excluded': True, 'startup_ms': max(0,int(startup_s*1000))}
    def status():
        (directory / 'session.json').write_text(json.dumps(state,indent=2),encoding='utf-8')
    status()
    save({'format':1,'kind':'history_probe_session_setup','stage':'manual_login_wait','stop':'probe_not_started'})
    emit(json.dumps({'code': 'manual_login_wait', 'directory': str(directory)}))
    while True:
        action = command().strip()
        if action == 'status':
            # Presence comparison only; no credentials or snapshots while logged out.
            try:
                config, contract, scope, offset=load_probe_config(root)
                title=page.locator(contract.chat_title)
                matched=title.count()==1 and title.is_visible() and title.inner_text()==expected_title
                emit(json.dumps({'code':'target_ready' if matched else 'manual_action_needed'}))
            except BaseException:
                emit('{"code":"manual_action_needed"}')
        elif action == 'cancel':
            state['stage']='cancelled_before_probe'; status(); return None
        if action == 'ready':
            ready=True; state['stage']='manual_setup'; status()
            emit('{"code":"manual_ready"}')
        elif action in ('inspect','validate','hover-inspect') and ready:
            if inspections >= 5:
                state['stage']='setup_inspection_limit';status()
                raise ExperimentError('setup_inspection_limit')
            inspections += 1
            state['setup_inspections']=inspections;status()
            try:
                if action=='hover-inspect':
                    if state.get('hover_inspections',0):
                        raise ExperimentError('setup_hover_limit')
                    state['hover_inspections']=1
                    # This is diagnostic input, so the session consumes a real
                    # attempt even if Run is never reached. Charge its time too.
                    state['probe_attempts']=1;status()
                    began=clock()
                    candidates=[]
                    try:
                        deadline=began+max(0,300-max(0,startup_s)-state.get('setup_action_ms',0)/1000)
                        def hover_budget():
                            left=int((deadline-clock())*1000)
                            if left<=0:raise ExperimentError('collection_deadline')
                            return min(1500,contract.timeout_ms,left)
                        if deadline<=clock():raise ExperimentError('collection_deadline')
                        validate_chat_url(page.url)
                        config,contract,scope,offset=load_probe_config(root)
                        if config['chat_title']!=expected_title:
                            raise ExperimentError('session_title_config_mismatch')
                        title=page.locator(contract.chat_title) if contract.chat_title else None
                        if title is None or title.count()!=1 or title.inner_text()!=expected_title:
                            raise ExperimentError('selected_chat_title_mismatch')
                        page.set_default_timeout(hover_budget())
                        candidates=page.locator(contract.timeline).locator(contract.message).element_handles()
                        if len(candidates)>100:raise ExperimentError('probe_card_limit')
                        selected=next((n for n in candidates if n.evaluate('''(n, selector)=>{
                            const r=n.getBoundingClientRect(),t=n.closest(selector).getBoundingClientRect();
                            return n.isConnected && r.width>0 && r.height>0 && r.top>=Math.max(0,t.top) && r.bottom<=Math.min(innerHeight,t.bottom);
                        }''',contract.timeline)),None)
                        if selected is None:raise ExperimentError('probe_no_fully_visible_card')
                        selected.hover(timeout=hover_budget())
                    finally:
                        for candidate in candidates:candidate.dispose()
                        state['setup_action_ms']=state.get('setup_action_ms',0)+max(1,int((clock()-began)*1000));status()
                snapshot=structure(page, expected_title)
                if action=='validate':
                    config,contract,scope,offset=load_probe_config(root)
                    snapshot['configured_selector_counts']=selector_counts(page,contract)
            except BaseException:
                state['stage']='setup_inspection_failed';status();raise
            (directory/f'setup-{inspections}.json').write_text(json.dumps(snapshot,indent=2),encoding='utf-8')
            emit(json.dumps(snapshot))
        elif action == 'run' and ready:
            state['probe_attempts']=1; state['stage']='config_validation'; status()
            save({'format':1,'stage':'config_validation','stop':'probe_not_completed'})
            try:
                config, contract, scope, offset = load_probe_config(root)
                if config['chat_title'] != expected_title:
                    raise ExperimentError('session_title_config_mismatch')
                state['stage']='probe'; status()
                save({'format':1,'stage':'preflight','stop':'probe_not_completed'})
                if operation is not None:
                    result=operation(page,config,contract,scope,offset)
                    state['stage']='operation_finished';status();return result
                deadline = clock() + max(0,60-startup_s)
                result=probe(BrowserAdapter(page,contract,scope,None,offset,expected_title=expected_title),
                    loading=config.get('loading'),end=config.get('end'),deadline=deadline,save=save,clock=clock)
                state['stage']='probe_body_finished'; status()
                return result
            except BaseException:
                state['stage']='stopped_preserve_files'; status()
                raise  # No second run command is accepted after any failed attempt.
        else:
            emit('{"code":"command_not_available"}')


def main(argv=None):
    parser=_Parser(description='Manual login/setup, then one history diagnostic. No credentials in stdin.',
                   allow_abbrev=False,color=False)
    parser.add_argument('--workspace',required=True)
    parser.add_argument('--browsers',required=True)
    parser.add_argument('--expected-title',required=True)
    args=parser.parse_args(argv)
    result=None
    save=None
    try:
        root=workspace_path(args.workspace)
        if os.environ.get('DEBUG') or os.environ.get('PWDEBUG'):
            raise ExperimentError('debug_logging_forbidden')
        os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(Path(args.browsers).resolve(strict=True))
        with session_gate(profile_dir=root,mode='maintenance',timeout=0):
            directory,save=report_writer(root)
            save({'format':1,'stage':'browser_open','stop':'browser_open_not_completed'})
            started=time.monotonic()
            try:
                with browser_session(root/'browser-profile','https://web.max.ru') as page:
                    startup_s=time.monotonic()-started
                    result=manual_session(page,root,directory,save,args.expected_title,startup_s=startup_s)
            except BaseException:
                if result is not None:
                    result['command_outcome']='browser_cleanup_failed';save(result)
                raise
            if result is not None:
                result['command_outcome']='browser_closed';save(result)
        print('{"code":"manual_session_closed"}')
        return 0
    except KeyboardInterrupt:
        print('{"code":"manual_session_cancelled"}')
        return 130
    except BaseException:
        print('{"code":"manual_session_stopped_preserve_files"}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
