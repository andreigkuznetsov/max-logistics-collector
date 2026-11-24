"""Synthetic integration of bounded history with main's v4 and identity guards."""
from contextlib import contextmanager
from pathlib import Path
import json,time
import pytest
from tests.test_full_history import setup
from tests.test_history_reply import SCENARIO_DAY, scenario
from tests.test_author_association import local_page,KEY
from max_logistics_collector import full_history as full
from max_logistics_collector.storage import MessageKey, MessageTimeReading


def test_frozen_period_includes_lower_and_excludes_upper_after_reopen(setup):
    root,browser,sha,state=setup
    path=root/'trial.json';info=json.loads(path.read_text())
    info.update(requested_from='2026-11-01T06:00:00+00:00',requested_to='2026-11-01T06:02:00+00:00')
    path.write_text(json.dumps(info))
    report,data=full.execute(root,source_sha=sha,budget_s=90,scroll_limit=12,window_wait_ms=100)
    assert report['status']=='finished_bounded_unknown' and report['reopen_verified']
    assert report['cutoff']==info['requested_to'] and report['sets_equal'] is True
    assert {k.source_message_id for k in data[0]['messages']}=={'SOURCE','REPLY'}
    assert all(r.coverage_status=='unknown' for r in data[0]['runs'].values())
    path,stats,sheets=full.export_trial(root,root/'bounded.xlsx',ui_zone='Europe/Moscow',expected_count=2,with_replies=True,history_report=report)
    assert path.exists() and len(sheets['Сообщения'])==3
    assert dict(sheets['О выгрузке'][1:])['Временная граница текущей проверки (исключительно)']=='2026-11-01T09:02:00+03:00'


def test_card_absent_from_second_fragment_keeps_saved_history_and_unknown(setup,monkeypatch):
    root,browser,sha,state=setup;original=full.HistoryAdapter.read_pass
    def read(self,number):
        if number==2:
            self.page.locator('[data-key=DUPLICATE]').evaluate('n=>n.remove()')
        yield from original(self,number)
    monkeypatch.setattr(full.HistoryAdapter,'read_pass',read)
    report,data=full.execute(root,source_sha=sha,budget_s=90,scroll_limit=12,window_wait_ms=100)
    assert report['sets_equal'] is False and report['reopen_verified']
    assert [p['count'] for p in report['passes']]==[3,2]
    key=MessageKey('max','max_link','TEST-CHAT','DUPLICATE');message=data[0]['messages'][key]
    assert message.current_version.text=='Reply own body'
    assert len(data[0]['messages'])==3
    assert all(r.coverage_status=='unknown' for r in data[0]['runs'].values())
    path,stats,sheets=full.export_trial(root,root/'incomplete.xlsx',ui_zone='Europe/Moscow',expected_count=3,with_replies=True,history_report=report)
    assert stats['reply_count_complete'] is False
    assert all(row[-2]!='Ответа нет' for row in sheets['Сообщения'][1:])
    assert any('перечни сообщений двух проходов не совпали' in row[-2] for row in sheets['Сообщения'][1:])


@pytest.mark.parametrize('mutation',[None,'rebind','replace','gain_text'])
def test_textless_author_final_key_and_physical_card_recheck(local_page,mutation):
    page,adapter,resolver,records=local_page()
    page.locator('[data-key=A] > .bubble > .bubbleContent > .text').evaluate('n=>n.remove()')
    original=resolver.save
    def save(name,value):
        original(name,value)
        if name=='own-header.json' and not page.evaluate('window.integrationMutation||false'):
            page.evaluate('window.integrationMutation=true')
            if mutation=='rebind':page.evaluate("originalCard.dataset.key='B'")
            elif mutation=='replace':page.evaluate('originalCard.replaceWith(originalCard.cloneNode(true))')
            elif mutation=='gain_text':page.evaluate("()=>{const n=document.createElement('div');n.className='text';n.textContent='new body';originalCard.querySelector('.bubbleContent').append(n)}")
    resolver.save=save
    expected_time=MessageTimeReading('09:01','2030-01-02T09:01','minute','+03:00')
    if mutation is None:
        result=resolver.resolve(KEY,None,expected_time=expected_time)
        assert result.author.name=='Alice' and records['author-association.json']['same_physical_card']
    else:
        with pytest.raises(Exception,match='author_target_changed'):resolver.resolve(KEY,None,expected_time=expected_time)
        assert 'author-association.json' not in records
    assert resolver.inputs==0


@pytest.mark.parametrize('ui_state',['normal','draft','auth'])
def test_textless_quote_final_copy_guard_preserves_draft_and_auth(scenario,ui_state):
    from max_logistics_collector.max_browser import DomContract,parse_offset
    from max_logistics_collector.storage import RunScope
    from max_logistics_collector.history_reply import confirm_relation
    from max_logistics_collector.history_reply_probe import require_authenticated,AuthRequired
    from max_logistics_collector.reply_session import SafeReplyAdapter
    from max_logistics_collector.reply_diagnostics import ReplyDiagnostics
    from max_logistics_collector.private_files import private_directory
    probe,workspace,browser,sha,state=scenario
    state.update(late_quote_state=ui_state,late_copy_number=4)
    cfg=json.loads((browser/'dom-contract.json').read_text());cfg.pop('format')
    directory=workspace/'textless-quote';private_directory(directory,exclusive=True)
    with probe.browser_session(browser/'browser-profile','https://web.max.ru') as page:
        page.locator('[data-key=REPLY] .bubble > .bubbleContent > .text').evaluate('n=>n.remove()')
        adapter=SafeReplyAdapter(page,DomContract(**cfg),RunScope('max','max_link','TEST-CHAT'),None,parse_offset('+03:00'),expected_title='TEST CHAT',deadline=time.monotonic()+30,scroll_limit=0,diagnostics=ReplyDiagnostics(directory))
        expected_time=MessageTimeReading('09:01',f'{SCENARIO_DAY}T09:01','minute','+03:00')
        def read():
            return confirm_relation(adapter,MessageKey('max','max_link','TEST-CHAT','REPLY'),None,
                guard=lambda:require_authenticated(page),expected_time=expected_time)
        if ui_state=='normal':assert read()['source'].source_message_id=='SOURCE'
        else:
            with pytest.raises(AuthRequired if ui_state=='auth' else RuntimeError,match='manual_auth_required' if ui_state=='auth' else 'user_editor_content_present'):read()
    assert state['late_state_applied'] and state['closed']
    assert state['quote_clicks']==(1 if ui_state=='normal' else 0)
    assert state['draft_after']==('USER DRAFT' if ui_state=='draft' else '')
    assert state['late_auth_present']==(ui_state=='auth')


@pytest.mark.parametrize('deny_rollback',[False,True])
def test_storage_commit_uncertain_does_not_retry_finish_or_claim_success(setup,monkeypatch,deny_rollback):
    import sqlite3
    from max_logistics_collector.managed import _ManagedStore,managed_open
    root,browser,sha,state=setup
    original=_ManagedStore.observe;observes=[];finishes=[];denied=[]
    def observe(self,*args,**kwargs):
        observes.append(True)
        def authorizer(action,arg1,arg2,database,origin):
            if action==sqlite3.SQLITE_TRANSACTION and (arg1=='COMMIT' or (deny_rollback and arg1=='ROLLBACK')):
                denied.append(arg1);return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self._connection.set_authorizer(authorizer)
        try:return original(self,*args,**kwargs)
        finally:self._connection.set_authorizer(None)
    def finish(*args,**kwargs):
        finishes.append(True);raise AssertionError('unexpected finish after uncertain store write')
    monkeypatch.setattr(_ManagedStore,'observe',observe);monkeypatch.setattr(_ManagedStore,'finish_run',finish)
    report,data=full.execute(root,source_sha=sha,budget_s=60,scroll_limit=12,window_wait_ms=100)
    assert report['status']=='stopped' and report['storage_uncertain'] is True
    assert len(observes)==1 and not finishes and 'COMMIT' in denied
    assert ('ROLLBACK' in denied)==deny_rollback
    assert data is None and not report.get('reopen_verified') and not (root/'final-verified.sqlite3').exists()
    assert report['browser_closed']
    info=json.loads((root/'trial.json').read_text())
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        assert store.get_run(info['run_ids'][0]).status=='running'
        assert not store.list_run_observations(info['run_ids'][0])
