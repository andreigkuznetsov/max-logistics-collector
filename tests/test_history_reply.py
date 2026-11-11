"""Real-shape sanitized fixtures plus additional synthetic state changes."""
from pathlib import Path
import pytest
from max_logistics_collector.history_reply import inspect_quote,QUOTE_SELECTOR

# The synthetic transport and the saved Store observations share these inputs.
# REPLY/SOURCE share a minute; only their fresh full links establish identity.
SCENARIO_DAY='2026-11-01'
SCENARIO_MESSAGES=(('REPLY','Reply own body','09:01'),
                   ('SOURCE','Forwarded own body','09:01'),
                   ('DUPLICATE','Reply own body','09:00'))

@pytest.fixture
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page();page.route('**/*',lambda route:route.abort())
        page.set_content((Path(__file__).parent/'fixtures'/'history_reply_quote.html').read_text(encoding='utf-8'))
        yield page
        browser.close()


def test_real_shape_quote_is_not_composer_reply_or_forward(page):
    cards=page.locator('.history .messageWrapper')
    assert cards.count()==3
    evidence=inspect_quote(cards.nth(0))
    assert evidence['state']=='quote_present' and evidence['quote_count']==1
    assert evidence['quote_author_count']==1 and evidence['quote_text_count']==1
    assert evidence['quote_text']=='Quoted original body' and evidence['quote_author']=='Quoted author'
    assert evidence['links']==[] and set(evidence['attributes'])=={'class','data-author-color'}
    assert cards.nth(0).locator('.bubble > .bubbleContent > .text').inner_text()=='Reply own body'
    assert inspect_quote(cards.nth(1))['state']=='no_quote_checked'
    assert inspect_quote(cards.nth(1))['reason']=='forward_header_not_reply'
    assert inspect_quote(cards.nth(2))['state']=='no_quote_checked'


def test_duplicate_quotes_are_unresolved_not_first_match(page):
    card=page.locator('.history .messageWrapper').first
    card.locator('.link').evaluate('n=>n.parentElement.append(n.cloneNode(true))')
    result=inspect_quote(card)
    assert result['state']=='unresolved' and result['quote_count']==2
    assert len(result['matches'])==2


def test_unknown_link_layout_is_not_absence(page):
    card=page.locator('.history .messageWrapper').first
    card.locator('.link').evaluate('n=>n.innerHTML="<a>Unknown structure</a>"')
    result=inspect_quote(card)
    assert result['state']=='unresolved' and result['quote_count']==0


def test_unresolved_quote_fields_report_exact_counts(page):
    card=page.locator('.history .messageWrapper').first
    card.locator('.link > button.mark > .text').evaluate('n=>n.remove()')
    result=inspect_quote(card)
    assert result['state']=='unresolved' and result['reason']=='quote_fields_not_unique'
    assert result['quote_author_count']==1 and result['quote_text_count']==0


@pytest.fixture
def scenario(tmp_path,monkeypatch):
    import json
    from dataclasses import asdict
    from contextlib import contextmanager
    from max_logistics_collector import history_reply_probe as probe
    from max_logistics_collector.private_files import private_directory
    from playwright.sync_api import sync_playwright
    workspace=tmp_path/'diagnostic';browser_root=tmp_path/'synthetic-browser'
    for path in (workspace,browser_root):private_directory(path,exclusive=True)
    private_directory(workspace/'attempts',exclusive=True)
    private_directory(browser_root/'browser-profile',exclusive=True)
    contract=json.loads((Path(__file__).parent/'reply-author-config.json').read_text())['contract']
    (browser_root/'dom-contract.json').write_text(json.dumps({'format':1,**contract}))
    (browser_root/'config.json').write_text(json.dumps({'chat_url':'https://web.max.ru','chat_id':'TEST-CHAT','chat_title':'TEST CHAT',
       'dom_contract':str((browser_root/'dom-contract.json').absolute()),'ui_offset':'+03:00'}))
    (workspace/'plan.json').write_text(json.dumps({'max_real_launches':3,'chat_id':'TEST-CHAT','chat_title':'TEST CHAT',
      'reply_url':'https://max.ru/c/TEST-CHAT/REPLY','reply_text':'Reply own body',
      'requested_from':'2026-10-30T00:00:00+03:00','requested_to':'2026-11-03T00:00:00+03:00'}))
    html=(Path(__file__).parent/'fixtures'/'history_reply_quote.html').read_text(encoding='utf-8')
    html=html.replace('<div class="action">','<div style="display:none" class="action">')
    html='<style>.history .scrollListScrollable{height:600px;overflow:auto}.messageWrapper{min-height:100px}svg{width:15px;height:15px}</style><span class="title"><span class="name"><span class="text">TEST CHAT</span></span></span>'+html
    html+=r"""<script>
    const cards=[...document.querySelectorAll('.history .messageWrapper')];
    const entries=SCENARIO_ENTRIES,keys=entries.map(row=>row[0]);
    const day=document.createElement('div');day.className='day';day.textContent=SCENARIO_DATE;
    document.querySelector('.history .scrollListContent').prepend(day);
    cards.forEach((c,i)=>{
      // Saved MAX own-clock shape, with synthetic values from the Store seed.
      const body=c.querySelector('.bubbleContent'),meta=document.createElement('span');meta.className='meta';
      meta.innerHTML='<div class="meta meta--text"><span class="text"></span></div>';
      meta.querySelector('.text').textContent=entries[i][2];body.append(meta);
      body.querySelector(':scope > .text').textContent=entries[i][1];
      c.dataset.key=keys[i];const controls=document.createElement('div');controls.className='messageControls';
      controls.innerHTML='<button><svg><use href="#icon_dots_vertical_mini"></use></svg></button>';c.prepend(controls);
      controls.querySelector('button').onclick=()=>{
       window.menuClicks=(window.menuClicks||0)+1;
       const menu=document.createElement('div');const button=document.createElement('button');button.textContent='Скопировать ссылку на сообщение';
       button.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+keys[i]);menu.remove()};menu.append(button);document.body.append(menu);
      };
    });
    document.querySelector('.history .link > button.mark').onclick=()=>{
      window.quoteClicks=(window.quoteClicks||0)+1;cards[1].classList.add('message--highlighted');cards[1].querySelector('.bubble').classList.add('bubble--highlighted');setTimeout(()=>{cards[1].classList.remove('message--highlighted');cards[1].querySelector('.bubble').classList.remove('bubble--highlighted')},1100);
    };
    </script>""".replace('SCENARIO_ENTRIES',json.dumps(SCENARIO_MESSAGES)).replace('SCENARIO_DATE',json.dumps(SCENARIO_DAY))
    state={}
    @contextmanager
    def synthetic_browser(profile,url,deadline=None):
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True)
            context=browser.new_context(permissions=['clipboard-read','clipboard-write'])
            context.route('**/*',lambda r:r.fulfill(body=html,content_type='text/html; charset=utf-8'))
            if state.get('ambiguous_target'):
                context.add_init_script("document.addEventListener('DOMContentLoaded',()=>{const n=document.querySelector('.history .link > button.mark');const old=n.onclick;n.onclick=()=>{old();document.querySelectorAll('.history .messageWrapper')[2].querySelector('.bubble').classList.add('bubble--highlighted');};});")
            if state.get('auth_after_quote'):
                context.add_init_script("document.addEventListener('DOMContentLoaded',()=>{const n=document.querySelector('.history .link > button.mark');const old=n.onclick;n.onclick=()=>{old();const x=document.createElement('input');x.type='password';x.id='synthetic-auth';document.body.append(x);};});")
            if state.get('draft_on_navigation'):
                context.add_init_script("document.addEventListener('DOMContentLoaded',()=>{if(location.pathname.startsWith('/c/'))document.querySelector('[data-lexical-editor]').textContent='USER DRAFT';});")
            if state.get('missing_target'):
                context.add_init_script("document.addEventListener('DOMContentLoaded',()=>{document.querySelector('.history .link > button.mark').onclick=()=>{window.quoteClicks=(window.quoteClicks||0)+1;};});")
            if state.get('missing_lookup_field'):
                selector=contract[state['missing_lookup_field']]
                context.add_init_script("document.addEventListener('DOMContentLoaded',()=>{document.querySelectorAll(SELECTOR).forEach(n=>n.remove());});".replace('SELECTOR',json.dumps(selector)))
            if state.get('replace_source_on_menu'):
                context.add_init_script("document.addEventListener('DOMContentLoaded',()=>{const source=document.querySelectorAll('.history .messageWrapper')[1],b=source.querySelector('.messageControls button'),old=b.onclick;b.onclick=()=>{old();if(document.querySelector('.bubble--highlighted')){source.replaceWith(source.cloneNode(true));window.sourceReplaced=true;}};});")
            if state.get('media_controls_without_menu'):
                context.add_init_script("""document.addEventListener('DOMContentLoaded',()=>{
                  const card=document.querySelector('.history .messageWrapper'),body=card.querySelector('.bubbleContent');
                  const media=document.createElement('div');media.className='media';media.innerHTML='<div class="grid"><button class="tile"><div class="image-placeholder"><img alt=""/></div></button></div>';body.prepend(media);
                  card.querySelector('.messageControls button').onclick=()=>{window.menuClicks=(window.menuClicks||0)+1;};
                  body.querySelector(':scope > .text').addEventListener('contextmenu',e=>{
                    e.preventDefault();window.captionContextClicks=(window.captionContextClicks||0)+1;
                    const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
                    b.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/REPLY');b.remove()};document.body.append(b);
                  });
                });""")
            if state.get('nested_media'):
                context.add_init_script("document.addEventListener('DOMContentLoaded',()=>{const m=document.createElement('div');m.className='media';document.querySelector('.history .link > button.mark > .text').append(m);});")
            if state.get('source_caption_failure'):
                context.add_init_script("""document.addEventListener('DOMContentLoaded',()=>{
                  const card=document.querySelectorAll('.history .messageWrapper')[1],body=card.querySelector('.bubbleContent'),text=body.querySelector(':scope > .text');
                  const media=document.createElement('div');media.className='media';body.prepend(media);
                  const mode=MODE;
                  if(mode==='missing')text.remove();
                  if(mode==='ambiguous')body.append(text.cloneNode(true));
                  if(mode==='replaced')text.addEventListener('contextmenu',e=>{e.preventDefault();card.replaceWith(card.cloneNode(true));window.sourceReplaced=true;});
                });""".replace('MODE',json.dumps(state['source_caption_failure'])))
            if state.get('late_quote_state'):
                # Audit #79: only the local UI copy handler changes. Real
                # adapter/recheck/guards/native quote input stay unpatched.
                context.add_init_script("""document.addEventListener('DOMContentLoaded',()=>{
                  const trigger=document.querySelector('.history .messageWrapper .messageControls button'),open=trigger.onclick;
                  trigger.onclick=()=>{
                    open();
                    const button=[...document.querySelectorAll('button')].find(n=>n.textContent==='Скопировать ссылку на сообщение');
                    const copy=button.onclick;
                    button.onclick=async()=>{
                      await copy();window.replyCopies=(window.replyCopies||0)+1;
                      if(window.replyCopies===COPY_NUMBER){
                        window.lateStateApplied=true;
                        if(STATE==='draft')document.querySelector('[data-lexical-editor]').textContent='USER DRAFT';
                        if(STATE==='auth'){const input=document.createElement('input');input.type='password';input.id='late-auth';document.body.append(input);}
                        if(STATE==='chat')document.querySelector('span.title .name .text').textContent='OTHER CHAT';
                      }
                    };
                  };
                });""".replace('COPY_NUMBER',str(state['late_copy_number'])).replace('STATE',json.dumps(state['late_quote_state'])))
            page=context.new_page();page.goto('https://web.max.ru')
            state['page']=page
            if state.get('draft'):page.locator('[data-lexical-editor]').evaluate('n=>n.textContent="USER DRAFT"')
            try:yield page
            finally:
                state['late_state_applied']=page.evaluate('()=>!!window.lateStateApplied')
                state['reply_copies']=page.evaluate('()=>window.replyCopies||0')
                state['late_auth_present']=page.locator('#late-auth').count()==1
                state['quote_clicks']=page.evaluate('()=>window.quoteClicks||0')
                state['draft_after']=page.locator('[data-lexical-editor]').text_content()
                state['menu_clicks']=page.evaluate('()=>window.menuClicks||0')
                state['source_replaced']=page.evaluate('()=>!!window.sourceReplaced')
                state['caption_context_clicks']=page.evaluate('()=>window.captionContextClicks||0')
                context.close();browser.close();state['closed']=True
    monkeypatch.setattr(probe,'browser_session',synthetic_browser)
    monkeypatch.setattr(probe,'ensure_reviewed_source',lambda sha:None)
    # The actual execute path still verifies git SHA, config, private roots,
    # native clipboard/menu and exact saved reply key. Only transport is local.
    sha=probe.subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    return probe,workspace,browser_root,sha,state


def test_full_local_calibration_native_copy_quote_and_close(scenario):
    probe,workspace,browser,sha,state=scenario
    directory,report=probe.execute(workspace,browser,source_sha=sha,budget_s=30)
    assert report['status']=='observed_only' and report['pairs_confirmed']==0
    assert report['reply_id']=='REPLY' and report['browser_closed']
    assert state['quote_clicks']==1 and state['closed'] and not state['draft_after']
    assert (directory/'window-before.json').exists() and (directory/'window-after-4.json').exists()
    assert not list(workspace.rglob('*.sqlite3'))


def test_user_draft_stops_calibration_without_click_or_clear(scenario):
    probe,workspace,browser,sha,state=scenario
    state['draft']=True
    with pytest.raises(RuntimeError,match='user_editor_content_present'):
        probe.execute(workspace,browser,source_sha=sha,budget_s=30)
    assert state['quote_clicks']==0 and state['closed'] and state['draft_after']=='USER DRAFT'


def test_auth_after_quote_is_not_captured_and_not_replayed(scenario,monkeypatch):
    probe,workspace,browser,sha,state=scenario
    state['auth_after_quote']=True
    waited=[]
    def manual(page,deadline,report,save,directory):
        assert page.locator('input[type=password]').is_visible()
        assert not list(directory.glob('page-after-*'))
        assert not list(directory.glob('window-after-*'))
        waited.append(True)
        page.locator('input[type=password]').evaluate('n=>n.remove()')
        return deadline
    monkeypatch.setattr(probe,'wait_manual_auth',manual)
    directory,report=probe.execute(workspace,browser,source_sha=sha,budget_s=30)
    assert waited==[True] and state['quote_clicks']==1 and state['closed']
    assert report['status']=='not_checked' and report['reason']=='auth_interrupted_quote_navigation'
    assert not list(directory.glob('page-after-*')) and not list(directory.glob('window-after-*'))


def test_dirty_source_guard_refuses_even_same_head(monkeypatch):
    from max_logistics_collector import history_reply_probe as probe
    calls=[]
    def output(command,**kwargs):
        calls.append(command)
        return 'frozen-head\n' if command[1]=='rev-parse' else ' M src/module.py\n'
    monkeypatch.setattr(probe.subprocess,'check_output',output)
    with pytest.raises(probe.ExperimentError,match='reviewed_source_changed'):probe.ensure_reviewed_source('frozen-head')
    assert len(calls)==2


def test_minimal_pair_twice_uses_own_fresh_target_link(scenario):
    import json
    probe,workspace,browser,sha,state=scenario
    directory,report=probe.execute(workspace,browser,source_sha=sha,budget_s=30,mode='pair')
    assert report['status']=='pair_confirmed_twice' and report['pairs_confirmed']==1 and report['reads']==2
    pairs=json.loads((directory/'pairs.json').read_text(encoding='utf-8'))
    assert len(pairs)==2 and pairs[0]==pairs[1]
    assert pairs[0]['reply']['source_message_id']=='REPLY'
    assert pairs[0]['source']['source_message_id']=='SOURCE'
    assert pairs[0]['source_url']=='https://max.ru/c/TEST-CHAT/SOURCE'
    assert state['quote_clicks']==1 and state['closed'] and not state['draft_after']


def test_ambiguous_navigation_target_aborts_without_guess(scenario):
    probe,workspace,browser,sha,state=scenario
    state['ambiguous_target']=True
    with pytest.raises(probe.ExperimentError,match='reply_navigation_target_not_unique'):
        probe.execute(workspace,browser,source_sha=sha,budget_s=30,mode='pair')
    assert state['closed']
    assert not list(workspace.rglob('pairs.json'))


@pytest.fixture
def stored_scenario(scenario,monkeypatch):
    import json
    from datetime import datetime,UTC
    from max_logistics_collector import reply_session as session
    from max_logistics_collector.storage import open_store,RunScope,MessageKey,MessageObservation,TextReading,AuthorReading,MessageTimeReading
    from max_logistics_collector.managed import bootstrap_store,managed_open
    from max_logistics_collector.period_trial import snapshot
    probe,workspace,browser,sha,state=scenario
    keys=[MessageKey('max','max_link','TEST-CHAT',row[0]) for row in SCENARIO_MESSAGES]
    db=workspace/'messages.sqlite3'
    with open_store(db,create=True) as store:
        run=store.start_run(RunScope('max','max_link','TEST-CHAT'),'browser')
        for i,(key,(_,text,clock)) in enumerate(zip(keys,SCENARIO_MESSAGES)):
            store.observe(run,str(i),MessageObservation(key,datetime(2026,11,8,tzinfo=UTC),TextReading('complete',text),AuthorReading('Test author','message_header'),MessageTimeReading(clock,f'{SCENARIO_DAY}T{clock}','minute',None)))
        store.finish_run(run,'succeeded');baseline=snapshot(store,[run])
    sid=bootstrap_store(db,profile_dir=workspace/'control').storage_id
    with managed_open(sid,profile_dir=workspace/'control') as store:
        store.enable_reply_authors(workspace/'v1.sqlite3');store.enable_terminal_catalog(workspace/'v2.sqlite3')
    config=json.loads((browser/'config.json').read_text(encoding='utf-8'))
    (workspace/'trial.json').write_text(json.dumps({'storage_id':sid,'run_ids':[run],'chat_id':'TEST-CHAT',
        'ui_offset':config['ui_offset'],'requested_from':'2026-10-30T00:00:00+03:00','requested_to':'2026-11-03T00:00:00+03:00'}))
    monkeypatch.setattr(session,'browser_session',probe.browser_session)
    monkeypatch.setattr(session,'ensure_reviewed_source',lambda value:None)
    return session,workspace,browser,sha,state,sid,run,baseline,keys


def test_full_store_session_two_passes_native_ui_and_reopen(stored_scenario):
    from max_logistics_collector.managed import managed_open
    from max_logistics_collector.period_trial import snapshot
    session,workspace,browser,sha,state,sid,run,baseline,keys=stored_scenario
    directory,report=session.execute(workspace,browser,source_sha=sha,expected_count=3,budget_s=90)
    assert report['status']=='completed' and report['reopen_verified'] and report['browser_closed']
    assert len(report['passes'])==2
    assert [p['relation_observations'] for p in report['passes']]==[3,6]
    assert [p['relation_versions'] for p in report['passes']]==[3,3]
    assert all(p['results']=={'confirmed':1,'no_quote_checked':2,'failed':0} for p in report['passes'])
    with managed_open(sid,profile_dir=workspace/'control') as store:
        assert snapshot(store,[run])==baseline
        assert store.get_reply_relation(keys[0]).current.source==keys[1]
        for key in keys:
            relation=store.get_reply_relation(key)
            assert relation.current.state==('confirmed' if key==keys[0] else 'no_quote_checked')
            assert [o.result for o in store.list_reply_observations(key)]==['accepted','no_change']
            assert len(store.list_reply_versions(key))==1
        assert all(store.get_run(r).status=='succeeded' for r in report['run_ids'])
    assert state['closed'] and not state['draft_after']


@pytest.mark.parametrize('field,reason',[('day','message_day_context_changed'),('clock','dom_field_not_unique')])
def test_missing_lookup_context_stops_before_saved_target_input(stored_scenario,field,reason):
    import json
    from max_logistics_collector.managed import managed_open
    from max_logistics_collector.period_trial import snapshot
    from max_logistics_collector.ui_recovery import UIExhausted
    session,workspace,browser,sha,state,sid,run,baseline,keys=stored_scenario
    state['missing_lookup_field']=field
    with pytest.raises(UIExhausted,match='^message_lookup_attempts_exhausted$') as error:
        session.execute(workspace,browser,source_sha=sha,expected_count=3,budget_s=30)
    assert str(error.value.cause)==reason
    assert state['closed'] and not state['draft_after']
    # Chat navigation must still verify its own fresh link before target lookup.
    # The current page has that one menu input, and no quote/target lookup input.
    assert state['menu_clicks']==1 and state['quote_clicks']==0
    navigation=list((workspace/'reply-attempts').glob('*/pass-1-navigation-1.json'))
    assert len(navigation)==1
    proof=json.loads(navigation[0].read_text(encoding='utf-8'))
    assert proof['confirmed'] and proof['fresh_message_id']=='REPLY'
    with managed_open(sid,profile_dir=workspace/'control') as store:
        assert snapshot(store,[run])==baseline
        assert all(store.get_reply_relation(key).current is None for key in keys)


def test_explicit_priority_changes_order_not_set_or_two_pass_results(stored_scenario):
    import json
    session,workspace,browser,sha,state,*_=stored_scenario
    directory,report=session.execute(workspace,browser,source_sha=sha,expected_count=3,budget_s=90,priority_ids=('REPLY','SOURCE'))
    assert report['status']=='completed' and report['reopen_verified']
    for number in (1,2):
        rows=json.loads((directory/f'pass-{number}-outcomes.json').read_text())
        assert [r['key'] for r in rows]==['REPLY','SOURCE','DUPLICATE']
        assert rows[0]['source']=='SOURCE'


@pytest.mark.parametrize('ids',[('MISSING',),('REPLY','REPLY'),None,(['REPLY'],)])
def test_priority_cannot_drop_or_duplicate_set_or_start_browser(stored_scenario,ids):
    session,workspace,browser,sha,state,*_=stored_scenario
    with pytest.raises(Exception,match='reply_priority_not_existing_unique_set'):
        session.execute(workspace,browser,source_sha=sha,expected_count=3,budget_s=30,priority_ids=ids)
    assert 'page' not in state


def test_navigation_restored_draft_stops_before_any_menu_input(stored_scenario):
    session,workspace,browser,sha,state,*_=stored_scenario
    state['draft_on_navigation']=True
    with pytest.raises(RuntimeError,match='user_editor_content_present'):
        session.execute(workspace,browser,source_sha=sha,expected_count=3,budget_s=30)
    assert state['closed'] and state['draft_after']=='USER DRAFT'
    assert state['menu_clicks']==0 and state['quote_clicks']==0


def test_media_caption_reuses_native_context_and_full_fresh_identity(stored_scenario):
    session,workspace,browser,sha,state,*_=stored_scenario
    configure_synthetic_media_contract(browser)
    state['media_controls_without_menu']=True
    directory,report=session.execute(workspace,browser,source_sha=sha,expected_count=3,budget_s=90)
    assert report['status']=='completed' and report['reopen_verified']
    assert all(p['results']['confirmed']==1 for p in report['passes'])
    assert state['caption_context_clicks']>0 and state['closed'] and not state['draft_after']


def test_nested_quote_media_does_not_select_caption_strategy(stored_scenario):
    session,workspace,browser,sha,state,*_=stored_scenario
    configure_synthetic_media_contract(browser)
    state['nested_media']=True
    directory,report=session.execute(workspace,browser,source_sha=sha,expected_count=3,budget_s=90)
    assert report['status']=='completed' and state['caption_context_clicks']==0


@pytest.mark.parametrize('mode',['missing','ambiguous','replaced'])
def test_native_media_target_caption_failure_stops_without_wrong_pair(stored_scenario,mode):
    from max_logistics_collector.managed import managed_open
    session,workspace,browser,sha,state,sid,base,baseline,keys=stored_scenario
    configure_synthetic_media_contract(browser)
    state['source_caption_failure']=mode
    reason='^message_target_lost$' if mode=='replaced' else '^context_target_not_unique$'
    with pytest.raises(session.ExperimentError,match=reason):
        session.execute(workspace,browser,source_sha=sha,expected_count=3,budget_s=30)
    assert state['closed'] and not state['draft_after']
    assert state['quote_clicks']==1
    with managed_open(sid,profile_dir=workspace/'control') as store:
        rec=store.get_reply_relation(keys[0]);assert rec.current is None
        assert rec.latest.reading.state=='failed'
    if mode=='replaced':assert state['source_replaced']


def configure_synthetic_media_contract(browser):
    """Optional existing adapter strategy, never edit the real profile config."""
    import json
    path=browser/'dom-contract.json';contract=json.loads(path.read_text())
    own='.bubble > .bubbleContent:not(.bubbleContent .bubbleContent)'
    contract.update(context_media=own+' > .media',context_target=own+' > .text')
    path.write_text(json.dumps(contract))


@pytest.mark.parametrize('failure',['missing_target','replace_source_on_menu'])
def test_native_destination_failure_preserves_accepted_pair(stored_scenario,failure):
    import json
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    from datetime import datetime,UTC
    from max_logistics_collector.storage import ReplyReading,RunScope
    from max_logistics_collector.managed import managed_open
    from max_logistics_collector.period_trial import snapshot
    session,workspace,browser,sha,state,sid,base,baseline,keys=stored_scenario
    with managed_open(sid,profile_dir=workspace/'control') as store:
        store.enable_reply_relations(workspace/'pre-failure-v3.sqlite3')
        run=store.start_run(RunScope('max','max_link','TEST-CHAT'),'browser')
        store.observe_reply(run,'prior',ReplyReading(keys[0],datetime.now(UTC),'confirmed',keys[1],source_sha=sha))
        store.finish_run(run,'succeeded')
        versions=store.list_reply_versions(keys[0])
    state[failure]=True
    error_type=PlaywrightTimeout if failure=='missing_target' else session.ExperimentError
    reason='Page.wait_for_function' if failure=='missing_target' else '^message_target_lost$'
    with pytest.raises(error_type,match=reason):
        session.execute(workspace,browser,source_sha=sha,expected_count=3,budget_s=30)
    assert state['closed'] and not state['draft_after']
    assert state['quote_clicks']==1
    if failure=='replace_source_on_menu':assert state['source_replaced']
    with managed_open(sid,profile_dir=workspace/'control') as store:
        rec=store.get_reply_relation(keys[0])
        assert rec.current.source==keys[1] and rec.latest.reading.state=='failed'
        assert store.list_reply_versions(keys[0])==versions
        assert snapshot(store,[base])==baseline
    reports=list((workspace/'reply-attempts').glob('*/report.json'))
    result=json.loads(reports[0].read_text())
    assert result['status']=='stopped' and result['browser_closed']
    assert len(result['run_ids'])==1 and result['passes']==[]
    assert list(reports[0].parent.glob('*failure*'))


@pytest.mark.parametrize('mode',['pair','calibration'])
@pytest.mark.parametrize('evidence_state',['quote','absent'])
def test_connected_reply_reuse_is_refused_before_quote_or_absence(scenario,monkeypatch,mode,evidence_state):
    from max_logistics_collector import history_reply as relation
    probe,workspace,browser,sha,state=scenario
    original=relation.inspect_quote
    changed=[]
    def reused(node):
        if evidence_state=='absent':node.evaluate("n=>n.querySelector('.link')?.remove()")
        evidence=original(node)
        node.evaluate("n=>{keys[0]='FOREIGN';n.dataset.key='FOREIGN';}")
        changed.append(True)
        return evidence
    monkeypatch.setattr(relation,'inspect_quote',reused)
    monkeypatch.setattr(probe,'inspect_quote',reused)
    with pytest.raises(probe.ExperimentError,match='author_target_changed|reply_relation_identity_changed|quote_not_unique_or_absent'):
        probe.execute(workspace,browser,source_sha=sha,budget_s=30,mode=mode)
    assert changed and state['closed'] and state['quote_clicks']==0
    assert not list(workspace.rglob('pairs.json'))


def test_native_destination_connected_reuse_after_copy_is_not_confirmed(scenario,monkeypatch):
    from max_logistics_collector import history_reply as relation
    probe,workspace,browser,sha,state=scenario
    original=probe.QuoteProbeAdapter._copy_key
    changed=[]
    def copy(self,node):
        result=original(self,node)
        if result.source_message_id=='SOURCE' and node.evaluate("n=>!!n.querySelector('.bubble--highlighted')"):
            node.evaluate("n=>{keys[1]='FOREIGN';n.dataset.key='FOREIGN';}")
            changed.append(True)
        return result
    monkeypatch.setattr(probe.QuoteProbeAdapter,'_copy_key',copy)
    with pytest.raises(probe.ExperimentError,match='reply_navigation_target_changed'):
        probe.execute(workspace,browser,source_sha=sha,budget_s=30,mode='pair')
    assert changed and state['closed'] and state['quote_clicks']==1
    assert not list(workspace.rglob('pairs.json'))



def test_changed_quote_evidence_with_same_reply_key_is_refused(scenario,monkeypatch):
    from max_logistics_collector import history_reply as relation
    probe,workspace,browser,sha,state=scenario
    original=relation.inspect_quote;changed=[]
    def edited(node):
        evidence=original(node)
        if not changed:
            node.evaluate("n=>n.querySelector('.link > button.mark > .text').textContent='Changed quoted body'")
            changed.append(True)
        return evidence
    monkeypatch.setattr(relation,'inspect_quote',edited)
    with pytest.raises(probe.ExperimentError,match='reply_relation_quote_changed'):
        probe.execute(workspace,browser,source_sha=sha,budget_s=30,mode='pair')
    assert changed and state['closed'] and state['quote_clicks']==0
    assert not list(workspace.rglob('pairs.json'))


@pytest.mark.parametrize('path',['relation','calibration'])
@pytest.mark.parametrize('ui_state',['draft','auth','normal'])
def test_quote_safety_after_final_copy(scenario,monkeypatch,path,ui_state):
    import json,time
    from max_logistics_collector.history_reply import confirm_relation
    from max_logistics_collector.history_reply_probe import AuthRequired,require_authenticated
    from max_logistics_collector.max_browser import DomContract,parse_offset
    from max_logistics_collector.reply_session import SafeReplyAdapter
    from max_logistics_collector.reply_diagnostics import ReplyDiagnostics
    from max_logistics_collector.private_files import private_directory
    from max_logistics_collector.storage import MessageKey,RunScope
    probe,workspace,browser,sha,state=scenario
    state['late_quote_state']=ui_state
    # Direct relation: four native reply copies from audit #79. Calibration
    # first proves the chat via navigation, then performs the same four copies.
    state['late_copy_number']=4 if path=='relation' else 5
    if path=='relation':
        config=json.loads((browser/'dom-contract.json').read_text());config.pop('format')
        contract=DomContract(**config)
        diagnostics=workspace/'relation-diagnostics';private_directory(diagnostics,exclusive=True)
        with probe.browser_session(browser/'browser-profile','https://web.max.ru') as page:
            adapter=SafeReplyAdapter(page,contract,RunScope('max','max_link','TEST-CHAT'),None,
                parse_offset('+03:00'),expected_title='TEST CHAT',deadline=time.monotonic()+30,scroll_limit=0,diagnostics=ReplyDiagnostics(diagnostics))
            def read():
                return confirm_relation(adapter,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',
                    guard=lambda:require_authenticated(page))
            if ui_state=='normal':
                result=read();assert result['state']=='confirmed' and result['source'].source_message_id=='SOURCE'
            else:
                error=AuthRequired if ui_state=='auth' else RuntimeError
                message='manual_auth_required' if ui_state=='auth' else 'user_editor_content_present'
                with pytest.raises(error,match=message):read()
    else:
        waits=[]
        def manual(page,deadline,report,save,directory):
            assert page.locator('#late-auth').is_visible()
            # Nothing from the auth UI may be captured as post-quote evidence.
            assert not list(directory.glob('page-after-*'))
            assert not list(directory.glob('window-after-*'))
            waits.append(True)
            return deadline
        monkeypatch.setattr(probe,'wait_manual_auth',manual)
        if ui_state=='draft':
            with pytest.raises(RuntimeError,match='user_editor_content_present'):
                probe.execute(workspace,browser,source_sha=sha,budget_s=30,mode='calibration')
        else:
            _,report=probe.execute(workspace,browser,source_sha=sha,budget_s=30,mode='calibration')
            assert report['status']==('not_checked' if ui_state=='auth' else 'observed_only')
        assert waits==([True] if ui_state=='auth' else [])
    assert state['late_state_applied'] and state['closed']
    assert state['quote_clicks']==(1 if ui_state=='normal' else 0)
    assert state['draft_after']==('USER DRAFT' if ui_state=='draft' else '')
    assert state['late_auth_present']==(ui_state=='auth')
