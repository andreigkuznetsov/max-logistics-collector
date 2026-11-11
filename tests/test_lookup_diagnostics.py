"""Original addressed lookup survives a later recovery using the same callback."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import json,time
import pytest
from tests.test_copy_dialog import setup,scenario,local
from max_logistics_collector.chat_navigation import ChatNavigator
from max_logistics_collector.message_lookup_time import saved_lookup_time,lookup_minute
from max_logistics_collector.ui_recovery import UIExhausted


def test_original_failed_lookup_is_not_overwritten_by_recovery(setup):
    with local(setup,recovery=True) as (a,*rest):
        a.contract=replace(a.contract,timeout_ms=30000)
        summary=Path(a.diagnostics.directory)/'legacy-navigation.json'
        save=lambda v:summary.write_text(json.dumps(v))
        original=ChatNavigator(a,deadline=time.monotonic()+45,save=save)
        with pytest.raises(UIExhausted):
            original.open_message('https://max.ru/c/TEST-CHAT/MISSING','Not in the loaded DOM')
        assert a.ui_operations['message_lookup']['attempts']==3
        recovery=ChatNavigator(a,deadline=a.deadline,save=save)
        recovery.open_message('https://max.ru/c/TEST-CHAT/SOURCE','Forwarded own body')
        assert json.loads(summary.read_text())['navigation_id']==recovery.report['navigation_id']
        read=lambda nav:json.loads((Path(a.diagnostics.directory)/('navigation-'+nav.report['navigation_id']+'.json')).read_text())
        before=read(original);after=read(recovery)
        assert before['expected_message_id']=='MISSING' and before['stage']=='message_unconfirmed'
        assert before['error_type']=='UIExhausted' and not before['message_confirmed']
        assert after['expected_message_id']=='SOURCE' and after['message_confirmed']
        assert before['navigation_id']!=after['navigation_id']


@pytest.mark.parametrize('source_offset,context_offset,expected',[
    ('+00:00','+03:00','2026-11-02T00:00'),
    (None,'+03:00','2026-11-01T21:00'),(None,None,None)])
def test_time_context_is_explicit_and_never_changes_saved_fields(source_offset,context_offset,expected):
    version=SimpleNamespace(message_time_raw='raw saved clock',message_time_value='2026-11-01T21:00',
        message_time_precision='minute',message_time_zone=source_offset)
    before=dict(vars(version))
    reading=saved_lookup_time(version,confirmed_ui_offset=context_offset)
    from max_logistics_collector.max_browser import parse_offset
    adapter=SimpleNamespace(offset=parse_offset('+03:00'))
    if expected:assert lookup_minute(adapter,reading).isoformat(timespec='minutes')==expected
    else:
        with pytest.raises(UIExhausted):lookup_minute(adapter,reading)
    assert vars(version)==before
