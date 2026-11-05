"""B4 synthetic activation, no active source SQLite connection in maintenance."""
from datetime import UTC,datetime,timedelta
from pathlib import Path
from dataclasses import asdict
import errno,json,os,subprocess,sys,time
from uuid import uuid4
import pytest
from max_logistics_collector import managed,backup,backup_catalog as catalog
from max_logistics_collector import restore_candidate as prep,restore_activation as activation
from max_logistics_collector.descriptor_control import decode_control
from max_logistics_collector.storage import open_store,RunScope,RequestedPeriod,MessageKey,MessageObservation,TextReading
pytestmark=pytest.mark.skipif(os.name!='nt',reason='Windows managed activation')
T=datetime(2030,1,2,tzinfo=UTC);KEY=MessageKey('max','max_link','Synthetic','ID')

@pytest.fixture
def ready(tmp_path):
    source=tmp_path/'source.sqlite3';profile=tmp_path/'profile'
    with open_store(source,create=True,clock=lambda:T+timedelta(days=2)) as store:
        run=store.start_run(RunScope('max','max_link','Synthetic'),'browser',RequestedPeriod(T,T+timedelta(days=1)))
        for i,text in enumerate(['\u03a9','second','second','']):
            store.observe(run,str(i),MessageObservation(KEY,T+timedelta(seconds=i),TextReading('complete',text)))
        store.finish_run(run,'succeeded','complete','synthetic coverage')
        store.start_run(RunScope('max','max_link','Synthetic'),'bot')
    sid=managed.bootstrap_store(source,profile_dir=profile).storage_id;bid=str(uuid4())
    with managed.managed_open(sid,profile_dir=profile) as store:store.publish_backup(bid)
    with prep.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid);candidate=session.prepare_backup(selection,str(uuid4()),confirm_data_loss=True)
    return source,profile,sid,bid,candidate

def invoke(ready,op=None,**kwargs):
    _,profile,sid,_,candidate=ready
    return activation.activate_candidate(sid,candidate.attempt_id,op or str(uuid4()),candidate.report_sha256,
        confirm_restore=True,confirm_format_migration=True,profile_dir=profile,**kwargs)

def files(path):return {str(p.relative_to(path)):p.read_bytes() for p in path.rglob('*') if p.is_file()}
def load(path):return json.loads(path.read_bytes())

def test_success_migration_history_and_retry_after_working_writes(ready):
    source,profile,sid,bid,candidate=ready;op=str(uuid4())
    source.write_bytes(b'synthetic emergency');journal=Path(str(source)+'-journal');journal.write_bytes(b'preserved journal')
    backup_before=files(profile/'backups'/sid/bid)
    result=invoke(ready,op);assert (result.state,result.generation,result.cleanup_warning)==('active',3,False)
    current=managed._load(profile)
    assert current.format==2 and current.storage_id==sid and current.active.path==str(candidate.path)
    assert (profile/'restore-candidates'/sid/candidate.attempt_id/'released.json').is_file()
    assert not (profile/'backups'/sid/bid/'restore.pin').exists()
    with managed.managed_open(sid,profile_dir=profile) as store:
        assert [v.text for v in store.list_versions(KEY)]==['\u03a9','second','']
        assert [o.effective_revision for o in store.list_run_observations(1)]==[1,2,2,3]
        assert store.get_run(2).status=='running'
        assert store.start_run(RunScope('max','max_link','Synthetic'),'bot')==3
    assert invoke(ready,op)==result  # original snapshot hash may now differ; no re-switch
    assert activation.activation_status(sid,op,profile_dir=profile).state=='active'
    assert source.read_bytes()==b'synthetic emergency' and journal.read_bytes()==b'preserved journal'
    backup_after=files(profile/'backups'/sid/bid);backup_before.pop('restore.pin')
    assert backup_after==backup_before
    with pytest.raises(activation.ActivationError):activation.cancel_activation(sid,op,confirm_cancel=True,profile_dir=profile)

@pytest.mark.parametrize('fault',['stale','content','identity','released','import-state','pin','hash','migration-consent','restore-consent'])
def test_refusals_never_change_descriptor(ready,fault):
    source,profile,sid,bid,candidate=ready;op=str(uuid4());hash_value=candidate.report_sha256
    if fault=='stale':
        moved=source.with_name('renamed.sqlite3');assert moved.parent==source.parent
        source.rename(moved);managed.rebind_store(moved,profile_dir=profile)
    elif fault=='content':candidate.path.write_bytes(b'changed')
    elif fault=='identity':
        raw=candidate.path.read_bytes();candidate.path.rename(candidate.path.with_suffix('.kept'));candidate.path.write_bytes(raw)
    elif fault=='released':
        with prep.restore_preparation(sid,profile_dir=profile) as session:
            selection=prep.BackupSelection(**load(candidate.path.parent/'request.json')['selection'])
            session.release_preparation(selection,candidate.attempt_id)
    elif fault=='import-state':
        report=load(candidate.path.parent/'ready.json');report['state']='IMPORT_READY'
        raw=catalog._json(report);(candidate.path.parent/'ready.json').write_bytes(raw);hash_value=catalog._hash(raw)
    elif fault=='pin':(profile/'backups'/sid/bid/'restore.pin').write_bytes(b'foreign pin')
    elif fault=='hash':hash_value='0'*64
    before=(profile/'store.json').read_bytes()
    with pytest.raises(activation.ActivationError):
        activation.activate_candidate(sid,candidate.attempt_id,op,hash_value,
            confirm_restore=fault!='restore-consent',confirm_format_migration=fault!='migration-consent',profile_dir=profile)
    assert (profile/'store.json').read_bytes()==before

@pytest.mark.parametrize('boundary',['before-pending','after-pending','before-active','after-active'])
def test_publication_fault_boundaries_and_explicit_retry(ready,monkeypatch,boundary):
    source,profile,sid,bid,candidate=ready;op=str(uuid4());original=activation._publish
    def fail(owner,new,previous):
        phase=new.phase
        hit=(phase=='switch_pending' if 'pending' in boundary else phase=='active')
        if hit:
            if boundary.startswith('after'):original(owner,new,previous)
            raise OSError(errno.ENOSPC,'SENSITIVE_PUBLICATION_MARKER')
        return original(owner,new,previous)
    monkeypatch.setattr(activation,'_publish',fail)
    with pytest.raises(activation.ActivationError):invoke(ready,op)
    monkeypatch.setattr(activation,'_publish',original)
    state=activation.activation_status(sid,op,profile_dir=profile).state
    assert state==('not_started' if boundary=='before-pending' else 'active' if boundary=='after-active' else 'pending')
    if state=='pending':
        with pytest.raises(managed.RegistrationError):
            with managed.managed_open(sid,profile_dir=profile):pass
        assert invoke(ready,op).state=='pending'  # no automatic completion
        result=activation.complete_activation(sid,op,confirm_restore=True,profile_dir=profile)
    else:result=invoke(ready,op)
    assert result.state=='active' and result.generation==3


def pending(ready,monkeypatch):
    original=activation._publish
    def stop(owner,new,previous):
        original(owner,new,previous)
        if new.phase=='switch_pending':raise OSError('injected lost pending response')
    monkeypatch.setattr(activation,'_publish',stop);op=str(uuid4())
    with pytest.raises(activation.ActivationError):invoke(ready,op)
    monkeypatch.setattr(activation,'_publish',original)
    return op


def test_cancel_pending_preserves_emergency_source_and_blocks_bad_open(ready,monkeypatch):
    source,profile,sid,bid,candidate=ready;op=pending(ready,monkeypatch)
    source.write_bytes(b'emergency');Path(str(source)+'-journal').write_bytes(b'journal')
    candidate.path.write_bytes(b'bad candidate')
    with pytest.raises(activation.ActivationError):activation.complete_activation(sid,op,confirm_restore=True,profile_dir=profile)
    result=activation.cancel_activation(sid,op,confirm_cancel=True,profile_dir=profile)
    assert result.state=='cancelled' and result.generation==3
    assert managed._load(profile).active.path==str(source)
    assert activation.cancel_activation(sid,op,confirm_cancel=True,profile_dir=profile)==result
    assert invoke(ready,op).state=='cancelled'
    with pytest.raises(managed.RegistrationError):
        with managed.managed_open(sid,profile_dir=profile):pass
    assert source.read_bytes()==b'emergency'


def test_cleanup_failure_reports_committed_activation(ready,monkeypatch):
    source,profile,sid,bid,candidate=ready;op=str(uuid4());original=Path.unlink
    pin=profile/'backups'/sid/bid/'restore.pin'
    def denied(path,*args,**kwargs):
        if path==pin:raise PermissionError(errno.EACCES,'sensitive cleanup marker')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',denied)
    result=invoke(ready,op)
    assert result.state=='active' and result.cleanup_warning and pin.exists()
    assert activation.activation_status(sid,op,profile_dir=profile).state=='active'
    monkeypatch.setattr(Path,'unlink',original)
    assert not invoke(ready,op).cleanup_warning and not pin.exists()
    assert managed._load(profile).generation==3


def test_close_failure_before_active_retains_gate(ready,monkeypatch):
    source,profile,sid,bid,candidate=ready;op=pending(ready,monkeypatch)
    primary,final=backup._primary_close,managed._final_close
    def fail(*args):raise RuntimeError('injected close failure')
    monkeypatch.setattr(backup,'_primary_close',fail);monkeypatch.setattr(managed,'_final_close',fail)
    try:
        with pytest.raises(BaseExceptionGroup):activation.complete_activation(sid,op,confirm_restore=True,profile_dir=profile)
        owner=managed.pending_managed_closes()[0];assert not owner.released
        from max_logistics_collector.access import AccessBusyError
        with pytest.raises(AccessBusyError):activation.activation_status(sid,op,profile_dir=profile,timeout=0)
        assert managed._load_control(profile).phase=='switch_pending'
        monkeypatch.setattr(managed,'_final_close',final);owner.retry_close();assert owner.released
    finally:
        monkeypatch.setattr(backup,'_primary_close',primary);monkeypatch.setattr(managed,'_final_close',final)
        for owner in managed.pending_managed_closes():owner.retry_close()
    assert activation.complete_activation(sid,op,confirm_restore=True,profile_dir=profile).state=='active'


@pytest.mark.parametrize('point',['intent','pending','active','cancelled'])
def test_process_kill_at_control_boundaries(ready,tmp_path,point,monkeypatch):
    source,profile,sid,bid,candidate=ready;op=str(uuid4());signal=tmp_path/'signal'
    before=source.read_bytes()
    candidate_before=files(candidate.path.parent)
    backup_before=files(profile/'backups'/sid/bid)
    with managed.managed_open(sid,profile_dir=profile) as store:
        history_before=(store.get_message(KEY),store.list_versions(KEY),
                        store.list_run_observations(1),store.get_run(1),store.get_run(2))
    if point=='cancelled':op=pending(ready,monkeypatch)
    code=r'''
import sys,time
from pathlib import Path
from max_logistics_collector import restore_activation as a,backup_catalog as c
sid,attempt,op,sha,profile,point,signal=sys.argv[1:]
def wait():
 Path(signal).write_text('reached')
 while True:time.sleep(.02)
if point=='intent':
 original=c._write
 def write(path,value):
  original(path,value)
  if path.name=='intent.json':wait()
 c._write=write
else:
 original=a._publish
 def publish(owner,new,previous):
  original(owner,new,previous)
  if (point=='pending' and new.phase=='switch_pending') or (point in ('active','cancelled') and new.phase=='active'):wait()
 a._publish=publish
if point=='cancelled':a.cancel_activation(sid,op,confirm_cancel=True,profile_dir=profile)
else:a.activate_candidate(sid,attempt,op,sha,confirm_restore=True,confirm_format_migration=True,profile_dir=profile)
'''
    child=subprocess.Popen([sys.executable,'-c',code,sid,candidate.attempt_id,op,candidate.report_sha256,str(profile),point,str(signal)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        end=time.monotonic()+15
        while not signal.exists():
            if child.poll() is not None:pytest.fail(str(child.communicate(timeout=2)))
            if time.monotonic()>end:pytest.fail('Child did not reach boundary')
            time.sleep(.02)
        from max_logistics_collector.access import AccessBusyError
        with pytest.raises(AccessBusyError):activation.activation_status(sid,op,profile_dir=profile,timeout=0)
        child.kill();child.communicate(timeout=5)
        assert files(candidate.path.parent)==candidate_before
        assert files(profile/'backups'/sid/bid)==backup_before
        intent=load(profile/'activation-operations'/sid/op/'intent.json')
        assert intent['transition']['attempt_id']==candidate.attempt_id
        assert intent['transition']['ready_sha256']==candidate.report_sha256
        descriptor=managed._load_control(profile)
        assert (descriptor.phase,descriptor.generation)=={
            'intent':('active',1),'pending':('switch_pending',2),
            'active':('active',3),'cancelled':('active',3)}[point]
        control_before=(profile/'store.json').read_bytes()
        status=activation.activation_status(sid,op,profile_dir=profile)
        assert (profile/'store.json').read_bytes()==control_before
        assert files(candidate.path.parent)==candidate_before
        assert files(profile/'backups'/sid/bid)==backup_before
        assert status.state=={'intent':'not_started','pending':'pending','active':'active','cancelled':'cancelled'}[point]
        if point=='pending':
            with pytest.raises(managed.RegistrationError):
                with managed.managed_open(sid,profile_dir=profile):pass
            result=activation.complete_activation(sid,op,confirm_restore=True,profile_dir=profile)
        else:result=invoke(ready,op)
        assert result.state==('cancelled' if point=='cancelled' else 'active') and result.generation==3
        assert managed._load(profile).active.path==str(source if point=='cancelled' else candidate.path)
        assert source.read_bytes()==before
        with managed.managed_open(sid,profile_dir=profile) as store:
            assert (store.get_message(KEY),store.list_versions(KEY),
                    store.list_run_observations(1),store.get_run(1),store.get_run(2))==history_before
        assert not (profile/'backups'/sid/bid/'restore.pin').exists()
        assert load(candidate.path.parent/'released.json')==load(candidate.path.parent/'request.json')
        assert (profile/'activation-operations'/sid/op/'cleanup.json').is_file()
    finally:
        if child.poll() is None:child.kill();child.communicate(timeout=5)


def test_v1_decoder_rejects_v2_and_unknown_control_format(ready):
    source,profile,sid,bid,candidate=ready;invoke(ready)
    raw=(profile/'store.json').read_bytes()
    with pytest.raises(managed.RegistrationError):managed._decode(raw)
    value=load(profile/'store.json');value['format']=3;(profile/'store.json').write_bytes(catalog._json(value))
    with pytest.raises(managed.RegistrationError):
        with managed.managed_open(sid,profile_dir=profile):pass

from max_logistics_collector.storage.errors import StorageError



def test_v2_second_activation_and_superseded_operation_never_replays(ready):
    source,profile,sid,bid,first_candidate=ready;first_op=str(uuid4());first=invoke(ready,first_op)
    with prep.restore_preparation(sid,profile_dir=profile) as session:
        selection=session.inspect_backup(bid)
        assert selection.expected_descriptor['format']==2
        second=session.prepare_backup(selection,str(uuid4()),confirm_data_loss=True)
    pin=profile/'backups'/sid/bid/'restore.pin';pin_before=pin.read_bytes()
    assert invoke(ready,first_op)==first and pin.read_bytes()==pin_before
    result=activation.activate_candidate(sid,second.attempt_id,str(uuid4()),second.report_sha256,confirm_restore=True,profile_dir=profile)
    assert result.state=='active' and result.generation==5
    before=(profile/'store.json').read_bytes()
    with pytest.raises(activation.ActivationError):invoke(ready,first_op)
    assert (profile/'store.json').read_bytes()==before
    with managed.managed_open(sid,profile_dir=profile) as store:assert store.get_run(2).status=='running'


def test_v2_rebind_preserves_format_and_supersedes_receipt(ready):
    source,profile,sid,bid,candidate=ready;op=str(uuid4());invoke(ready,op)
    renamed=candidate.path.with_name('renamed.sqlite3');assert renamed.parent==candidate.path.parent
    candidate.path.rename(renamed)
    result=managed.rebind_store(renamed,profile_dir=profile)
    assert result.format==2 and result.generation==4 and result.activation is None
    with pytest.raises(activation.ActivationError):invoke(ready,op)
    with managed.managed_open(sid,profile_dir=profile) as store:assert len(store.list_versions(KEY))==3


@pytest.mark.parametrize('damage',['version','phase','generation','candidate','receipt','bool'])
def test_corrupt_v2_blocks_before_sqlite_open(ready,monkeypatch,damage):
    source,profile,sid,bid,candidate=ready;op=pending(ready,monkeypatch)
    value=load(profile/'store.json')
    if damage=='version':value['format']=999
    elif damage=='phase':value['phase']='active'  # switch still present
    elif damage=='generation':value['generation']+=1
    elif damage=='candidate':value['switch']['candidate']=value['active']
    elif damage=='receipt':value['activation']={'outcome':'activated'}
    else:value['switch']['expected_generation']=True
    (profile/'store.json').write_bytes(catalog._json(value))
    def forbidden(*args,**kwargs):pytest.fail('SQLite/active preflight must not be reached')
    monkeypatch.setattr(managed,'_healthy_file',forbidden)
    with pytest.raises(managed.RegistrationError):
        with managed.managed_open(sid,profile_dir=profile):pass
    with pytest.raises(activation.ActivationError):activation.complete_activation(sid,op,confirm_restore=True,profile_dir=profile)


def test_operation_id_parameter_conflict_does_not_change_active(ready):
    source,profile,sid,bid,candidate=ready;op=str(uuid4());invoke(ready,op);before=(profile/'store.json').read_bytes()
    with pytest.raises(activation.ActivationError):
        activation.activate_candidate(sid,str(uuid4()),op,candidate.report_sha256,confirm_restore=True,profile_dir=profile)
    with pytest.raises(activation.ActivationError):
        activation.activate_candidate(sid,candidate.attempt_id,op,'0'*64,confirm_restore=True,profile_dir=profile)
    assert (profile/'store.json').read_bytes()==before


def test_legacy_load_rejects_v2_before_any_database_preflight(ready):
    source,profile,sid,bid,candidate=ready;invoke(ready)
    code=r"""
import sys
from pathlib import Path
from max_logistics_collector import managed
# The retained v1 decoder and the v1 client's load-before-open order.
managed._load=lambda root:managed._decode((root/'store.json').read_bytes())
def forbidden(*args,**kwargs):raise AssertionError('Legacy reader reached database')
managed._healthy_file=forbidden
try:
 with managed.managed_open(sys.argv[1],profile_dir=sys.argv[2]):pass
except managed.RegistrationError:sys.exit(0)
sys.exit(4)
"""
    child=subprocess.run([sys.executable,'-c',code,sid,str(profile)],capture_output=True,timeout=10)
    assert child.returncode==0,child.stderr


def test_failed_intent_never_guessed_or_overwritten(ready,monkeypatch):
    source,profile,sid,bid,candidate=ready;op=str(uuid4());original=catalog._write
    before=(profile/'store.json').read_bytes()
    def fail(path,value):
        if path.name=='intent.json':raise OSError(errno.ENOSPC,'injected intent failure')
        return original(path,value)
    monkeypatch.setattr(catalog,'_write',fail)
    with pytest.raises(activation.ActivationError):invoke(ready,op)
    assert (profile/'store.json').read_bytes()==before
    monkeypatch.setattr(catalog,'_write',original)
    with pytest.raises(activation.ActivationError):invoke(ready,op)
    with pytest.raises(activation.ActivationError):activation.activation_status(sid,op,profile_dir=profile)
    assert invoke(ready).state=='active'


def test_corrupt_cleanup_json_types_report_warning_without_second_switch(ready):
    source,profile,sid,bid,candidate=ready;op=str(uuid4());invoke(ready,op)
    path=profile/'activation-operations'/sid/op/'cleanup.json'
    receipt=load(path);receipt['format']=True;path.write_bytes(catalog._json(receipt))
    before=(profile/'store.json').read_bytes()
    status=activation.activation_status(sid,op,profile_dir=profile)
    assert status.state=='active' and status.cleanup_warning
    assert invoke(ready,op).cleanup_warning
    assert (profile/'store.json').read_bytes()==before


@pytest.mark.parametrize("after_pending", [False, True])
def test_sqlite_verification_error_has_safe_diagnostic_and_releases_resources(ready, monkeypatch, after_pending):
    source, profile, sid, bid, candidate = ready
    op = pending(ready, monkeypatch) if after_pending else str(uuid4())
    before = (profile / 'store.json').read_bytes()
    original = backup._validate
    def invalid_query(connection, expected, deadline):
        # Real SQLite exception on the actual verification connection; injected SQL.
        connection.execute('SELECT * FROM SENSITIVE_SQLITE_DIAGNOSTIC_MARKER')
    monkeypatch.setattr(backup, '_validate', invalid_query)
    with pytest.raises(activation.ActivationError) as caught:
        if after_pending:
            activation.complete_activation(sid, op, confirm_restore=True, profile_dir=profile)
        else:
            invoke(ready, op)
    assert 'SENSITIVE_SQLITE_DIAGNOSTIC_MARKER' not in str(caught.value)
    assert caught.value.__suppress_context__
    assert (profile / 'store.json').read_bytes() == before
    assert not managed.pending_managed_closes()
    monkeypatch.setattr(backup, '_validate', original)
    if after_pending:
        assert activation.activation_status(sid, op, profile_dir=profile, timeout=0).state == 'pending'
        assert activation.complete_activation(sid, op, confirm_restore=True, profile_dir=profile).state == 'active'
    else:
        with managed.managed_open(sid, profile_dir=profile, timeout=0) as store:
            assert store.get_run(2).status == 'running'
        assert invoke(ready, op).state == 'active'


def test_v2_b1_b2_b3_use_new_active_file(ready, tmp_path):
    source, profile, sid, bid, candidate = ready
    invoke(ready)
    new_bid = str(uuid4())
    staging = tmp_path / 'v2-staging.sqlite3'
    with managed.managed_open(sid, profile_dir=profile) as store:
        assert store.start_run(RunScope('max','max_link','Synthetic'),'bot') == 3
        copied = store.backup_to(staging)
        published = store.publish_backup(new_bid)
        assert store.backup_catalog()['latest']['backup_id'] == new_bid
    with open_store(staging) as store:
        assert store.get_run(3).status == 'running'
        assert [o.effective_revision for o in store.list_run_observations(1)] == [1,2,2,3]
    with prep.restore_preparation(sid, profile_dir=profile) as session:
        selection = session.inspect_backup(new_bid)
        assert selection.expected_descriptor['format'] == 2
        prepared = session.prepare_backup(selection, str(uuid4()), confirm_data_loss=True)
    with open_store(prepared.path) as store:
        assert store.get_run(3).status == 'running'
        assert [v.text for v in store.list_versions(KEY)] == ['\u03a9','second','']
    assert copied.path == staging and published.backup_id == new_bid
