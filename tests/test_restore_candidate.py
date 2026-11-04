"""B3 synthetic candidates; active emergency SQLite files are never opened."""
from datetime import UTC,datetime,timedelta
from pathlib import Path
from dataclasses import replace
import json
import errno
import os
import subprocess
import sys
import time
import traceback
from uuid import uuid4

import pytest
from max_logistics_collector import managed, backup, backup_catalog as catalog
from max_logistics_collector import restore_candidate as restore
from max_logistics_collector.private_files import check_private
from max_logistics_collector.storage import open_store,RunScope,RequestedPeriod,MessageKey,MessageObservation,TextReading

pytestmark=pytest.mark.skipif(os.name!='nt',reason='Windows maintenance protocol')
T=datetime(2030,1,2,tzinfo=UTC)
KEY=MessageKey('max','max_link','Synthetic','ID')

@pytest.fixture
def ready(tmp_path):
    source=tmp_path/'source.sqlite3';profile=tmp_path/'profile'
    with open_store(source,create=True,clock=lambda:T+timedelta(days=2)) as store:
        run=store.start_run(RunScope('max','max_link','Synthetic'),'browser',RequestedPeriod(T,T+timedelta(days=1)))
        for i,text in enumerate(['\u03a9','second','second','']):
            store.observe(run,str(i),MessageObservation(KEY,T+timedelta(seconds=i),TextReading('complete',text)))
        store.finish_run(run,'succeeded','complete','synthetic coverage')
        store.start_run(RunScope('max','max_link','Synthetic'),'bot')
    sid=managed.bootstrap_store(source,profile_dir=profile).storage_id
    with managed.managed_open(sid,profile_dir=profile) as store:
        bid=str(uuid4());store.publish_backup(bid)
    return source,profile,sid,bid

def files(root):return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
def attempts(ready):return ready[1]/'restore-candidates'/ready[2]
def published(ready):return ready[1]/'backups'/ready[2]/ready[3]
def load(path):return json.loads(path.read_bytes())

def test_prepare_history_identity_and_lost_response_retry(ready):
    source,profile,sid,bid=ready;original=files(profile/'backups');descriptor=(profile/'store.json').read_bytes()
    # Emergency source and journal deliberately unusable, and preserved byte-for-byte.
    source.write_bytes(b'synthetic emergency source');journal=Path(str(source)+'-journal');journal.write_bytes(b'emergency journal')
    attempt=str(uuid4())
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid)
        result=session.prepare_backup(selection,attempt,confirm_data_loss=True)
        assert result.storage_id==sid and result.backup_id==bid
        report=load(result.path.parent/'ready.json')
        assert report['request']['selection']['expected_descriptor']['active']==load(profile/'store.json')['active']
        assert report['lineage']['origin_storage_id']==sid
        assert report['candidate']['file_id']!=load(profile/'store.json')['active']['file_id']
        assert result.path.read_bytes()==(published(ready)/'database.sqlite3').read_bytes()
        check_private(result.path);check_private(result.path.parent)
    before=result.path.read_bytes()
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        assert session.prepare_backup(selection,attempt,confirm_data_loss=True)==result
    with open_store(result.path) as copied:
        assert [v.text for v in copied.list_versions(KEY)]==['\u03a9','second','']
        assert [o.effective_revision for o in copied.list_run_observations(1)]==[1,2,2,3]
        assert copied.get_run(2).status=='running'
        assert copied.start_run(RunScope('max','max_link','Synthetic'),'bot')==3
    assert (profile/'store.json').read_bytes()==descriptor
    assert source.read_bytes()==b'synthetic emergency source' and journal.read_bytes()==b'emergency journal'
    # Only the expected persistent pin was added to the published copy.
    after=files(profile/'backups');after.pop(str(Path(sid)/bid/'restore.pin'))
    assert after==original

@pytest.mark.parametrize('damage',['database','manifest','schema','history','representation'])
def test_damaged_backup_refused_without_candidate(ready,damage,monkeypatch):
    source,profile,sid,bid=ready;folder=published(ready)
    manifest=load(folder/'manifest.json')
    if damage=='database':(folder/'database.sqlite3').write_bytes(b'bad')
    elif damage=='manifest':manifest['storage_id']=str(uuid4())
    else:
        import sqlite3
        with sqlite3.connect(folder/'database.sqlite3',autocommit=True) as c:
            if damage=='schema':c.execute('PRAGMA user_version=2')
            elif damage=='representation':c.execute("UPDATE observations SET payload_json=json_set(payload_json,'$.text.state','invalid') WHERE id=1")
            else:
                c.execute('PRAGMA foreign_keys=OFF')
                c.execute('BEGIN')
                creator=c.execute('SELECT created_by_observation_id FROM message_versions WHERE message_id=1 AND revision=2').fetchone()[0]
                c.execute('UPDATE observations SET effective_revision=1 WHERE message_id=1 AND effective_revision=2')
                c.execute('DELETE FROM message_versions WHERE message_id=1 AND revision=2')
                c.execute('DELETE FROM observations WHERE id=?',(creator,))
                c.execute('COMMIT')
                assert c.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
                assert c.execute('PRAGMA foreign_key_check').fetchall()==[]
        raw=(folder/'database.sqlite3').read_bytes();manifest['sha256']=catalog._hash(raw);manifest['file_size']=len(raw)
    if damage!='database':
        raw=catalog._json(manifest);(folder/'manifest.json').write_bytes(raw)
        index=load(folder.parent/'index.json');index['latest']['manifest_sha256']=catalog._hash(raw)
        (folder.parent/'index.json').write_bytes(catalog._json(index))
    before=files(folder.parent)
    health=backup.validate_history;rejections=[]
    def checking(connection):
        try:health(connection)
        except StorageError:
            rejections.append(True);raise
    monkeypatch.setattr(backup,'validate_history',checking)
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        with pytest.raises(StorageError):session.inspect_backup(bid)
    assert files(folder.parent)==before and not attempts(ready).exists()
    if damage in ('history','representation'):assert rejections==[True]

@pytest.mark.parametrize('kind',['consent','unknown','selection','destination','lost-registration','wrong-store'])
def test_explicit_selection_and_no_overwrite(ready,kind):
    source,profile,sid,bid=ready
    if kind=='lost-registration':
        (profile/'store.json').unlink()
        with pytest.raises(managed.RegistrationError):
            with restore.restore_preparation(sid,profile_dir=profile):pass
        return
    if kind=='wrong-store':
        with pytest.raises(restore.PreparationError):
            with restore.restore_preparation(str(uuid4()),profile_dir=profile):pass
        return
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        if kind=='unknown':
            with pytest.raises(restore.PreparationError):session.inspect_backup(str(uuid4()))
            return
        selection=session.inspect_backup(bid);attempt=str(uuid4())
        if kind=='selection':selection=replace(selection,created_at='changed')
        if kind=='destination':
            folder=session._attempts()/attempt;folder.mkdir();(folder/'candidate.sqlite3').write_bytes(b'foreign sentinel')
            before=files(folder)
        with pytest.raises(restore.PreparationError):
            session.prepare_backup(selection,attempt,confirm_data_loss=(kind!='consent'))
        if kind=='destination':assert files(folder)==before
        assert not (published(ready)/'restore.pin').exists()

@pytest.mark.parametrize('fault',['copy','validation','before-ready','after-ready'])
def test_failures_and_retry_preserve_source_backup(ready,monkeypatch,fault):
    source,profile,sid,bid=ready;attempt=str(uuid4());source_before=source.read_bytes();before=files(published(ready))
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid)
        if fault=='copy':
            def fail(*args):raise OSError(errno.ENOSPC,'SENSITIVE_MESSAGE_MARKER')
            monkeypatch.setattr(restore,'_copy_file',fail)
        elif fault=='validation':
            def fail(*args):raise restore.PreparationError('Injected validation failure')
            monkeypatch.setattr(session,'_validate_candidate',fail)
        else:
            original=restore._publish_ready
            def fail(*args):
                if fault=='after-ready':original(*args)
                raise OSError(errno.EACCES,'SENSITIVE_MESSAGE_MARKER')
            monkeypatch.setattr(restore,'_publish_ready',fail)
        with pytest.raises(StorageError) as caught:session.prepare_backup(selection,attempt,confirm_data_loss=True)
        assert 'SENSITIVE_MESSAGE_MARKER' not in ''.join(traceback.format_exception(caught.value))
        assert (attempts(ready)/attempt/'ready.json').exists()==(fault=='after-ready')
        monkeypatch.undo()
        if fault=='after-ready':session.prepare_backup(selection,attempt,confirm_data_loss=True)
        else:
            with pytest.raises(StorageError):session.prepare_backup(selection,attempt,confirm_data_loss=True)
        session.release_preparation(selection,attempt)
        session.release_preparation(selection,attempt)
        with pytest.raises(restore.PreparationError):session.prepare_backup(selection,attempt,confirm_data_loss=True)
    assert source.read_bytes()==source_before and files(published(ready))==before


def test_pin_survives_rotation_until_explicit_release(ready):
    source,profile,sid,bid=ready;attempt=str(uuid4())
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid);result=session.prepare_backup(selection,attempt,confirm_data_loss=True)
    with managed.managed_open(sid,profile_dir=profile) as store:
        store.publish_backup(str(uuid4()));store.publish_backup(str(uuid4()))
    assert published(ready).is_dir() and (published(ready)/'restore.pin').is_file()
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        assert session.prepare_backup(selection,attempt,confirm_data_loss=True)==result
        with pytest.raises(restore.PreparationError):session.prepare_backup(selection,str(uuid4()),confirm_data_loss=True)
        session.release_preparation(selection,attempt)
    assert not (published(ready)/'restore.pin').exists() and published(ready).is_dir()


def test_unconfirmed_close_retains_gate_and_revokes_session(ready,monkeypatch):
    source,profile,sid,bid=ready;attempt=str(uuid4());original=restore._copy_file
    primary,final=backup._primary_close,managed._final_close
    def fail(*args):raise RuntimeError('synthetic close failure')
    def arm(*args):
        original(*args)
        monkeypatch.setattr(backup,'_primary_close',fail);monkeypatch.setattr(managed,'_final_close',fail)
    monkeypatch.setattr(restore,'_copy_file',arm)
    try:
        with pytest.raises(BaseExceptionGroup):
            with restore.restore_preparation(sid,profile_dir=profile) as session:
                selection=session.inspect_backup(bid);session.prepare_backup(selection,attempt,confirm_data_loss=True)
        owner=managed.pending_managed_closes()[0];assert not owner.released
        from max_logistics_collector.access import AccessBusyError
        with pytest.raises(AccessBusyError):
            with restore.restore_preparation(sid,profile_dir=profile,timeout=0):pass
        assert not (attempts(ready)/attempt/'ready.json').exists()
        with pytest.raises(restore.PreparationError):session.inspect_backup(bid)
        monkeypatch.setattr(managed,'_final_close',final);owner.retry_close();assert owner.released
    finally:
        monkeypatch.setattr(backup,'_primary_close',primary);monkeypatch.setattr(managed,'_final_close',final)
        for owner in managed.pending_managed_closes():owner.retry_close()


def test_process_kill_keeps_pin_not_ready_and_gate_recovers(ready,tmp_path):
    source,profile,sid,bid=ready;attempt=str(uuid4());signal=tmp_path/'signal'
    source_before=source.read_bytes();backup_before=files(published(ready));descriptor_before=(profile/'store.json').read_bytes()
    code=r'''
import sys,time
from pathlib import Path
from max_logistics_collector import restore_candidate as r
profile,sid,bid,attempt,signal=sys.argv[1:]
original=r._copy_file
def paused(source,target,deadline):
 with source.open('rb') as src,target.open('xb') as dst:
  dst.write(src.read(4096));dst.flush()
 Path(signal).write_text('partial-copy')
 while True:time.sleep(.02)
r._copy_file=paused
with r.restore_preparation(sid,profile_dir=profile) as session:
 selection=session.inspect_backup(bid)
 session.prepare_backup(selection,attempt,confirm_data_loss=True)
'''
    child=subprocess.Popen([sys.executable,'-c',code,str(profile),sid,bid,attempt,str(signal)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        end=time.monotonic()+15
        while not signal.exists():
            if child.poll() is not None:pytest.fail(str(child.communicate(timeout=2)))
            if time.monotonic()>end:pytest.fail('Child did not reach copy')
            time.sleep(.02)
        from max_logistics_collector.access import AccessBusyError
        with pytest.raises(AccessBusyError):
            with restore.restore_preparation(sid,profile_dir=profile,timeout=0):pass
        child.kill();child.communicate(timeout=5)
        assert (published(ready)/'restore.pin').exists() and not (attempts(ready)/attempt/'ready.json').exists()
        partial=attempts(ready)/attempt/'candidate.sqlite3'
        expected_partial=(published(ready)/'database.sqlite3').read_bytes()[:4096]
        assert partial.read_bytes()==expected_partial
        request=load(attempts(ready)/attempt/'request.json')
        assert load(published(ready)/'restore.pin')==request
        assert request['attempt_id']==attempt and request['mode']=='registered'
        assert request['selection']['backup_id']==bid
        after=files(published(ready));after.pop('restore.pin')
        assert after==backup_before
        assert source.read_bytes()==source_before and (profile/'store.json').read_bytes()==descriptor_before
        with restore.restore_preparation(sid,profile_dir=profile) as session:
            selection=restore.BackupSelection(**request['selection'])
            with pytest.raises(restore.PreparationError):session.prepare_backup(selection,attempt,confirm_data_loss=True)
            session.release_preparation(selection,attempt)
            result=session.prepare_backup(selection,str(uuid4()),confirm_data_loss=True)
            assert result.path.is_file() and partial.read_bytes()==expected_partial
    finally:
        if child.poll() is None:child.kill();child.communicate(timeout=5)

from max_logistics_collector.storage.errors import StorageError

@pytest.mark.parametrize('change',['candidate','identity','report','request','descriptor-type'])
def test_ready_retry_rejects_substitution_and_conflicting_metadata(ready,change):
    source,profile,sid,bid=ready;attempt=str(uuid4())
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid);result=session.prepare_backup(selection,attempt,confirm_data_loss=True)
        if change=='candidate':result.path.write_bytes(b'changed synthetic candidate')
        elif change=='identity':
            raw=result.path.read_bytes();result.path.rename(result.path.with_suffix('.kept'));result.path.write_bytes(raw)
        elif change=='report':
            path=result.path.parent/'ready.json';report=load(path);report['lineage']['backup_id']=str(uuid4());path.write_bytes(catalog._json(report))
        elif change=='request':selection=replace(selection,created_at='changed')
        else:
            desc=dict(selection.expected_descriptor);desc['generation']=True;selection=replace(selection,expected_descriptor=desc)
        before=files(attempts(ready));pin=(published(ready)/'restore.pin').read_bytes()
        with pytest.raises(StorageError):session.prepare_backup(selection,attempt,confirm_data_loss=True)
        assert files(attempts(ready))==before and (published(ready)/'restore.pin').read_bytes()==pin


@pytest.mark.parametrize('scenario',['before','after','body-plus-cleanup'])
def test_confirmed_close_failures_and_body_errors_not_ready(ready,monkeypatch,scenario):
    source,profile,sid,bid=ready;attempt=str(uuid4());original=restore._copy_file
    primary=backup._primary_close
    original_body=RuntimeError('synthetic body marker')
    def closing(connection):
        if scenario in ('after','body-plus-cleanup'):primary(connection)
        raise RuntimeError('synthetic cleanup marker')
    def fail_body(*args):raise original_body
    def arm(*args):
        original(*args);monkeypatch.setattr(backup,'_primary_close',closing)
        if scenario=='body-plus-cleanup':monkeypatch.setattr(backup,'_validate',fail_body)
    monkeypatch.setattr(restore,'_copy_file',arm)
    try:
        with pytest.raises(BaseException) as caught:
            with restore.restore_preparation(sid,profile_dir=profile) as session:
                selection=session.inspect_backup(bid);session.prepare_backup(selection,attempt,confirm_data_loss=True)
        if scenario=='body-plus-cleanup':
            assert isinstance(caught.value,BaseExceptionGroup)
            assert caught.value.exceptions[0] is original_body
        else:assert isinstance(caught.value,managed.ManagedCleanupError)
        assert not managed.pending_managed_closes()
        assert not (attempts(ready)/attempt/'ready.json').exists()
        monkeypatch.undo()
        with restore.restore_preparation(sid,profile_dir=profile) as session:
            session.release_preparation(selection,attempt)
            assert session.prepare_backup(selection,str(uuid4()),confirm_data_loss=True).path.is_file()
    finally:
        monkeypatch.undo()
        for owner in managed.pending_managed_closes():owner.retry_close()


def test_explicit_import_after_registration_loss_preserves_origin_and_new_bootstrap(ready):
    source,profile,origin,bid=ready;before=source.read_bytes();(profile/'store.json').unlink()
    with restore.restore_import_preparation(origin,confirm_new_storage=True,profile_dir=profile) as session:
        selection=session.inspect_backup(bid);assert selection.expected_descriptor is None
        result=session.prepare_backup(selection,str(uuid4()),confirm_data_loss=True)
        assert result.storage_id is None  # not invented before explicit bootstrap
        report=load(result.path.parent/'ready.json')
        assert report['state']=='IMPORT_READY' and report['lineage']['origin_storage_id']==origin
        assert report['request']['selection']['expected_descriptor'] is None
        assert not (profile/'store.json').exists()
        session.release_preparation(selection,result.attempt_id)
    # Separate explicit pre-existing P2 operation, not performed by B3 production code.
    registered=managed.bootstrap_store(result.path,profile_dir=profile)
    assert registered.storage_id!=origin and registered.generation==1
    assert load(result.path.parent/'ready.json')['lineage']['origin_storage_id']==origin
    with managed.managed_open(registered.storage_id,profile_dir=profile) as store:
        assert store.get_run(2).status=='running'
        assert [v.text for v in store.list_versions(KEY)]==['\u03a9','second','']
    assert source.read_bytes()==before


@pytest.mark.parametrize('state',['consent','existing','corrupt','pending-temp'])
def test_import_never_guesses_missing_or_ambiguous_registration(ready,state):
    source,profile,sid,bid=ready
    if state=='consent':
        with pytest.raises(restore.PreparationError):
            with restore.restore_import_preparation(sid,profile_dir=profile):pass
        return
    if state=='corrupt':(profile/'store.json').write_text('{')
    elif state=='pending-temp':
        (profile/'store.json').unlink();(profile/'.store-ambiguous.tmp').write_text('unknown')
    with pytest.raises(restore.PreparationError):
        with restore.restore_import_preparation(sid,confirm_new_storage=True,profile_dir=profile):pass


def test_partial_context_initialization_releases_gate(ready,monkeypatch):
    source,profile,sid,bid=ready;original=restore.RestorePreparation
    error=RuntimeError('synthetic initialization failure')
    def failed(*args):raise error
    monkeypatch.setattr(restore,'RestorePreparation',failed)
    with pytest.raises(RuntimeError) as caught:
        with restore.restore_preparation(sid,profile_dir=profile):pass
    assert caught.value is error and not managed.pending_managed_closes()
    monkeypatch.setattr(restore,'RestorePreparation',original)
    with restore.restore_preparation(sid,profile_dir=profile,timeout=0) as session:
        assert session.inspect_backup(bid).backup_id==bid

@pytest.mark.parametrize('selected_slot',['latest','previous'])
def test_healthy_explicit_choice_not_blocked_by_other_damaged_copy(ready,selected_slot):
    source,profile,sid,bid=ready
    with managed.managed_open(sid,profile_dir=profile) as store:
        second=str(uuid4());store.publish_backup(second)
    selected=second if selected_slot=='latest' else bid
    damaged=bid if selected_slot=='latest' else second
    (profile/'backups'/sid/damaged/'database.sqlite3').write_bytes(b'synthetic other-copy damage')
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(selected)
        assert selection.backup_id==selected
        result=session.prepare_backup(selection,str(uuid4()),confirm_data_loss=True)
        assert result.backup_id==selected


def test_import_inaccessible_descriptor_is_not_absent(ready,monkeypatch):
    source,profile,sid,bid=ready;original=os.lstat
    def denied(path,*args,**kwargs):
        if Path(path)==profile/'store.json':raise PermissionError(errno.EACCES,'SENSITIVE_PERMISSION_MARKER')
        return original(path,*args,**kwargs)
    # Windows 3.14 lexists is a native boolean predicate: simulate the documented
    # ambiguous False while strict lstat exposes the underlying lookup failure.
    original_lexists=os.path.lexists
    monkeypatch.setattr(os.path,'lexists',lambda path:False if Path(path)==profile/'store.json' else original_lexists(path))
    monkeypatch.setattr(os,'lstat',denied)
    with pytest.raises(restore.PreparationError):
        with restore.restore_import_preparation(sid,confirm_new_storage=True,profile_dir=profile):pass


def test_released_ready_never_revives_if_marker_cannot_be_statted(ready,monkeypatch):
    source,profile,sid,bid=ready;attempt=str(uuid4());original_unlink=Path.unlink
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid);session.prepare_backup(selection,attempt,confirm_data_loss=True)
        pin=published(ready)/'restore.pin';marker=attempts(ready)/attempt/'released.json'
        def fail_unlink(path,*args,**kwargs):
            if path==pin:raise PermissionError(errno.EACCES,'synthetic unpin failure')
            return original_unlink(path,*args,**kwargs)
        monkeypatch.setattr(Path,'unlink',fail_unlink)
        with pytest.raises(restore.PreparationError):session.release_preparation(selection,attempt)
        assert marker.is_file() and pin.is_file()
        monkeypatch.setattr(Path,'unlink',original_unlink)
        original_lstat=os.lstat
        def denied(path,*args,**kwargs):
            if Path(path)==marker:raise PermissionError(errno.EACCES,'SENSITIVE_PERMISSION_MARKER')
            return original_lstat(path,*args,**kwargs)
        original_lexists=os.path.lexists
        monkeypatch.setattr(os.path,'lexists',lambda path:False if Path(path)==marker else original_lexists(path))
        monkeypatch.setattr(os,'lstat',denied)
        with pytest.raises(restore.PreparationError):session.prepare_backup(selection,attempt,confirm_data_loss=True)



def test_import_directory_scan_error_is_not_empty_profile(ready,monkeypatch):
    source,profile,sid,bid=ready;(profile/'store.json').unlink()
    (profile/'.store-unknown.tmp').write_bytes(b'synthetic pending registration')
    original=os.scandir
    def denied(path):
        if Path(path)==profile:raise PermissionError(errno.EACCES,'SENSITIVE_SCAN_MARKER')
        return original(path)
    monkeypatch.setattr(os,'scandir',denied)
    with pytest.raises(restore.PreparationError):
        with restore.restore_import_preparation(sid,confirm_new_storage=True,profile_dir=profile):pass


def test_release_cannot_report_success_if_pin_lookup_is_denied(ready,monkeypatch):
    source,profile,sid,bid=ready;attempt=str(uuid4())
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid);session.prepare_backup(selection,attempt,confirm_data_loss=True)
        pin=published(ready)/'restore.pin';before=pin.read_bytes()
        original_lstat=os.lstat;original_exists=os.path.exists
        def denied(path,*args,**kwargs):
            if Path(path)==pin:raise PermissionError(errno.EACCES,'SENSITIVE_PIN_MARKER')
            return original_lstat(path,*args,**kwargs)
        monkeypatch.setattr(os,'lstat',denied)
        monkeypatch.setattr(os.path,'exists',lambda path:False if Path(path)==pin else original_exists(path))
        with pytest.raises(restore.PreparationError):session.release_preparation(selection,attempt)
        assert pin.read_bytes()==before
        monkeypatch.undo()
        session.release_preparation(selection,attempt)
        assert not pin.exists()
        with pytest.raises(restore.PreparationError):session.prepare_backup(selection,attempt,confirm_data_loss=True)


def test_candidate_creation_race_never_overwrites_competitor(ready,monkeypatch):
    source,profile,sid,bid=ready;original=Path.open;attempt=str(uuid4());reached=[]
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid)
        target=attempts(ready)/attempt/'candidate.sqlite3'
        def racing(path,mode='r',*args,**kwargs):
            if path==target and mode=='xb':
                with original(path,'xb') as stream:stream.write(b'synthetic competing file')
                reached.append(True)
            return original(path,mode,*args,**kwargs)
        monkeypatch.setattr(Path,'open',racing)
        with pytest.raises(restore.PreparationError):session.prepare_backup(selection,attempt,confirm_data_loss=True)
        assert reached==[True] and target.read_bytes()==b'synthetic competing file'
        assert not (target.parent/'ready.json').exists()


def test_confirmation_cannot_be_reused_for_other_selection_same_attempt(ready):
    source,profile,sid,bid=ready;second=str(uuid4());attempt=str(uuid4())
    with managed.managed_open(sid,profile_dir=profile) as store:store.publish_backup(second)
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selected=session.inspect_backup(bid);other=session.inspect_backup(second)
        result=session.prepare_backup(selected,attempt,confirm_data_loss=True)
        before=files(profile/'backups');candidate=files(result.path.parent)
        with pytest.raises(restore.PreparationError):session.prepare_backup(other,attempt,confirm_data_loss=True)
        assert files(profile/'backups')==before and files(result.path.parent)==candidate


def test_repeat_release_cannot_remove_new_owners_pin(ready):
    source,profile,sid,bid=ready;first=str(uuid4());second=str(uuid4())
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid)
        session.prepare_backup(selection,first,confirm_data_loss=True)
        session.release_preparation(selection,first)
        result=session.prepare_backup(selection,second,confirm_data_loss=True)
        pin=(published(ready)/'restore.pin').read_bytes();candidate=files(result.path.parent)
        with pytest.raises(restore.PreparationError):session.release_preparation(selection,first)
        assert (published(ready)/'restore.pin').read_bytes()==pin and files(result.path.parent)==candidate
        assert session.prepare_backup(selection,second,confirm_data_loss=True)==result


def test_retry_never_refreshes_expected_descriptor_after_rebind(ready):
    source,profile,sid,bid=ready;attempt=str(uuid4())
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid);result=session.prepare_backup(selection,attempt,confirm_data_loss=True)
    moved=source.with_name('renamed.sqlite3');assert source.parent==moved.parent
    source.rename(moved);descriptor=managed.rebind_store(moved,profile_dir=profile)
    assert descriptor.generation==selection.expected_descriptor['generation']+1
    before=files(result.path.parent);pin=(published(ready)/'restore.pin').read_bytes()
    with restore.restore_preparation(sid,profile_dir=profile) as session:
        with pytest.raises(restore.PreparationError):session.prepare_backup(selection,attempt,confirm_data_loss=True)
    assert files(result.path.parent)==before and (published(ready)/'restore.pin').read_bytes()==pin
