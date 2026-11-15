"""Identity comes from project/artifact metadata and never changes on launch."""
import json
from pathlib import Path
import runpy
import subprocess
import tomllib
from datetime import datetime
import pytest
from max_logistics_collector import app_identity as identity

ROOT=Path(__file__).resolve().parents[1]
BUILD=runpy.run_path(str(ROOT/'tools/prepare_app_artifact.py'))
import build_registry as REGISTRY


def test_source_version_is_current_project_metadata_without_invented_build():
    value=identity.load_identity()
    assert value.version==tomllib.loads((ROOT/'pyproject.toml').read_text(encoding='utf8'))['project']['version']
    assert value.build is None and value.source_commit is None


def test_repeated_preparation_issues_unique_numbers_for_same_source(tmp_path):
    registry=tmp_path/'registry.sqlite3';REGISTRY.initialize_registry(registry)
    first=BUILD['build_identity'](ROOT,registry=registry);second=BUILD['build_identity'](ROOT,registry=registry)
    assert first['source_commit']==second['source_commit']
    assert first['build']!=second['build'] and first['allocation_id']!=second['allocation_id']
    assert first['registry_id']==second['registry_id']
    assert first['build']==first['build_date'].replace('-','.')+'.'+str(first['build_sequence'])
    assert first['source_commit'][:12] not in first['build']
    exported=BUILD['export_artifact'](ROOT,tmp_path/'artifact',registry=registry)
    assert exported['build'] not in (first['build'],second['build'])
    assert (exported['version'],exported['runtime_sha'])==(first['version'],first['source_commit'])
    resource=tmp_path/'artifact/src/max_logistics_collector/data/application-build.json'
    assert json.loads(resource.read_text(encoding='utf8'))['build']==exported['build']
    assert REGISTRY.registry_info(registry)['issued']==3
    assert 'max_logistics_collector/data/application-build.json' in exported['files']


def test_artifact_identity_survives_without_git_network_or_source_project(tmp_path,monkeypatch):
    registry=tmp_path/'registry.sqlite3';REGISTRY.initialize_registry(registry)
    value=BUILD['build_identity'](ROOT,registry=registry)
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


def test_calendar_sequence_uses_issuance_utc_day_and_resets_next_day(tmp_path,monkeypatch):
    registry=tmp_path/'registry.sqlite3';REGISTRY.initialize_registry(registry)
    source=dict(version='0.1.0',source_commit='a'*40,revision_count=1)
    results=[]
    for stamp in ('2026-11-14T23:00:00+00:00','2026-11-15T01:00:00+03:00','2026-11-15T00:15:00+00:00'):
        monkeypatch.setattr(REGISTRY,'utc_now',lambda stamp=stamp:datetime.fromisoformat(stamp))
        results.append(REGISTRY.allocate_build(registry,source)['build'])
    assert results==['2026.11.14.1','2026.11.14.2','2026.11.15.1']


def test_legacy_calendar_artifact_remains_readable(monkeypatch):
    value=dict(schema_version=2,version='0.1.0',build='2026.11.15.3',build_date='2026-11-15',
               build_sequence=3,source_commit='a'*40,revision_count=332)
    monkeypatch.setattr(identity,'resource_bytes',lambda _:json.dumps(value).encode())
    assert identity.load_identity()==identity.Identity('0.1.0','2026.11.15.3','a'*40)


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
