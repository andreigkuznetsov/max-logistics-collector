"""Actual isolated bootstrap subprocesses with cwd/PYTHONPATH shadow packages."""
from hashlib import sha256
from pathlib import Path
import json,os,shutil,subprocess,sys
import pytest

HELPER=Path(__file__).resolve().parents[1]/'tools/launch_offline_demo.py'


def fixture(tmp_path):
    root=tmp_path/'demo';package=root/'runtime/src/max_logistics_collector';package.mkdir(parents=True)
    (package/'__init__.py').write_text('MARK="NEW"',encoding='utf-8')
    for module in ('offline_excel','export_parameters','monthly_summary'):(package/(module+'.py')).write_text('VALUE="NEW"',encoding='utf-8')
    (package/'offline_desktop.py').write_text('''import json,sys
from pathlib import Path
def main(argv):
 root=Path(argv[argv.index('--workspace')+1]).parent
 (root/'observed.json').write_text(json.dumps(dict(argv=argv,origin=__file__,python=sys.executable)),encoding='utf-8')
 return 0
if __name__=='__main__':raise SystemExit(main(sys.argv[1:]))
''',encoding='utf-8')
    files={str(p.relative_to(root/'runtime/src')):sha256(p.read_bytes()).hexdigest() for p in package.glob('*.py')}
    (root/'runtime-manifest.json').write_text(json.dumps(dict(runtime_sha='a'*40,delivery_pr_head='b'*40,demo_label='Synthetic demo',files=files)),encoding='utf-8')
    shutil.copyfile(HELPER,root/'runtime/launch-demo.py')
    shadow=tmp_path/'old';old=shadow/'max_logistics_collector';old.mkdir(parents=True)
    (old/'__init__.py').write_text('',encoding='utf-8')
    (old/'offline_desktop.py').write_text('print("OLD")',encoding='utf-8')
    return root,shadow


def run(root,shadow,env):
    return subprocess.run([sys.executable,'-I','-B',str(root/'runtime/launch-demo.py')],cwd=shadow,env=env,capture_output=True,timeout=20)


def test_old_cwd_overrides_original_module_route_but_isolated_bootstrap_pins_runtime(tmp_path):
    root,shadow=fixture(tmp_path);env=os.environ.copy();env['PYTHONPATH']=str(root/'runtime/src')
    original=subprocess.run([sys.executable,'-B','-m','max_logistics_collector.offline_desktop'],cwd=shadow,env=env,capture_output=True,text=True,timeout=20)
    assert original.returncode==0 and original.stdout.strip()=='OLD'
    env['PYTHONPATH']=str(shadow);env['PYTHONHOME']=str(tmp_path/'invalid-home')
    fixed=run(root,shadow,env)
    assert fixed.returncode==0,fixed.stderr
    evidence=json.loads((root/'diagnostics/last-launch.json').read_text('utf-8'))
    actual=json.loads((root/'observed.json').read_text('utf-8'))
    assert evidence['isolated'] is True and evidence['runtime_sha']=='a'*40
    assert all(Path(path).is_relative_to(root/'runtime/src') for path in evidence['modules'].values())
    assert actual['origin']==evidence['modules']['offline_desktop']
    assert actual['argv'][-2:]==['--demo-label','Synthetic demo - bbbbbbbb - demo']
    assert Path(actual['python']).samefile(sys.executable)


def test_live_demo_requires_explicit_manifest_opt_in(tmp_path):
    root,shadow=fixture(tmp_path)
    initial=run(root,shadow,os.environ.copy());assert initial.returncode==0
    actual=json.loads((root/'observed.json').read_text('utf-8'))
    assert '--synthetic-refresh-only' in actual['argv']
    path=root/'runtime-manifest.json';value=json.loads(path.read_text('utf-8'))
    value['max_refresh_enabled']=True;path.write_text(json.dumps(value),encoding='utf-8')
    live=run(root,shadow,os.environ.copy());assert live.returncode==0
    actual=json.loads((root/'observed.json').read_text('utf-8'))
    assert '--synthetic-refresh-only' not in actual['argv']


def test_prepared_browser_cache_reaches_application_and_children_without_shell_env(tmp_path):
    root,shadow=fixture(tmp_path);cache=tmp_path/'installed-browsers';cache.mkdir()
    path=root/'runtime-manifest.json';value=json.loads(path.read_text('utf8'))
    value['browsers_path']=str(cache);path.write_text(json.dumps(value),encoding='utf8')
    module=root/'runtime/src/max_logistics_collector/offline_desktop.py'
    module.write_text('''import os,subprocess,sys,json
from pathlib import Path
def main(argv):
 root=Path(argv[argv.index('--workspace')+1]).parent
 child=subprocess.check_output([sys.executable,'-I','-c','import os;print(os.environ["PLAYWRIGHT_BROWSERS_PATH"])'],text=True).strip()
 (root/'browser-cache.json').write_text(json.dumps([os.environ['PLAYWRIGHT_BROWSERS_PATH'],child]))
 return 0
''',encoding='utf8')
    value['files'][str(module.relative_to(root/'runtime/src'))]=sha256(module.read_bytes()).hexdigest()
    path.write_text(json.dumps(value),encoding='utf8')
    env=os.environ.copy();env.pop('PLAYWRIGHT_BROWSERS_PATH',None)
    result=run(root,shadow,env)
    assert result.returncode==0,result.stderr
    assert json.loads((root/'browser-cache.json').read_text())==[str(cache)]*2


@pytest.mark.parametrize('fault',['changed','extra'])
def test_wrong_runtime_stops_before_app_and_preserves_workspace(tmp_path,fault):
    root,shadow=fixture(tmp_path);saved=root/'saved';saved.mkdir();source=saved/'messages.sqlite3';source.write_bytes(b'source')
    package=root/'runtime/src/max_logistics_collector'
    (package/('offline_excel.py' if fault=='changed' else 'unexpected.py')).write_text('raise RuntimeError("not allowed")',encoding='utf-8')
    result=run(root,shadow,os.environ.copy())
    assert result.returncode==1 and not (root/'observed.json').exists()
    assert source.read_bytes()==b'source' and not (root/'diagnostics/last-launch.json').exists()


def test_timestamp_valid_stale_bytecode_cannot_execute_despite_correct_source_hash(tmp_path):
    import py_compile
    root,shadow=fixture(tmp_path)
    module=root/'runtime/src/max_logistics_collector/offline_desktop.py'
    source=module.read_bytes();stamp=module.stat()
    assert b'return 0' in source
    module.write_bytes(source.replace(b'return 0',b'return 9'))
    os.utime(module,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
    py_compile.compile(str(module),doraise=True)
    module.write_bytes(source);os.utime(module,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
    manifest=json.loads((root/'runtime-manifest.json').read_text('utf-8'))
    assert sha256(module.read_bytes()).hexdigest()==manifest['files'][str(module.relative_to(root/'runtime/src'))]
    result=run(root,shadow,os.environ.copy())
    assert result.returncode==1 and not (root/'observed.json').exists()
    assert result.stderr and not (root/'diagnostics/last-launch.json').exists()
