"""Issue #72: native controls and copied keys stay with the pinned card.

Only sanitized structure / synthetic HTML, local ephemeral Chromium contexts.
The fixture reuses the independently reproduced audit page, never user HTML.
"""
from pathlib import Path
import time

import pytest

from max_logistics_collector.experiment import ExperimentError
from max_logistics_collector.max_browser import BrowserAdapter, DomContract, parse_offset
from max_logistics_collector.storage import RunScope


@pytest.fixture
def menu_page():
    from playwright.sync_api import sync_playwright
    html=(Path(__file__).parent/'fixtures/menu-outside.synthetic.html').read_text(encoding='utf8')
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        try:
            context=browser.new_context()
            context.route('**/*',lambda route:route.fulfill(body=html,content_type='text/html'))
            page=context.new_page()
            page.goto('https://web.max.ru/')
            yield page
            context.close()
        finally:
            browser.close()


def make_adapter(page,selector,*,message='.message'):
    contract=DomContract(timeline='#timeline',message=message,day='.day',text='.text',
        clock='time',author=None,link_pattern=r'https://max\.ru/c/(?P<chat>[^/]+)/(?P<message>[^/]+)',
        menu_button=selector,chat_title='#title',timeout_ms=1500)
    return BrowserAdapter(page,contract,RunScope('max','max_link','TEST-CHAT'),None,
        parse_offset('+03:00'),expected_title='TEST CHAT',deadline=time.monotonic()+10)


@pytest.mark.parametrize('selector',[
    'xpath=../button[@id="outside"]',
    ':scope >> xpath=../button[@id="outside"]',
])
def test_menu_locator_cannot_escape_pinned_card(menu_page,selector):
    page=menu_page
    node=page.locator('.message').element_handle()
    result=None;error=None
    try:
        try:result=make_adapter(page,selector)._copy_key(node)
        except Exception as caught:error=caught
    finally:
        node.dispose()
    # Negative control must fail on the old code for a real external click/key,
    # rather than merely an exception type, unsupported fixture, or timeout.
    clicks=page.evaluate('window.outsideClicks')
    assert clicks==0, f'outside_clicks={clicks}; accepted_key={result!r}; error={error!r}'
    assert result is None, f'accepted outside key: {result!r}'
    assert isinstance(error,ExperimentError)
    assert str(error)=='invalid_menu_trigger_selector'
    assert page.locator('[data-e1-copy-target]').count()==0


def install_own_controls(page):
    page.evaluate('''() => {
        window.ownClicks=0; window.foreignClicks=0; window.writes=[];
        const write=navigator.clipboard.writeText;
        navigator.clipboard.writeText=async value=>{window.writes.push(value);await write(value)};
        document.querySelector('#outside').className='menu-trigger';
        const card=document.querySelector('.message');
        const controls=document.createElement('div'); controls.className='messageControls';
        const button=document.createElement('button');button.className='menu-trigger';
        button.dataset.label='x>>y';button.textContent='Own menu';
        button.onclick=()=>{
            window.ownClicks++;
            const action=document.createElement('button');
            action.textContent='Скопировать ссылку на сообщение';
            action.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/A');action.remove()};
            document.body.append(action);
        };
        controls.append(button);card.append(controls);
    }''')


@pytest.mark.parametrize('selector',[
    '.menu-trigger', '.messageControls > button', '.menu-trigger[data-label="x>>y"]',
    ':scope > .messageControls > button',
])
def test_owned_menu_produces_fresh_key_despite_foreign_button(menu_page,selector):
    page=menu_page;install_own_controls(page)
    node=page.locator('.message').element_handle()
    try:key=make_adapter(page,selector)._copy_key(node)
    finally:node.dispose()
    assert key.chat_id=='TEST-CHAT' and key.source_message_id=='A'
    assert page.evaluate('[window.ownClicks,window.outsideClicks]')==[1,0]
    writes=page.evaluate('window.writes')
    assert len(writes)==2 and writes[0].startswith('e1-no-link-')
    assert writes[1]=='https://max.ru/c/TEST-CHAT/A'
    assert page.locator('[data-e1-copy-target]').count()==0


def test_relative_css_message_selector_preserves_root_scope(menu_page):
    page=menu_page;install_own_controls(page)
    node=page.locator('.message').element_handle()
    try:key=make_adapter(page,'.menu-trigger',message=':scope > .message')._copy_key(node)
    finally:node.dispose()
    assert key.source_message_id=='A'
    assert page.evaluate('[window.ownClicks,window.outsideClicks]')==[1,0]


def test_saved_closed_message_controls_are_empty_then_synthetic_hover_can_mount(menu_page):
    """Actual wrapper/empty-controls structure; synthetic mounting is explicit."""
    page=menu_page
    fragment=(Path(__file__).parent/'fixtures/message-controls.closed.html').read_text(encoding='utf8')
    page.evaluate('html=>document.querySelector("#timeline").innerHTML=html',fragment)
    assert page.locator('.messageWrapper .messageControls').count()==1
    assert page.locator('.messageControls *').count()==0
    page.evaluate('''() => {
        const card=document.querySelector('.messageWrapper');
        card.classList.add('message');
        card.onmouseenter=()=>{
            if(card.querySelector('button'))return;
            const b=document.createElement('button');b.className='menu-trigger';b.textContent='Synthetic control';
            b.onclick=()=>{
                const a=document.createElement('button');a.textContent='Скопировать ссылку на сообщение';
                a.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/A');a.remove()};
                document.body.append(a);
            };
            card.querySelector('.messageControls').append(b);
        };
        card.style.cssText='height:100px;width:400px';
    }''')
    node=page.locator('.message').element_handle()
    try:key=make_adapter(page,'.messageControls > button')._copy_key(node)
    finally:node.dispose()
    assert key.source_message_id=='A'
    assert page.evaluate('window.outsideClicks')==0


@pytest.mark.parametrize('mode,code',[
    ('replace-card','message_target_lost'),
    ('reuse-card','message_target_not_unique'),
    ('lose-card','message_target_lost'),
    ('foreign-after-lookup','menu_trigger_not_owned'),
    ('duplicate-after-lookup','menu_trigger_not_unique'),
])
def test_native_input_checks_current_card_ownership(menu_page,monkeypatch,mode,code):
    from playwright.sync_api import Locator
    page=menu_page;install_own_controls(page)
    original=Locator.click;injected=[]
    def click(locator,*args,**kwargs):
        if not injected and locator.evaluate('n=>n.matches(".menu-trigger")'):
            injected.append(mode)
            locator.evaluate('''(button,mode) => {
                const card=button.closest('.message');
                const foreign=()=>{
                    const b=document.createElement('button');b.className='menu-trigger';b.textContent='Foreign';
                    b.onclick=()=>{window.foreignClicks++};return b;
                };
                if(mode==='replace-card'){
                    const replacement=card.cloneNode(true);
                    replacement.querySelector('button').onclick=()=>{window.foreignClicks++};
                    card.replaceWith(replacement);
                }else if(mode==='reuse-card'){
                    // Same live node is recycled, dropping our local binding.
                    // No production source identity is inferred from a data-id.
                    card.removeAttribute('data-e1-copy-target');
                    card.textContent='Recycled';card.append(foreign());
                }else if(mode==='lose-card')card.remove();
                else if(mode==='foreign-after-lookup'){
                    button.remove();const nested=document.createElement('article');nested.className='message';
                    nested.append(foreign());card.append(nested);
                }else button.after(foreign());
            }''',mode)
        return original(locator,*args,**kwargs)
    monkeypatch.setattr(Locator,'click',click)
    node=page.locator('.message').element_handle()
    try:
        with pytest.raises(ExperimentError,match='^'+code+'$'):
            make_adapter(page,'.menu-trigger')._copy_key(node)
    finally:node.dispose()
    assert injected==[mode]
    assert page.evaluate('[window.ownClicks,window.outsideClicks,window.foreignClicks]')==[0,0,0]
    assert page.locator('[data-e1-copy-target]').count()==0


def test_foreign_css_control_without_owned_control_never_produces_key(menu_page):
    page=menu_page
    page.locator('#outside').evaluate('n=>n.className="menu-trigger"')
    node=page.locator('.message').element_handle()
    try:
        with pytest.raises(ExperimentError,match='^(menu_rerender_limit|copy_deadline_exceeded)$'):
            make_adapter(page,'.menu-trigger')._copy_key(node)
    finally:node.dispose()
    assert page.evaluate('window.outsideClicks')==0


def test_missing_owned_native_input_cannot_accept_menu_key(menu_page,monkeypatch):
    from playwright.sync_api import Locator
    page=menu_page;install_own_controls(page)
    original=Locator.click
    def click(locator,*args,**kwargs):
        if locator.evaluate('n=>n.matches(".menu-trigger")'):
            # Driver returns without input; a foreign synthetic menu appears.
            page.evaluate('''() => {
                const action=document.createElement('button');
                action.textContent='Скопировать ссылку на сообщение';
                action.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/B');action.remove()};
                document.body.append(action);
            }''')
            return
        return original(locator,*args,**kwargs)
    monkeypatch.setattr(Locator,'click',click)
    node=page.locator('.message').element_handle()
    try:
        with pytest.raises(ExperimentError,match='^(menu_trigger_not_owned|copy_menu_open_result_uncertain)$'):
            make_adapter(page,'.menu-trigger')._copy_key(node)
    finally:node.dispose()
    assert page.evaluate('window.ownClicks')==0
    assert page.evaluate('window.clip').startswith('e1-no-link-')


def test_untrusted_synthetic_event_is_not_native_ownership_evidence(menu_page,monkeypatch):
    from playwright.sync_api import Locator
    page=menu_page;install_own_controls(page)
    original=Locator.click
    def click(locator,*args,**kwargs):
        if locator.evaluate('n=>n.matches(".menu-trigger")'):
            # Fault injection only: an application event, not native input.
            locator.dispatch_event('click')
            return
        return original(locator,*args,**kwargs)
    monkeypatch.setattr(Locator,'click',click)
    node=page.locator('.message').element_handle()
    try:
        with pytest.raises(ExperimentError,match='^copy_menu_open_result_uncertain$'):
            make_adapter(page,'.menu-trigger')._copy_key(node)
    finally:node.dispose()
    assert page.evaluate('window.ownClicks')==1  # synthetic event was delivered
    assert page.evaluate('window.clip').startswith('e1-no-link-')
