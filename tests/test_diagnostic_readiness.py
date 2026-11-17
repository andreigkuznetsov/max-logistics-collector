"""Observed startup-shell shape plus synthetic transitions. Never live MAX."""
from pathlib import Path
from threading import Event,Timer
import time,json
import pytest

from tests.test_refresh_diagnostic import page,html,contract,adapter,make_stand
from max_logistics_collector.refresh_diagnostic import wait_for_history,Budget,Limits,DiagnosticStop
from max_logistics_collector.message_refresh import RefreshCancelled,execute,Batch,run_records
from max_logistics_collector.history_reply_probe import AuthRequired
from max_logistics_collector.refresh_state import summarize,receipt
from max_logistics_collector.refresh_presentation import history,result_lines
from max_logistics_collector.desktop_workspace import DesktopSession
from tests.test_refresh_diagnostic import PERIOD,SCOPE

SHELL=(Path(__file__).parent/'fixtures/max_startup_shell.html').read_text(encoding='utf8')


def test_startup_transitions_to_observable_ready_chat_without_reset(page,tmp_path):
    page.set_content(SHELL)
    a,b=adapter(page,tmp_path,Limits(seconds=3));deadline=b.deadline
    page.evaluate('html=>setTimeout(()=>{document.open();document.write(html);document.close()},250)',html())
    state=wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title)
    assert state['history_count']==1 and state['title_matches'] and b.deadline==deadline
    assert b.copies==b.scrolls==len(b.keys)==0
    a.preflight() # Existing composer and fresh full chat-key guards still run.
    assert b.copies==1


def test_permanent_startup_shell_exhausts_same_deadline_without_logout_claim(page,tmp_path):
    page.set_content(SHELL);a,b=adapter(page,tmp_path,Limits(seconds=.35));deadline=b.deadline
    start=time.monotonic()
    with pytest.raises(DiagnosticStop,match='time_limit'):wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title)
    assert b.deadline==deadline and time.monotonic()-start<1.5
    assert b.copies==b.scrolls==len(b.keys)==0


def test_history_without_title_keeps_current_dom_evidence(page,tmp_path):
    page.locator('#title').evaluate('n=>n.remove()')
    a,b=adapter(page,tmp_path,Limits(seconds=.35))
    with pytest.raises(DiagnosticStop,match='time_limit'):wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title)
    snapshots=list((tmp_path/'diagnostics').glob('history-state-*.json'))
    assert len(snapshots)==1
    capture=json.loads(snapshots[0].read_text(encoding='utf8'))
    assert capture['count']==1 and capture['matches'][0]['message_count']==2
    assert b.copies==b.scrolls==0


def test_ambiguous_history_stops_before_native_input(page,tmp_path):
    page.locator('.history').evaluate('n=>n.after(n.cloneNode(true))')
    a,b=adapter(page,tmp_path)
    with pytest.raises(DiagnosticStop,match='readiness_ambiguous'):wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title)
    assert b.copies==b.scrolls==0


def test_existing_visible_auth_scenario_stops_without_login(page,tmp_path):
    page.set_content('<button>Войти</button>');a,b=adapter(page,tmp_path)
    with pytest.raises(AuthRequired):wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title)
    assert b.copies==b.scrolls==0


@pytest.mark.parametrize('cancelled',[False,True])
def test_expired_deadline_or_cancel_prevents_readiness_work(page,tmp_path,cancelled):
    a,b=adapter(page,tmp_path);b.deadline=time.monotonic()-1
    if cancelled:b.cancel.set()
    with pytest.raises(RefreshCancelled if cancelled else DiagnosticStop):
        wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title)
    assert b.copies==b.scrolls==0


def test_wrong_chat_is_not_treated_as_ready(page,tmp_path):
    page.locator('#title').evaluate("n=>n.textContent='Другой чат'");a,b=adapter(page,tmp_path)
    with pytest.raises(DiagnosticStop,match='target_chat_mismatch'):wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title)
    assert b.copies==0


def test_cancel_during_startup_wait_stops_without_new_deadline(page,tmp_path):
    page.set_content(SHELL);a,b=adapter(page,tmp_path);deadline=b.deadline
    timer=Timer(.15,b.cancel.set);timer.start()
    try:
        with pytest.raises(RefreshCancelled):wait_for_history(page,a.contract,b,a.diagnostics,a.expected_title)
    finally:timer.join()
    assert b.deadline==deadline and b.copies==b.scrolls==0


def test_worker_uses_startup_transition_and_only_writes_copy(tmp_path):
    from max_logistics_collector.refresh_diagnostic import supervise
    root,source,settings=make_stand(tmp_path)
    original=(source/'messages.sqlite3').read_bytes()
    ready=json.dumps(html()).replace('</','<\\/') # Do not close the outer HTML script inside a JS string.
    settings['fixture_html']=SHELL+'<script>setTimeout(()=>{document.open();document.write('+ready+');document.close()},250)</script>'
    value=supervise(settings,Limits(seconds=20,unique=2,transition_ms=100),root/'attempts/test/result.json')
    assert value['messages_read']==2 and value['coverage']=='unknown' and value['stop_reason']=='unique_limit'
    assert (source/'messages.sqlite3').read_bytes()==original


def test_incomplete_succeeded_run_is_not_a_ui_or_planning_success(tmp_path):
    from contextlib import contextmanager
    root,source,settings=make_stand(tmp_path)
    class Failure:
        scope=SCOPE
        @contextmanager
        def open(self,period,cancel,progress):yield iter([Batch(errors=('Синтетическая история не готова',))])
    result=execute(root/'saved',Failure(),PERIOD)
    with DesktopSession(root/'saved') as session:runs=run_records(session.store)
    run=next(r for r in runs if r.id==result.run_id)
    assert run.status=='succeeded' and receipt(run)['result']=='incomplete'
    state=summarize(runs,SCOPE)
    assert state['last_success'] is None and state['frontier'] is None and not state['checked']
    presented=history(runs,SCOPE)
    assert 'частично' in presented['status'] and not presented['backup_reading_complete']
    lines=result_lines(result,runs=runs)
    assert lines[0]=='Обновление выполнено частично'
    assert not any(line.startswith('Проверенный период:') for line in lines)
    # No scheduler is implemented for message_refresh; its planning/freshness API
    # is summarize/normal_period, not process exit or the low-level run flag.
