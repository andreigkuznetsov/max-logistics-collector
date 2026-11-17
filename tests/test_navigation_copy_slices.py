"""Live-03 timing mechanism reproduced on synthetic native clipboard/menu UI."""
import json,time
from dataclasses import replace
import pytest
from tests.test_refresh_diagnostic import page,adapter
from max_logistics_collector.refresh_diagnostic import Limits,select_chat,DiagnosticStop
from max_logistics_collector.ui_recovery import UIExhausted
from max_logistics_collector.experiment import ExperimentError


def delay_trigger(a):
    original=a._event
    def event(name,**details):
        original(name,**details)
        if name in ('controls_click','context_click'):time.sleep(.6)
    a._event=event


def test_old_equal_slices_expire_before_input_with_operation_budget_left(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=8));a.recovery_enabled=True;delay_trigger(a)
    node=page.locator('.messageWrapper').first.element_handle()
    try:
        with pytest.raises(UIExhausted):a._copy_key(node)
    finally:node.dispose()
    assert page.evaluate('copyCalls')==0 and not b.keys and 1<=b.copies<=3
    captures=[json.loads(p.read_text(encoding='utf8')) for p in (tmp_path/'diagnostics').glob('copy-input-state-*.json')]
    assert any(v['budget']['attempt_remaining_ms']==0 and v['budget']['operation_remaining_ms']>0
               for v in captures if v['stage']=='before_context_click')


def test_working_operation_timeout_confirms_native_fresh_key_without_slice_workaround(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=20));a.contract=replace(a.contract,timeout_ms=30000)
    delay_trigger(a);deadline=b.deadline
    start=time.monotonic();result=select_chat(a,b,a.diagnostics);elapsed=time.monotonic()-start
    assert result['confirmed'] and len(b.keys)==1 and b.copies==1
    assert page.evaluate('copyCalls')==1 and b.scrolls==0 and b.deadline==deadline
    assert a.contract.timeout_ms==30000 and elapsed<3
    assert not hasattr(a,'copy_attempt_weights') and a.recovery_enabled


def test_weighted_navigation_still_rejects_foreign_full_key_and_restores_settings(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=8));a.copy_attempt_weights=(2,1,1)
    page.evaluate("()=>{navigator.clipboard.writeText=async x=>{window.syntheticClip=x.replace('SYNTHETIC-CHAT-V1','OTHER-CHAT')}}")
    with pytest.raises(ExperimentError,match='link_identity_mismatch'):select_chat(a,b,a.diagnostics)
    assert not b.keys and a.copy_attempt_weights==(2,1,1) and a.recovery_enabled


def test_weighted_navigation_cannot_reset_expired_deadline(page,tmp_path):
    a,b=adapter(page,tmp_path,Limits(seconds=8));b.deadline=time.monotonic()-1
    with pytest.raises(DiagnosticStop,match='time_limit'):select_chat(a,b,a.diagnostics)
    assert not b.keys and b.copies==0 and not hasattr(a,'copy_attempt_weights')
