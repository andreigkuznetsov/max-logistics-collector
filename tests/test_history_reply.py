"""Real-shape sanitized fixtures plus additional synthetic state changes."""
from pathlib import Path
import pytest
from max_logistics_collector.history_reply import inspect_quote,QUOTE_SELECTOR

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
    const keys=['REPLY','SOURCE','DUPLICATE'];cards.forEach((c,i)=>{
      c.dataset.key=keys[i];const controls=document.createElement('div');controls.className='messageControls';
      controls.innerHTML='<button><svg><use href="#icon_dots_vertical_mini"></use></svg></button>';c.prepend(controls);
      controls.querySelector('button').onclick=()=>{
       const menu=document.createElement('div');const button=document.createElement('button');button.textContent='Скопировать ссылку на сообщение';
       button.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+keys[i]);menu.remove()};menu.append(button);document.body.append(menu);
      };
    });
    cards[2].querySelector('.bubbleContent > .text').textContent='Reply own body';
    document.querySelector('.history .link > button.mark').onclick=()=>{
      window.quoteClicks=(window.quoteClicks||0)+1;cards[1].classList.add('synthetic-navigation-highlight');
    };
    </script>"""
    state={}
    @contextmanager
    def synthetic_browser(profile,url,deadline=None):
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True)
            context=browser.new_context(permissions=['clipboard-read','clipboard-write'])
            context.route('**/*',lambda r:r.fulfill(body=html,content_type='text/html; charset=utf-8'))
            page=context.new_page();page.goto('https://web.max.ru')
            state['page']=page
            if state.get('draft'):page.locator('[data-lexical-editor]').evaluate('n=>n.textContent="USER DRAFT"')
            try:yield page
            finally:
                state['quote_clicks']=page.evaluate('()=>window.quoteClicks||0')
                state['draft_after']=page.locator('[data-lexical-editor]').text_content()
                context.close();browser.close();state['closed']=True
    monkeypatch.setattr(probe,'browser_session',synthetic_browser)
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
