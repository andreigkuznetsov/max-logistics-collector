"""Observed sanitized popover + synthetic capture/error cases; no real MAX."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import json
import pytest
from tests.test_copy_dialog import setup,scenario,local,owned_menu,copy_source
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.storage import MessageKey
from max_logistics_collector.copy_evidence import native_summary,record,error_chain
from max_logistics_collector.ui_recovery import budget_snapshot

def states(a,exclude=()):
    return sorted([json.loads(p.read_text()) for p in a.diagnostics.directory.glob('copy-input-state-*.json') if p not in exclude],key=lambda v:v['monotonic'])

def test_before_after_popup_actual_native_target_and_returned_key(setup):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);previous=set(a.diagnostics.directory.glob('copy-input-state-*.json'));key=copy_source(a)
        data=states(a,previous);before=next(v for v in data if v['stage']=='before_controls_click')
        after=next(v for v in data if v['stage']=='after_controls_click')
        assert before['button_count']==1 and before['buttons'][0]['attributes']['aria-expanded']=='false'
        assert before['associated_popups'][0]['count']==0
        assert after['buttons'][0]['attributes']['aria-expanded']=='true'
        assert after['associated_popups'][0]['count']==1 and after['visible_menu_count']==1
        assert after['copy_items']['count']==1 and after['copy_items']['visible_count']==1 # actual NBSP
        assert all(v['capture_elapsed_s']>=0 and v['budget']['session_remaining_ms']>0 for v in data)
        events=[json.loads(line) for line in (a.diagnostics.directory/'events.jsonl').read_text().splitlines()]
        native=[e for e in events if e['stage']=='native_copy_events'][-1]
        assert native['returned_full_key']['source_message_id']==key.source_message_id
        # The shared fixture's existing capture handler stops propagation of
        # the control click, while its visible effect/key are still confirmed.
        assert native['summary']['completed_primary_cycles']==2
        assert native['summary']['capture_sequence_status']=='complete_observed_cycles'
        assert all(e['trusted'] and e['input_target'] for e in native['events'])

def test_missing_item_and_owned_recovery_keep_original_cause(setup):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a,'missing_item');a.contract=replace(a.contract,timeout_ms=3000)
        with pytest.raises(Exception):copy_source(a)
        data=states(a)
        waiting=[v for v in data if v['stage']=='after_copy_action_visible' and v['error_chain']]
        assert waiting and all(v['copy_items']['count']==0 for v in waiting)
        assert any(e['type']=='TimeoutError' and 'Call log:' in e['message'] and 'Скопировать ссылку' in e['message'] for v in waiting for e in v['error_chain'])
        recovered=[v for v in data if v['stage']=='copy_recovery_result']
        assert recovered and recovered[-1]['recovery']['completed_without_error']
        assert recovered[-1]['visible_menu_count']==0
        ReplyAuthorResolver(a).safe()

def test_capture_without_card_and_no_capped_menu_count(setup):
    with local(setup,recovery=True) as (a,*rest):
        a.page.evaluate('''()=>{for(let i=0;i<11;i++){const n=document.createElement('div');n.role='menu';n.textContent='Synthetic menu';document.body.append(n);}}''')
        a.diagnostics.copy_input_state('no_node',a.page,None,adapter=a)
        value=next(v for v in states(a) if v['stage']=='no_node')
        assert value['card_connected'] is None and value['button_count']==0
        assert value['menu_count']==11 and len(value['menus'])==8 and value['menus_truncated']

def test_capture_is_buffered_until_copy_finishes(setup):
    with local(setup,recovery=True) as (a,*rest):
        diag=a.diagnostics;baseline=len(states(a));diag.copy_active=True
        try:diag.copy_input_state('buffer_test',a.page,None,adapter=a)
        finally:diag.copy_active=False
        assert diag.pending and len(states(a))==baseline
        diag.flush();assert len(states(a))==baseline+1

def test_diagnostic_failure_does_not_hide_original_input_error(setup,monkeypatch):
    with local(setup,recovery=True) as (a,*rest):
        def bad(*args,**kwargs):raise OSError('synthetic diagnostic failure')
        monkeypatch.setattr(a.diagnostics,'copy_input_state',bad)
        error=ValueError('original input error')
        record(a,'test',None,error=error)
        assert str(error)=='original input error' and 'diagnostic_failed' in error.__notes__[0]

def test_candidate_result_survives_later_candidate_failure(setup):
    from tests.test_textless_lookup import install_window,window_data
    from tests.test_ui_recovery import install
    from max_logistics_collector.storage import MessageTimeReading
    with local(setup,recovery=True) as (a,*rest):
        data=window_data('same_minute');data['rows']=[r for r in data['rows'] if r['id'] in ('TARGET','NEIGHBOR')]
        install_window(a,'same_minute',data_override=data);install(a)
        from max_logistics_collector.chat_navigation import ChatNavigator
        native=a._copy_key;saved=[];calls=[]
        nav=ChatNavigator(a,deadline=a.deadline,save=lambda v:saved.append(json.loads(json.dumps(v))))
        def copy(node):
            calls.append(1)
            if len(calls)==2:raise ValueError('second candidate failed')
            return native(node)
        a._copy_key=copy
        key=MessageKey('max','max_link','TEST-CHAT','TARGET')
        clock=MessageTimeReading('saved',data['saved_value'],'minute',data['saved_offset'])
        with pytest.raises(ValueError,match='second candidate'):
            ReplyAuthorResolver(a,save=nav._lookup_evidence).find(key,None,allow_scroll=False,expected_time=clock)
        results=saved[-1]['candidate_results']
        assert len(results)==2
        assert results[0]['obtained_key'] is not None and results[0]['identity_checks_passed']
        assert results[1]['obtained_key'] is None and results[1]['error_chain'][0]['type']=='ValueError'

def test_auth_state_is_not_captured(setup):
    with local(setup,recovery=True) as (a,*rest):
        before=len(states(a))
        a.page.evaluate('''()=>{const n=document.createElement('input');n.type='password';document.body.append(n);}''')
        a.diagnostics.copy_input_state('auth_test',a.page,None,adapter=a)
        assert len(states(a))==before

def test_other_dialog_input_values_are_never_serialized(setup):
    with local(setup,recovery=True) as (a,*rest):
        a.page.evaluate('''()=>{const d=document.createElement('div');d.role='dialog';
          d.innerHTML='<input value="PRIVATE_SENTINEL"><textarea>PRIVATE_SENTINEL</textarea>';document.body.append(d);}''')
        a.diagnostics.copy_input_state('foreign_dialog_test',a.page,None,adapter=a)
        value=next(v for v in states(a) if v['stage']=='foreign_dialog_test')
        assert value['dialog_count']==1 and 'PRIVATE_SENTINEL' not in json.dumps(value)

def test_root_textarea_popup_value_is_never_serialized(setup):
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a)
        node=a.page.locator('.history .messageWrapper').nth(1).element_handle()
        try:
            node.evaluate('''n=>{const t=document.createElement('textarea');t.id='input-root-target';
              t.textContent='ROOT_PRIVATE_SENTINEL';document.body.append(t);
              n.querySelector('.messageControls button:not([aria-label])').setAttribute('aria-controls',t.id);}''')
            a.diagnostics.copy_input_state('root_input_test',a.page,node,selector=a.contract.menu_button,adapter=a)
        finally:node.dispose()
        value=next(v for v in states(a) if v['stage']=='root_input_test')
        assert value['associated_popups'][0]['count']==1
        assert value['associated_popups'][0]['matches'][0]['content_omitted']
        assert 'ROOT_PRIVATE_SENTINEL' not in json.dumps(value)

def test_read_only_budget_and_incomplete_native_summary():
    a=SimpleNamespace(deadline=0)
    assert budget_snapshot(a)['session_remaining_ms']==0 and a.deadline==0
    events=[{'event':'pointerdown','trusted':True,'button':0,'pointer_id':1,'input_target_token':1}]
    assert native_summary(events)['unpaired_observed_pointerdowns']==1
    assert native_summary(events)['capture_sequence_status']=='unconfirmed_from_capture'
    assert native_summary(events,dropped=1)['unpaired_observed_pointerdowns'] is None
    inner=RuntimeError('original');outer=ValueError('wrapper');outer.__context__=inner
    assert [e['message'] for e in error_chain(outer)]==['wrapper','original']
