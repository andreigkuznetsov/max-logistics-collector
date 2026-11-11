"""Regression from independent audit84: preserve an uncertain Store primary."""
import json
import pytest
from tests.test_addressed_history import seeded,setup,scenario

@pytest.mark.parametrize('cleanup_fail',[True,False])
def test_addressed_cleanup_preserves_uncertain_storage_primary(seeded,monkeypatch,cleanup_fail):
    from pathlib import Path
    from max_logistics_collector import addressed_history as addressed
    from max_logistics_collector.managed import _ManagedStore
    from max_logistics_collector.storage import StorageError
    from max_logistics_collector.preliminary_links import PreliminaryLinks
    root,sha,state,plan,before,keys=seeded
    observe=_ManagedStore.observe;close=PreliminaryLinks.close;backup=_ManagedStore.backup_to
    committed=[];backups=[];late_reads=[];late_finishes=[]
    snapshot=addressed.snapshot;finish=_ManagedStore.finish_run
    def check_snapshot(*args,**kwargs):
        if committed:late_reads.append(1)
        return snapshot(*args,**kwargs)
    def check_finish(self,*args,**kwargs):
        if committed:late_finishes.append(1)
        return finish(self,*args,**kwargs)
    def uncertain(self,*args,**kwargs):
        result=observe(self,*args,**kwargs)
        committed.append(1);raise StorageError('synthetic uncertain commit after actual observe')
    def cleanup(self):
        close(self);raise RuntimeError('synthetic preliminary cleanup failure')
    def record_backup(self,path,**kwargs):
        backups.append(Path(path).name);return backup(self,path,**kwargs)
    monkeypatch.setattr(_ManagedStore,'observe',uncertain)
    if cleanup_fail:monkeypatch.setattr(PreliminaryLinks,'close',cleanup)
    monkeypatch.setattr(addressed,'snapshot',check_snapshot)
    monkeypatch.setattr(_ManagedStore,'finish_run',check_finish)
    monkeypatch.setattr(_ManagedStore,'backup_to',record_backup)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    print(json.dumps({'committed':len(committed),'error_type':report.get('error_type'),'error':report.get('error'),'storage_uncertain':report.get('storage_uncertain'),'reopen_verified':report.get('reopen_verified'),'backups':backups}))
    assert committed==[1]
    assert report['storage_uncertain'] is True and report['error_type']=='StorageError'
    assert 'final-verified.sqlite3' not in backups

    assert backups==['before-verified.sqlite3']
    assert not report.get('reopen_verified') and after is None
    assert late_reads==[] and late_finishes==[]
    if cleanup_fail:assert 'preliminary_cleanup_failed: RuntimeError' in report['error_notes']
    # execute has left every managed/browser context before this explicit new read.
    from max_logistics_collector.managed import managed_open
    with managed_open(json.loads((root/'trial.json').read_text())['storage_id'],profile_dir=root/'control') as reader:
        assert reader.get_run(report['run_ids'][0]).status=='running'
