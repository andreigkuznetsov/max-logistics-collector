"""Prepare copies only. Never imports/starts Playwright or runs MAX."""
from contextlib import ExitStack
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse,json,os,shutil,sqlite3,subprocess,sys

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'src'))
from max_logistics_collector.desktop_workspace import outside,create_copy,DesktopSession
from max_logistics_collector.access import freeze_files,session_gate
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.storage.sqlite import Store,_check_schema
from max_logistics_collector.storage.health import validate_history
from max_logistics_collector.history_probe import workspace_path,load_probe_config
from max_logistics_collector.message_refresh import retry_backup
from max_logistics_collector.refresh_diagnostic import Limits,write_json,validate_settings
from dataclasses import asdict

def stamp(path):
    s=Path(path).stat();digest=sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return dict(size=s.st_size,mtime_ns=s.st_mtime_ns,sha256=digest.hexdigest())

def inventory(path):
    path=Path(path).resolve(strict=True)
    if any(Path(str(path)+s).exists() for s in ('-journal','-wal','-shm')):raise ValueError('source_sidecar')
    with freeze_files(path):
        before=stamp(path)
        with path.open('rb') as f:header=f.read(20)
        if header[:16]!=b'SQLite format 3\0' or header[18:20]!=b'\1\1':raise ValueError('source_rollback_required')
        db=sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True,autocommit=True,timeout=0)
        try:
            db.execute('PRAGMA query_only=ON');_check_schema(db);validate_history(db)
            if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:raise ValueError('copy_integrity')
            if db.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('copy_foreign_keys')
            tables={}
            for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
                values=sorted(json.dumps(list(r),ensure_ascii=False,separators=(',',':')) for r in db.execute('SELECT * FROM "'+name+'"'))
                tables[name]=dict(rows=len(values),sha256=sha256(json.dumps(values,ensure_ascii=False).encode()).hexdigest())
            snapshot=Store(db).saved_flight_snapshot()
            keys=sorted((m.source_system,m.identity_namespace,m.chat_id,m.source_message_id) for m in snapshot.messages)
            scopes=sorted({k[:3] for k in keys})
            conflicts=[(mid,json.loads(raw)) for mid,raw in db.execute("SELECT message_id,conflicts_json FROM observations WHERE conflicts_json<>'[]'")]
            ambiguous=[mid for mid,codes in conflicts if 'message_time_ambiguous' in codes]
            kinds=dict(Counter(e['kind'] for e in snapshot.decisions['history']))
            return dict(tables=tables,messages=len(snapshot.messages),versions=tables['message_versions']['rows'],
                keyset_sha256=sha256(json.dumps(keys,ensure_ascii=False).encode()).hexdigest(),
                scopes_sha256=sha256(json.dumps(scopes,ensure_ascii=False).encode()).hexdigest(),
                flight_kinds=kinds,active=sum(s['active_id'] is not None for s in snapshot.decisions['states'].values()),
                ambiguous_observations=len(ambiguous),ambiguous_messages=len(set(ambiguous)),schema=db.execute('PRAGMA user_version').fetchone()[0])
        finally:
            db.close()
            if stamp(path)!=before:raise ValueError('database_changed_during_inspection')

def profile_tree(source):
    source=outside(source).resolve(strict=True);files={}
    for p in sorted(source.rglob('*')):
        if p.is_symlink() or p.is_junction():raise ValueError('profile_reparse')
        if p.is_file():files[str(p.relative_to(source))]=p
    return files

def copy_profile(source,target):
    """Whole tree under deny-write/delete handles and cooperative source gate."""
    source=outside(source).resolve(strict=True);target=outside(target)
    if target.exists() or target.is_relative_to(source) or source.is_relative_to(target):raise ValueError('profile_copy_path')
    with session_gate(profile_dir=source.parent,mode='maintenance',timeout=0),ExitStack() as stack:
        files=profile_tree(source)
        dirs=sorted(str(p.relative_to(source)) for p in source.rglob('*') if p.is_dir())
        for path in files.values():stack.enter_context(freeze_files(path))
        before={name:stamp(p) for name,p in files.items()}
        if set(profile_tree(source))!=set(files):raise ValueError('profile_tree_changed')
        private_directory(target,exclusive=True)
        for name in dirs:(target/name).mkdir(parents=True,exist_ok=True)
        for name,path in files.items():
            dest=target/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,dest)
        after={name:stamp(p) for name,p in profile_tree(source).items()}
        copied={name:stamp(p) for name,p in profile_tree(target).items()}
        after_dirs=sorted(str(p.relative_to(source)) for p in source.rglob('*') if p.is_dir())
        copied_dirs=sorted(str(p.relative_to(target)) for p in target.rglob('*') if p.is_dir())
        if before!=after or before!=copied or dirs!=after_dirs or dirs!=copied_dirs:raise ValueError('profile_copy_not_confirmed')
        return dict(files=len(files),bytes=sum(v['size'] for v in before.values()),
            directories=len(dirs),tree_sha256=sha256(json.dumps(dict(files=before,dirs=dirs),sort_keys=True).encode()).hexdigest(),original_unchanged=True,copy_exact=True)

def prepare(repo,root,source,browser_workspace,python,*,browsers,expected=None):
    repo=Path(repo).resolve(strict=True);root=outside(root);source=outside(source).resolve(strict=True)
    browser_workspace=workspace_path(Path(browser_workspace).resolve(strict=True))
    cfg,contract,scope,offset=load_probe_config(browser_workspace)
    if cfg['chat_title']!='Некачественная загрузка' or cfg['ui_offset']!='+03:00':raise ValueError('stand_scope')
    if root.exists() or root.is_relative_to(source.parent) or root.is_relative_to(browser_workspace):raise ValueError('new_stand_required')
    # Only fixed code, never a mixed uncommitted runtime.
    def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],encoding='utf8').strip()
    if git('status','--porcelain','--','src','tools','pyproject.toml'):raise ValueError('stand_requires_committed_code')
    head=git('rev-parse','HEAD');before=inventory(source)
    if before['scopes_sha256']!=sha256(json.dumps([('max','max_link',scope.chat_id)],ensure_ascii=False).encode()).hexdigest():
        raise ValueError('source_chat_scope')
    if expected is not None:
        for field,value in expected.items():
            if field=='source_file_sha256':
                if stamp(source)['sha256']!=value:raise ValueError('source_bytes_changed_since_comparison')
                continue
            if before[field]!=value:raise ValueError('source_expected_mismatch_'+field)
    private_directory(root,exclusive=True);private_directory(root/'attempts',exclusive=True)
    with freeze_files(source):
        original=stamp(source)
        create_copy(source,root/'saved')
        if stamp(source)!=original:raise ValueError('source_changed_during_copy')
    copied=inventory(root/'saved/messages.sqlite3')
    if before!=copied:raise ValueError('copy_rows_not_equal')
    private_directory(root/'browser',exclusive=True)
    profile=copy_profile(browser_workspace/'browser-profile',root/'browser/browser-profile')
    private_directory(root/'browser/reports',exclusive=True)
    write_json(root/'browser/probe-workspace.json',dict(format=1,purpose='history-probe'))
    shutil.copy2(browser_workspace/'dom-contract.json',root/'browser/dom-contract.json')
    cfg['dom_contract']=str(root/'browser/dom-contract.json');write_json(root/'browser/config.json',cfg)
    # Existing verified B5 initial copy; previous may still be null.
    if retry_backup(root/'saved').status!='success':raise ValueError('stand_initial_backup')
    with DesktopSession(root/'saved') as session:
        catalog=session.store.backup_catalog(timeout=30)
        backup=root/'saved/control/backups'/catalog['storage_id']/catalog['latest']['backup_id']/'database.sqlite3'
    if inventory(backup)!=copied:raise ValueError('stand_backup_rows')
    runtime=root/'runtime';private_directory(runtime,exclusive=True)
    package=runtime/'src/max_logistics_collector';package.mkdir(parents=True)
    for name in git('ls-files','src/max_logistics_collector').splitlines():
        file=repo/name;target=runtime/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(file,target)
    launcher=runtime/'launch-diagnostic.py'
    launcher.write_text('''from pathlib import Path
from hashlib import sha256
import json,sys
root=Path(__file__).resolve().parent.parent
manifest=json.loads((root/'stand.json').read_text(encoding='utf8'))
actual={str(p.relative_to(root/'runtime')).replace('\\\\','/'):sha256(p.read_bytes()).hexdigest() for p in (root/'runtime').rglob('*') if p.is_file()}
if actual!=manifest['runtime_files']:raise RuntimeError('Diagnostic runtime differs from pinned source')
sys.path.insert(0,str(root/'runtime/src'))
from max_logistics_collector.refresh_diagnostic import main
if __name__=='__main__':raise SystemExit(main([*sys.argv[1:],'--root',str(root)]))
''',encoding='utf8')
    files={str(p.relative_to(runtime)).replace('\\','/'):sha256(p.read_bytes()).hexdigest() for p in runtime.rglob('*') if p.is_file()}
    settings=dict(root=str(root),workspace=str(root/'saved'),profile=str(root/'browser/browser-profile'),
        browsers_path=str(Path(browsers).resolve(strict=True)),
        source_database=str(source),source_profile=str(browser_workspace/'browser-profile'),contract=cfg['dom_contract'],
        chat_id=scope.chat_id,title=cfg['chat_title'],url=cfg['chat_url'],
        **{'from':'2026-11-15T12:00:00+03:00','to':'2026-11-15T13:00:00+03:00'})
    validate_settings(settings)
    manifest=dict(format='refresh-diagnostic-stand/1',root=str(root),source_commit=head,settings=settings,
        limits=asdict(Limits()),runtime_files=files,source_fingerprint=original,data_inventory=copied,profile_copy=profile,
        backup=str(backup),backup_previous=catalog['previous'],live_started=False)
    write_json(root/'stand.json',manifest)
    command=('@echo off\r\nchcp 65001 >nul\r\nsetlocal DisableDelayedExpansion\r\n'
        'pushd "%~dp0"\r\nif errorlevel 1 exit /b 1\r\n"'+str(python)+'" -I -B "%~dp0runtime\\launch-diagnostic.py" %*\r\n'
        'set "DIAG_EXIT=%ERRORLEVEL%"\r\npopd\r\nexit /b %DIAG_EXIT%\r\n')
    (root/'diagnostic.cmd').write_bytes(command.encode('utf8'))
    if inventory(source)!=before or stamp(source)!=original:raise ValueError('source_after_prepare')
    return dict(root=str(root),workspace=str(root/'saved'),profile=settings['profile'],backup=str(backup),source_commit=head,
        data_preserved=True,profile_copy=profile,source_unchanged=True,live_started=False)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('root','source','browser-workspace','python','browsers'):parser.add_argument('--'+name,required=True,type=Path)
    parser.add_argument('--expected',type=Path)
    args=parser.parse_args()
    expected=json.loads(args.expected.read_text(encoding='utf8')) if args.expected else None
    print(json.dumps(prepare(REPO,args.root,args.source,args.browser_workspace,args.python,browsers=args.browsers,expected=expected),ensure_ascii=False))

if __name__=='__main__':main()
