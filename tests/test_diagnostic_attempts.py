"""Attempt bookkeeping on fresh private synthetic directories, no browser/DB."""
from pathlib import Path
import json,multiprocessing as mp
import pytest
from max_logistics_collector.diagnostic_attempts import attempt_state,registered_attempt,finish_attempt,digest
from max_logistics_collector.refresh_diagnostic import write_json
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.access import AccessBusyError

SHA='a'*40


def root_at(path):
    private_directory(path,exclusive=True);private_directory(path/'attempts',exclusive=True)
    return path


def result(path,reason='synthetic_diagnosed_error'):
    write_json(path,dict(status='incomplete',coverage='unknown',checked=[],stop_reason=reason,messages_read=0))


def legacy(root,reason='synthetic_diagnosed_error'):
    write_json(root/'live-attempt.json',dict(started='2026-11-16T05:15:24+00:00',source_commit=SHA))
    private_directory(root/'attempts/live-01',exclusive=True);result(root/'attempts/live-01/result.json',reason)
    write_json(root/'attempt-policy.json',dict(format=1,total_limit=4,legacy=dict(
        marker_sha256=digest(root/'live-attempt.json'),result_sha256=digest(root/'attempts/live-01/result.json'))))


def permit(root,n,sha):
    private_directory(root/'attempt-permits')
    private_directory(root/'checks')
    for name in ('tests.xml','review.md'):(root/'checks'/name).write_text('synthetic PASS',encoding='utf8')
    write_json(root/'attempt-permits'/f'live-{n:02}.json',dict(format=1,number=n,source_commit=sha,
        diagnosis='Established synthetic failure',verified_fix='Locally checked fix',restart_from_chat_entry=True,
        previous_result_sha256=digest(root/'attempts'/f'live-{n-1:02}'/'result.json'),
        proofs=[dict(path='checks/'+name,sha256=digest(root/'checks'/name)) for name in ('tests.xml','review.md')]))


def test_explicit_new_authorization_after_time_limit_is_bound_to_attempt_and_fix(tmp_path):
    root=root_at(tmp_path/'stand');legacy(root);permit(root,2,'b'*40)
    with registered_attempt(root,'b'*40) as attempt:
        result(attempt/'result.json','time_limit');finish_attempt(attempt,'b'*40)
    permit(root,3,'c'*40);path=root/'attempt-permits/live-03.json'
    with pytest.raises(ValueError,match='after_limit'):
        with registered_attempt(root,'c'*40):pass
    value=json.loads(path.read_text(encoding='utf8'))
    value['time_limit_authorization']=dict(attempt_number=3,source_commit='c'*40,
        previous_result_sha256=digest(root/'attempts/live-02/result.json'),restart_from_chat_entry=True,
        user_instruction='Explicit synthetic renewal for verified navigation fix, not cursor continuation')
    write_json(path,value)
    with registered_attempt(root,'c'*40) as attempt:
        result(attempt/'result.json');finish_attempt(attempt,'c'*40)
    assert attempt_state(root)['attempts_registered']==3 and attempt_state(root)['remaining']==1


@pytest.mark.parametrize('damage',['number','source','previous','restart','cancelled'])
def test_time_limit_renewal_cannot_authorize_other_attempt_or_cancel(tmp_path,damage):
    root=root_at(tmp_path/'stand');legacy(root);permit(root,2,'b'*40)
    with registered_attempt(root,'b'*40) as attempt:
        result(attempt/'result.json','cancelled' if damage=='cancelled' else 'time_limit');finish_attempt(attempt,'b'*40)
    permit(root,3,'c'*40);path=root/'attempt-permits/live-03.json'
    value=json.loads(path.read_text(encoding='utf8'))
    renewed=dict(attempt_number=3,source_commit='c'*40,previous_result_sha256=digest(root/'attempts/live-02/result.json'),
                 restart_from_chat_entry=True,user_instruction='Explicit fresh attempt after checked fix')
    if damage=='number':renewed['attempt_number']=4
    if damage=='source':renewed['source_commit']='b'*40
    if damage=='previous':renewed['previous_result_sha256']='0'*64
    if damage=='restart':renewed['restart_from_chat_entry']=False
    value['time_limit_authorization']=renewed;write_json(path,value)
    with pytest.raises(ValueError,match='after_limit'):
        with registered_attempt(root,'c'*40):pass
    assert attempt_state(root)['attempts_registered']==2


def test_inspect_unused_legacy_and_unfinished_is_truthful_and_read_only(tmp_path):
    root=root_at(tmp_path/'stand');before=list(root.rglob('*'))
    assert attempt_state(root)['live_started'] is False
    assert before==list(root.rglob('*'))
    legacy(root);marker=(root/'live-attempt.json').read_bytes()
    state=attempt_state(root);assert state['live_started'] and state['attempts_registered']==1 and state['remaining']==3
    permit(root,2,'b'*40)
    with registered_attempt(root,'b'*40):pass
    state=attempt_state(root)
    assert state['attempts_registered']==2 and state['attempts'][-1]['state']=='registered_without_completion'
    with pytest.raises(ValueError,match='unfinished'): 
        with registered_attempt(root,'c'*40):pass
    assert (root/'live-attempt.json').read_bytes()==marker


def test_four_total_including_legacy_and_no_marker_deletion(tmp_path):
    root=root_at(tmp_path/'stand');legacy(root);marker=(root/'live-attempt.json').read_bytes()
    for n in (2,3,4):
        sha=str(n)*40;permit(root,n,sha)
        with registered_attempt(root,sha) as attempt:
            result(attempt/'result.json');finish_attempt(attempt,sha)
    state=attempt_state(root)
    assert state['attempts_registered']==4 and state['remaining']==0
    with pytest.raises(ValueError,match='attempt_limit'):
        with registered_attempt(root,'5'*40):pass
    assert (root/'live-attempt.json').read_bytes()==marker
    assert len(list((root/'attempts').iterdir()))==4


def test_bad_or_missing_state_never_looks_unused(tmp_path):
    root=root_at(tmp_path/'stand');legacy(root)
    (root/'live-attempt.json').write_text('broken',encoding='utf8')
    state=attempt_state(root)
    assert state['state']=='invalid' and state['live_started'] and state['remaining'] is None
    with pytest.raises(ValueError):
        with registered_attempt(root,'b'*40):pass


@pytest.mark.parametrize('reason',['time_limit','copy_limit','scroll_limit','unique_limit','cancelled','AuthRequired'])
def test_no_retry_to_bypass_limit_cancel_or_auth(tmp_path,reason):
    root=root_at(tmp_path/'stand');legacy(root,reason);permit(root,2,'b'*40)
    with pytest.raises(ValueError,match='cannot_continue'):
        with registered_attempt(root,'b'*40):pass
    assert attempt_state(root)['attempts_registered']==1


def test_missing_proof_or_changed_fix_does_not_consume_attempt(tmp_path):
    root=root_at(tmp_path/'stand');legacy(root)
    with pytest.raises(OSError):
        with registered_attempt(root,'b'*40):pass
    permit(root,2,'b'*40);(root/'checks/tests.xml').write_text('changed',encoding='utf8')
    with pytest.raises(ValueError,match='proof_changed'):
        with registered_attempt(root,'b'*40):pass
    assert attempt_state(root)['attempts_registered']==1


def test_third_attempt_needs_new_verified_fix_and_policy_cannot_exceed_four(tmp_path):
    root=root_at(tmp_path/'stand');legacy(root);permit(root,2,'b'*40)
    with registered_attempt(root,'b'*40) as attempt:
        result(attempt/'result.json');finish_attempt(attempt,'b'*40)
    permit(root,3,'b'*40)
    with pytest.raises(ValueError,match='requires_verified_new_fix'):
        with registered_attempt(root,'b'*40):pass
    policy=json.loads((root/'attempt-policy.json').read_text(encoding='utf8'));policy['total_limit']=5
    write_json(root/'attempt-policy.json',policy)
    state=attempt_state(root)
    assert state['state']=='invalid' and state['live_started'] and state['remaining'] is None


@pytest.mark.parametrize('damage',['missing_marker','missing_legacy_materials','non_object_policy'])
def test_retained_legacy_policy_cannot_reset_used_attempt(tmp_path,damage):
    root=root_at(tmp_path/'stand');legacy(root)
    # Move only fresh synthetic test materials aside; never any actual stand file.
    (root/'live-attempt.json').rename(root/'archived-synthetic-marker.json')
    if damage=='missing_legacy_materials':(root/'attempts/live-01').rename(root/'archived-synthetic-result')
    if damage=='non_object_policy':write_json(root/'attempt-policy.json',[])
    state=attempt_state(root)
    assert state['state']=='invalid' and state['live_started'] is not False and state['remaining'] is None
    with pytest.raises(ValueError,match='requires_inspection'):
        with registered_attempt(root,'b'*40):pass
    assert not (root/'attempt-records').exists()


def hold_admission(root,ready,release):
    with registered_attempt(Path(root),SHA):ready.set();release.wait(10)


def test_concurrent_process_cannot_register_second_run(tmp_path):
    root=root_at(tmp_path/'stand');ctx=mp.get_context('spawn');ready=ctx.Event();release=ctx.Event()
    child=ctx.Process(target=hold_admission,args=(str(root),ready,release));child.start()
    try:
        assert ready.wait(8)
        with pytest.raises(AccessBusyError):
            with registered_attempt(root,SHA):pass
        assert attempt_state(root)['attempts_registered']==1
    finally:
        release.set();child.join(5)
        if child.is_alive():child.terminate();child.join(2)
    assert child.exitcode==0
