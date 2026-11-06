"""Pure parsing and a locally fulfilled synthetic page, never real MAX."""

from datetime import UTC, datetime
import json
import os

import pytest

from max_logistics_collector.experiment import ExperimentError
from max_logistics_collector.max_browser import (
    BrowserAdapter, DomContract, fresh_link, load_contract, message_key,
    parse_day, parse_offset, time_reading, validate_chat_url,
)
from max_logistics_collector.storage import RequestedPeriod, RunScope

SCOPE = RunScope('max', 'max_link', 'SyntheticChat')
PATTERN = r'https://web\.max\.ru/test/(?P<chat>[^/]+)/(?P<message>[^/?#]+)'


@pytest.mark.parametrize('value', ['http://max.ru/x','https://evil.test','https://max.ru@evil.test',
                                  'https://max.ru:444/x','file:///tmp/max.ru'])
def test_origin_rejected(value):
    with pytest.raises(ExperimentError):
        validate_chat_url(value)


def test_link_full_chat_case_and_message_identity():
    first = message_key('https://web.max.ru/test/SyntheticChat/ID', PATTERN, SCOPE)
    second = message_key('https://web.max.ru/test/SyntheticChat/id', PATTERN, SCOPE)
    assert first != second
    assert first.source_message_id == 'ID'
    with pytest.raises(ExperimentError):
        message_key('https://web.max.ru/test/syntheticchat/ID', PATTERN, SCOPE)


class ClipboardPage:
    def __init__(self):
        self.value = 'PRIVATE-OLD-CLIPBOARD'
        self.reads = []
    def evaluate(self, script, value=None):
        if 'writeText' in script:
            self.value = value
        else:
            self.reads.append(self.value)
            return self.value
    def wait_for_timeout(self, delay):
        pass


def test_stale_clipboard_not_read_and_same_link_can_be_copied_again():
    page = ClipboardPage()
    link = 'https://web.max.ru/test/SyntheticChat/ID'
    for _ in range(2):
        key = fresh_link(page, lambda: setattr(page, 'value', link),
                        lambda value: message_key(value, PATTERN, SCOPE), 100)
        assert key.source_message_id == 'ID'
    assert page.reads == [link, link]


def test_copy_did_not_happen_does_not_adopt_old_clipboard():
    page = ClipboardPage()
    with pytest.raises(ExperimentError, match='no_fresh_link'):
        fresh_link(page, lambda: None, lambda value: pytest.fail('parse must not run'), 1)
    assert all(value.startswith('e1-no-link-') for value in page.reads)


@pytest.mark.parametrize('raw,year,expected', [
    ('2030-01-02', None, '2030-01-02'), ('02.01.2030',None,'2030-01-02'),
    ('2 января 2030',None,'2030-01-02'),('2 января',2030,'2030-01-02'),
    ('Сегодня',None,'2030-01-03'),('Вчера',None,'2030-01-02'),
])
def test_days(raw,year,expected):
    assert parse_day(raw,datetime(2030,1,3,tzinfo=UTC),year).isoformat()==expected


def test_no_invented_year_seconds_zone_or_context():
    with pytest.raises(ExperimentError):
        parse_day('2 января',datetime(2030,1,3,tzinfo=UTC))
    reading, value = time_reading(parse_day('2030-01-02',datetime.now(UTC)), ' 9:05 ')
    assert reading.raw == ' 9:05 ' and reading.zone is None
    assert reading.value=='2030-01-02T09:05' and reading.precision=='minute'
    with pytest.raises(ExperimentError):
        time_reading(value.date(),'9:05:07')


@pytest.mark.parametrize('raw,expected', [
    ('00:00', '00:00'), ('23:59', '23:59'), ('9:05', '09:05'),
    ('08:10 ред.', '08:10'), (' 9:05 ред. ', '09:05'),
])
def test_message_clock_with_optional_edit_label(raw, expected):
    day = datetime(2030, 1, 2).date()
    reading, value = time_reading(day, raw)
    assert reading.raw == raw
    assert reading.value == f'2030-01-02T{expected}'
    assert reading.precision == 'minute' and reading.zone is None
    assert value == datetime.fromisoformat(reading.value)


@pytest.mark.parametrize('raw', [
    '24:00', '23:60', '99:99 ред.', '24:00 ред.', '08:60 ред.',
    '08:10:30', '08:10:30 ред.', '08:1 ред.', '008:10 ред.',
    'ред.', 'ред. 08:10', '08:10ред.', '08:10 edited', '08:10 РЕД.',
    '08:10 ред. ред.', '08:10 ред. 09:20', '08:10 09:20',
    'Цитата 08:10 ред.', 'Встреча в 08:10', '08:10 текст',
    '08:10\nред.', '08:10\tред.', '٠٨:١٠ ред.',
])
def test_message_clock_rejects_invalid_or_unconfirmed_format(raw):
    with pytest.raises(ExperimentError, match='^unconfirmed_message_time$'):
        time_reading(datetime(2030, 1, 2).date(), raw)


@pytest.mark.parametrize('offset', ['03:00','+25:00','+03:99','SECRET'])
def test_offset_invalid(offset):
    with pytest.raises(ExperimentError):
        parse_offset(offset)


def test_contract_rejects_unknown_or_wrong_format(tmp_path):
    p=tmp_path/'contract.json'
    p.write_text(json.dumps({'format':True}),encoding='utf-8')
    with pytest.raises(ExperimentError):
        load_contract(p)
    with pytest.raises(ExperimentError):
        DomContract('#t','.m','.d','.text','.time',None,'no-groups')


@pytest.fixture
def local_page():
    pw=pytest.importorskip('playwright.sync_api')
    from pathlib import Path
    browsers=Path(__file__).resolve().parents[1]/'.playwright'/'browsers'
    if not browsers.exists():
        pytest.skip('explicit local Chromium not installed')
    old=os.environ.get('PLAYWRIGHT_BROWSERS_PATH')
    os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(browsers)
    try:
        with pw.sync_playwright() as p:
            browser=p.chromium.launch(headless=True)
            try:
                context=browser.new_context()
                page=context.new_page()
                # Every request is fulfilled locally; no request reaches MAX.
                context.route('**/*',lambda route: route.fulfill(status=200,content_type='text/html',body='''
<meta charset="utf-8"><style>.text{white-space:pre-wrap}</style>
<h1 id="chat-title">Synthetic Chat</h1>
<div id="timeline"><div class="day">2030-01-02</div>
<div class="message" data-id="A"><span class="text">Пример 🧪</span><time>09:05</time><b>Автор</b></div>
<div class="message" data-id="B"><span class="text"> </span><time>09:06</time></div></div>
<script>
let clip='PRIVATE-OLD';
Object.defineProperty(navigator,'clipboard',{value:{writeText:async v=>{clip=v},readText:async()=>clip}});
document.querySelectorAll('.message').forEach(n=>n.addEventListener('contextmenu',e=>{
e.preventDefault(); const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
b.onclick=async()=>{await navigator.clipboard.writeText('https://web.max.ru/test/SyntheticChat/'+n.dataset.id);b.remove()};
document.body.append(b);
}));
</script>'''))
                page.goto('https://web.max.ru/test/SyntheticChat')
                yield page
            finally:
                browser.close()
    finally:
        if old is None: os.environ.pop('PLAYWRIGHT_BROWSERS_PATH',None)
        else: os.environ['PLAYWRIGHT_BROWSERS_PATH']=old


def contract(**overrides):
    # A cold local Chromium action can exceed 150 ms while waiting for layout
    # stability. Keep a bounded test budget without changing runtime defaults.
    values=dict(timeline='#timeline',message='.message',day='.day',text='.text',
                clock='time',author='b',link_pattern=PATTERN,timeout_ms=1000,max_scrolls=2)
    return DomContract(**(values|overrides))


def adapter(page, **kwargs):
    return BrowserAdapter(page,contract(**kwargs),SCOPE,
        RequestedPeriod('2030-01-02T09:05+00:00','2030-01-02T09:07+00:00'),parse_offset('+00:00'))


@pytest.mark.parametrize('raw', ['09:05', '09:05 ред.'])
def test_own_clock_dom_ignores_message_and_quote_times(local_page, raw):
    # Observed DOM: the clock and edit label are text nodes of the same span.
    local_page.locator('[data-id=A]').evaluate('''(node, raw) => {
        node.querySelector('time').remove();
        const meta = document.createElement('div');
        meta.className = 'meta meta--text';
        const clock = document.createElement('span');
        clock.className = 'text';
        clock.append(document.createTextNode(raw));
        meta.append(clock);
        node.append(meta);
        node.querySelector(':scope > .text').textContent = 'Встреча в 22:45';
        const quote = document.createElement('blockquote');
        quote.textContent = 'Цитата 23:59 ред.';
        node.append(quote);
    }''', raw)
    # Give B the same scoped clock structure with an ordinary time.
    local_page.locator('[data-id=B] time').evaluate('''n => {
        const meta = document.createElement('div');
        meta.className = 'meta--text';
        const clock = document.createElement('span');
        clock.className = 'text';
        clock.textContent = n.textContent;
        meta.append(clock);
        n.replaceWith(meta);
    }''')
    result = list(adapter(local_page, text=':scope > .text',
                          clock='.meta--text > .text').read_pass(1))
    assert [x.key.source_message_id for x in result] == ['A', 'B']
    assert result[0].message_time.raw == raw
    assert result[0].message_time.value == '2030-01-02T09:05'
    assert result[0].message_time.zone is None
    assert result[0].source_edit is None


@pytest.mark.parametrize('state', ['missing', 'duplicate', 'unconfirmed'])
def test_invalid_own_clock_cannot_fall_back_to_quote(local_page, state):
    local_page.locator('[data-id=A]').evaluate('''(node, state) => {
        const clock = node.querySelector(':scope > time');
        if (state === 'missing') clock.remove();
        if (state === 'duplicate') node.append(clock.cloneNode(true));
        if (state === 'unconfirmed') clock.textContent = 'Встреча в 09:05';
        const quote = document.createElement('blockquote');
        quote.innerHTML = '<time>09:05 ред.</time>';
        node.append(quote);
    }''', state)
    code = 'unconfirmed_message_time' if state == 'unconfirmed' else 'dom_field_not_unique'
    with pytest.raises(ExperimentError, match=f'^{code}$'):
        list(adapter(local_page, clock=':scope > time').read_pass(1))


def test_actual_local_browser_dom_two_passes_and_unknown_author(local_page):
    a=adapter(local_page)
    first=list(a.read_pass(1));second=list(a.read_pass(2))
    assert [x.key.source_message_id for x in first]==['A','B']
    assert [x.payload() for x in first]==[x.payload() for x in second]
    assert first[0].text.value=='Пример 🧪'
    assert first[1].text.value==' ' and first[1].author is None
    assert all(x.message_time.zone is None for x in first)


def test_missing_day_fails_instead_of_inheriting(local_page):
    local_page.locator('.day').evaluate('(n)=>n.remove()')
    with pytest.raises(ExperimentError,match='day_separator_required'):
        list(adapter(local_page).read_pass(1))


def test_partial_and_explicit_empty_are_distinct(local_page):
    local_page.locator('[data-id=A]').evaluate('(n)=>{const s=document.createElement("i");s.className="partial";n.append(s)}')
    local_page.locator('[data-id=B]').evaluate('(n)=>{const s=document.createElement("i");s.className="empty";n.append(s);n.querySelector(".text").textContent=""}')
    result=list(adapter(local_page,partial_text='.partial',empty_text='.empty').read_pass(1))
    assert result[0].text.state=='partial'
    assert result[1].text.state=='complete' and result[1].text.value==''


def test_absent_text_not_confused_with_empty(local_page):
    local_page.locator('[data-id=B] .text').evaluate('(n)=>n.remove()')
    result=list(adapter(local_page).read_pass(1))
    assert result[1].text.state=='absent' and result[1].text.value is None


def test_ui_offset_filters_but_does_not_invent_source_zone(local_page):
    a=BrowserAdapter(local_page,contract(),SCOPE,
        RequestedPeriod('2030-01-02T06:05+00:00','2030-01-02T06:06+00:00'),parse_offset('+03:00'))
    result=list(a.read_pass(1))
    assert len(result)==1 and result[0].key.source_message_id=='A'
    assert result[0].message_time.zone is None


def test_synthetic_browser_to_real_store_two_passes(local_page, tmp_path):
    if os.name != 'nt':
        pytest.skip('Windows managed Store')
    from contextlib import contextmanager
    from max_logistics_collector.experiment import prepare, run_experiment
    from max_logistics_collector.managed import managed_open
    profile = tmp_path/'profile'
    sid = prepare(tmp_path/'synthetic.sqlite3', profile)
    @contextmanager
    def factory():
        yield adapter(local_page)
    result = run_experiment(sid, profile, factory, SCOPE,
        RequestedPeriod('2030-01-02T09:05+00:00','2030-01-02T09:07+00:00'))
    assert result.second_results == {'no_change':2}
    with managed_open(sid, profile_dir=profile) as store:
        assert len(store.list_run_observations(result.run_ids[0]))==2
        for record in store.list_run_observations(result.run_ids[1]):
            assert record.effective_revision==1 and record.result=='no_change'


def test_scroll_loads_history_and_repeated_dom_does_not_duplicate(local_page):
    local_page.evaluate('''() => {
        const root=document.querySelector('#timeline');
        root.style.height='20px';root.style.overflow='auto';
        let loaded=false;
        root.addEventListener('scroll',()=>{
            if (root.scrollTop===0 && !loaded) {
                loaded=true;
                const day=document.createElement('div');day.className='day';day.textContent='2030-01-02';
                const msg=document.createElement('div');msg.className='message';
                msg.innerHTML='<span class="text">older</span><time>09:04</time>';
                msg.addEventListener('contextmenu',event=>{
                    event.preventDefault();const b=document.createElement('button');
                    b.textContent='Скопировать ссылку на сообщение';
                    b.onclick=async()=>{await navigator.clipboard.writeText('https://web.max.ru/test/SyntheticChat/Older');b.remove()};
                    document.body.append(b);
                });
                root.prepend(msg);root.prepend(day);
            }
        });
    }''')
    a=BrowserAdapter(local_page,contract(timeout_ms=1000,max_scrolls=3),SCOPE,
        RequestedPeriod('2030-01-02T09:04+00:00','2030-01-02T09:07+00:00'),parse_offset('+00:00'))
    result=list(a.read_pass(1))
    assert {x.key.source_message_id for x in result}=={'A','B','Older'}
    assert len(result)==3


def test_preflight_checks_title_and_fresh_link(local_page):
    a=BrowserAdapter(local_page,contract(chat_title='#chat-title'),SCOPE,
        RequestedPeriod('2030-01-02T09:05Z','2030-01-02T09:07Z'),parse_offset('+00:00'),
        expected_title='Synthetic Chat')
    a.preflight()
    a.expected_title='Wrong Chat'
    with pytest.raises(ExperimentError,match='selected_chat_title_mismatch'):
        a.preflight()


def test_seek_newest_does_not_treat_link_position_as_period_anchor(local_page):
    local_page.evaluate('''() => {
        const root=document.querySelector('#timeline');
        root.style.height='10px';root.style.overflow='auto';let loaded=false;
        root.addEventListener('scroll',()=>{
            if (!loaded && root.scrollTop>0) {
                loaded=true;const newer=document.createElement('div');
                newer.textContent='newer loaded batch';root.append(newer);
            }
        });
    }''')
    a=adapter(local_page,timeout_ms=500,max_scrolls=3)
    a._seek_newest(a._timeline())
    assert 'newer loaded batch' in local_page.locator('#timeline').inner_text()


@pytest.mark.parametrize('content,partial', [(None,True),('',True),('known',True),('known',False)])
def test_contradictory_text_markers_refused(local_page, content, partial):
    local_page.locator('[data-id=B]').evaluate('''(node, data) => {
        if (data.content === null) node.querySelector('.text').remove();
        else node.querySelector('.text').textContent=data.content;
        const empty=document.createElement('i');empty.className='empty';node.append(empty);
        if (data.partial) { const marker=document.createElement('i');marker.className='partial';node.append(marker); }
    }''', {'content':content,'partial':partial})
    node=local_page.locator('[data-id=B]').element_handle()
    try:
        with pytest.raises(ExperimentError,match='contradictory_text_evidence'):
            adapter(local_page,empty_text='.empty',partial_text='.partial')._fields(node)
    finally:
        node.dispose()


def test_contradictory_second_read_cannot_erase_known_text(local_page,tmp_path):
    if os.name!='nt': pytest.skip('Windows managed Store')
    from contextlib import contextmanager
    from max_logistics_collector.experiment import prepare,run_experiment
    from max_logistics_collector.managed import managed_open
    from max_logistics_collector.storage import MessageKey
    local_page.locator('[data-id=B] .text').evaluate('(node)=>{node.textContent="known synthetic message"}')
    profile=tmp_path/'profile'
    sid=prepare(tmp_path/'synthetic.sqlite3',profile)
    source=adapter(local_page,empty_text='.empty',partial_text='.partial')
    read=source.read_pass
    def changed(number):
        if number==2:
            local_page.locator('[data-id=B]').evaluate('''node => {
                node.querySelector('.text').remove();
                for (const name of ['partial','empty']) {
                    const marker=document.createElement('i');marker.className=name;node.append(marker);
                }
            }''')
        yield from read(number)
    source.read_pass=changed
    @contextmanager
    def factory(): yield source
    with pytest.raises(ExperimentError,match='contradictory_text_evidence'):
        run_experiment(sid,profile,factory,SCOPE,
            RequestedPeriod('2030-01-02T09:05Z','2030-01-02T09:07Z'))
    with managed_open(sid,profile_dir=profile) as store:
        key=MessageKey('max','max_link','SyntheticChat','B')
        assert store.get_message(key).current_version.text=='known synthetic message'
        assert len(store.list_versions(key))==1
        assert store.get_run(1).status=='succeeded'
        assert store.get_run(2).status=='failed'
        assert store.get_run(2).coverage_status=='unknown'


def test_partial_without_text_remains_absent(local_page):
    local_page.locator('[data-id=B]').evaluate('''node => {
        node.querySelector('.text').remove();
        const marker=document.createElement('i');marker.className='partial';node.append(marker);
    }''')
    node=local_page.locator('[data-id=B]').element_handle()
    try:
        reading,author,clock=adapter(local_page,partial_text='.partial')._fields(node)
        assert reading.state=='absent' and reading.value is None
        assert author is None and clock=='09:06'
    finally:
        node.dispose()


def test_batch_loaded_during_copy_is_rescanned(local_page, monkeypatch):
    a=adapter(local_page,max_scrolls=3)
    original=a._copy_key
    added=False
    def copy(node):
        nonlocal added
        key=original(node)
        if not added:
            added=True
            local_page.evaluate('''() => {
                const root=document.querySelector('#timeline');
                const day=document.createElement('div');day.className='day';day.textContent='2030-01-02';
                const msg=document.createElement('div');msg.className='message';
                msg.innerHTML='<span class="text">new batch</span><time>09:05</time>';
                msg.addEventListener('contextmenu',event=>{
                    event.preventDefault();const b=document.createElement('button');
                    b.textContent='Скопировать ссылку на сообщение';
                    b.onclick=async()=>{await navigator.clipboard.writeText('https://web.max.ru/test/SyntheticChat/LateBatch');b.remove()};
                    document.body.append(b);
                });
                root.prepend(msg);root.prepend(day);
            }''')
        return key
    monkeypatch.setattr(a,'_copy_key',copy)
    result=list(a.read_pass(1))
    assert {x.key.source_message_id for x in result}=={'A','B','LateBatch'}


@pytest.fixture
def hover_menu_page(local_page):
    local_page.evaluate('''() => {
        window.menuClicks = [];
        document.querySelectorAll('.message').forEach(node => {
            node.style.minHeight = '80px';
            node.addEventListener('mouseenter', () => {
                if (node.dataset.noMenu || node.querySelector('.menu-trigger')) return;
                setTimeout(() => {
                    const button = document.createElement('button');
                    button.className = 'menu-trigger';
                    button.textContent = 'Menu';
                    button.style.visibility = 'hidden';
                    button.onclick = () => {
                        window.menuClicks.push(node.dataset.id);
                        const action = document.createElement('button');
                        action.textContent = '\u0421\u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u0441\u0441\u044b\u043b\u043a\u0443 \u043d\u0430 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435';
                        action.onclick = async () => {
                            await navigator.clipboard.writeText(
                                'https://web.max.ru/test/SyntheticChat/' + node.dataset.id);
                            action.remove();
                        };
                        document.body.append(action);
                    };
                    node.append(button);
                    setTimeout(() => { button.style.visibility = 'visible'; }, 50);
                }, 50);
            });
        });
    }''')
    return local_page


def test_menu_button_mounted_after_hover_is_scoped_to_message(hover_menu_page):
    page = hover_menu_page
    assert page.locator('.menu-trigger').count() == 0
    # Leave another message's valid menu button mounted before selecting A.
    page.locator('[data-id=B]').hover()
    page.locator('[data-id=B] .menu-trigger').wait_for(state='visible')
    assert page.locator('[data-id=A] .menu-trigger').count() == 0
    node = page.locator('[data-id=A]').element_handle()
    try:
        key = adapter(page, menu_button='.menu-trigger')._copy_key(node)
    finally:
        node.dispose()
    assert key.source_message_id == 'A'
    assert page.evaluate('window.menuClicks') == ['A']


@pytest.mark.parametrize('state', ['absent', 'hidden', 'duplicate'])
def test_menu_button_unavailable_cannot_use_other_message(hover_menu_page, state):
    page = hover_menu_page
    page.locator('[data-id=B]').hover()
    page.locator('[data-id=B] .menu-trigger').wait_for(state='visible')
    page.locator('[data-id=A]').evaluate('''(node, state) => {
        node.dataset.noMenu = 'true';
        if (state !== 'absent') {
            for (let i = 0; i < (state === 'duplicate' ? 2 : 1); i++) {
                const button = document.createElement('button');
                button.className = 'menu-trigger';
                button.textContent = 'Menu';
                if (state === 'hidden') button.style.display = 'none';
                button.onclick = () => window.menuClicks.push('A');
                node.append(button);
            }
        }
    }''', state)
    node = page.locator('[data-id=A]').element_handle()
    try:
        if state == 'duplicate':
            with pytest.raises(ExperimentError, match='menu_trigger_not_unique'):
                adapter(page, menu_button='.menu-trigger')._copy_key(node)
        else:
            with pytest.raises(ExperimentError, match='^(menu_rerender_limit|copy_deadline_exceeded)$'):
                adapter(page, menu_button='.menu-trigger')._copy_key(node)
    finally:
        node.dispose()
    assert page.evaluate('window.menuClicks') == []
    assert page.evaluate('navigator.clipboard.readText()').startswith('e1-no-link-')


@pytest.fixture
def rerender_before_click(hover_menu_page, monkeypatch):
    """Inject the render exactly after lookup and before the real Playwright click."""
    from playwright.sync_api import ElementHandle, Locator
    page = hover_menu_page
    state = {'mode': None, 'calls': 0}
    for cls in (ElementHandle, Locator):
        original = cls.click
        def click(value, *args, _original=original, **kwargs):
            if state['mode'] and value.evaluate("n => n.matches('.menu-trigger')"):
                state['calls'] += 1
                mode = state['mode']
                if mode != 'churn':
                    state['mode'] = None
                value.evaluate('''(button, mode) => {
                    const card = button.closest('.message');
                    const replacement = button.cloneNode(true);
                    replacement.onclick = button.onclick;
                    if (mode === 'lost') { card.remove(); return; }
                    if (mode === 'duplicate-target') {
                        card.after(card.cloneNode(true)); return;
                    }
                    if (mode === 'duplicate-button') {
                        button.after(replacement); return;
                    }
                    if (mode === 'reorder') {
                        card.before(document.querySelector('[data-id=B]'));
                    }
                    button.replaceWith(replacement);
                }''', mode)
                if mode == 'churn':
                    from playwright.sync_api import Error
                    raise Error('Element is not attached to the DOM')
            return _original(value, *args, **kwargs)
        monkeypatch.setattr(cls, 'click', click)
    return page, state


@pytest.mark.parametrize('mode', ['replace', 'reorder'])
def test_rerendered_controls_keep_selected_message(rerender_before_click, mode):
    page, state = rerender_before_click
    state['mode'] = mode
    node = page.locator('[data-id=A]').element_handle()
    try:
        key = adapter(page, menu_button='.menu-trigger')._copy_key(node)
    finally:
        node.dispose()
    assert state['calls'] == 1
    assert key.source_message_id == 'A'
    assert page.evaluate('window.menuClicks') == ['A']
    if mode == 'reorder':
        assert page.locator('.message').first.get_attribute('data-id') == 'B'
    assert page.locator('[data-e1-copy-target]').count() == 0


@pytest.mark.parametrize('mode,code', [
    ('duplicate-button', 'menu_trigger_not_unique'),
    ('duplicate-target', 'message_target_not_unique'),
    ('lost', 'message_target_lost'),
])
def test_rerender_ambiguous_or_lost_target_never_uses_neighbor(rerender_before_click, mode, code):
    page, state = rerender_before_click
    state['mode'] = mode
    node = page.locator('[data-id=A]').element_handle()
    try:
        with pytest.raises(ExperimentError, match=f'^{code}$'):
            adapter(page, menu_button='.menu-trigger')._copy_key(node)
    finally:
        node.dispose()
    assert page.evaluate('window.menuClicks') == []
    assert page.evaluate('navigator.clipboard.readText()').startswith('e1-no-link-')


def test_controls_rerender_retry_count_is_bounded(rerender_before_click):
    page, state = rerender_before_click
    state['mode'] = 'churn'
    node = page.locator('[data-id=A]').element_handle()
    try:
        with pytest.raises(ExperimentError, match='^menu_rerender_limit$'):
            adapter(page, menu_button='.menu-trigger')._copy_key(node)
    finally:
        node.dispose()
    assert state['calls'] == 3
    assert page.evaluate('window.menuClicks') == []
    assert page.evaluate('navigator.clipboard.readText()').startswith('e1-no-link-')


def test_copy_deadline_includes_opening_menu(monkeypatch):
    from max_logistics_collector import max_browser as module
    now = [0.0]
    monkeypatch.setattr(module.time, 'monotonic', lambda: now[0])
    page = ClipboardPage()
    def slow_copy():
        now[0] += 0.11
        page.value = 'fresh-but-too-late'
    with pytest.raises(ExperimentError, match='^no_fresh_link$'):
        fresh_link(page, slow_copy, lambda value: value, 100)
    assert page.reads == []


def test_uncertain_trigger_result_is_not_retried(hover_menu_page, monkeypatch):
    from playwright.sync_api import Error, Locator
    page = hover_menu_page
    original = Locator.click
    def click(value, *args, **kwargs):
        trigger = value.evaluate("n => n.matches('.menu-trigger')")
        result = original(value, *args, **kwargs)
        if trigger:
            raise Error('Element is not attached to the DOM')
        return result
    monkeypatch.setattr(Locator, 'click', click)
    node = page.locator('[data-id=A]').element_handle()
    try:
        with pytest.raises(ExperimentError, match='^copy_menu_open_result_uncertain$'):
            adapter(page, menu_button='.menu-trigger')._copy_key(node)
    finally:
        node.dispose()
    assert page.evaluate('window.menuClicks') == ['A']
    assert page.evaluate('navigator.clipboard.readText()').startswith('e1-no-link-')


def test_existing_copy_action_is_not_reused(hover_menu_page):
    page = hover_menu_page
    page.locator('[data-id=B]').hover()
    page.locator('[data-id=B] .menu-trigger').click()
    node = page.locator('[data-id=A]').element_handle()
    try:
        with pytest.raises(ExperimentError, match='^copy_menu_already_open$'):
            adapter(page, menu_button='.menu-trigger')._copy_key(node)
    finally:
        node.dispose()
    assert page.evaluate('window.menuClicks') == ['B']
    assert page.evaluate('navigator.clipboard.readText()').startswith('e1-no-link-')


@pytest.mark.parametrize('operation,code', [
    ('readText', 'no_fresh_link'), ('writeText', 'clipboard_deadline_exceeded'),
])
def test_unresolved_clipboard_promise_is_bounded(local_page, operation, code):
    local_page.evaluate("name => navigator.clipboard[name] = () => new Promise(() => {})", operation)
    with pytest.raises(ExperimentError, match=f'^{code}$'):
        fresh_link(local_page, lambda: None, lambda value: pytest.fail('unexpected parse'), 150)


@pytest.fixture
def shifting_controls(local_page, monkeypatch):
    """A real layout shift moves the hovered card away from a stationary pointer."""
    from playwright.sync_api import Locator
    page = local_page
    page.evaluate('''() => {
        const timeline = document.querySelector('#timeline');
        timeline.style.cssText = 'height:300px;overflow:auto;position:absolute;top:64px;width:800px;overflow-anchor:none';
        const tail = document.createElement('div');
        tail.style.height = '1500px';
        timeline.append(tail);
        window.menuClicks = [];
        window.hoverEvents = [];
        document.querySelectorAll('.message').forEach(card => {
            card.style.cssText = 'height:80px;position:relative';
            function mount() {
                if (card.querySelector('.menu-trigger')) return;
                const button = document.createElement('button');
                button.className = 'menu-trigger';
                button.textContent = 'Menu';
                button.style.cssText = 'position:absolute;right:0;top:0;width:32px;height:32px';
                button.onclick = () => {
                    window.menuClicks.push(card.dataset.id);
                    const action = document.createElement('button');
                    action.textContent = '\u0421\u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u0441\u0441\u044b\u043b\u043a\u0443 \u043d\u0430 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435';
                    action.style.cssText = 'position:fixed;top:5px;left:5px;z-index:100';
                    action.onclick = async () => {
                        await navigator.clipboard.writeText('https://web.max.ru/test/SyntheticChat/' + card.dataset.id);
                        action.remove();
                    };
                    document.body.append(action);
                };
                card.append(button);
            }
            card.addEventListener('mouseenter', () => { window.hoverEvents.push('enter-' + card.dataset.id); mount(); });
            card.addEventListener('mouseleave', () => {
                window.hoverEvents.push('leave-' + card.dataset.id);
                card.querySelectorAll('.menu-trigger').forEach(button => button.remove());
            });
        });
        timeline.scrollTop = 1000;
    }''')
    state = {'phase': 'click', 'remaining': 1, 'calls': 0, 'mode': 'shift', 'reorder': False}
    originals = {name: getattr(Locator, name) for name in ('wait_for', 'click')}
    for phase, original in originals.items():
        def action(value, *args, _phase=phase, _original=original, **kwargs):
            if (_phase == state['phase'] and state['remaining'] and value.count()
                    and value.evaluate("n => n.matches('.menu-trigger')")):
                state['calls'] += 1
                state['remaining'] -= 1
                value.evaluate('''(button, config) => {
                    const card = button.closest('.message');
                    const timeline = document.querySelector('#timeline');
                    if (config.mode === 'replace') { card.replaceWith(card.cloneNode(true)); return; }
                    if (config.mode === 'replace-unmarked') {
                        const clone = card.cloneNode(true); clone.removeAttribute('data-e1-copy-target');
                        card.replaceWith(clone); return;
                    }
                    if (config.mode === 'lost') { card.remove(); return; }
                    if (config.mode === 'duplicate') { card.after(card.cloneNode(true)); return; }
                    if (config.reorder) card.before(document.querySelector('[data-id=B]'));
                    const prefix = document.createElement('div'); prefix.style.height = '1000px';
                    card.before(prefix);
                    // Loading/scroll anchoring moves the SAME card out from under the pointer.
                    timeline.scrollTop += 1300;
                }''', state)
                if state['mode'] == 'shift':
                    page.wait_for_function("() => !document.querySelector('[data-id=A] .menu-trigger')", timeout=500)
            return _original(value, *args, **kwargs)
        monkeypatch.setattr(Locator, phase, action)
    return page, state


@pytest.mark.parametrize('phase', ['wait_for', 'click'])
@pytest.mark.parametrize('reorder', [False, True])
def test_hover_shift_rehovers_same_connected_card(shifting_controls, phase, reorder):
    page, state = shifting_controls
    state.update(phase=phase, reorder=reorder)
    node = page.locator('[data-id=A]').element_handle()
    try:
        key = adapter(page, menu_button='.menu-trigger', timeout_ms=1500)._copy_key(node)
    finally:
        node.dispose()
    assert state['calls'] == 1
    assert key.source_message_id == 'A'
    assert page.evaluate('window.menuClicks') == ['A']
    events = page.evaluate('window.hoverEvents')
    assert events.count('enter-A') >= 2 and 'leave-A' in events
    if reorder:
        assert page.locator('.message').first.get_attribute('data-id') == 'B'
    assert page.locator('[data-e1-copy-target]').count() == 0


@pytest.mark.parametrize('phase', ['wait_for', 'click'])
def test_repeated_hover_shifts_are_bounded(shifting_controls, phase):
    import time
    page, state = shifting_controls
    state.update(phase=phase, remaining=100)
    node = page.locator('[data-id=A]').element_handle()
    started = time.monotonic()
    try:
        with pytest.raises(ExperimentError, match='^(menu_rerender_limit|copy_deadline_exceeded)$'):
            adapter(page, menu_button='.menu-trigger', timeout_ms=1500)._copy_key(node)
    finally:
        node.dispose()
    assert 1 <= state['calls'] <= 3
    # Bounded shared budget, with allowance for browser IPC/cleanup scheduling.
    assert time.monotonic() - started < 2.5
    assert page.evaluate('window.menuClicks') == []
    assert page.evaluate('navigator.clipboard.readText()').startswith('e1-no-link-')
    assert page.locator('[data-e1-copy-target]').count() == 0


@pytest.mark.parametrize('mode,code', [
    ('replace', 'message_target_lost'), ('replace-unmarked', 'message_target_lost'),
    ('lost', 'message_target_lost'), ('duplicate', 'message_target_not_unique'),
])
def test_hover_recovery_does_not_adopt_changed_target(shifting_controls, mode, code):
    page, state = shifting_controls
    state['mode'] = mode
    node = page.locator('[data-id=A]').element_handle()
    try:
        with pytest.raises(ExperimentError, match=f'^{code}$'):
            adapter(page, menu_button='.menu-trigger', timeout_ms=1500)._copy_key(node)
        assert node.evaluate("n => !n.hasAttribute('data-e1-copy-target')")
    finally:
        node.dispose()
    assert page.evaluate('window.menuClicks') == []
    assert page.evaluate('navigator.clipboard.readText()').startswith('e1-no-link-')
    assert page.locator('[data-e1-copy-target]').count() == 0


@pytest.mark.parametrize('kind', ['other', 'timeout'])
def test_hover_recovery_preserves_unrelated_errors(hover_menu_page, monkeypatch, kind):
    from playwright.sync_api import Error, TimeoutError, Locator
    page = hover_menu_page
    original = Locator.click
    error = TimeoutError('synthetic timeout') if kind == 'timeout' else Error('synthetic protocol failure')
    calls = []
    def click(value, *args, **kwargs):
        if value.evaluate("n => n.matches('.menu-trigger')"):
            calls.append(1)
            raise error
        return original(value, *args, **kwargs)
    monkeypatch.setattr(Locator, 'click', click)
    node = page.locator('[data-id=A]').element_handle()
    try:
        with pytest.raises(type(error)) as caught:
            adapter(page, menu_button='.menu-trigger')._copy_key(node)
        assert caught.value is error
    finally:
        node.dispose()
    assert calls == [1]
    assert page.evaluate('window.menuClicks') == []
    assert page.locator('[data-e1-copy-target]').count() == 0


def test_hover_shift_after_pointerdown_has_uncertain_result(shifting_controls, monkeypatch):
    from playwright.sync_api import TimeoutError, Locator
    page, state = shifting_controls
    state['remaining'] = 0
    original = Locator.click
    calls = []
    def click(value, *args, **kwargs):
        if value.evaluate("n => n.matches('.menu-trigger')"):
            calls.append(1)
            box = value.bounding_box()
            page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
            page.mouse.down()
            try:
                value.evaluate('''button => {
                    const card = button.closest('.message');
                    const prefix = document.createElement('div'); prefix.style.height = '1000px';
                    card.before(prefix); button.remove();
                }''')
            finally:
                page.mouse.up()
            raise TimeoutError('synthetic loss of response after pointerdown')
        return original(value, *args, **kwargs)
    monkeypatch.setattr(Locator, 'click', click)
    node = page.locator('[data-id=A]').element_handle()
    try:
        with pytest.raises(ExperimentError, match='^copy_menu_open_result_uncertain$'):
            adapter(page, menu_button='.menu-trigger', timeout_ms=1500)._copy_key(node)
    finally:
        node.dispose()
    assert calls == [1]
    assert page.evaluate('window.menuClicks') == []
    assert page.evaluate('navigator.clipboard.readText()').startswith('e1-no-link-')
    assert page.locator('[data-e1-copy-target]').count() == 0


@pytest.fixture
def preflight_controls_page(shifting_controls, monkeypatch):
    """Shift after native hover but BEFORE its caller can sample a baseline."""
    from playwright.sync_api import Locator, TimeoutError
    page, injection = shifting_controls
    injection['remaining'] = 0
    state = {'mode': 'early-shift', 'remaining': 1, 'reorder': False,
             'hover_targets': [], 'returned_positions': [], 'waits': [], 'on_timeout': None}
    native_hover = Locator.hover
    native_wait = Locator.wait_for
    def position():
        return page.evaluate('''() => {
            const n = document.querySelector('[data-id=A]');
            if (!n) return null;
            const r = n.getBoundingClientRect(); return [r.x, r.y, r.width, r.height];
        }''')
    def hover(value, *args, **kwargs):
        state['hover_targets'].append(value.get_attribute('data-id'))
        result = native_hover(value, *args, **kwargs)
        before = position()
        if state['remaining']:
            state['remaining'] -= 1
            if state['mode'] == 'early-shift':
                value.evaluate('''(card, reorder) => {
                    const timeline = document.querySelector('#timeline');
                    if (reorder) card.before(document.querySelector('[data-id=B]'));
                    const prefix = document.createElement('div'); prefix.style.height = '1000px';
                    card.before(prefix); timeline.scrollTop += 1300;
                }''', state['reorder'])
                page.wait_for_function("() => !document.querySelector('[data-id=A] .menu-trigger')", timeout=500)
            elif state['mode'] == 'no-shift':
                page.mouse.move(1, 1)  # Loss of hover without moving/replacing the card.
                page.wait_for_function("() => !document.querySelector('[data-id=A] .menu-trigger')", timeout=500)
            elif state['mode'] == 'lost':
                value.evaluate('card => card.remove()')
            elif state['mode'] == 'replace':
                value.evaluate('card => card.replaceWith(card.cloneNode(true))')
            elif state['mode'] == 'duplicate':
                value.evaluate('card => card.after(card.cloneNode(true))')
        state['returned_positions'].append({'before': before, 'returned': position()})
        # Old _copy_key samples its geometry only AFTER this function returns.
        return result
    def wait(value, *args, **kwargs):
        entry = None
        if not page.evaluate('window.menuClicks.length'):
            entry = {'before': position(), 'budget_ms': kwargs.get('timeout')}
            state['waits'].append(entry)
        try:
            return native_wait(value, *args, **kwargs)
        except TimeoutError:
            if entry is not None:
                entry['after'] = position()
                if state['on_timeout']:
                    state['on_timeout']()
            raise
    monkeypatch.setattr(Locator, 'hover', hover)
    monkeypatch.setattr(Locator, 'wait_for', wait)
    return page, state


def assert_missing_controls_preflight_passes(page, state):
    checked = adapter(page, menu_button='.menu-trigger', timeout_ms=1500,
                      chat_title='#chat-title')
    checked.expected_title = 'Synthetic Chat'
    checked.preflight()  # Exercise title check, first-card selection, nonce, menu and full ID.
    assert state['hover_targets'] == ['A', 'A']
    assert page.evaluate('window.menuClicks') == ['A']
    assert page.evaluate('navigator.clipboard.readText()') == 'https://web.max.ru/test/SyntheticChat/A'
    assert state['waits'][0]['before'] == state['waits'][0]['after']
    assert state['waits'][0]['before'] == state['returned_positions'][0]['returned']
    assert 0 < state['waits'][0]['budget_ms'] <= 500
    assert page.locator('[data-e1-copy-target]').count() == 0


@pytest.mark.parametrize('reorder', [False, True])
def test_preflight_rehovers_after_shift_before_baseline(preflight_controls_page, reorder):
    page, state = preflight_controls_page
    state['reorder'] = reorder
    assert_missing_controls_preflight_passes(page, state)
    assert state['returned_positions'][0]['before'] != state['returned_positions'][0]['returned']
    events = page.evaluate('window.hoverEvents')
    assert events.count('enter-A') >= 2 and 'leave-A' in events
    if reorder:
        assert page.locator('.message').first.get_attribute('data-id') == 'B'


def test_preflight_rehovers_without_geometry_change(preflight_controls_page):
    page, state = preflight_controls_page
    state['mode'] = 'no-shift'
    assert_missing_controls_preflight_passes(page, state)
    assert state['returned_positions'][0]['before'] == state['returned_positions'][0]['returned']


def test_preflight_missing_controls_exhausts_three_attempts(preflight_controls_page):
    page, state = preflight_controls_page
    state.update(mode='no-shift', remaining=100)
    with pytest.raises(ExperimentError, match='^(menu_rerender_limit|copy_deadline_exceeded)$'):
        adapter(page, menu_button='.menu-trigger', timeout_ms=1500).preflight()
    assert state['hover_targets'] == ['A', 'A', 'A']
    assert len(state['waits']) == 3
    assert page.evaluate('window.menuClicks') == []
    assert page.evaluate('navigator.clipboard.readText()').startswith('e1-no-link-')
    assert page.locator('[data-e1-copy-target]').count() == 0


def test_preflight_missing_controls_uses_original_deadline(preflight_controls_page, monkeypatch):
    from types import SimpleNamespace
    import time
    from max_logistics_collector import max_browser as module
    page, state = preflight_controls_page
    state.update(mode='no-shift', remaining=100)
    now = time.monotonic
    offset = [0]
    # Isolate the product clock; Playwright's own timers remain real and unchanged.
    monkeypatch.setattr(module, 'time', SimpleNamespace(monotonic=lambda: now() + offset[0]))
    def expire():
        offset[0] += 2
    state['on_timeout'] = expire
    with pytest.raises(ExperimentError, match='^copy_deadline_exceeded$'):
        adapter(page, menu_button='.menu-trigger', timeout_ms=1500).preflight()
    assert state['hover_targets'] == ['A']
    assert len(state['waits']) == 1 and 0 < state['waits'][0]['budget_ms'] <= 500
    assert page.evaluate('window.menuClicks') == []
    assert page.locator('[data-e1-copy-target]').count() == 0


@pytest.mark.parametrize('mode,code', [
    ('lost', 'message_target_lost'), ('replace', 'message_target_lost'),
    ('duplicate', 'message_target_not_unique'),
])
def test_preflight_missing_controls_never_adopts_another_card(preflight_controls_page, mode, code):
    page, state = preflight_controls_page
    state['mode'] = mode
    with pytest.raises(ExperimentError, match=f'^{code}$'):
        adapter(page, menu_button='.menu-trigger', timeout_ms=1500).preflight()
    assert state['hover_targets'] == ['A']
    assert page.evaluate('window.menuClicks') == []
    assert page.evaluate('navigator.clipboard.readText()').startswith('e1-no-link-')
    assert page.locator('[data-e1-copy-target]').count() == 0
