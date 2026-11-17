"""Pinned entry point for an explicitly prepared private offline demo copy."""
from hashlib import sha256
from importlib import import_module, invalidate_caches
import json
import os
from pathlib import Path
import sys

MODULES=('offline_desktop','offline_excel','export_parameters','monthly_summary')


def pin_runtime(root):
    root=Path(root).resolve(strict=True);src=(root/'runtime/src').resolve(strict=True)
    manifest=json.loads((root/'runtime-manifest.json').read_text(encoding='utf-8'))
    if manifest.get('browsers_path'):
        browsers=Path(manifest['browsers_path']).resolve(strict=True)
        if not browsers.is_dir():raise RuntimeError('Не найден подготовленный кэш браузера')
        os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(browsers)
    package=src/'max_logistics_collector'
    if any(p.name=='__pycache__' or p.suffix in ('.pyc','.pyo') for p in package.rglob('*')):
        raise RuntimeError('В runtime найден кэш Python. Используйте проверенную копию демо.')
    actual={str(p.relative_to(src)):p for p in package.rglob('*')
        if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}
    expected={str(Path(name)):digest for name,digest in manifest['files'].items()}
    if actual.keys()!=expected.keys():raise RuntimeError('Состав runtime отличается от проверенной сборки.')
    for name,digest in expected.items():
        path=actual[name]
        if not path.resolve().is_relative_to(src) or sha256(path.read_bytes()).hexdigest()!=digest:
            raise RuntimeError('Runtime не совпадает с проверенной сборкой: '+name)
    if any(name=='max_logistics_collector' or name.startswith('max_logistics_collector.') for name in sys.modules):
        raise RuntimeError('Пакет приложения уже загружен до проверки runtime.')
    sys.path.insert(0,str(src));invalidate_caches()
    modules={name:import_module('max_logistics_collector.'+name) for name in MODULES}
    origins={name:str(Path(module.__file__).resolve()) for name,module in modules.items()}
    if any(not Path(path).is_relative_to(package.resolve()) for path in origins.values()):
        raise RuntimeError('Импортирован модуль вне выбранного runtime.')
    return manifest,modules,origins


def main(root=None):
    root=Path(root) if root is not None else Path(__file__).resolve().parent.parent
    try:
        manifest,modules,origins=pin_runtime(root)
        head=manifest.get('delivery_pr_head',manifest['runtime_sha'])
        if 'version' in manifest and 'build' in manifest:
            identity=import_module('max_logistics_collector.app_identity').load_identity()
            if (identity.version,identity.build,identity.source_commit)!=(manifest['version'],manifest['build'],manifest['runtime_sha']):
                raise RuntimeError('Версия/сборка runtime не совпадают с manifest')
            label=manifest.get('demo_label','Офлайн-демо')+' - '+identity.version+' - сборка '+identity.build
        else:
            label=manifest.get('demo_label','Офлайн-демо')+' - '+head[:8]+' - '+root.name.rsplit('-',1)[-1]
        evidence=dict(python=sys.executable,base_python=getattr(sys,'_base_executable',None),
            python_version=sys.version,isolated=bool(sys.flags.isolated),cwd=str(Path.cwd()),
            runtime_sha=manifest['runtime_sha'],delivery_pr_head=head,modules=origins,
            sys_path=sys.path,window_label=label)
        diag=root/'diagnostics';diag.mkdir(exist_ok=True)
        (diag/'last-launch.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
        options=['--workspace',str(root/'saved'),'--ui-offset','+03:00','--edit-flights']
        if not manifest.get('max_refresh_enabled',False):options.append('--synthetic-refresh-only')
        options.extend(['--demo-label',label])
        return modules['offline_desktop'].main(options)
    except Exception as error:
        print('Демо не запущено: '+str(error),file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
