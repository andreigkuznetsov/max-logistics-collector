"""The preliminary cleanup must preserve a committed Store's unknown ACK."""
import json
import pytest
from tests.test_full_history import setup
from tests.test_history_reply import scenario
from max_logistics_collector import full_history as full
from max_logistics_collector.managed import _ManagedStore
from max_logistics_collector.preliminary_links import PreliminaryLinks
from max_logistics_collector.storage import StorageError


def test_cleanup_does_not_hide_storage_uncertainty_or_enable_final_backup(setup,monkeypatch):
    root,browser,sha,state=setup
    observe=_ManagedStore.observe;close=PreliminaryLinks.close;backup=_ManagedStore.backup_to
    calls=[];backups=[];finishes=[]
    def lost_ack(self,*args,**kwargs):
        value=observe(self,*args,**kwargs);calls.append(True)
        raise StorageError('synthetic_committed_observe_lost_ack')
    def cleanup(self):
        close(self)
        raise RuntimeError('synthetic_preliminary_cleanup_error')
    def backed(self,path,**kwargs):
        backups.append(str(path));return backup(self,path,**kwargs)
    def finished(*args,**kwargs):
        finishes.append(True);raise AssertionError('finish after unknown storage ACK')
    monkeypatch.setattr(_ManagedStore,'observe',lost_ack)
    monkeypatch.setattr(_ManagedStore,'finish_run',finished)
    monkeypatch.setattr(_ManagedStore,'backup_to',backed)
    monkeypatch.setattr(PreliminaryLinks,'close',cleanup)
    report,data=full.execute(root,source_sha=sha,budget_s=60,scroll_limit=12,window_wait_ms=100)
    assert len(calls)==1, report
    assert report['storage_uncertain'] is True, report
    assert report['status']=='stopped' and report['error_type']=='StorageError'
    assert len(calls)==1 and not finishes and not backups
    assert data is None and not report.get('reopen_verified')
    assert report['browser_closed']
