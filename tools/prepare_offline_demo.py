"""Prepare a new private offline demo, immutable identity and Windows shortcut."""
import argparse
import base64
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from prepare_app_artifact import build_identity,_export_issued,git


def shortcut(root,python,label):
    pythonw=python.with_name('pythonw.exe')
    if not pythonw.is_file():raise ValueError('Рядом с Python нет pythonw.exe для ярлыка')
    icon=root/'runtime/src/max_logistics_collector/data/identity/app.ico'
    if not icon.is_file():raise ValueError('В артефакте нет app.ico')
    def literal(value):return "'"+str(value).replace("'","''")+"'"
    arguments=subprocess.list2cmdline(['-I','-B',str(root/'runtime/launch-demo.py')])
    script=("$ErrorActionPreference='Stop';$shell=New-Object -ComObject WScript.Shell;"
        '$link=$shell.CreateShortcut('+literal(root/(label+'.lnk'))+');'
        '$link.TargetPath='+literal(pythonw)+';$link.Arguments='+literal(arguments)+';'
        '$link.WorkingDirectory='+literal(root)+';$link.IconLocation='+literal(str(icon)+',0')+';'
        '$link.Description='+literal(label)+';$link.Save()')
    encoded=base64.b64encode(script.encode('utf-16le')).decode('ascii')
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',encoded],
                   check=True,creationflags=subprocess.CREATE_NO_WINDOW)


def prepare_demo(repo,source_workspace,output,python,*,registry=None,synthetic_refresh_source=None,browser_workspace=None,diagnostic_period=None,browsers_path=None):
    repo=Path(repo).resolve(strict=True);source_workspace=Path(source_workspace).resolve(strict=True)
    output=Path(output).absolute();python=Path(python).resolve(strict=True)
    if browsers_path is not None:browsers_path=Path(browsers_path).resolve(strict=True)
    if sys.platform!='win32':raise ValueError('Ярлык демо подготавливается на Windows')
    if output.exists():raise FileExistsError('Новое демо не перезаписывает существующую папку')
    refresh=None
    if browser_workspace is not None and synthetic_refresh_source is not None:
        raise ValueError('Выберите один явный источник обновления')
    if diagnostic_period is not None and browser_workspace is None:raise ValueError('Для диагностического интервала нужен явный тестовый MAX-источник')
    if browser_workspace is not None:
        sys.path.insert(0,str(repo/'src'))
        from max_logistics_collector.history_probe import workspace_path,load_probe_config
        browser_workspace=workspace_path(Path(browser_workspace).resolve(strict=True))
        load_probe_config(browser_workspace)
    if synthetic_refresh_source is not None:
        refresh=json.loads(Path(synthetic_refresh_source).read_text(encoding='utf8'))
        if refresh.get('format') not in (1,2) or refresh.get('kind')!='synthetic' or not refresh.get('chat_id'):
            raise ValueError('Офлайн-демо принимает только явный синтетический источник обновления')
        sys.path.insert(0,str(repo/'src'))
        from max_logistics_collector.refresh_sources import SyntheticSource
        SyntheticSource(refresh) # Reject malformed/duplicate snapshots before issuing an artifact number.
    if git(repo,'diff','HEAD','--name-only','--','src','tools','pyproject.toml').strip():
        raise ValueError('Подготовка демо требует зафиксированных исходников и инструментов')
    identity=build_identity(repo,registry=registry)
    output=Path(str(output).replace('{version}',identity['version']).replace('{build}',identity['build']))
    # Import backend only for a new registered copy; the source database is not opened for writing.
    sys.path.insert(0,str(repo/'src'))
    from max_logistics_collector.private_files import private_directory
    from max_logistics_collector.desktop_workspace import create_copy,outside
    from max_logistics_collector.app_identity import PRODUCT_NAME
    output=outside(output)
    if output.is_relative_to(source_workspace):raise ValueError('Новое демо должно находиться отдельно от источника')
    private_directory(output,exclusive=True)
    manifest=_export_issued(repo,output/'runtime',identity)
    create_copy(source_workspace/'messages.sqlite3',output/'saved')
    if browser_workspace is not None:
        from max_logistics_collector.refresh_setup import configure
        configure(output/'saved',browser_workspace,diagnostic_period=diagnostic_period)
    if refresh is not None:
        (output/'saved/refresh-source.json').write_text(json.dumps(refresh,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    label=PRODUCT_NAME+' - '+manifest['version']+' - сборка '+manifest['build']
    manifest['demo_label']=('Демо - Синтетическое обновление - ' if refresh is not None else 'Демо - ')+PRODUCT_NAME
    manifest['max_refresh_enabled']=browser_workspace is not None
    if browsers_path is not None:manifest['browsers_path']=str(browsers_path)
    if refresh is not None:
        label='Синтетическое обновление - '+label
    (output/'runtime-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    command=('@echo off\r\nchcp 65001 >nul\r\nsetlocal DisableDelayedExpansion\r\n'
        'pushd "%~dp0"\r\nif errorlevel 1 exit /b 1\r\n"'+str(python).replace('%','%%')+
        '" -I -B "%~dp0runtime\\launch-demo.py"\r\nset "DEMO_EXIT=%ERRORLEVEL%"\r\n'
        'popd\r\nif not "%DEMO_EXIT%"=="0" pause\r\nexit /b %DEMO_EXIT%\r\n')
    (output/'start-demo.cmd').write_bytes(command.encode('utf8'))
    shortcut(output,python,label)
    return dict(root=str(output),version=manifest['version'],build=manifest['build'],
                source_commit=manifest['runtime_sha'],shortcut=str(output/(label+'.lnk')),cmd=str(output/'start-demo.cmd'))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--source-workspace',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--python',type=Path,default=Path(sys.executable))
    parser.add_argument('--build-registry',type=Path)
    parser.add_argument('--synthetic-refresh-source',type=Path)
    parser.add_argument('--browser-workspace',type=Path,help='Явная отдельная тестовая копия профиля для живого GUI-обновления')
    parser.add_argument('--browsers-path',type=Path,help='Явный установленный кэш Playwright для демо и дочерних процессов')
    parser.add_argument('--diagnostic-period',nargs=2,metavar=('FROM','TO'),help='Явно показанный в GUI фиксированный тестовый интервал внутри дня')
    args=parser.parse_args(argv)
    print(json.dumps(prepare_demo(args.repo,args.source_workspace,args.output,args.python,registry=args.build_registry,synthetic_refresh_source=args.synthetic_refresh_source,browser_workspace=args.browser_workspace,diagnostic_period=args.diagnostic_period,browsers_path=args.browsers_path),ensure_ascii=False))
    return 0


if __name__=='__main__':raise SystemExit(main())
