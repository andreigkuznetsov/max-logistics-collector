"""Real shared allocations and parallel artifact export, isolated from release state."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from hashlib import sha256
import json,os,runpy,shutil,sqlite3,subprocess,sys
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]
BUILDER=runpy.run_path(str(ROOT/'tools/prepare_app_artifact.py'))
import build_registry as registry
from max_logistics_collector import app_identity

SOURCE=dict(version='0.1.0',source_commit='a'*40,revision_count=1)


def git(repo,*args):
    return subprocess.check_output(['git','-c','user.name=Synthetic','-c','user.email=test@example.invalid',*args],cwd=repo)


def branches(tmp_path,authority):
    repo=tmp_path/'repo';repo.mkdir();git(repo,'init','-q')
    (repo/'pyproject.toml').write_text('[project]\nversion="0.1.0"\n',encoding='utf8')
    (repo/'README.md').write_text('Synthetic artifact fixture',encoding='utf8')
    package=repo/'src/max_logistics_collector';package.mkdir(parents=True)
    (package/'app_identity.py').write_bytes((ROOT/'src/max_logistics_collector/app_identity.py').read_bytes())
    (package/'__init__.py').write_text('MARK="base"\n',encoding='utf8')
    (repo/'tools').mkdir();shutil.copyfile(ROOT/'tools/launch_offline_demo.py',repo/'tools/launch_offline_demo.py')
    git(repo,'add','.');git(repo,'commit','-q','-m','Synthetic base')
    base=git(repo,'rev-parse','HEAD').decode().strip()
    other=tmp_path/'other';git(repo,'worktree','add','-q','-b','other',str(other),base)
    for path,mark in ((repo,'left'),(other,'right')):
        (path/'src/max_logistics_collector/__init__.py').write_text('MARK="'+mark+'"\n',encoding='utf8')
        git(path,'add','.');git(path,'commit','-q','-m','Synthetic '+mark)
    git(repo,'config','--local',registry.CONFIG,str(authority))
    assert git(repo,'rev-list','--first-parent','--count','HEAD')==git(other,'rev-list','--first-parent','--count','HEAD')
    assert git(repo,'rev-parse','HEAD')!=git(other,'rev-parse','HEAD')
    return repo,other


def export_process(repo,output,env):
    result=subprocess.run([sys.executable,'-I','-B','-X','utf8',str(ROOT/'tools/prepare_app_artifact.py'),
        '--repo',str(repo),'--output',str(output)],env=env,capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr.decode('utf8',errors='replace')
    value=json.loads((output/'src/max_logistics_collector/data/application-build.json').read_text(encoding='utf8'))
    return value


def test_old_colliding_numbers_are_imported_not_reissued(tmp_path,monkeypatch):
    files=[]
    for i,commit in enumerate(('a'*40,'b'*40)):
        path=tmp_path/(str(i)+'.json')
        path.write_text(json.dumps(dict(version='0.1.0',build='2026.11.15.3',runtime_sha=commit)),encoding='utf8');files.append(path)
    authority=tmp_path/'authority.sqlite3'
    info=registry.initialize_registry(authority,legacy_artifacts=files)
    assert info['reserved']==1 and info['legacy_artifacts']==2
    assert info['legacy_collisions']==[dict(day='2026-11-15',sequence=3,sources=2)]
    monkeypatch.setattr(registry,'utc_now',lambda:datetime(2026,11,15,12,tzinfo=timezone.utc))
    result=registry.allocate_build(authority,SOURCE)
    assert result['build']=='2026.11.15.4'
    before=authority.read_bytes()
    with pytest.raises(FileExistsError):registry.initialize_registry(authority)
    assert authority.read_bytes()==before


def test_missing_wrong_and_locked_authority_never_start_local_counter(tmp_path):
    missing=tmp_path/'missing.sqlite3'
    with pytest.raises(FileNotFoundError):registry.allocate_build(missing,SOURCE)
    assert not missing.exists()
    wrong=tmp_path/'wrong.sqlite3'
    with sqlite3.connect(wrong) as db:db.execute('CREATE TABLE unrelated (n INTEGER)')
    before=wrong.read_bytes()
    with pytest.raises(sqlite3.DatabaseError):registry.allocate_build(wrong,SOURCE)
    assert wrong.read_bytes()==before
    authority=tmp_path/'authority.sqlite3';registry.initialize_registry(authority)
    blocker=sqlite3.connect(authority,isolation_level=None)
    try:
        blocker.execute('BEGIN IMMEDIATE')
        with pytest.raises(sqlite3.OperationalError,match='locked'):registry.allocate_build(authority,SOURCE,timeout=.03)
    finally:blocker.execute('ROLLBACK');blocker.close()
    assert registry.registry_info(authority)['issued']==0


def test_repeated_parallel_branches_and_configured_clone_share_one_sequence(tmp_path,monkeypatch):
    monkeypatch.delenv(registry.ENVIRONMENT,raising=False)
    authority=tmp_path/'authority.sqlite3';registry.initialize_registry(authority)
    left,right=branches(tmp_path,authority);env=os.environ.copy();env.pop(registry.ENVIRONMENT,None)
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures=[pool.submit(export_process,left if i%2==0 else right,tmp_path/('artifact-'+str(i)),env) for i in range(8)]
        results=[future.result() for future in futures]
    assert len({r['build'] for r in results})==8
    assert len({r['allocation_id'] for r in results})==8 and len({r['registry_id'] for r in results})==1
    assert {r['source_commit'] for r in results}=={git(left,'rev-parse','HEAD').decode().strip(),git(right,'rev-parse','HEAD').decode().strip()}
    repeated=export_process(left,tmp_path/'repeat',env)
    assert repeated['build'] not in {r['build'] for r in results}
    clone=tmp_path/'clone';git(tmp_path,'clone','-q',str(left),str(clone))
    with pytest.raises(ValueError,match='Не настроен'):BUILDER['export_artifact'](clone,tmp_path/'unconfigured')
    assert not (tmp_path/'unconfigured').exists()
    git(clone,'config','--local',registry.CONFIG,str(authority))
    copied_repo=export_process(clone,tmp_path/'clone-artifact',env)
    assert copied_repo['build'] not in {r['build'] for r in [*results,repeated]}
    assert registry.registry_info(authority)['issued']==10


def test_failed_preparation_burns_reservation_and_missing_registry_creates_no_artifact(tmp_path,monkeypatch):
    monkeypatch.delenv(registry.ENVIRONMENT,raising=False)
    authority=tmp_path/'authority.sqlite3';registry.initialize_registry(authority)
    left,_=branches(tmp_path,authority)
    (left/'src/max_logistics_collector/app_identity.py').write_text('BUILD_SCHEMA_VERSIONS=(2,)\n',encoding='utf8')
    git(left,'add','.');git(left,'commit','-q','-m','Synthetic unsupported reader')
    with pytest.raises(ValueError,match='не поддерживает'):BUILDER['export_artifact'](left,tmp_path/'failed')
    assert not (tmp_path/'failed').exists() and registry.registry_info(authority)['issued']==1
    (left/'src/max_logistics_collector/app_identity.py').write_bytes((ROOT/'src/max_logistics_collector/app_identity.py').read_bytes())
    git(left,'add','.');git(left,'commit','-q','-m','Synthetic current reader')
    value=BUILDER['export_artifact'](left,tmp_path/'good')
    assert registry.registry_info(authority)['issued']==2
    count=registry.registry_info(authority)['issued']
    with pytest.raises(FileExistsError):BUILDER['export_artifact'](left,tmp_path/'good')
    assert registry.registry_info(authority)['issued']==count
    with pytest.raises(FileNotFoundError):BUILDER['export_artifact'](left,tmp_path/'no-authority',registry=tmp_path/'absent')
    assert not (tmp_path/'no-authority').exists()


def test_completed_artifact_and_copy_keep_number_without_git_network_or_registry(tmp_path,monkeypatch):
    monkeypatch.delenv(registry.ENVIRONMENT,raising=False)
    authority=tmp_path/'authority.sqlite3';registry.initialize_registry(authority)
    left,_=branches(tmp_path,authority)
    export=tmp_path/'ready';manifest=BUILDER['export_artifact'](left,export)
    copied=tmp_path/'copied';shutil.copytree(export,copied)
    digest=sha256((export/'src/max_logistics_collector/data/application-build.json').read_bytes()).hexdigest()
    # Removing access to the authority affects preparation only, never a completed artifact.
    authority.rename(tmp_path/'offline-authority.sqlite3')
    probe=tmp_path/'probe.py'
    probe.write_text('''import sys,json,socket,subprocess
sys.path.insert(0,sys.argv[1])
def forbidden(*a,**k):raise AssertionError('runtime dependency')
socket.socket=forbidden;subprocess.Popen=forbidden
from max_logistics_collector.app_identity import load_identity
value=load_identity()
print(json.dumps(dict(version=value.version,build=value.build,source_commit=value.source_commit)))
''',encoding='utf8')
    env=os.environ.copy();env['PATH']=str(Path(sys.executable).parent);env.pop(registry.ENVIRONMENT,None)
    observed=[]
    for artifact in (export,copied,export):
        result=subprocess.run([sys.executable,'-I','-B',str(probe),str(artifact/'src')],cwd=tmp_path,env=env,capture_output=True,timeout=10)
        assert result.returncode==0,result.stderr
        observed.append(json.loads(result.stdout))
        assert sha256((artifact/'src/max_logistics_collector/data/application-build.json').read_bytes()).hexdigest()==digest
    assert observed==[dict(version=manifest['version'],build=manifest['build'],source_commit=manifest['runtime_sha'])]*3


@pytest.mark.parametrize('fault',[{'allocation_id':'bad'},{'registry_id':None},{'assigned_at':'2026-11-14T10:00:00Z'},
                                {'assigned_at':'2026-11-15T10:00:00+03:00'},{'build_sequence':True}])
def test_receipt_corruption_is_not_replaced_by_a_plausible_number(tmp_path,monkeypatch,fault):
    authority=tmp_path/'authority.sqlite3';registry.initialize_registry(authority)
    monkeypatch.setattr(registry,'utc_now',lambda:datetime(2026,11,15,12,tzinfo=timezone.utc))
    # A sequence greater than revision_count is valid with the shared allocator.
    for _ in range(3):value=registry.allocate_build(authority,SOURCE)
    monkeypatch.setattr(app_identity,'resource_bytes',lambda _:json.dumps(value).encode())
    assert app_identity.load_identity().build=='2026.11.15.3'
    value.update(fault)
    assert app_identity.load_identity()==app_identity.Identity(None,None)
