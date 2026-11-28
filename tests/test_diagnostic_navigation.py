"""Observed sidebar button.cell/h3.title structure, synthetic chat transitions.

Only disposable profiles and locally fulfilled HTML. Never real MAX.
"""
import json,time
import pytest
from tests.test_refresh_diagnostic import page,html,adapter,make_stand
from tests.test_diagnostic_readiness import SHELL
from max_logistics_collector.refresh_diagnostic import wait_for_history,select_chat,Limits,DiagnosticStop,supervise
from max_logistics_collector.history_reply_probe import AuthRequired
from max_logistics_collector.experiment import ExperimentError


def sidebar(mode='closed'):
    title='Некачественная загрузка'
    buttons=['Другой чат'] if mode=='missing' else [title]*(2 if mode=='ambiguous' else 1)
    rows=''.join('<button class="cell"><h3 class="title">'+t+'</h3></button>' for t in buttons)
    script='''<script>window.sidebarClicks=0;
    for(const s of ['#title','.history','[data-testid=composer]'])document.querySelector(s).style.display='none';
    document.querySelectorAll('.cell').forEach(n=>n.addEventListener('click',()=>{
      window.sidebarClicks++;for(const s of ['#title','.history','[data-testid=composer]'])document.querySelector(s).style.display='';
    }));</script>'''
    return html()+'<div class="scrollListScrollable">'+rows+'</div>'+script


def ready(page,tmp_path,mode='closed',seconds=8):
    page.set_content(sidebar(mode));a,b=adapter(page,tmp_path,Limits(seconds=seconds))
    state=wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title,allow_chat_list=True)
    return a,b,state


def test_ready_sidebar_selects_unique_chat_and_confirms_full_key(page,tmp_path):
    a,b,state=ready(page,tmp_path);deadline=b.deadline
    assert state['chat_rows_visible']==state['matching_chat_rows']==1 and not state['history_visible']
    result=select_chat(a,b,a.diagnostics)
    assert result['confirmed'] and 'target_history_ready' in result['actions']
    assert page.evaluate('sidebarClicks')==1 and b.copies==len(b.keys)==1 and b.scrolls==0
    assert b.deadline==deadline and all(k.chat_id==a.scope.chat_id for k in b.keys)
    assert a.recovery_enabled



@pytest.mark.parametrize('variant', ['sidebar', 'outside', 'two_fields', 'legacy'])
def test_naiti_search_requires_one_sidebar_field(page, tmp_path, variant):
    a, b, _ = ready(page, tmp_path, 'missing')
    page.evaluate("""variant=>{
        const control='<div class="header"><div class="addition"><div class="search">'+
          '<div class="input input--m input--default"><input type="text" class="field" placeholder="Найти"></div>'+
          '</div></div></div>';
        const mount=variant==='outside'?control:
          '<aside class="aside"><div class="aside">'+control+(variant==='two_fields'?control:'')+'</div></aside>';
        document.body.insertAdjacentHTML('beforeend',mount);
        window.searchInputs=[];
        document.querySelectorAll('input.field').forEach(field=>field.addEventListener('input',()=>{
            window.searchInputs.push(field.value);
            document.querySelector('.cell h3').textContent=field.value;
        }));
    }""", variant)
    if variant in ('outside','two_fields'):
        with pytest.raises(ExperimentError, match='navigation_search_not_unique_or_unavailable'):
            select_chat(a, b, a.diagnostics)
        assert page.evaluate('searchInputs') == []
        assert page.evaluate('sidebarClicks') == b.copies == 0
        return
    result = select_chat(a, b, a.diagnostics)
    assert result['confirmed'] and 'search_exact_title' in result['actions']
    assert page.evaluate('searchInputs') == [a.expected_title]
    assert page.evaluate('sidebarClicks') == b.copies == len(b.keys) == 1
    assert all(key.chat_id == a.scope.chat_id for key in b.keys)


def test_already_open_chat_is_confirmed_without_sidebar_input(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=8));page.evaluate('window.sidebarClicks=0')
    state=wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title,allow_chat_list=True)
    result=select_chat(a,b,a.diagnostics)
    assert state['title_matches'] and result['confirmed'] and 'target_already_open' in result['actions']
    assert page.evaluate('sidebarClicks')==0 and b.copies==len(b.keys)==1


@pytest.mark.parametrize('mode,reason',[('ambiguous','navigation_ambiguous_title'),('missing','navigation_target_unavailable')])
def test_bad_sidebar_never_selects_an_arbitrary_chat(page,tmp_path,mode,reason):
    a,b,state=ready(page,tmp_path,mode)
    if mode=='missing':page.locator('body').evaluate("n=>n.insertAdjacentHTML('beforeend','<input placeholder=\"Поиск\">')")
    with pytest.raises(Exception,match=reason):select_chat(a,b,a.diagnostics)
    assert page.evaluate('sidebarClicks')==0 and b.copies==b.scrolls==len(b.keys)==0


@pytest.mark.parametrize('auth',[False,True])
def test_shell_and_auth_never_become_ready_chat_list(page,tmp_path,auth):
    page.set_content('<button>Войти</button>' if auth else SHELL)
    a,b=adapter(page,tmp_path,Limits(seconds=.35));deadline=b.deadline
    with pytest.raises(AuthRequired if auth else DiagnosticStop):
        wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title,allow_chat_list=True)
    assert b.deadline==deadline and b.copies==b.scrolls==0


def test_deadline_during_selection_prevents_native_input_and_copy(page,tmp_path):
    a,b,state=ready(page,tmp_path)
    def expire(row):b.deadline=time.monotonic()-1;b.check()
    a.prepare_chat_row=expire
    with pytest.raises(DiagnosticStop,match='time_limit'):select_chat(a,b,a.diagnostics)
    assert page.evaluate('sidebarClicks')==0 and b.copies==b.scrolls==0


def test_same_title_does_not_accept_a_foreign_full_chat_key(page,tmp_path):
    a,b,state=ready(page,tmp_path)
    page.evaluate("document.querySelector('.messageWrapper').dataset.id='FOREIGN'")
    page.evaluate("()=>{navigator.clipboard.writeText=async x=>{window.syntheticClip=x.replace('SYNTHETIC-CHAT-V1','OTHER-CHAT')}}")
    with pytest.raises(ExperimentError,match='link_identity_mismatch'):select_chat(a,b,a.diagnostics)
    assert not b.keys and b.copies>=1


def test_offscreen_sidebar_positioning_uses_common_scroll_budget(page,tmp_path):
    a,b,state=ready(page,tmp_path)
    page.locator('.scrollListScrollable').evaluate("n=>{n.style.cssText='height:100px;overflow:auto';n.firstElementChild.style.cssText='margin-top:150px;height:40px';n.querySelector('h3').style.margin='0'}")
    select_chat(a,b,a.diagnostics)
    assert b.scrolls==1 and b.copies==1 and page.evaluate('sidebarClicks')==1


def test_worker_selects_chat_and_only_writes_synthetic_copy(tmp_path):
    root,source,settings=make_stand(tmp_path);original=(source/'messages.sqlite3').read_bytes()
    settings['fixture_html']=sidebar()
    value=supervise(settings,Limits(seconds=20,unique=2,transition_ms=100),root/'attempts/test/result.json')
    assert value['coverage']=='unknown' and value['messages_read']==2 and value['worker_reaped']
    assert (source/'messages.sqlite3').read_bytes()==original
    events=json.loads((root/'attempts/test/telemetry.json').read_text(encoding='utf8'))['events']
    assert any(e['name']=='chat_navigation' and e.get('state',{}).get('chat_confirmed') for e in events)


def test_navigation_copy_limit_stops_before_another_attempt(page,tmp_path):
    a,b,state=ready(page,tmp_path);b.copies=b.limits.copies
    with pytest.raises(DiagnosticStop,match='copy_limit'):select_chat(a,b,a.diagnostics)
    assert page.evaluate('sidebarClicks')==0 and b.copies==b.limits.copies


def test_hung_native_selection_keeps_unknown_without_confirmation(tmp_path):
    root,source,settings=make_stand(tmp_path);original=(source/'messages.sqlite3').read_bytes()
    settings['fixture_html']=sidebar().replace('window.sidebarClicks++;','window.sidebarClicks++;while(true){};')
    value=supervise(settings,Limits(seconds=8),root/'attempts/test/result.json')
    assert value['status']=='time_limit' and value['coverage']=='unknown' and value['elapsed_s']<9.5
    assert value['worker_reaped'] and not value['worker_json_received']
    assert any(e['name']=='chat_selection' and e['event']=='begin' for e in value['telemetry']['phase_events'])
    assert (source/'messages.sqlite3').read_bytes()==original
    events=json.loads((root/'attempts/test/telemetry.json').read_text(encoding='utf8'))['events']
    assert not any(e['name']=='chat_navigation' and e.get('state',{}).get('chat_confirmed') for e in events)
