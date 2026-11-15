"""Identity comes from project/artifact metadata and never changes on launch."""
import json
from pathlib import Path
import runpy
import subprocess
import tomllib
from datetime import datetime,timezone
import os
import pytest
from max_logistics_collector import app_identity as identity

ROOT=Path(__file__).resolve().parents[1]
BUILD=runpy.run_path(str(ROOT/'tools/prepare_app_artifact.py'))


def test_source_version_is_current_project_metadata_without_invented_build():
    value=identity.load_identity()
    assert value.version==tomllib.loads((ROOT/'pyproject.toml').read_text(encoding='utf8'))['project']['version']
    assert value.build is None and value.source_commit is None


def test_artifact_build_is_reproducible_and_source_bound(tmp_path):
    first=BUILD['build_identity'](ROOT);second=BUILD['build_identity'](ROOT)
    assert first==second
    stamp=BUILD['git'](ROOT,'show','-s','--format=%ct',first['source_commit']).strip()
    day=datetime.fromtimestamp(int(stamp),timezone.utc).date().isoformat()
    assert first['build_date']==day
    assert first['build']==day.replace('-','.')+'.'+str(first['build_sequence'])
    assert first['source_commit'][:12] not in first['build']
    exported=BUILD['export_artifact'](ROOT,tmp_path/'artifact')
    assert (exported['version'],exported['build'],exported['runtime_sha'])==(first['version'],first['build'],first['source_commit'])
    resource=tmp_path/'artifact/src/max_logistics_collector/data/application-build.json'
    assert json.loads(resource.read_text(encoding='utf8'))==first
    assert 'max_logistics_collector/data/application-build.json' in exported['files']


def test_artifact_identity_survives_without_git_network_or_source_project(tmp_path,monkeypatch):
    value=BUILD['build_identity'](ROOT)
    package=tmp_path/'package';(package/'data').mkdir(parents=True)
    (package/identity.BUILD_RESOURCE).write_text(json.dumps(value),encoding='utf8')
    monkeypatch.setattr(identity.resources,'files',lambda _:package)
    monkeypatch.setattr(subprocess,'check_output',lambda *_a,**_k:(_ for _ in ()).throw(AssertionError('Git/subprocess during launch')))
    import socket
    monkeypatch.setattr(socket,'socket',lambda *_a,**_k:(_ for _ in ()).throw(AssertionError('network during launch')))
    a=identity.load_identity();b=identity.load_identity()
    assert a==b==identity.Identity(value['version'],value['build'],value['source_commit'])


def test_invalid_metadata_does_not_turn_into_fictional_numbers(monkeypatch):
    for raw in (b'{}',b'not-json',b'[]',b'{"schema_version":1,"version":"1.0.0","build":"demo"}'):
        monkeypatch.setattr(identity,'resource_bytes',lambda _,raw=raw:raw)
        assert identity.load_identity()==identity.Identity(None,None)


def test_calendar_sequence_uses_utc_and_resets_on_next_commit_day(tmp_path):
    repo=tmp_path/'synthetic-repo';repo.mkdir()
    def git(*args,stamp=None):
        env=os.environ.copy()
        if stamp:env.update(GIT_AUTHOR_DATE=stamp,GIT_COMMITTER_DATE=stamp)
        return subprocess.check_output(['git','-c','user.name=Synthetic','-c','user.email=test@example.invalid',*args],cwd=repo,env=env)
    git('init','-q')
    (repo/'pyproject.toml').write_text('[project]\nversion="0.1.0"\n',encoding='utf8')
    git('add','pyproject.toml')
    for stamp,expected in (
        ('2026-11-14T23:00:00+00:00','2026.11.14.1'),
        ('2026-11-15T01:00:00+03:00','2026.11.14.2'),
        ('2026-11-15T00:15:00+00:00','2026.11.15.1'),
        ('2026-11-15T00:30:00+00:00','2026.11.15.2'),
    ):
        git('commit','-q','--allow-empty','-m','Synthetic calendar fixture',stamp=stamp)
        assert BUILD['build_identity'](repo)['build']==expected
    (repo/'.git/shallow').write_text(git('rev-parse','HEAD').decode(),encoding='ascii')
    with pytest.raises(ValueError,match='полная история'):BUILD['build_identity'](repo)


@pytest.mark.parametrize('fault',[
    {'build_date':'2026-02-30'}, {'build_date':'20261115'}, {'build_sequence':0},
    {'build_sequence':True}, {'build':'2026.11.15.1-rc'}, {'schema_version':1},
    {'build':'332-gaaaaaaaaaaaa'}, {'build':'2026.11.15.99'},
])
def test_calendar_metadata_rejects_invalid_or_legacy_numbers(monkeypatch,fault):
    value=dict(schema_version=2,version='0.1.0',build='2026.11.15.1',
               build_date='2026-11-15',build_sequence=1,
               source_commit='a'*40,revision_count=7)
    value.update(fault)
    monkeypatch.setattr(identity,'resource_bytes',lambda _:json.dumps(value).encode())
    assert identity.load_identity()==identity.Identity(None,None)
