"""New preliminary callback on main's post-copy safety boundary; local DOM only."""
import json,time
import pytest
from tests.test_full_history import setup
from tests.test_history_reply import scenario
from max_logistics_collector import full_history as full
from max_logistics_collector.history_probe import load_probe_config
from max_logistics_collector.history_reply import confirm_relation
from max_logistics_collector.history_reply_probe import require_authenticated,AuthRequired
from max_logistics_collector.preliminary_links import PreliminaryLinks,PreliminaryJournal
from max_logistics_collector.managed import managed_open
from max_logistics_collector.storage import MessageKey,RequestedPeriod
from max_logistics_collector.private_files import private_directory


@pytest.mark.parametrize('state_name',['normal','draft','auth'])
def test_preliminary_callback_keeps_post_final_copy_quote_guard(setup,state_name):
    root,browser,sha,state=setup
    state.update(late_quote_state=state_name,late_copy_number=4)
    cfg,contract,scope,offset=load_probe_config(browser)
    period=RequestedPeriod('2000-01-01T00:00:00+00:00','2030-01-01T00:00:00+00:00')
    info=json.loads((root/'trial.json').read_text())
    directory=root/'handler-quote';private_directory(directory,exclusive=True)
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        run=store.start_run(scope,'browser',period)
        with full.browser_session(browser/'browser-profile','https://web.max.ru') as page:
            adapter=full.HistoryAdapter(page,contract,scope,period,offset,expected_title=cfg['chat_title'],deadline=time.monotonic()+30,diagnostics=full.HistoryDiagnostics(directory))
            handler=PreliminaryLinks(adapter,PreliminaryJournal(root/'quote-preliminary.json'),store,lambda:run)
            adapter.link_handler=handler
            try:
                def read():return confirm_relation(adapter,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:require_authenticated(page))
                if state_name=='normal':assert read()['source'].source_message_id=='SOURCE'
                else:
                    with pytest.raises(AuthRequired if state_name=='auth' else RuntimeError,match='manual_auth_required' if state_name=='auth' else 'user_editor_content_present'):read()
                assert handler.anchor is not None
            finally:handler.close()
        store.finish_run(run,'succeeded',coverage_status='unknown')
    assert state['late_state_applied'] and state['closed']
    assert state['quote_clicks']==(1 if state_name=='normal' else 0)
    assert state['draft_after']==('USER DRAFT' if state_name=='draft' else '')
    assert state['late_auth_present']==(state_name=='auth')
