"""B5 synthetic integration: no browser, user data or automatic run interruption."""
from datetime import datetime, timedelta, UTC
from pathlib import Path
from uuid import uuid4
import errno, json, os, subprocess, sys, time
import pytest
from max_logistics_collector import managed, backup_catalog as catalog
from max_logistics_collector import collection_workflow as workflow
from max_logistics_collector import restore_candidate as prep, restore_activation as activation
from max_logistics_collector.storage import open_store, RunScope, RequestedPeriod, MessageKey, MessageObservation, TextReading
from max_logistics_collector.storage.errors import RunStateError, ValidationError

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows managed workflow')
T = datetime(2030,1,1,tzinfo=UTC)
S = RunScope('max','max_link','Synthetic')
P = RequestedPeriod(T,T+timedelta(days=1))
K = MessageKey('max','max_link','Synthetic','Id')

def period(a,b):
    return RequestedPeriod(T+timedelta(days=a), T+timedelta(days=b))

@pytest.fixture
def registered(tmp_path):
    source=tmp_path/'source.sqlite3'; profile=tmp_path/'profile'
    with open_store(source,create=True):pass
    sid=managed.bootstrap_store(source,profile_dir=profile).storage_id
    return source,profile,sid

def session(registered):
    return workflow.managed_collection(registered[2],profile_dir=registered[1],clock=lambda:T+timedelta(days=30))

def index(registered):
    return json.loads((registered[1]/'backups'/registered[2]/'index.json').read_bytes())

def files(root):
    return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}

@pytest.mark.parametrize('coverage',['unknown','partial','complete'])
def test_initial_success_rotation_and_repeat(registered,coverage):
    with session(registered) as flow:
        assert flow.backup_status().state=='initial_required'
        run=flow.start_run(S,'browser',P)
        first=index(registered)
        manifest=json.loads((registered[1]/'backups'/registered[2]/first['latest']['backup_id']/'manifest.json').read_bytes())
        assert manifest['trigger']=='initial' and manifest['trigger_run_id'] is None
        assert manifest['coverage']=='unknown' and manifest['status'] is None
        flow.observe(run,'one',MessageObservation(K,T,TextReading('complete','synthetic')))
        result=flow.finish_run(run,'succeeded',coverage,'basis' if coverage!='unknown' else None)
        assert result.run.status=='succeeded' and result.backup_state=='published'
        assert index(registered)['generation']==3
        assert flow.finish_run(run,'succeeded',coverage,'basis' if coverage!='unknown' else None).backup_state=='published'
        assert index(registered)['generation']==3
        next_run=flow.start_run(S,'browser',P)
        flow.observe(next_run,'two',MessageObservation(K,T+timedelta(seconds=1),TextReading('complete','synthetic')))
        assert flow.finish_run(next_run,'succeeded').backup_state=='published'
        assert index(registered)['generation']==4 and index(registered)['previous'] is not None
        assert len(flow.list_versions(K))==1 and flow.list_run_observations(next_run)[0].result=='no_change'
    with session(registered) as reopened:
        assert reopened.backup_status().state=='ready'
        assert reopened.get_message(K).current_version.text=='synthetic'
        assert reopened.retry_backup().generation==4
        assert index(registered)['generation']==4
    with pytest.raises(workflow.CollectionError):reopened.backup_status()

@pytest.mark.parametrize('kind',['failed','interrupted','running'])
def test_non_success_never_rotates_and_running_requires_issue7(registered,kind):
    with session(registered) as flow:
        run=flow.start_run(S,'browser',P)
        if kind=='failed':
            result=flow.finish_run(run,'failed',error_code='synthetic')
            assert result.backup_state=='not_required'
        elif kind=='interrupted':
            # Explicit existing low-level operation only, not implemented by B5.
            flow._store.mark_interrupted(run)
        assert index(registered)['generation']==2
    with session(registered) as flow:
        if kind=='running':
            with pytest.raises(workflow.UnresolvedRunError):flow.start_run(S,'browser',P)
            assert flow.get_run(run).status=='running'
        else:assert flow.start_run(S,'browser',P)==2

@pytest.mark.parametrize('fault',['copy','verify','before-index','after-index'])
def test_failure_restart_block_and_retry(registered,monkeypatch,fault):
    with session(registered) as flow:
        run=flow.start_run(S,'browser',P)
        prior=index(registered)
        original_replace=catalog._replace_index
        original_backup=managed._ManagedStore.backup_to
        if fault=='copy':
            def fail(*args,**kwargs):raise catalog.CatalogError('SENSITIVE_BACKUP_MARKER')
            monkeypatch.setattr(managed._ManagedStore,'backup_to',fail)
        elif fault=='verify':
            from max_logistics_collector import backup
            original_validate=backup._validate
            def invalid(connection,expected,deadline):
                if connection.execute("SELECT 1 FROM runs WHERE status='succeeded'").fetchone():
                    raise backup.BackupError('Synthetic verification failure')
                return original_validate(connection,expected,deadline)
            monkeypatch.setattr(backup,'_validate',invalid)
        else:
            def fail(root,value,**kwargs):
                if fault=='after-index':original_replace(root,value,**kwargs)
                raise OSError(errno.ENOSPC,'SENSITIVE_BACKUP_MARKER')
            monkeypatch.setattr(catalog,'_replace_index',fail)
        result=flow.finish_run(run,'succeeded')
        assert result.run.status=='succeeded'
        assert result.backup_state==('published' if fault=='after-index' else 'failed')
        assert 'SENSITIVE_BACKUP_MARKER' not in repr(result)
        assert index(registered)==prior if fault!='after-index' else index(registered)['generation']==3
    monkeypatch.setattr(catalog,'_replace_index',original_replace)
    monkeypatch.setattr(managed._ManagedStore,'backup_to',original_backup)
    if fault=='verify':monkeypatch.setattr(backup,'_validate',original_validate)
    with session(registered) as flow:
        assert flow.get_run(run).status=='succeeded'
        if fault!='after-index':
            with pytest.raises(workflow.BackupRequiredError):flow.start_run(S,'browser',P)
        flow.retry_backup()
        assert flow.backup_status().state=='ready'
        assert index(registered)['generation']==3
        assert flow.finish_run(run,'succeeded').backup_state=='published'
        assert index(registered)['generation']==3
        assert flow.start_run(S,'browser',P)==2


def test_initial_failure_requires_explicit_retry_after_restart(registered,monkeypatch):
    original=managed._ManagedStore.backup_to
    def fail(*a,**k):raise catalog.CatalogError('secret')
    monkeypatch.setattr(managed._ManagedStore,'backup_to',fail)
    with session(registered) as flow:
        with pytest.raises(workflow.CollectionError):flow.start_run(S,'browser',P)
    monkeypatch.setattr(managed._ManagedStore,'backup_to',original)
    with session(registered) as flow:
        with pytest.raises(workflow.BackupRequiredError):flow.start_run(S,'browser',P)
        assert flow.retry_backup().generation==2
        assert flow.start_run(S,'browser',P)==1


def test_cleanup_warning_is_a_published_backup(registered,monkeypatch):
    with session(registered) as flow:
        run=flow.start_run(S,'browser',P);flow.finish_run(run,'succeeded')
        run=flow.start_run(S,'browser',P)
        def fail(*a):raise PermissionError(errno.EACCES,'SENSITIVE_CLEANUP')
        monkeypatch.setattr(catalog,'_delete_retired',fail)
        result=flow.finish_run(run,'succeeded')
        assert result.backup_state=='published' and result.publication.cleanup_warning
        assert flow.backup_status().state=='ready'
        assert flow.start_run(S,'browser',P)==3

@pytest.mark.parametrize('point',['finish','index'])
def test_real_process_kill_commit_boundaries(registered,tmp_path,point):
    with session(registered) as flow:run=flow.start_run(S,'browser',P)
    signal=tmp_path/'ready'
    code=r'''
import sys,time
from datetime import datetime,UTC
from pathlib import Path
from max_logistics_collector import collection_workflow as w,backup_catalog as c
sid,profile,run,point,signal=sys.argv[1:]
def stop():
 Path(signal).write_text('reached')
 while True:time.sleep(.02)
with w.managed_collection(sid,profile_dir=profile,clock=lambda:datetime(2030,2,1,tzinfo=UTC)) as flow:
 if point=='finish':
  original=flow._store.finish_run
  def finish(*a,**k):
   result=original(*a,**k);stop();return result
  flow._store.finish_run=finish
 else:
  original=c._replace_index
  def replace(*a,**k):
   original(*a,**k);stop()
  c._replace_index=replace
 flow.finish_run(int(run),'succeeded')
'''
    child=subprocess.Popen([sys.executable,'-c',code,registered[2],str(registered[1]),str(run),point,str(signal)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        end=time.monotonic()+20
        while not signal.exists():
            if child.poll() is not None:pytest.fail(str(child.communicate(timeout=2)))
            if time.monotonic()>end:pytest.fail('Child did not reach committed boundary')
            time.sleep(.02)
        from max_logistics_collector.access import AccessBusyError
        with pytest.raises(AccessBusyError):
            with workflow.managed_collection(registered[2],profile_dir=registered[1],timeout=0):pass
        child.kill();child.communicate(timeout=5)
        with session(registered) as flow:
            assert flow.get_run(run).status=='succeeded'
            assert flow.backup_status().state==('backup_required' if point=='finish' else 'ready')
            if point=='finish':
                with pytest.raises(workflow.BackupRequiredError):flow.start_run(S,'browser',P)
            flow.retry_backup();assert index(registered)['generation']==3
            assert flow.finish_run(run,'succeeded').backup_state=='published'
            assert index(registered)['generation']==3
    finally:
        if child.poll() is None:child.kill();child.communicate(timeout=5)

@pytest.mark.parametrize('intervals,first', [([(1,5),(5,8)],8), ([(1,5),(3,8)],8), ([(1,4),(6,8)],4), ([(1,8)],8), ([],1), ([(0,11)],10), ([(-2,1),(10,12)],1)])
def test_union_first_gap_partial_does_not_subtract(registered,intervals,first):
    with managed.managed_open(registered[2],profile_dir=registered[1],clock=lambda:T+timedelta(days=30)) as store:
        for a,b in intervals:
            run=store.start_run(S,'browser',period(a,b));store.finish_run(run,'succeeded','complete','basis')
        for coverage in ('partial','unknown'):
            run=store.start_run(S,'browser',period(3,5));store.finish_run(run,'succeeded',coverage,'partial' if coverage=='partial' else None)
        for scope,adapter in ((RunScope('max','max_link','synthetic'),'browser'),(S,'bot')):
            run=store.start_run(scope,adapter,period(0,12));store.finish_run(run,'succeeded','complete','other')
    with session(registered) as flow:
        before=registered[0].read_bytes()
        plan=flow.plan_recollection(S,'browser',period(1,10),timedelta(days=1),history_from=T)
        assert plan.first_gap==T+timedelta(days=first)
        assert plan.proposed.requested_from==T+timedelta(days=first-1)
        assert registered[0].read_bytes()==before
        if intervals==[(1,4),(6,8)]:
            assert [(p.requested_from,p.requested_to) for p in plan.gaps]==[(T+timedelta(days=4),T+timedelta(days=6)),(T+timedelta(days=8),T+timedelta(days=10))]


def test_restore_earlier_snapshot_plan_and_new_baseline(registered):
    with session(registered) as flow:
        run=flow.start_run(S,'browser',period(1,4));first=flow.finish_run(run,'succeeded','complete','first').publication.backup_id
    with prep.restore_preparation(registered[2],profile_dir=registered[1]) as p:
        selection=p.inspect_backup(first);candidate=p.prepare_backup(selection,str(uuid4()),confirm_data_loss=True)
    with session(registered) as flow:
        run=flow.start_run(S,'browser',period(4,10));flow.finish_run(run,'succeeded','complete','later')
    activation.activate_candidate(registered[2],candidate.attempt_id,str(uuid4()),candidate.report_sha256,confirm_restore=True,confirm_format_migration=True,profile_dir=registered[1])
    with session(registered) as flow:
        plan=flow.plan_recollection(S,'browser',period(1,10),timedelta(days=1),history_from=T)
        assert plan.first_gap==T+timedelta(days=4) and plan.proposed==period(3,10)
        assert flow.backup_status().state=='initial_required'
        run=flow.start_run(S,'browser',plan.proposed)
        assert flow.get_run(run).status=='running' and run==2
        manifest=json.loads((registered[1]/'backups'/registered[2]/index(registered)['latest']['backup_id']/'manifest.json').read_bytes())
        assert manifest['trigger']=='initial' and manifest['trigger_run_id'] is None

@pytest.mark.parametrize('overlap',[timedelta(0),timedelta(days=-1),None,1])
def test_invalid_overlap_is_rejected(registered,overlap):
    with session(registered) as flow:
        with pytest.raises(ValidationError):flow.plan_recollection(S,'browser',period(1,10),overlap)


def test_finish_conflict_invalid_timeout_and_unsafe_source(registered):
    with session(registered) as flow:
        run=flow.start_run(S,'browser',P)
        with pytest.raises(ValidationError):flow.finish_run(run,'succeeded',timeout=0)
        assert flow.get_run(run).status=='running'
        flow.finish_run(run,'succeeded')
        with pytest.raises(RunStateError):flow.finish_run(run,'failed',error_code='different')
    journal=Path(str(registered[0])+'-journal');journal.write_bytes(b'synthetic preserved journal')
    source_before=registered[0].read_bytes()
    with pytest.raises(managed.RegistrationError):
        with session(registered):pass
    assert registered[0].read_bytes()==source_before and journal.read_bytes()==b'synthetic preserved journal'


def test_truncated_overlap_offsets_and_unknown_lower_boundary(registered):
    with session(registered) as flow:
        plan=flow.plan_recollection(S,'browser',period(1,10),timedelta(days=2),history_from=T)
        assert plan.overlap_truncated and plan.proposed==period(0,10)
        unknown=flow.plan_recollection(S,'browser',period(1,10),timedelta(days=2))
        assert unknown.history_from is None and unknown.proposed==period(-1,10)
        offset=RequestedPeriod('2030-01-02T03:00:00+03:00','2030-01-11T00:00:00+00:00')
        assert flow.plan_recollection(S,'browser',offset,timedelta(days=2),history_from=T).proposed==plan.proposed


@pytest.mark.parametrize('scope_args',[('other','max_link','Synthetic'),('max','other','Synthetic')])
def test_unsupported_source_namespace_are_not_silently_merged(scope_args):
    with pytest.raises(ValidationError):RunScope(*scope_args)


def test_corrupt_index_refuses_retry_without_new_publication(registered):
    with session(registered) as flow:
        run=flow.start_run(S,'browser',P)
    root=registered[1]/'backups'/registered[2]
    (root/'index.json').write_bytes(b'{broken SENSITIVE_INDEX_MARKER')
    before=files(root)
    with session(registered) as flow:
        with pytest.raises(workflow.CollectionError) as caught:flow.retry_backup()
        assert 'SENSITIVE_INDEX_MARKER' not in str(caught.value)
        assert files(root)==before


def test_verification_close_failure_retains_protection(registered,monkeypatch):
    from max_logistics_collector import backup
    from max_logistics_collector.access import AccessBusyError
    primary,final=backup._primary_close,managed._final_close
    def fail(*a):raise RuntimeError('SENSITIVE_CLOSE_MARKER')
    try:
        with pytest.raises(BaseExceptionGroup):
            with session(registered) as flow:
                run=flow.start_run(S,'browser',P)
                monkeypatch.setattr(backup,'_primary_close',fail)
                monkeypatch.setattr(managed,'_final_close',fail)
                flow.finish_run(run,'succeeded')
        owner=managed.pending_managed_closes()[0]
        assert not owner.released
        with pytest.raises(AccessBusyError):
            with workflow.managed_collection(registered[2],profile_dir=registered[1],timeout=0):pass
        with pytest.raises(workflow.CollectionError):flow.backup_status()
    finally:
        monkeypatch.setattr(backup,'_primary_close',primary);monkeypatch.setattr(managed,'_final_close',final)
        for owner in managed.pending_managed_closes():owner.retry_close()
    with session(registered) as reopened:
        assert reopened.get_run(run).status=='succeeded'
        assert reopened.retry_backup().generation==3

def test_unconfirmed_publication_refuses_guess_then_recovers(registered,monkeypatch):
    with session(registered) as flow:
        run=flow.start_run(S,'browser',P)
        original=catalog._read
        def fail(view,owner,root,deadline,**kwargs):
            if json.loads((root/'index.json').read_bytes())['generation']==3:
                raise catalog.CatalogError('SENSITIVE_UNCONFIRMED')
            return original(view,owner,root,deadline,**kwargs)
        monkeypatch.setattr(catalog,'_read',fail)
        with pytest.raises(workflow.CollectionError) as caught:flow.finish_run(run,'succeeded')
        assert 'SENSITIVE_UNCONFIRMED' not in str(caught.value)
        assert flow.get_run(run).status=='succeeded'
        with pytest.raises(workflow.CollectionError):flow.start_run(S,'browser',P)
    monkeypatch.setattr(catalog,'_read',original)
    with session(registered) as flow:
        assert flow.retry_backup().generation==3
        assert flow.finish_run(run,'succeeded').backup_state=='published'
        assert index(registered)['generation']==3


def test_initial_marker_publish_failure_preserves_no_false_marker(registered,monkeypatch):
    original=workflow.os.rename
    def fail(source,target):
        if Path(target).name=='initial-request.json':
            raise OSError(errno.ENOSPC,'SENSITIVE_INITIAL')
        return original(source,target)
    with session(registered) as flow:
        monkeypatch.setattr(workflow.os,'rename',fail)
        with pytest.raises(workflow.CollectionError):flow.start_run(S,'browser',P)
    assert not list((registered[1]/'collection-workflow').rglob('initial-request.json'))
    assert list((registered[1]/'collection-workflow').rglob('*.tmp'))
    monkeypatch.setattr(workflow.os,'rename',original)
    with session(registered) as flow:
        flow.retry_backup()
        assert flow.start_run(S,'browser',P)==1


def test_long_control_receipts_keep_two_verified_backups(tmp_path, monkeypatch):
    from tempfile import gettempdir, mkdtemp

    base = tmp_path
    target_length = 136
    if len(str(base)) + 1 >= target_length:
        base = Path(mkdtemp(prefix='mlc-b5-', dir=gettempdir()))
    padding = target_length - len(str(base)) - 1
    if padding < 1:
        pytest.fail('Cannot prepare the 136-character B5 profile. Set TMP or TEMP to a shorter test directory.')
    profile = base / ('p' * padding)
    assert len(str(profile)) == target_length
    source = base / 'source.sqlite3'
    with open_store(source, create=True):
        pass
    registration = managed.bootstrap_store(source, profile_dir=profile)
    written = []
    write = catalog._write

    def require_extended_path(path, value):
        if path.name.startswith(('.initial-', '.baseline-')):
            ordinary = str(path).removeprefix('\\\\?\\')
            assert len(ordinary) > 259
            assert str(path).startswith('\\\\?\\')
            written.append(path.name)
        return write(path, value)

    monkeypatch.setattr(catalog, '_write', require_extended_path)
    with workflow.managed_collection(registration.storage_id, profile_dir=profile) as flow:
        flow.retry_backup()
        assert flow.backup_status(read_only=True).verified_copies == 2
    assert len(written) == 2
    receipt = Path('\\\\?\\' + str(profile)) / 'collection-workflow' / registration.storage_id
    assert len(list(receipt.rglob('initial-request.json'))) == 1
    assert len(list(receipt.rglob('baseline.json'))) == 1
    with workflow.managed_collection(registration.storage_id, profile_dir=profile) as flow:
        assert flow.backup_status(read_only=True).state == 'ready'


def test_existing_run_backup_is_not_a_fictitious_initial(registered):
    with managed.managed_open(registered[2],profile_dir=registered[1],clock=lambda:T) as store:
        run=store.start_run(S,'browser',P);store.finish_run(run,'succeeded');store.publish_backup(str(uuid4()),trigger='run',run_id=run)
    with session(registered) as flow:
        assert flow.backup_status().state=='initial_required'
        assert flow.start_run(S,'browser',P)==2
        manifest=json.loads((registered[1]/'backups'/registered[2]/index(registered)['latest']['backup_id']/'manifest.json').read_bytes())
        assert manifest['trigger']=='initial' and index(registered)['generation']==2


def test_corrupt_baseline_never_authorizes_collection(registered):
    with session(registered) as flow:
        run=flow.start_run(S,'browser',P);flow.finish_run(run,'succeeded')
    receipt=next((registered[1]/'collection-workflow').rglob('baseline.json'))
    value=json.loads(receipt.read_bytes());value['format']=True;receipt.write_bytes(catalog._json(value))
    before=index(registered)
    with session(registered) as flow:
        with pytest.raises(workflow.CollectionError):flow.start_run(S,'browser',P)
        with pytest.raises(workflow.CollectionError):flow.retry_backup()
        assert index(registered)==before


@pytest.mark.parametrize('damage',['generation','noninitial','retired-generation'])
def test_baseline_must_match_publication_generation_and_trigger(registered,damage):
    with session(registered) as flow:
        run=flow.start_run(S,'browser',P);flow.finish_run(run,'succeeded')
        if damage=='retired-generation':
            run=flow.start_run(S,'browser',P);flow.finish_run(run,'succeeded')
    receipt=next((registered[1]/'collection-workflow').rglob('baseline.json'))
    value=json.loads(receipt.read_bytes())
    if damage=='noninitial':
        value.update(index(registered)['latest'])
        value['index_generation']=index(registered)['generation']
    else:value['index_generation']=1
    receipt.write_bytes(catalog._json(value))
    before=index(registered)
    with session(registered) as flow:
        with pytest.raises(workflow.CollectionError):flow.start_run(S,'browser',P)
        assert index(registered)==before


def test_old_finish_retry_cannot_discharge_newer_backup_debt(registered,monkeypatch):
    with session(registered) as flow:
        first_run=flow.start_run(S,'browser',P)
        flow.observe(first_run,'first',MessageObservation(K,T,TextReading('complete','first synthetic text')))
        first=flow.finish_run(first_run,'succeeded')
        saved=index(registered)
        folder=registered[1]/'backups'/registered[2]/first.publication.backup_id
        previous_bytes=files(folder)
        second_run=flow.start_run(S,'browser',P)
        flow.observe(second_run,'second',MessageObservation(K,T+timedelta(seconds=1),TextReading('complete','second synthetic text')))
        original=managed._ManagedStore.backup_to
        def fail(*a,**k):raise catalog.CatalogError('SENSITIVE_NEW_RUN_BACKUP')
        monkeypatch.setattr(managed._ManagedStore,'backup_to',fail)
        assert flow.finish_run(second_run,'succeeded').backup_state=='failed'
        old=flow.finish_run(first_run,'succeeded')
        assert old.backup_state=='published' and old.publication.backup_id==first.publication.backup_id
        assert index(registered)==saved and files(folder)==previous_bytes
        with pytest.raises(workflow.BackupRequiredError):flow.start_run(S,'browser',P)
        assert flow.backup_status().run_id==second_run
    monkeypatch.setattr(managed._ManagedStore,'backup_to',original)
    with session(registered) as flow:
        assert flow.get_run(first_run).status==flow.get_run(second_run).status=='succeeded'
        assert flow.get_message(K).current_version.text=='second synthetic text'
        assert [v.text for v in flow.list_versions(K)]==['first synthetic text','second synthetic text']
        assert flow.finish_run(first_run,'succeeded').publication.backup_id==first.publication.backup_id
        with pytest.raises(workflow.BackupRequiredError):flow.start_run(S,'browser',P)
        publication=flow.retry_backup()
        assert publication.generation==4 and publication.backup_id!=first.publication.backup_id
        manifest=json.loads((registered[1]/'backups'/registered[2]/publication.backup_id/'manifest.json').read_bytes())
        assert manifest['trigger_run_id']==second_run
        assert flow.backup_status().state=='ready' and files(folder)==previous_bytes


def test_second_initial_publication_failure_keeps_first_and_retry_fills_pair(registered,monkeypatch):
    original=catalog._replace_index
    def fail_second(root,value,**kwargs):
        if value['generation']==2:raise OSError(errno.ENOSPC,'synthetic')
        return original(root,value,**kwargs)
    with session(registered) as flow:
        monkeypatch.setattr(catalog,'_replace_index',fail_second)
        with pytest.raises(workflow.CollectionError):flow.retry_backup()
        first=index(registered)['latest']
        state=flow.backup_status(read_only=True)
        assert state.state=='initial_required' and state.verified_copies==1
        assert index(registered)['previous'] is None
    monkeypatch.setattr(catalog,'_replace_index',original)
    with session(registered) as flow:
        flow.retry_backup()
        assert index(registered)['previous']==first
        assert flow.backup_status(read_only=True).verified_copies==2
