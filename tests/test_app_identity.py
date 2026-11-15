"""Identity comes from project/artifact metadata and never changes on launch."""
import json
from pathlib import Path
import runpy
import subprocess
import tomllib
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
    assert first['build']==str(first['revision_count'])+'-g'+first['source_commit'][:12]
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
