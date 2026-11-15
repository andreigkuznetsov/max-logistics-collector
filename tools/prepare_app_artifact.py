"""Export an exact Git commit and stamp immutable, reproducible build identity."""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tomllib


def git(repo,*args):
    return subprocess.check_output(['git',*args],cwd=repo)


def build_identity(repo,revision='HEAD'):
    repo=Path(repo).resolve(strict=True)
    if git(repo,'rev-parse','--is-shallow-repository').strip()!=b'false':
        raise ValueError('Для воспроизводимого номера сборки нужна полная история Git')
    commit=git(repo,'rev-parse','--verify',revision+'^{commit}').decode().strip()
    if len(commit)!=40 or any(c not in '0123456789abcdef' for c in commit):raise ValueError('Некорректный commit')
    metadata=tomllib.loads(git(repo,'show',commit+':pyproject.toml').decode('utf8'))
    version=metadata['project']['version']
    if not isinstance(version,str) or not version:raise ValueError('Нет версии в project metadata')
    def utc_day(timestamp):return datetime.fromtimestamp(int(timestamp),timezone.utc).date()
    day=utc_day(git(repo,'show','-s','--format=%ct',commit).strip())
    sequence=sum(utc_day(stamp)==day for stamp in git(repo,'log','--first-parent','--format=%ct',commit).splitlines())
    count=int(git(repo,'rev-list','--count',commit))
    return dict(schema_version=2,version=version,build=f'{day.isoformat().replace("-",".")}.{sequence}',
                build_date=day.isoformat(),build_sequence=sequence,
                source_commit=commit,revision_count=count)


def export_artifact(repo,destination,*,revision='HEAD'):
    repo=Path(repo).resolve(strict=True);destination=Path(destination).absolute()
    identity=build_identity(repo,revision);commit=identity['source_commit']
    paths=git(repo,'ls-tree','-r','--name-only',commit,'--','src/max_logistics_collector').decode().splitlines()
    if not paths:raise ValueError('В выбранном commit нет пакета приложения')
    destination.mkdir(parents=True,exist_ok=False)
    for name in paths:
        relative=Path(name)
        if relative.is_absolute() or '..' in relative.parts:raise ValueError('Некорректный путь в Git')
        target=destination/relative;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(git(repo,'show',commit+':'+name))
    for name in ('pyproject.toml','README.md'):
        (destination/name).write_bytes(git(repo,'show',commit+':'+name))
    (destination/'launch-demo.py').write_bytes(git(repo,'show',commit+':tools/launch_offline_demo.py'))
    package=destination/'src/max_logistics_collector'
    (package/'data/application-build.json').write_text(json.dumps(identity,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    files={p.relative_to(destination/'src').as_posix():sha256(p.read_bytes()).hexdigest()
           for p in sorted(package.rglob('*')) if p.is_file()}
    manifest=dict(runtime_sha=commit,delivery_pr_head=commit,version=identity['version'],build=identity['build'],files=files)
    (destination/'artifact-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    return manifest


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--revision',default='HEAD');parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(argv)
    manifest=export_artifact(args.repo,args.output,revision=args.revision)
    print(json.dumps({k:v for k,v in manifest.items() if k!='files'},ensure_ascii=False))
    return 0


if __name__=='__main__':raise SystemExit(main())
