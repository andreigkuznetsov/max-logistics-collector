"""Customer delivery adapter over native APIs; never copies authorization."""
from pathlib import Path,PurePosixPath
from uuid import uuid4
import hashlib,json,os,re,sqlite3,traceback,zipfile,zlib,shutil

MAX_BYTES=512*1024*1024
REQUIRED={'store/messages.sqlite3','settings/chat.json','settings/dom-contract.json'}
NETWORK_SOURCE='settings/network-source.json'
NETWORK_METADATA='settings/network-metadata.json'


def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


IMPORT_MESSAGES = {
    'history_already_connected': 'История уже подключена. Откройте приложение обычным запускателем.',
    'archive_busy': 'Выбранный ZIP занят записью. Закройте программу, которая его изменяет, и повторите импорт.',
    'archive_missing': 'Выбранный ZIP-файл истории не найден.',
    'checksum_missing': 'Рядом с выбранным ZIP отсутствует файл с таким же именем и суффиксом .sha256.',
    'checksum_format': 'Файл .sha256 не содержит корректную контрольную сумму SHA-256.',
    'checksum_mismatch': 'SHA-256 выбранного ZIP не совпадает с файлом .sha256.',
    'archive_invalid': 'ZIP истории повреждён или имеет неподдерживаемый формат.',
    'access_denied': 'Windows отказала в доступе к файлу или папке при импорте.',
    'private_storage': 'Не удалось подтвердить закрытый доступ к папке истории или резервной копии.',
    'backup_request': 'Не удалось создать служебный файл для двух резервных копий.',
    'backup_failed': 'Не удалось создать или проверить две резервные копии истории.',
    'file_not_found': 'При импорте не найден служебный файл или каталог.',
    'restore_failed': 'Не удалось восстановить историю. Подробности доступны в отчёте об импорте.',
}
IMPORT_DETAILS = {
    'Collection operation refused; inspect saved state safely': 'collection_operation_refused',
    'Backup catalog operation failed; inspect safely and retry by attempt ID': 'catalog_failed',
    'Backup failed; staging and source files preserved': 'backup_failed',
    'Backup deadline expired': 'backup_timeout',
    'Backup is busy': 'backup_busy',
    'Unsupported staging filesystem': 'unsupported_staging_filesystem',
    'Private backup ACL is required': 'missing_private_acl',
    'Unexpected backup ACL': 'unexpected_acl',
    'Incomplete backup ACL': 'incomplete_acl',
    'Backup links are not supported': 'reparse_point',
}


class HistoryImportError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(IMPORT_MESSAGES[code])


def checked_archive_digest(archive, *, stream=None):
    try:
        text = Path(str(archive) + '.sha256').read_text(encoding='utf8')
    except FileNotFoundError as error:
        raise HistoryImportError('checksum_missing') from error
    except UnicodeDecodeError as error:
        raise HistoryImportError('checksum_format') from error
    tokens = text.split()
    if not tokens or not re.fullmatch('[0-9a-fA-F]{64}', tokens[0]):
        raise HistoryImportError('checksum_format')
    expected = tokens[0].lower()
    try:
        actual = digest(archive) if stream is None else hashlib.file_digest(stream, 'sha256').hexdigest()
    except FileNotFoundError as error:
        raise HistoryImportError('archive_missing') from error
    if actual != expected:
        raise HistoryImportError('checksum_mismatch')
    return expected


def import_error_report(error):
    from max_logistics_collector.private_files import PrivateDirectoryError
    stack = [error]
    seen = set()
    details = []
    code = error.code if isinstance(error, HistoryImportError) else None
    backup = request = missing = denied = private = False
    while stack and len(details) < 12:
        entry = stack.pop()
        if id(entry) in seen:
            continue
        seen.add(id(entry))
        frames = traceback.extract_tb(entry.__traceback__)
        names = {frame.name for frame in frames if Path(frame.filename).name == 'collection_workflow.py'}
        backup |= 'retry_backup' in names
        request |= '_initial_request' in names
        missing |= isinstance(entry, FileNotFoundError)
        denied |= isinstance(entry, PermissionError) or getattr(entry, 'winerror', None) == 5
        private |= isinstance(entry, PrivateDirectoryError)
        item = {
            'type': type(entry).__name__, 'errno': getattr(entry, 'errno', None),
            'winerror': getattr(entry, 'winerror', None),
            'sqlite_errorcode': getattr(entry, 'sqlite_errorcode', None),
            'frames': [{'module': Path(f.filename).name, 'function': f.name, 'line': f.lineno}
                       for f in frames[-20:]],
        }
        filename = getattr(entry, 'filename', None)
        if isinstance(filename, str):
            item['filename_utf16_length'] = len(filename.encode('utf-16-le', errors='surrogatepass')) // 2
        if type(entry).__module__.startswith('max_logistics_collector.'):
            reason = IMPORT_DETAILS.get(str(entry))
            if reason:
                item['reason'] = reason
        details.append(item)
        for related in (entry.__context__, entry.__cause__):
            if related is not None:
                stack.append(related)
        if isinstance(entry, BaseExceptionGroup):
            stack.extend(reversed(entry.exceptions[:12]))
    if not code:
        if denied:
            code = 'access_denied'
        elif private:
            code = 'private_storage'
        elif request and missing:
            code = 'backup_request'
        elif backup:
            code = 'backup_failed'
        elif missing:
            code = 'file_not_found'
        else:
            code = 'restore_failed'
    return {'format': 1, 'code': code, 'errors': details}


def save_import_error(directory, report):
    from max_logistics_collector.private_files import private_directory, check_private
    private_directory(directory)
    path = directory / f'import-{uuid4()}.json'
    with path.open('x', encoding='utf8') as output:
        json.dump(report, output, ensure_ascii=True, indent=2)
    check_private(path)
    return path


def fingerprints(database):
    c=sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro&immutable=1',uri=True)
    try:
        if c.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise ValueError('Database integrity check failed.')
        if c.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('Database foreign key check failed.')
        result={}
        for (name,) in c.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"):
            rows=c.execute('SELECT * FROM "'+name.replace('"','""')+'"').fetchall()
            result[name]={'count':len(rows),'sha256':hashlib.sha256('\n'.join(sorted(repr(row) for row in rows)).encode()).hexdigest()}
        return result
    finally:c.close()


def safe_member(name):
    p=PurePosixPath(name)
    return bool(name and not p.is_absolute() and not any(x in ('','..','.') for x in name.split('/'))
        and not any(ch in name for ch in (':','\\','\x00'))
        and all(not part.endswith((' ','.')) and part.split('.')[0].upper() not in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]} for part in p.parts)
        and (name in REQUIRED or name in (NETWORK_SOURCE, NETWORK_METADATA) or name=='journal/lock.bin' or (name.startswith(('reserves/','journal/')) and p.suffix in ('.json','.jsonl','.sqlite3','.lock'))))


def validate_archive(z):
    names=z.namelist()
    if len(names)!=len(set(n.casefold() for n in names)) or len(names)>200:raise ValueError('Недопустимый состав архива истории.')
    if sum(i.file_size for i in z.infolist())>MAX_BYTES or z.getinfo('MANIFEST.json').file_size>256000:raise ValueError('Архив превышает допустимый размер.')
    manifest=json.loads(z.read('MANIFEST.json'))
    files=manifest.get('files',{})
    if manifest.get('format')!=1 or manifest.get('kind')!='max-portable-history' or not REQUIRED<=files.keys():raise ValueError('Это не подготовленная история программы.')
    if NETWORK_METADATA in files and NETWORK_SOURCE not in files:raise ValueError('Не указан сетевой источник истории.')
    if set(names)!={'MANIFEST.json'}|files.keys() or not all(safe_member(n) for n in files):raise ValueError('Недопустимые пути в архиве.')
    if sum(i.file_size for i in z.infolist())>MAX_BYTES:raise ValueError('Архив превышает допустимый размер.')
    for name,entry in files.items():
        info=z.getinfo(name)
        if ((info.external_attr>>16)&0o170000)==0o120000:raise ValueError('Ссылки в архиве запрещены.')
        data=z.read(name)
        if len(data)!=entry['bytes'] or hashlib.sha256(data).hexdigest()!=entry['sha256']:raise ValueError('Контрольная сумма истории не совпала.')
    if z.testzip() is not None:raise ValueError('Архив истории повреждён.')
    return manifest


def export_history(workspace,browser,archive,scratch,*,core_sha):
    from max_logistics_collector.desktop_workspace import DesktopSession,outside
    from max_logistics_collector.history_probe import load_probe_config,workspace_path
    from max_logistics_collector.private_files import check_private,private_directory
    from max_logistics_collector.backup_dialog import inspect_backups
    from max_logistics_collector.support_export import _guard, read as read_journal
    workspace=outside(workspace);archive=outside(archive);scratch=outside(scratch)
    check_private(archive.parent)
    receipt=Path(str(archive)+'.sha256')
    if archive.exists() or receipt.exists():raise FileExistsError('Выберите новый путь для архива.')
    private_directory(scratch,exclusive=True)
    browser=workspace_path(browser)
    cfg,contract,scope,offset=load_probe_config(browser)
    files={}
    with DesktopSession(workspace) as session:
        before=digest(session.active_database)
        reserve_root,choices=inspect_backups(session.store)
        if len(choices)!=2 or not all(c.verified for c in choices):raise ValueError('Исходные резервы не подтверждены.')
        session.store.backup_to(scratch/'messages.sqlite3',timeout=60)
        config={k:v for k,v in cfg.items() if k!='dom_contract'};config['dom_contract']='dom-contract.json'
        files.update({'store/messages.sqlite3':(scratch/'messages.sqlite3').read_bytes(),
            'settings/chat.json':json.dumps(config,ensure_ascii=False,indent=2).encode(),
            'settings/dom-contract.json':(browser/'dom-contract.json').read_bytes()})
        source_config=workspace/'refresh-source.json'
        if source_config.is_file():
            check_private(source_config)
            source=json.loads(source_config.read_bytes())
            if source.get('kind') not in ('max','max_network') or (
                source.get('chat_id')!=scope.chat_id or Path(source['browser_workspace'])!=browser):
                raise ValueError('Источник не соответствует выбранному хранилищу и чату.')
            if source['kind']=='max_network':
                files[NETWORK_SOURCE]=b'{"kind":"max_network"}'
                metadata=workspace/'passive-network-private.json'
                if metadata.is_file():
                    check_private(metadata)
                    files[NETWORK_METADATA]=metadata.read_bytes()
        for p in [reserve_root/'index.json', *(reserve_root/c.backup_id/name for c in choices
                  for name in ('database.sqlite3','manifest.json','validation.json'))]:
            check_private(p);files['reserves/'+p.relative_to(reserve_root.parent).as_posix()]=p.read_bytes()
        journal=workspace/'technical-journal-v1'
        if journal.is_dir():
            check_private(journal)
            _,missing=read_journal(workspace)
            if missing:raise ValueError('Журнал истории не прошёл проверку.')
            with _guard(journal):
                for p in journal.iterdir():
                    if p.name not in ('owner.json','lock.bin') and not re.fullmatch(r'slot-[0-9]+\.jsonl',p.name):
                        raise ValueError('Неизвестный файл технического журнала.')
                    check_private(p)
                    # _guard validates and locks the one-byte sentinel on Windows.
                    files['journal/'+p.name]=b'L' if p.name=='lock.bin' else p.read_bytes()
        if digest(session.active_database)!=before:raise ValueError('Исходная история изменилась.')
    tables=fingerprints(scratch/'messages.sqlite3')
    manifest={'format':1,'kind':'max-portable-history','core_sha':core_sha,'messages':tables['messages']['count'],
        'tables':tables,'files':{n:{'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()} for n,data in files.items()},
        'authorization_included':False,'registration':'recreated_for_recipient'}
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        z.writestr('MANIFEST.json',json.dumps(manifest,ensure_ascii=False,indent=2))
        for n,data in files.items():z.writestr(n,data)
    check_private(archive)
    with zipfile.ZipFile(archive) as z:validate_archive(z)
    with receipt.open('x',encoding='ascii') as output:
        output.write(digest(archive)+' *'+archive.name+'\n')
    check_private(receipt)
    return manifest


def restore_history(archive,user_root,scratch,*,runtime=None):
    from max_logistics_collector.private_files import private_directory,check_private
    from max_logistics_collector.desktop_workspace import create_copy,DesktopSession,outside
    from max_logistics_collector.history_probe import prepare,workspace_path,load_probe_config
    from max_logistics_collector.collection_workflow import CollectionSession
    from max_logistics_collector.access import open_frozen_reader
    archive=Path(archive);user_root=outside(user_root);scratch=outside(scratch)
    pointer=user_root/'current.json'
    if os.path.lexists(pointer):
        raise HistoryImportError('history_already_connected')
    try:
        stream = open_frozen_reader(archive)
    except FileNotFoundError as error:
        raise HistoryImportError('archive_missing') from error
    except OSError as error:
        if getattr(error, 'winerror', None) == 32:
            raise HistoryImportError('archive_busy') from error
        raise
    with stream:
        expected = checked_archive_digest(archive, stream=stream)
        private_directory(user_root)
        private_directory(scratch)
        staging=scratch/('history-import-'+str(uuid4()));private_directory(staging,exclusive=True)
        try:
            with zipfile.ZipFile(stream) as z:
                try:
                    manifest=validate_archive(z)
                except (ValueError, KeyError, TypeError, AttributeError, RuntimeError) as error:
                    raise HistoryImportError('archive_invalid') from error
                for name, entry in manifest['files'].items():
                    data = z.read(name)
                    if len(data) != entry['bytes'] or hashlib.sha256(data).hexdigest() != entry['sha256']:
                        raise HistoryImportError('archive_invalid')
                    target=staging/PurePosixPath(name)
                    for parent in reversed(target.parents):
                        if parent==staging or parent.is_relative_to(staging):private_directory(parent)
                    with target.open('xb') as f:f.write(data)
        except (zipfile.BadZipFile, EOFError, zlib.error, NotImplementedError) as error:
            raise HistoryImportError('archive_invalid') from error
        stream.seek(0)
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
            raise HistoryImportError('checksum_mismatch')
    private_directory(user_root);stores=user_root/'stores';private_directory(stores)
    target=stores/('history-'+str(uuid4()));private_directory(target,exclusive=True)
    saved=target/'saved';browser=target/'browser'
    create_copy(staging/'store/messages.sqlite3',saved)
    tables = fingerprints(saved/'messages.sqlite3')
    if tables != manifest['tables']:
        raise ValueError('История восстановлена не полностью.')
    message_count = tables.get('messages', {}).get('count')
    reported_count = manifest.get('messages')
    if type(reported_count) is not int or reported_count != message_count:
        raise HistoryImportError('archive_invalid')
    prepare(browser)
    config=json.loads((staging/'settings/chat.json').read_text(encoding='utf8'));config['dom_contract']=str(browser/'dom-contract.json')
    (browser/'config.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf8')
    shutil.copyfile(staging/'settings/dom-contract.json',browser/'dom-contract.json')
    _,contract,_,_=load_probe_config(workspace_path(browser))
    if not contract.chat_title:
        raise HistoryImportError('archive_invalid')
    source=dict(format=1,kind='max',chat_id=config['chat_id'],browser_workspace=str(browser))
    if NETWORK_SOURCE in manifest['files']:
        network=json.loads((staging/NETWORK_SOURCE).read_bytes())
        if network!={'kind':'max_network'} or runtime is None:
            raise HistoryImportError('archive_invalid')
        source.update(kind='max_network',runtime=str(Path(runtime).resolve(strict=True)))
    (saved/'refresh-source.json').write_text(json.dumps(source,ensure_ascii=False,indent=2),encoding='utf8')
    if NETWORK_METADATA in manifest['files']:
        shutil.copyfile(staging/NETWORK_METADATA,saved/'passive-network-private.json')
    if (staging/'journal').exists():shutil.copytree(staging/'journal',saved/'technical-journal-v1')
    if (staging/'reserves').exists():shutil.copytree(staging/'reserves',target/'source-reserves')
    with DesktopSession(saved) as session:
        workflow=CollectionSession(session.store);workflow.retry_backup(timeout=60)
        state=workflow.backup_status(read_only=True)
        if state.state!='ready' or state.verified_copies!=2:raise ValueError('Две новые резервные копии не подтверждены.')
    if fingerprints(saved/'messages.sqlite3')!=manifest['tables']:raise ValueError('Данные изменились при подготовке резервов.')
    value=dict(format=1,workspace=str(saved),browser=str(browser),messages=message_count,archive_sha256=expected.lower())
    temporary=user_root/('pointer-'+str(uuid4())+'.json')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
    # This Windows delivery uses a no-replace rename, including concurrent imports.
    try:
        temporary.rename(pointer)
    except FileExistsError as error:
        raise HistoryImportError('history_already_connected') from error
    return value


def initialize_history(user_root, scratch):
    """Create an empty, independent workspace with two verified reserves."""
    from max_logistics_collector.collection_workflow import CollectionSession
    from max_logistics_collector.desktop_workspace import DesktopSession,create_copy,outside
    from max_logistics_collector.history_probe import prepare
    from max_logistics_collector.managed import bootstrap_store,managed_open
    from max_logistics_collector.private_files import private_directory
    from max_logistics_collector.storage import open_store
    user_root=outside(user_root);scratch=outside(scratch)
    pointer=user_root/'current.json'
    if os.path.lexists(pointer):
        raise HistoryImportError('history_already_connected')
    private_directory(user_root)
    private_directory(scratch)
    seed=scratch/f'empty-{uuid4()}'
    private_directory(seed,exclusive=True)
    database=seed/'source.sqlite3'
    with open_store(database,create=True):
        pass
    control=seed/'control'
    sid=bootstrap_store(database,profile_dir=control).storage_id
    with managed_open(sid,profile_dir=control) as store:
        for name,version in (('reply_authors',1),('terminal_catalog',2),('reply_relations',3),
                             ('cases',4),('flight_decisions',5),('flight_exclusions',7),
                             ('terminal_directory',8),('catalog_structure',9),('manual_authors',10)):
            getattr(store,'enable_'+name)(seed/f'before-v{version}.sqlite3')
    stores=user_root/'stores';private_directory(stores)
    target=stores/f'history-{uuid4()}';private_directory(target,exclusive=True)
    saved=create_copy(database,target/'saved')
    browser=target/'browser';prepare(browser)
    with DesktopSession(saved) as session:
        workflow=CollectionSession(session.store)
        workflow.retry_backup(timeout=60)
        state=workflow.backup_status(read_only=True)
        if state.state!='ready' or state.verified_copies!=2:
            raise ValueError('Две новые резервные копии не подтверждены.')
    value=dict(format=1,workspace=str(saved),browser=str(browser),messages=0)
    temporary=user_root/f'pointer-{uuid4()}.json'
    with temporary.open('x',encoding='utf8') as out:
        json.dump(value,out,ensure_ascii=False,indent=2)
    try:
        temporary.rename(pointer)
    except FileExistsError as error:
        raise HistoryImportError('history_already_connected') from error
    return saved


def configure_chat(workspace, config_path, runtime):
    """Attach an explicitly selected chat contract to an unconfigured workspace."""
    from max_logistics_collector.access import session_gate
    from max_logistics_collector.desktop_workspace import DesktopSession,outside
    from max_logistics_collector.history_probe import load_probe_config,workspace_path
    from max_logistics_collector.max_browser import load_contract,parse_offset,validate_chat_url
    from max_logistics_collector.private_files import check_private
    workspace=outside(workspace)
    browser=workspace_path(workspace.parent/'browser')
    config_path=Path(config_path)
    contract_path=config_path.parent/'dom-contract.json'
    cfg=json.loads(config_path.read_bytes())
    required={'chat_url','chat_id','chat_title','dom_contract','ui_offset'}
    if not isinstance(cfg,dict) or not required<=cfg.keys() or cfg.keys()-required-{'loading','end'}:
        raise ValueError('Некорректная конфигурация чата.')
    if any(not isinstance(cfg[k],str) or not cfg[k].strip() for k in required):
        raise ValueError('Некорректные поля чата.')
    if cfg['ui_offset']!='+03:00':
        raise ValueError('Сетевой источник использует часовой пояс Москвы.')
    validate_chat_url(cfg['chat_url']);parse_offset(cfg['ui_offset'])
    if not load_contract(contract_path).chat_title:
        raise ValueError('Для входа требуется селектор заголовка чата.')
    contract=contract_path.read_bytes()
    cfg['dom_contract']=str(browser/'dom-contract.json')
    source=workspace/'refresh-source.json'
    with DesktopSession(workspace) as session, session_gate(mode='maintenance',profile_dir=browser,timeout=0):
        if os.path.lexists(source) or session.store.list_message_keys():
            raise ValueError('Чат можно подключить к новому ненастроенному хранилищу.')
        # The source marker is published last. Interrupted setup can be retried.
        for path,data in ((browser/'dom-contract.json',contract),(browser/'config.json',json.dumps(cfg,ensure_ascii=False).encode())):
            if path.exists():check_private(path)
            temporary=path.with_name(f'chat-{uuid4()}.tmp')
            with temporary.open('xb') as out:out.write(data)
            os.replace(temporary,path)
        _,_,scope,_=load_probe_config(browser)
        marker=dict(format=1,kind='max_network',chat_id=scope.chat_id,browser_workspace=str(browser),
                    runtime=str(Path(runtime).resolve(strict=True)))
        temporary=workspace/f'chat-{uuid4()}.tmp'
        with temporary.open('x',encoding='utf8') as out:json.dump(marker,out,ensure_ascii=False)
        temporary.rename(source)


def load_current(user_root):
    from max_logistics_collector.desktop_workspace import outside
    from max_logistics_collector.private_files import check_private
    root=outside(user_root);check_private(root/'current.json')
    value=json.loads((root/'current.json').read_text(encoding='utf8'))
    workspace=outside(value['workspace'])
    if value.get('format')!=1 or not workspace.is_relative_to(root/'stores'):raise ValueError('Некорректное подключение истории.')
    return workspace


def pin(root):
    import importlib.util,sys
    app=Path(root)/'app';sys.path.insert(0,str(app/'runtime'))
    spec=importlib.util.spec_from_file_location('delivery_pinned',app/'runtime/launch-demo.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    manifest,modules,origins=module.pin_runtime(app)
    os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(app/'browsers')
    return manifest,modules


def main():
    import sys
    root=Path(__file__).resolve().parent
    try:
        manifest,modules=pin(root)
        from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox
        from max_logistics_collector.application_ui import configure_application
        app=QApplication.instance() or QApplication([]);configure_application()
    except Exception:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,'Не удалось запустить программу. Проверьте комплект и контрольные суммы.',
                                      'MAX Logistics Collector',0x10)
        return 1
    user_root=Path(os.environ['LOCALAPPDATA'])/'MAX-Logistics-Collector-Client'
    mode=sys.argv[1] if len(sys.argv)>1 else 'open'
    try:
        if mode=='import':
            filename,_=QFileDialog.getOpenFileName(None,'Подключить подготовленную историю','','Приватная история (*.zip)')
            if not filename:return 0
            result=restore_history(filename,user_root,user_root/'temporary',runtime=root/'app')
            QMessageBox.information(None,'История подключена','Сообщений: '+str(result['messages'])+'\nДве резервные копии проверены.\nОткройте «Открыть приложение.vbs».\nЕсли WSH недоступен — «Открыть приложение без VBS.cmd».\nЛичный вход: «О программе» → «Войти в MAX».')
            return 0
        if mode not in ('open','configure'):
            raise ValueError('Неизвестный режим запуска.')
        if mode=='open' and not os.path.lexists(user_root/'current.json'):
            choice=QMessageBox.question(None,'Первый запуск',
                'Создать своё пустое хранилище? Чтобы перенести готовую историю, нажмите «Нет» и запустите «Подключить историю».',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if choice!=QMessageBox.StandardButton.Yes:return 0
            initialize_history(user_root,user_root/'temporary')
        workspace=load_current(user_root)
        if mode=='configure':
            filename,_=QFileDialog.getOpenFileName(None,'Выберите конфигурацию чата','', 'Настройка JSON (*.json)')
            if not filename:return 0
            configure_chat(workspace,filename,root/'app')
            QMessageBox.information(None,'Чат настроен','Откройте приложение и выберите «О программе» → «Войти в MAX».')
            return 0
        code=modules['offline_desktop'].main(
            ['--workspace',str(workspace),'--ui-offset','+03:00','--edit-flights'],
            program_runtime=root/'app')
        if code:
            QMessageBox.warning(None,'Не удалось открыть историю','Проверьте подключение и целостность рабочей папки.')
        return code
    except Exception as error:
        if mode != 'import':
            QMessageBox.warning(None,'Не удалось подготовить или открыть историю',
                                'Проверьте состояние хранилища, конфигурацию чата и доступ к папкам.')
            return 1
        report = import_error_report(error)
        report['build'] = manifest.get('build')
        report['source_sha'] = manifest.get('runtime_sha')
        message = IMPORT_MESSAGES[report['code']]
        try:
            log = save_import_error(user_root.parent / 'MLC-Import-Diagnostics', report)
        except (OSError, RuntimeError, ValueError):
            message += '\n\nНе удалось сохранить отчёт. Код: ' + report['code']
        else:
            message += '\n\nОтчёт для поддержки:\n' + str(log)
        QMessageBox.warning(None, 'Не удалось подключить историю', message)
        return 1



if __name__=='__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(main())
