"""Restored shipped reader, operation limits and directed-repeat policy."""
from contextlib import contextmanager
from dataclasses import replace,asdict
from pathlib import Path
from threading import Event
import json,time
import pytest
from tests.test_refresh_diagnostic import page,adapter,make_stand,PERIOD,SCOPE
from tests.test_diagnostic_attempts import root_at,legacy,permit,result
from max_logistics_collector.refresh_diagnostic import Limits,read_existing,supervise
from max_logistics_collector.diagnostic_attempts import registered_attempt,finish_attempt,attempt_state
from max_logistics_collector.refresh_sources import MaxSource
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.ui_recovery import UIUnsafe


def directed(root):
    policy=json.loads((root/'attempt-policy.json').read_text(encoding='utf8'))
    policy.update(format=2,total_limit=None,mode='directed_recovery',user_instruction='Explicit user directed recovery until reading works, no preset run count')
    (root/'attempt-policy.json').write_text(json.dumps(policy),encoding='utf8')


def test_directed_recovery_preserves_legacy_and_can_continue_after_four(tmp_path):
    root=root_at(tmp_path/'stand');legacy(root);directed(root)
    for n in range(2,7):
        sha=f'{n:040x}';permit(root,n,sha)
        with registered_attempt(root,sha) as attempt:
            result(attempt/'result.json','time_limit');finish_attempt(attempt,sha)
    state=attempt_state(root,strict=True)
    assert state['attempts_registered']==6 and state['allowed_total'] is None and state['remaining'] is None
    assert state['repeat_policy']=='directed_recovery' and (root/'live-attempt.json').exists()


@pytest.mark.parametrize('reason',['cancelled','AuthRequired','manual_auth_required'])
def test_directed_recovery_stops_for_operator_participation(tmp_path,reason):
    root=root_at(tmp_path/'stand');legacy(root,reason);directed(root);permit(root,2,'b'*40)
    with pytest.raises(ValueError,match='operator_participation'):
        with registered_attempt(root,'b'*40):pass
    assert attempt_state(root)['attempts_registered']==1


def test_same_source_repeat_requires_a_new_specific_hypothesis(tmp_path):
    root=root_at(tmp_path/'stand');legacy(root);directed(root);sha='b'*40
    permit(root,2,sha)
    with registered_attempt(root,sha) as attempt:result(attempt/'result.json');finish_attempt(attempt,sha)
    permit(root,3,sha)
    with pytest.raises(ValueError,match='verified_new_fix'):
        with registered_attempt(root,sha):pass
    path=root/'attempt-permits/live-03.json';value=json.loads(path.read_text())
    value['experiment']=dict(hypothesis='Test a changed explicit operation profile',changed_conditions=dict(operation_ms=30000))
    path.write_text(json.dumps(value))
    with registered_attempt(root,sha) as attempt:result(attempt/'result.json');finish_attempt(attempt,sha)
    permit(root,4,sha);path=root/'attempt-permits/live-04.json';new=json.loads(path.read_text());new['experiment']=value['experiment'];path.write_text(json.dumps(new))
    with pytest.raises(ValueError,match='verified_new_fix'):
        with registered_attempt(root,sha):pass


def test_directed_recovery_rejects_a_b_a_cycle_across_all_recorded_attempts(tmp_path):
    root=root_at(tmp_path/'stand');legacy(root);directed(root);sha='b'*40
    for n,name in ((2,'A'),(3,'B')):
        permit(root,n,sha);path=root/'attempt-permits'/f'live-{n:02}.json'
        value=json.loads(path.read_text());value['experiment']=dict(hypothesis=name,changed_conditions=dict(condition=name));path.write_text(json.dumps(value))
        with registered_attempt(root,sha) as attempt:result(attempt/'result.json');finish_attempt(attempt,sha)
    permit(root,4,sha);path=root/'attempt-permits/live-04.json';value=json.loads(path.read_text())
    value['experiment']=dict(hypothesis='A',changed_conditions=dict(condition='A'));path.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='verified_new_fix'):
        with registered_attempt(root,sha):pass
    assert attempt_state(root)['attempts_registered']==3


def test_directed_recovery_rejects_return_to_an_old_source_and_experiment(tmp_path):
    root=root_at(tmp_path/'stand');legacy(root);directed(root)
    for n,sha,name in ((2,'b'*40,'A'),(3,'c'*40,'B')):
        permit(root,n,sha);path=root/'attempt-permits'/f'live-{n:02}.json'
        value=json.loads(path.read_text());value['experiment']=dict(hypothesis=name,changed_conditions=dict(condition=name));path.write_text(json.dumps(value))
        with registered_attempt(root,sha) as attempt:result(attempt/'result.json');finish_attempt(attempt,sha)
    permit(root,4,'b'*40);path=root/'attempt-permits/live-04.json';value=json.loads(path.read_text())
    value['experiment']=dict(hypothesis='A',changed_conditions=dict(condition='A'));path.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='verified_new_fix'):
        with registered_attempt(root,'b'*40):pass
    assert attempt_state(root)['attempts_registered']==3


def test_existing_reader_filters_period_and_never_fabricates_coverage(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100))
    a.contract=replace(a.contract,timeout_ms=30000,max_scrolls=2)
    # Use the real read_pass and its current own-field/fresh-link implementation.
    batches=[]
    try:
        for batch in read_existing(a,b):batches.append(batch)
    except UIUnsafe as error:assert str(error)=='history_traversal_progress_unconfirmed'
    assert len(a.keys)==2 and all(k.chat_id==SCOPE.chat_id for k in a.keys)
    assert sum(len(batch.observations) for batch in batches)==2
    assert not any(batch.checked for batch in batches)


def test_restored_worker_saves_through_existing_update_transaction(tmp_path):
    root,source,settings=make_stand(tmp_path);original=(source/'messages.sqlite3').read_bytes()
    value=supervise(settings,Limits(seconds=25,unique=2,transition_ms=100),root/'attempts/test/result.json')
    assert value['coverage']=='unknown' and value['messages_read']==2 and value['unique']==2
    assert value['copies']==4 and value['worker_reaped'] and value['worker_result_state']=='valid'
    assert (source/'messages.sqlite3').read_bytes()==original


def test_normal_max_source_uses_the_same_restored_reader(page,tmp_path,monkeypatch):
    from max_logistics_collector import max_browser
    from tests.test_refresh_diagnostic import contract
    browser=tmp_path/'browser';private_directory(browser,exclusive=True)
    for name in ('browser-profile','reports'):private_directory(browser/name,exclusive=True)
    (browser/'probe-workspace.json').write_text('{"format":1,"purpose":"history-probe"}')
    (browser/'dom-contract.json').write_text(json.dumps(dict(format=1,**asdict(contract()))))
    (browser/'config.json').write_text(json.dumps(dict(chat_id=SCOPE.chat_id,chat_title='Некачественная загрузка',chat_url=page.url,
        ui_offset='+03:00',dom_contract=str(browser/'dom-contract.json'),loading=None,end=None)))
    @contextmanager
    def session(*args,**kwargs):yield page
    monkeypatch.setattr(max_browser,'browser_session',session)
    from max_logistics_collector import refresh_diagnostic as diag
    original=diag.read_existing;captured={}
    def bounded(a,b,**kwargs):
        captured.update(timeout=a.contract.timeout_ms,recovery=a.recovery_enabled)
        a.transition_wait_ms=100;a.contract=replace(a.contract,max_scrolls=2)
        yield from original(a,b,**kwargs)
    monkeypatch.setattr(diag,'read_existing',bounded)
    source=MaxSource(dict(chat_id=SCOPE.chat_id,browser_workspace=str(browser)))
    observations=[]
    try:
        with source.open(PERIOD,Event(),lambda x:None) as batches:
            for batch in batches:observations.extend(batch.observations)
    except UIUnsafe as error:assert str(error)=='history_traversal_progress_unconfirmed'
    assert captured==dict(timeout=30000,recovery=True) and len(observations)==2
