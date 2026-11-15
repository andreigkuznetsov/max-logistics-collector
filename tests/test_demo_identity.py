"""Artifact identity is checked before the app runs; launches do not change it."""
from pathlib import Path
from hashlib import sha256
import json,os
import pytest
import runpy
from tests.test_demo_launcher import fixture,run


def prepared(tmp_path):
    root,shadow=fixture(tmp_path);package=root/'runtime/src/max_logistics_collector'
    source=Path(__file__).resolve().parents[1]/'src/max_logistics_collector/app_identity.py'
    (package/'app_identity.py').write_bytes(source.read_bytes())
    data=package/'data';data.mkdir()
    runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/prepare_app_artifact.py'))
    import build_registry
    registry=tmp_path/'registry.sqlite3';build_registry.initialize_registry(registry)
    value=build_registry.allocate_build(registry,dict(version='0.1.0',source_commit='a'*40,revision_count=7))
    (data/'application-build.json').write_text(json.dumps(value),encoding='utf8')
    m=json.loads((root/'runtime-manifest.json').read_text(encoding='utf8'))
    m.update(version=value['version'],build=value['build'])
    save_manifest(root,m)
    return root,shadow,value


def save_manifest(root,value):
    package=root/'runtime/src/max_logistics_collector'
    value['files']={str(p.relative_to(root/'runtime/src')):sha256(p.read_bytes()).hexdigest() for p in package.rglob('*') if p.is_file()}
    (root/'runtime-manifest.json').write_text(json.dumps(value),encoding='utf8')


def test_version_build_label_stays_identical_after_isolated_restart(tmp_path):
    root,shadow,value=prepared(tmp_path)
    before=(root/'runtime/src/max_logistics_collector/data/application-build.json').read_bytes()
    labels=[]
    for _ in range(2):
        result=run(root,shadow,os.environ.copy());assert result.returncode==0,result.stderr
        observed=json.loads((root/'observed.json').read_text(encoding='utf8'))
        labels.append(observed['argv'][-1])
    assert labels==['Synthetic demo - 0.1.0 - сборка '+value['build']]*2
    assert (root/'runtime/src/max_logistics_collector/data/application-build.json').read_bytes()==before


@pytest.mark.parametrize('fault',['version','build','source','missing'])
def test_untrusted_or_missing_identity_stops_before_app_without_fake_fallback(tmp_path,fault):
    root,shadow,value=prepared(tmp_path)
    m=json.loads((root/'runtime-manifest.json').read_text(encoding='utf8'))
    if fault=='version':m['version']='1.0.0'
    elif fault=='build':m['build']='999-demo'
    elif fault=='source':m['runtime_sha']='c'*40
    else:(root/'runtime/src/max_logistics_collector/data/application-build.json').unlink()
    save_manifest(root,m)
    saved=root/'saved';saved.mkdir();db=saved/'messages.sqlite3';db.write_bytes(b'original synthetic source')
    before=(db.read_bytes(),db.stat().st_mtime_ns)
    result=run(root,shadow,os.environ.copy())
    assert result.returncode==1 and not (root/'observed.json').exists()
    assert not (root/'diagnostics/last-launch.json').exists()
    assert (db.read_bytes(),db.stat().st_mtime_ns)==before
