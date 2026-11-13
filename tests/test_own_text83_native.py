"""Actual addressed adapter + native guarded Copy on local fixture, never MAX."""
from pathlib import Path
import pytest
import own_text83 as task
from tests.test_copy_dialog import setup,scenario,local,owned_menu,copy_source
from max_logistics_collector.full_history import HistoryDiagnostics
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.reply_author import ReplyAuthorResolver


def test_actual_caller_adapter_native_copy_and_buffered_diagnostics(setup,monkeypatch):
    with local(setup,recovery=True) as (old,handler,store,run,root,progress):
        owned_menu(old)
        directory=root/'own-adapter-diag';private_directory(directory,exclusive=True)
        diagnostics=HistoryDiagnostics(directory)
        adapter=task.make_adapter(old.page,old.contract,old.scope,old.period,old.offset,
            expected_title=old.expected_title,deadline=old.deadline,diagnostics=diagnostics)
        def forbidden(*args,**kw):pytest.fail('author/reply verification is out of scope')
        monkeypatch.setattr(ReplyAuthorResolver,'own_header',forbidden);monkeypatch.setattr(ReplyAuthorResolver,'resolve',forbidden)
        assert adapter.contract.author is None
        assert copy_source(adapter).source_message_id=='SOURCE'
        assert adapter.page.evaluate('window.sourceInputs')==1
        assert adapter.page.evaluate('window.copyItemInputs')==1
        assert adapter.page.evaluate('window.replyInputs')==0
        assert not diagnostics.copy_active and not diagnostics.pending
        assert list(directory.glob('copy-input-state-*.json'))
        assert 'native_copy_events' in (directory/'events.jsonl').read_text('utf8')
        ReplyAuthorResolver(adapter).safe()


def test_missing_diagnostics_rejected_before_native_input(setup):
    with local(setup,recovery=True) as (old,*rest):
        owned_menu(old)
        with pytest.raises(task.core.Stop,match='copy_diagnostics_required'):
            task.make_adapter(old.page,old.contract,old.scope,old.period,old.offset,
                expected_title=old.expected_title,deadline=old.deadline,diagnostics=None)
        assert old.page.evaluate('window.sourceInputs')==0 and old.page.evaluate('window.copyItemInputs')==0
