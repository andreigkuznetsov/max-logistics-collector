"""Export exact source and stamp a unique identity from the shared authority."""
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tomllib

sys.path.insert(0,str(Path(__file__).resolve().parent))
from build_registry import allocate_build,resolve_registry


def git(repo,*args):
    return subprocess.check_output(['git',*args],cwd=repo)


def source_identity(repo,revision='HEAD'):
    repo=Path(repo).resolve(strict=True)
    if git(repo,'rev-parse','--is-shallow-repository').strip()!=b'false':
        raise ValueError('Для достоверных метаданных исходников нужна полная история Git')
    commit=git(repo,'rev-parse','--verify',revision+'^{commit}').decode().strip()
    if len(commit)!=40 or any(c not in '0123456789abcdef' for c in commit):raise ValueError('Некорректный commit')
    metadata=tomllib.loads(git(repo,'show',commit+':pyproject.toml').decode('utf8'))
    version=metadata['project']['version']
    if not isinstance(version,str) or not version:raise ValueError('Нет версии в project metadata')
    count=int(git(repo,'rev-list','--count',commit))
    return dict(version=version,source_commit=commit,revision_count=count)


def build_identity(repo,revision='HEAD',*,registry=None):
    return allocate_build(resolve_registry(repo,registry),source_identity(repo,revision))


def _export_issued(repo,destination,identity):
    repo=Path(repo).resolve(strict=True);destination=Path(destination).absolute()
    commit=identity['source_commit']
    paths=git(repo,'ls-tree','-r','--name-only',commit,'--','src/max_logistics_collector').decode().splitlines()
    if not paths:raise ValueError('В выбранном commit нет пакета приложения')
    reader=ast.parse(git(repo,'show',commit+':src/max_logistics_collector/app_identity.py').decode('utf8'))
    supported=next((ast.literal_eval(node.value) for node in reader.body if isinstance(node,ast.Assign)
        and any(isinstance(target,ast.Name) and target.id=='BUILD_SCHEMA_VERSIONS' for target in node.targets)),())
    if 3 not in supported:raise ValueError('Выбранная ревизия не поддерживает метаданные реестра сборок')
    destination.mkdir(parents=True,exist_ok=False)
    for name in paths:
        relative=Path(name)
        if relative.is_absolute() or '..' in relative.parts:raise ValueError('Некорректный путь в Git')
        target=destination/relative;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(git(repo,'show',commit+':'+name))
    for name in ('pyproject.toml','README.md'):
        (destination/name).write_bytes(git(repo,'show',commit+':'+name))
    (destination/'launch-demo.py').write_bytes(git(repo,'show',commit+':tools/launch_offline_demo.py'))
    available=set(git(repo,'ls-tree','-r','--name-only',commit,'--','tools').decode().splitlines())
    for original,target in [('launch_portable.py','launch-portable.py'),('launch_portable.vbs','Открыть приложение.vbs')]:
        if 'tools/'+original in available:(destination/target).write_bytes(git(repo,'show',commit+':tools/'+original))
    package=destination/'src/max_logistics_collector'
    (package/'data').mkdir(parents=True,exist_ok=True)
    (package/'data/application-build.json').write_text(json.dumps(identity,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    files={p.relative_to(destination/'src').as_posix():sha256(p.read_bytes()).hexdigest()
           for p in sorted(package.rglob('*')) if p.is_file()}
    manifest=dict(runtime_sha=commit,delivery_pr_head=commit,version=identity['version'],build=identity['build'],files=files)
    (destination/'artifact-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    return manifest


def export_artifact(repo,destination,*,revision='HEAD',registry=None):
    destination=Path(destination)
    if destination.exists():raise FileExistsError('Готовый артефакт не перезаписывается')
    return _export_issued(repo,destination,build_identity(repo,revision,registry=registry))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--revision',default='HEAD');parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--build-registry',type=Path)
    args=parser.parse_args(argv)
    manifest=export_artifact(args.repo,args.output,revision=args.revision,registry=args.build_registry)
    print(json.dumps({k:v for k,v in manifest.items() if k!='files'},ensure_ascii=False))
    return 0


if __name__=='__main__':raise SystemExit(main())
