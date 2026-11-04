"""B2 synthetic publication/rotation; no browser or user stores."""
import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from uuid import uuid4

import pytest
from max_logistics_collector import backup_catalog as catalog, managed, backup
from max_logistics_collector.private_files import check_private, private_directory, PrivateDirectoryError
from max_logistics_collector.storage import open_store, RunScope, RequestedPeriod, MessageKey, MessageObservation, TextReading, StorageError
from datetime import UTC,datetime,timedelta

pytestmark=pytest.mark.skipif(os.name!='nt',reason='Windows managed catalog')
T=datetime(2030,1,2,tzinfo=UTC)

@pytest.fixture
def ready(tmp_path):
    source=tmp_path/'source.sqlite3'; profile=tmp_path/'profile'
    with open_store(source,create=True,clock=lambda:T+timedelta(days=2)) as store:
        scope=RunScope('max','max_link','Synthetic')
        run=store.start_run(scope,'browser',RequestedPeriod(T,T+timedelta(days=1)))
        key=MessageKey('max','max_link','Synthetic','ID')
        for i,text in enumerate(['\u03a9','second','second','']):
            store.observe(run,str(i),MessageObservation(key,T+timedelta(seconds=i),TextReading('complete',text)))
        store.finish_run(run,'succeeded','complete','SENSITIVE_REASON_MARKER')
        partial=store.start_run(scope,'browser',RequestedPeriod(T,T+timedelta(days=1)))
        store.finish_run(partial,'succeeded','partial','synthetic partial')
        store.start_run(scope,'bot')
    sid=managed.bootstrap_store(source,profile_dir=profile).storage_id
    return source,profile,sid

def root(ready):return ready[1]/'backups'/ready[2]
def load(path):return json.loads(path.read_bytes())
def raw_files(path):return {str(p.relative_to(path)):p.read_bytes() for p in path.rglob('*') if p.is_file()}
def publish(store,**kwargs):return store.publish_backup(str(uuid4()),**kwargs)

def test_initial_rotation_history_and_metadata(ready):
    source,profile,sid=ready; before=source.read_bytes(); ids=[]
    with managed.managed_open(sid,profile_dir=profile) as store:
        first=publish(store); ids.append(first.backup_id)
        assert first.generation==1 and first.previous is None
        manifest=load(root(ready)/first.backup_id/'manifest.json')
        assert (manifest['trigger'],manifest['trigger_run_id'],manifest['status'],manifest['coverage'])==('initial',None,None,'unknown')
        assert [r['coverage'] for r in manifest['coverage_evidence']]==['complete','partial','unknown']
        assert manifest['coverage_evidence'][0]['coverage_reason']=='SENSITIVE_REASON_MARKER'
        saved=raw_files(root(ready)/first.backup_id)
        second=publish(store,trigger='run',run_id=2); ids.append(second.backup_id)
        assert second.previous==first.backup_id
        assert raw_files(root(ready)/first.backup_id)==saved
        third=publish(store,trigger='manual-retry',run_id=1); ids.append(third.backup_id)
        assert third.generation==3 and third.previous==second.backup_id
        assert not (root(ready)/first.backup_id).exists()
        with pytest.raises(catalog.CatalogError,match='retired'):
            store.publish_backup(first.backup_id)
        assert store.backup_catalog()['generation']==3
        index=store.backup_catalog(); assert index['latest']['backup_id']==third.backup_id
        for bid in ids[1:]:
            folder=root(ready)/bid
            check_private(folder);check_private(folder/'database.sqlite3');check_private(folder/'manifest.json')
            with open_store(folder/'database.sqlite3') as copy:
                assert [v.text for v in copy.list_versions(MessageKey('max','max_link','Synthetic','ID'))]==['\u03a9','second','']
                assert [o.effective_revision for o in copy.list_run_observations(1)]==[1,2,2,3]
    assert source.read_bytes()==before

@pytest.mark.parametrize('when',['before','after'])
def test_publication_failure_retry_never_rotates_twice(ready,monkeypatch,when):
    _,profile,sid=ready; original=catalog._replace_index; bid=str(uuid4())
    with managed.managed_open(sid,profile_dir=profile) as store:
        first=publish(store); second=publish(store); pair=store.backup_catalog()
        saved={b:raw_files(root(ready)/b) for b in [first.backup_id,second.backup_id]}
        def failure(r,index,**kw):
            if when=='after':original(r,index,**kw)
            raise OSError(errno.ENOSPC,'SENSITIVE_FAILURE_MARKER')
        monkeypatch.setattr(catalog,'_replace_index',failure)
        with pytest.raises(catalog.CatalogError) as error:store.publish_backup(bid)
        assert 'SENSITIVE_FAILURE_MARKER' not in ''.join(traceback.format_exception(error.value))
        for b,files in saved.items():assert raw_files(root(ready)/b)==files
        if when=='before':assert store.backup_catalog()==pair
        else:assert store.backup_catalog()['generation']==3
        monkeypatch.setattr(catalog,'_replace_index',original)
        result=store.publish_backup(bid)
        assert result.generation==3 and result.previous==second.backup_id
        result2=store.publish_backup(bid)
        assert result2.generation==3 and store.backup_catalog()['generation']==3

@pytest.mark.parametrize('fault',['copy','manifest','directory','postcheck'])
def test_fault_boundaries_preserve_old_pair(ready,monkeypatch,fault):
    source,profile,sid=ready; bid=str(uuid4()); before=source.read_bytes()
    with managed.managed_open(sid,profile_dir=profile) as store:
        a=publish(store);b=publish(store); index=store.backup_catalog()
        saved={x:raw_files(root(ready)/x) for x in [a.backup_id,b.backup_id]}
        if fault=='copy':
            def fail(*args):raise OSError(errno.ENOSPC,'synthetic full')
            monkeypatch.setattr(backup,'_copy',fail)
        elif fault=='manifest':
            original=catalog._write
            def fail(path,value):
                if path.name=='manifest.json':raise PermissionError('synthetic denied')
                return original(path,value)
            monkeypatch.setattr(catalog,'_write',fail)
        elif fault=='directory':
            original=os.rename
            def fail(src,dst):
                if Path(src).name.startswith('.attempt-'):raise PermissionError('synthetic denied')
                return original(src,dst)
            monkeypatch.setattr(catalog.os,'rename',fail)
        else:
            original=catalog._read; calls=[]
            def fail(*args):
                calls.append(1)
                if len(calls)==2:raise catalog.CatalogError('Injected postpublication failure')
                return original(*args)
            monkeypatch.setattr(catalog,'_read',fail)
        with pytest.raises(catalog.CatalogError):store.publish_backup(bid)
        for x,files in saved.items():assert raw_files(root(ready)/x)==files
        if fault!='postcheck':assert load(root(ready)/'index.json')==index
        assert source.read_bytes()==before

@pytest.mark.parametrize('damage',['json','version','generation','same','missing','manifest','database','report'])
def test_corrupt_index_or_copy_no_fallback(ready,damage):
    _,profile,sid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        a=publish(store);publish(store); r=root(ready);index=load(r/'index.json')
        if damage=='json':(r/'index.json').write_text('{')
        elif damage=='missing':(r/'index.json').unlink()
        elif damage in ('version','generation','same'):
            if damage=='version':index['version']=2
            elif damage=='generation':index['generation']=True
            else:index['previous']=index['latest']
            (r/'index.json').write_bytes(catalog._json(index))
        else:
            target=r/a.backup_id/({'manifest':'manifest.json','database':'database.sqlite3','report':'validation.json'}[damage])
            target.write_bytes(b'damaged')
        before=raw_files(r)
        with pytest.raises(catalog.CatalogError):publish(store)
        assert raw_files(r)==before

@pytest.mark.parametrize('trigger,run_id',[('initial',1),('run',None),('run',3),('manual-retry',999),('invalid',None)])
def test_bad_trigger_does_not_create_attempt(ready,trigger,run_id):
    _,profile,sid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        publish(store);before=raw_files(root(ready))
        with pytest.raises(catalog.CatalogError):publish(store,trigger=trigger,run_id=run_id)
        assert raw_files(root(ready))==before

def test_previous_retry_conflict_and_retired_attempt(ready):
    _,profile,sid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        a=publish(store);b=publish(store);before=raw_files(root(ready))
        assert store.publish_backup(a.backup_id).generation==2
        with pytest.raises(catalog.CatalogError):store.publish_backup(a.backup_id,trigger='run',run_id=1)
        assert raw_files(root(ready))==before
        folder=root(ready)/a.backup_id
        (folder/'restore.pin').write_bytes(b'future restore owner')
        publish(store)
        assert folder.exists()
        with pytest.raises(catalog.CatalogError):store.publish_backup(a.backup_id)

def test_orphans_and_partial_attempt_not_published(ready,monkeypatch):
    _,profile,sid=ready;bid=str(uuid4())
    with managed.managed_open(sid,profile_dir=profile) as store:
        first=publish(store)
        private_directory(root(ready)/('.attempt-'+bid),exclusive=True)
        with pytest.raises(catalog.CatalogError):store.publish_backup(bid)
        assert store.backup_catalog()['latest']['backup_id']==first.backup_id
        new=publish(store);assert new.previous==first.backup_id

def test_retired_deletion_failure_is_warning_not_rollback(ready,monkeypatch):
    _,profile,sid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        a=publish(store);b=publish(store)
        def fail(*args):raise PermissionError('synthetic denied')
        monkeypatch.setattr(catalog,'_delete_retired',fail)
        c=publish(store)
        assert c.cleanup_warning and c.previous==b.backup_id
        assert (root(ready)/a.backup_id).exists()
        assert store.backup_catalog()['latest']['backup_id']==c.backup_id

@pytest.mark.parametrize('point',['copy','before-index','after-index'])
def test_process_kill_and_retry(ready,tmp_path,point):
    source,profile,sid=ready;bid=str(uuid4());signal=tmp_path/'ready.signal'
    if point=='copy':
        # More than 64 SQLite pages: signal from a real, incomplete backup step.
        with managed.managed_open(sid,profile_dir=profile) as store:
            store.observe(3,'large',MessageObservation(
                MessageKey('max','max_link','Synthetic','Large'),T,TextReading('complete','x'*1_000_000)))
    source_before=source.read_bytes()
    code=r'''
import sys,time
from pathlib import Path
from max_logistics_collector import backup,backup_catalog as c,managed
profile,sid,bid,point,signal=sys.argv[1:]
def wait():
 Path(signal).write_text('reached')
 while True:time.sleep(.02)
if point=='copy':
 original=backup._Deadline.progress
 def operation(self,status,remaining,total):
  if status==0 and remaining>0:wait()
  return original(self,status,remaining,total)
 backup._Deadline.progress=operation
else:
 original=c._replace_index
 def operation(*args,**kwargs):
  if not kwargs.get('initial'):
   if point=='after-index':original(*args,**kwargs)
   wait()
  return original(*args,**kwargs)
 c._replace_index=operation
with managed.managed_open(sid,profile_dir=profile) as store:store.publish_backup(bid)
'''
    with managed.managed_open(sid,profile_dir=profile) as store:
        first=publish(store);second=publish(store)
    prior_files={b:raw_files(root(ready)/b) for b in (first.backup_id,second.backup_id)}
    child=subprocess.Popen([sys.executable,'-c',code,str(profile),sid,bid,point,str(signal)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+15
        while not signal.exists():
            if child.poll() is not None:pytest.fail(str(child.communicate(timeout=2)))
            if time.monotonic()>deadline:pytest.fail('Child did not reach publication boundary')
            time.sleep(.02)
        # Child has reached the precise operation and still owns the real gate.
        contender=subprocess.run([sys.executable,'-c',"from max_logistics_collector.access import AccessBusyError\nfrom max_logistics_collector.managed import managed_open\nimport sys\ntry:\n with managed_open(sys.argv[2],profile_dir=sys.argv[1],timeout=0):sys.exit(3)\nexcept AccessBusyError:sys.exit(0)",str(profile),sid],capture_output=True,timeout=5)
        assert contender.returncode==0
        child.kill();child.communicate(timeout=5)
        # Do not open the incomplete target with SQLite (it may have a journal).
        staging=root(ready)/('.attempt-'+bid);final=root(ready)/bid
        residue=raw_files(staging if point=='copy' else final)
        if point=='copy':
            assert (staging/'database.sqlite3').is_file()
            assert 'manifest.json' not in residue and not final.exists()
        else:
            assert not staging.exists()
            assert set(residue)=={'database.sqlite3','manifest.json','validation.json'}
        with managed.managed_open(sid,profile_dir=profile) as store:
            idx=store.backup_catalog()
            assert idx['generation']==(3 if point=='after-index' else 2)
            assert idx['latest']['backup_id']==(bid if point=='after-index' else second.backup_id)
            assert idx['previous']['backup_id']==(second.backup_id if point=='after-index' else first.backup_id)
            assert raw_files(staging if point=='copy' else final)==residue
            for b,files in prior_files.items():assert raw_files(root(ready)/b)==files
            key=MessageKey('max','max_link','Synthetic','ID')
            for name in ('latest','previous'):
                with open_store(root(ready)/idx[name]['backup_id']/'database.sqlite3') as copy:
                    assert [v.text for v in copy.list_versions(key)]==['\u03a9','second','']
                    assert [o.effective_revision for o in copy.list_run_observations(1)]==[1,2,2,3]
            assert source.read_bytes()==source_before
            assert (root(ready)/first.backup_id).exists()
            if point=='copy':
                with pytest.raises(catalog.CatalogError):store.publish_backup(bid)
                assert publish(store).generation==3
            else:assert store.publish_backup(bid).generation==3
    finally:
        if child.poll() is None:child.kill();child.communicate(timeout=5)


def test_acl_rejects_broad_directory_before_data(ready):
    _,profile,sid=ready
    parent=profile/'backups';parent.mkdir()
    # Inherited test workspace ACL is intentionally not B2's SID+SYSTEM-only DACL.
    with pytest.raises(PrivateDirectoryError):check_private(parent)
    with managed.managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(catalog.CatalogError):publish(store)
    assert list(parent.iterdir())==[]


def test_unpublished_attempt_never_rebases_after_new_publication(ready,monkeypatch):
    _,profile,sid=ready;bid=str(uuid4());original=catalog._replace_index
    with managed.managed_open(sid,profile_dir=profile) as store:
        publish(store)
        def fail(*args,**kwargs):raise OSError(errno.ENOSPC,'synthetic')
        monkeypatch.setattr(catalog,'_replace_index',fail)
        with pytest.raises(catalog.CatalogError):store.publish_backup(bid)
        monkeypatch.setattr(catalog,'_replace_index',original)
        publish(store);before=raw_files(root(ready))
        with pytest.raises(catalog.CatalogError):store.publish_backup(bid)
        assert raw_files(root(ready))==before


def test_b2_owned_read_connection_close_failure_holds_gate(ready,monkeypatch):
    _,profile,sid=ready;original=catalog._runs;primary=backup._primary_close;final=managed._final_close
    def fail(*args):raise RuntimeError('synthetic close failure')
    calls=[]
    def arm(connection):
        result=original(connection);calls.append(connection)
        # first _runs uses source before attempt, second is the closed B1 copy.
        if len(calls)==2:
            monkeypatch.setattr(backup,'_primary_close',fail)
            monkeypatch.setattr(managed,'_final_close',fail)
        return result
    monkeypatch.setattr(catalog,'_runs',arm)
    try:
        with pytest.raises(BaseExceptionGroup):
            with managed.managed_open(sid,profile_dir=profile) as store:publish(store)
        owner=managed.pending_managed_closes()[0]
        assert not owner.released and len(owner._extra_connections)==1
        assert not managed._is_closed(owner._extra_connections[0])
        with pytest.raises(StorageError):store.get_run(1)
        assert load(root(ready)/'index.json')['generation']==0
        monkeypatch.setattr(managed,'_final_close',final)
        owner.retry_close();assert owner.released
        monkeypatch.setattr(backup,'_primary_close',primary)
        with managed.managed_open(sid,profile_dir=profile) as store:assert publish(store).generation==1
    finally:
        monkeypatch.setattr(backup,'_primary_close',primary)
        monkeypatch.setattr(managed,'_final_close',final)
        for owner in managed.pending_managed_closes():owner.retry_close()


def test_retry_does_not_accept_bool_as_run_id(ready):
    _,profile,sid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        result=publish(store,trigger='run',run_id=1)
        before=raw_files(root(ready))
        with pytest.raises(catalog.CatalogError):
            store.publish_backup(result.backup_id,trigger='run',run_id=True)
        assert raw_files(root(ready))==before

@pytest.mark.parametrize('run_id',[True,1.0])
def test_coverage_run_id_requires_exact_json_type(ready,run_id):
    _,profile,sid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        result=publish(store);r=root(ready);folder=r/result.backup_id
        manifest=load(folder/'manifest.json')
        manifest['coverage_evidence'][0]['run_id']=run_id
        raw=catalog._json(manifest);(folder/'manifest.json').write_bytes(raw)
        index=load(r/'index.json')
        index['latest']['manifest_sha256']=catalog._hash(raw)
        (r/'index.json').write_bytes(catalog._json(index))
        before=raw_files(r)
        with pytest.raises(catalog.CatalogError):store.publish_backup(result.backup_id)
        assert raw_files(r)==before


def test_deeply_nested_index_is_safe_catalog_error(ready):
    _,profile,sid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        publish(store);r=root(ready)
        (r/'index.json').write_text('['*2000+'0'+']'*2000,encoding='ascii')
        before=raw_files(r)
        with pytest.raises(catalog.CatalogError):store.backup_catalog()
        assert raw_files(r)==before


def test_manifest_base_index_must_match_previous_publication(ready):
    _,profile,sid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        publish(store);publish(store);result=publish(store)
        r=root(ready);folder=r/result.backup_id
        manifest=load(folder/'manifest.json');index=load(r/'index.json')
        fake=str(uuid4())
        manifest['base_index']['previous']['backup_id']=fake
        index['retired_ids']=[fake]
        raw=catalog._json(manifest);(folder/'manifest.json').write_bytes(raw)
        index['latest']['manifest_sha256']=catalog._hash(raw)
        (r/'index.json').write_bytes(catalog._json(index))
        before=raw_files(r)
        with pytest.raises(catalog.CatalogError):store.backup_catalog()
        assert raw_files(r)==before


def _junction(link,destination):
    result=subprocess.run(['cmd.exe','/c','mklink','/J',str(link),str(destination)],
                          capture_output=True,timeout=5)
    assert result.returncode==0,'Synthetic junction setup failed'
    assert link.is_junction()


def test_windows_junction_read_is_rejected_without_changes(ready):
    _,profile,sid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        result=publish(store);r=root(ready);folder=r/result.backup_id
        kept=r/('kept-'+result.backup_id)
        assert folder.parent==r and kept.parent==r
        folder.rename(kept)
        try:
            _junction(folder,kept)
            before=raw_files(kept);index_before=(r/'index.json').read_bytes()
            with pytest.raises(catalog.CatalogError):store.backup_catalog()
            assert raw_files(kept)==before and (r/'index.json').read_bytes()==index_before
        finally:
            if folder.is_junction():folder.rmdir()  # unlink junction, never recurse
            kept.rename(folder)


def test_cleanup_junction_after_publication_never_deletes_destination(ready,monkeypatch,tmp_path):
    _,profile,sid=ready;outside=tmp_path/'outside';private_directory(outside,exclusive=True)
    for name in ('database.sqlite3','manifest.json','validation.json'):(outside/name).write_bytes(b'synthetic external sentinel')
    before=raw_files(outside);original=catalog._delete_retired;links=[]
    def redirected(r,ref):
        folder=r/ref['backup_id'];kept=r/('kept-'+ref['backup_id'])
        assert folder.parent==r and kept.parent==r
        folder.rename(kept);_junction(folder,outside);links.append(folder)
        return original(r,ref)
    with managed.managed_open(sid,profile_dir=profile) as store:
        publish(store);second=publish(store)
        monkeypatch.setattr(catalog,'_delete_retired',redirected)
        try:
            result=publish(store)
            assert result.generation==3 and result.previous==second.backup_id and result.cleanup_warning
            assert store.backup_catalog()['latest']['backup_id']==result.backup_id
            assert raw_files(outside)==before
        finally:
            for link in links:
                if link.is_junction():link.rmdir()


@pytest.mark.parametrize('identifier',['../outside','..\\outside','C:\\outside','id:stream'])
def test_invalid_reference_never_escapes_catalog(ready,identifier,tmp_path):
    _,profile,sid=ready;outside=tmp_path/'outside';outside.write_bytes(b'synthetic preserved')
    with managed.managed_open(sid,profile_dir=profile) as store:
        publish(store);r=root(ready);index=load(r/'index.json')
        index['latest']['backup_id']=identifier;(r/'index.json').write_bytes(catalog._json(index))
        before=raw_files(r)
        with pytest.raises(catalog.CatalogError):publish(store)
        assert raw_files(r)==before and outside.read_bytes()==b'synthetic preserved'


def test_partial_cleanup_failure_is_publication_with_warning(ready,monkeypatch):
    _,profile,sid=ready;original=Path.unlink
    with managed.managed_open(sid,profile_dir=profile) as store:
        first=publish(store);second=publish(store);r=root(ready)
        def denied(path,*args,**kwargs):
            if path==r/first.backup_id/'manifest.json':raise PermissionError('synthetic cleanup failure')
            return original(path,*args,**kwargs)
        monkeypatch.setattr(Path,'unlink',denied)
        result=publish(store)
        assert result.cleanup_warning and result.previous==second.backup_id
        assert not (r/first.backup_id/'database.sqlite3').exists()
        assert (r/first.backup_id/'manifest.json').is_file()
        assert store.backup_catalog()['latest']['backup_id']==result.backup_id


def test_snapshot_coverage_preserves_scope_adapter_and_overlaps(ready):
    _,profile,sid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        scope=RunScope('max','max_link','Other synthetic chat')
        run=store.start_run(scope,'bot',RequestedPeriod(T,T+timedelta(days=1)))
        store.finish_run(run,'succeeded','complete','synthetic complete other scope')
        result=publish(store,trigger='run',run_id=run)
        manifest=load(root(ready)/result.backup_id/'manifest.json')
        evidence=manifest['coverage_evidence']
        assert [(r['run_id'],r['source_system'],r['identity_namespace'],r['chat_id'],r['adapter'],r['coverage']) for r in evidence]==[
            (1,'max','max_link','Synthetic','browser','complete'),
            (2,'max','max_link','Synthetic','browser','partial'),
            (3,'max','max_link','Synthetic','bot','unknown'),
            (4,'max','max_link','Other synthetic chat','bot','complete')]
        assert evidence[0]['requested_from']==evidence[1]['requested_from']
        assert evidence[0]['requested_to']==evidence[1]['requested_to']
        assert (manifest['trigger_run_id'],manifest['coverage'])==(4,'complete')
        assert store.backup_catalog()['latest']['backup_id']==result.backup_id
