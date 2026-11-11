"""Post-final-copy safety survives quote recovery and its native proof."""
import json,time
import pytest
from tests.test_history_reply import scenario
from max_logistics_collector.max_browser import DomContract,parse_offset
from max_logistics_collector.storage import MessageKey,RunScope
from max_logistics_collector.reply_session import SafeReplyAdapter
from max_logistics_collector.reply_diagnostics import ReplyDiagnostics
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.history_reply import confirm_relation
from max_logistics_collector.history_reply_probe import require_authenticated,AuthRequired


@pytest.mark.parametrize('ui_state',['normal','draft','auth','chat'])
def test_recovery_quote_checks_ui_after_final_native_key(scenario,ui_state):
    probe,workspace,browser,sha,state=scenario
    state.update(late_quote_state=ui_state,late_copy_number=4)
    cfg=json.loads((browser/'dom-contract.json').read_text());cfg.pop('format')
    directory=workspace/'recovery-quote-guard';private_directory(directory,exclusive=True)
    with probe.browser_session(browser/'browser-profile','https://web.max.ru') as page:
        adapter=SafeReplyAdapter(page,DomContract(**cfg),RunScope('max','max_link','TEST-CHAT'),None,parse_offset('+03:00'),expected_title='TEST CHAT',deadline=time.monotonic()+45,diagnostics=ReplyDiagnostics(directory))
        adapter.recovery_enabled=True
        def read():return confirm_relation(adapter,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:require_authenticated(page))
        if ui_state=='normal':assert read()['source'].source_message_id=='SOURCE'
        elif ui_state=='auth':
            with pytest.raises(AuthRequired):read()
        else:
            with pytest.raises(Exception,match='user_editor_content_present' if ui_state=='draft' else 'reply_target_chat_changed'):read()
    assert state['late_state_applied'] and state['closed']
    assert state['quote_clicks']==(1 if ui_state=='normal' else 0)
    assert state['draft_after']==('USER DRAFT' if ui_state=='draft' else '')
    assert state['late_auth_present']==(ui_state=='auth')
