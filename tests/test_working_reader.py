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


def test_existing_addressed_mode_ignores_unsupported_metadata_on_an_unselected_day(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100))
    a.contract=replace(a.contract,timeout_ms=30000,max_scrolls=2)
    page.locator('.history').evaluate('''n=>{
        const day=n.querySelector('.day').cloneNode(true);day.textContent='2026-11-16';
        const other=n.querySelector('.messageWrapper').cloneNode(true);other.dataset.id='UNSELECTED';
        other.querySelector('.meta.meta--text').append(document.createElement('span'));
        n.append(day,other);
    }''')
    values=[]
    try:
        for batch in read_existing(a,b):values.extend(batch.observations)
    except UIUnsafe as error:assert str(error)=='history_traversal_progress_unconfirmed'
    assert len(values)==2 and all(v.key.source_message_id!='UNSELECTED' for v in values)


def test_selected_day_unsupported_meta_is_not_silently_skipped_and_has_private_evidence(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100))
    page.locator('.messageWrapper').first.locator('.meta.meta--text').evaluate('n=>n.append(document.createElement("span"))')
    from max_logistics_collector.ui_recovery import UIFieldUnavailable
    node=page.locator('.messageWrapper').first.element_handle()
    try:
        with pytest.raises(UIFieldUnavailable,match='unsupported_meta_structure'):a._fields(node,day=PERIOD.requested_from.date())
    finally:node.dispose()
    evidence=json.loads(next((tmp_path/'diagnostics').glob('clock-*.json')).read_text(encoding='utf8'))
    assert evidence['stage']=='own_structure' and evidence['dom']['match_count_at_capture']==1
    assert not b.keys and b.copies==0


def test_clock_event_reports_successful_fields_without_counting_a_boundary_as_message(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100))
    card=page.locator('.messageWrapper').first
    node=card.element_handle()
    try:
        a._read_card_recovering(node,PERIOD.requested_from.date(),'2026-11-15')
        card.locator('.meta.meta--text .text').evaluate('n=>n.textContent="11:59"')
        a._read_card_recovering(node,PERIOD.requested_from.date(),'2026-11-15')
    finally:node.dispose()
    events=[json.loads(line) for line in (tmp_path/'diagnostics/events.jsonl').read_text(encoding='utf8').splitlines()]
    clocks=[e for e in events if e['stage']=='existing_reader_clock']
    assert [e['in_period'] for e in clocks]==[True,False]
    assert all(set(e)=={'monotonic','stage','day','local','in_period'} for e in clocks)
    assert clocks[-1]['local']=='2026-11-15T11:59:00'
    assert b.copies==0 and not b.keys


@pytest.mark.parametrize('case,reason',[('unknown','unknown_card')])
def test_restored_reader_keeps_previous_raw_and_loading_guard(page,tmp_path,case,reason):
    marker='<div class="messageWrapper">Synthetic unknown</div>' if case=='unknown' else '<div class="loader"></div>'
    page.locator('.history').evaluate('(n,html)=>n.insertAdjacentHTML("beforeend",html)',marker)
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100));records=[]
    from max_logistics_collector.refresh_diagnostic import DiagnosticStop
    with pytest.raises(DiagnosticStop,match=reason):list(read_existing(a,b,record=records.append))
    shape=next(r['shape'] for r in records if r['stage']=='existing_reader_shape')
    assert shape['unknown']==(1 if case=='unknown' else 0)
    assert shape['busy']==(case=='busy') and b.copies==0 and not b.keys
    if case=='unknown':
        evidence=[json.loads(p.read_text(encoding='utf8')) for p in (tmp_path/'diagnostics').glob('history-state*.json')]
        assert next(v for v in evidence if v['stage']=='existing_reader_unknown_card')['count']==1


def test_wrapper_outside_history_does_not_become_a_missing_history_card(page,tmp_path):
    page.locator('body').evaluate('n=>n.insertAdjacentHTML("beforeend","<div class=messageWrapper>Outside history</div>")')
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100));a.contract=replace(a.contract,max_scrolls=2)
    records=[];values=[]
    try:
        for batch in read_existing(a,b,record=records.append):values.extend(batch.observations)
    except UIUnsafe as error:assert str(error)=='history_traversal_progress_unconfirmed'
    assert len(values)==2
    shapes=[r['shape'] for r in records if r['stage']=='existing_reader_shape']
    assert shapes and all((s['all'],s['selected'],s['unknown'],s['outside_history'])==(2,2,0,1) for s in shapes)


def test_only_explicit_old_and_new_user_periods_are_admitted(tmp_path):
    from max_logistics_collector.refresh_diagnostic import validate_settings
    root,source,settings=make_stand(tmp_path)
    assert validate_settings(settings)==root
    settings.update({'from':'2026-11-13T10:00:00+03:00','to':'2026-11-13T12:00:00+03:00'})
    assert validate_settings(settings)==root
    settings['to']='2026-11-13T12:01:00+03:00'
    with pytest.raises(ValueError,match='diagnostic_period'):validate_settings(settings)


def test_existing_service_classifier_and_history_loader_do_not_hide_loaded_messages(page,tmp_path):
    fixture=json.loads((Path(__file__).parent/'fixtures/service_events.json').read_text(encoding='utf8'))['members_added']
    page.locator('.history').evaluate('(n,s)=>n.insertAdjacentHTML("beforeend",s+"<div class=loader></div>")',fixture)
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100));a.contract=replace(a.contract,max_scrolls=2)
    records=[];values=[]
    try:
        for batch in read_existing(a,b,record=records.append):
            assert not batch.checked
            values.extend(batch.observations)
    except UIUnsafe as error:assert str(error)=='history_traversal_progress_unconfirmed'
    assert len(values)==2
    shape=next(r['shape'] for r in records if r['stage']=='existing_reader_shape')
    assert (shape['all'],shape['selected'],shape['unknown'],shape['service_observations'])==(3,2,0,1)
    assert shape['service_types']=={'members_added':1} and shape['busy']
    assert all('candidates' not in r['shape'] and 'participant_displays' not in json.dumps(r) for r in records if r['stage']=='existing_reader_shape')


def test_loading_inside_own_card_still_fails_without_observation(page,tmp_path):
    page.locator('.bubbleContent').first.evaluate('n=>n.insertAdjacentHTML("beforeend","<div class=loader></div>")')
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100));values=[]
    from max_logistics_collector.ui_recovery import UIExhausted
    with pytest.raises(UIExhausted):
        for batch in read_existing(a,b):values.extend(batch.observations)
    assert not values and not b.keys and b.copies==0


def test_observed_edited_meta_uses_existing_clock_parser_and_own_slot(page,tmp_path):
    # Model the previously confirmed prefix/LF raw form, not MAX's CSS rules.
    page.add_style_tag(content='.meta .edited {display:block}')
    page.locator('.meta.meta--text .text').first.evaluate('''n=>{
        n.setAttribute('role','button');n.innerHTML='<span class="edited">ред.</span>12:11';
    }''')
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100));a.contract=replace(a.contract,max_scrolls=2)
    values=[]
    try:
        for batch in read_existing(a,b):
            assert not batch.checked
            values.extend(batch.observations)
    except UIUnsafe as error:assert str(error)=='history_traversal_progress_unconfirmed'
    assert len(values)==2 and b.copies==2
    payload=json.loads(values[0].payload())
    assert 'ред.' not in json.dumps(payload['text'],ensure_ascii=False)
    assert values[0].message_time.raw=='ред.\n12:11'


@pytest.mark.parametrize('markup',[
    '<span class="edited">ред.</span><span class="edited">ред.</span>12:11',
    '<span class="other">ред.</span>12:11',
    '<span class="edited"><i>ред.</i></span>12:11',
    '<span class="edited">неизвестно</span>12:11',
])
def test_unknown_edited_meta_topology_still_fails(page,tmp_path,markup):
    page.locator('.meta.meta--text .text').first.evaluate('(n,html)=>{n.setAttribute("role","button");n.innerHTML=html}',markup)
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100))
    from max_logistics_collector.ui_recovery import UIFieldUnavailable
    node=page.locator('.messageWrapper').first.element_handle()
    try:
        with pytest.raises(UIFieldUnavailable,match='unsupported_meta_structure'):a._fields(node,day=PERIOD.requested_from.date())
    finally:node.dispose()
    assert b.copies==0 and not b.keys


@pytest.mark.parametrize('change_text',[False,True])
def test_native_copy_history_reflow_still_requires_same_card_fields(page,tmp_path,change_text):
    page.evaluate('''change=>{
        const original=navigator.clipboard.writeText;
        navigator.clipboard.writeText=async value=>{
            await original(value);
            if(!value.startsWith('https://max.ru/c/'))return;
            const root=document.querySelector('.history');
            const spacer=document.createElement('div');spacer.style.height='1000px';root.prepend(spacer);
            root.scrollTop=800;
            if(change)root.querySelector('.bubbleContent > .text').textContent='Changed synthetic own text';
        };
    }''',change_text)
    a,b=adapter(page,tmp_path,Limits(seconds=8,transition_ms=100))
    node=page.locator('.messageWrapper').first.element_handle()
    day=PERIOD.requested_from.date()
    try:
        fields=a._fields(node,day=day,day_raw='2026-11-15')
        key=a._copy_key(node)
        if change_text:
            from max_logistics_collector.ui_recovery import UITargetLost
            with pytest.raises(UITargetLost,match='copy_link_reading_changed'):
                a._confirm_message_reading(node,key,fields,day,'2026-11-15')
        else:assert a._confirm_message_reading(node,key,fields,day,'2026-11-15')==fields
    finally:node.dispose()
    assert b.copies==1 and b.scrolls==1
    events=[json.loads(line) for line in (tmp_path/'diagnostics/events.jsonl').read_text(encoding='utf8').splitlines()]
    assert any(e['stage']=='copy_history_position_change' for e in events)


def test_inline_max_source_uses_the_same_restored_reader(page,tmp_path,monkeypatch):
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
    # The fixture patches the browser in this process. A spawned worker would
    # get the real browser implementation and navigate outside this fixture.
    monkeypatch.setattr(MaxSource, 'open', lambda *a, **kw: pytest.fail('Inline browser fixture cannot start a worker'))
    source=MaxSource(dict(chat_id=SCOPE.chat_id,browser_workspace=str(browser)))
    observations=[]
    try:
        with source.open_in_process(PERIOD,Event(),lambda x:None) as batches:
            for batch in batches:observations.extend(batch.observations)
    except UIUnsafe as error:assert str(error)=='history_traversal_progress_unconfirmed'
    assert captured==dict(timeout=30000,recovery=True) and len(observations)==2
