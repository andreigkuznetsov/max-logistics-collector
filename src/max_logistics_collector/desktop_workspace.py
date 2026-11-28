"""Explicit isolated desktop workspaces; no MAX/profile/implicit production open."""
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
import json
import os
import shutil

from .managed import ManagedCleanupError,bootstrap_store,managed_open,_load as load_registration
from .private_files import private_directory,check_private
from .storage.cases import CaseError


def outside(path):
    path=Path(path).absolute()
    for p in (path,*path.parents):
        if p.is_symlink() or p.is_junction():raise CaseError('Рабочая папка не должна использовать ссылки/junction.')
        if (p/'.git').exists():raise CaseError('Приватная рабочая папка должна находиться вне Git.')
    return path.resolve()


def digest(path):
    h=sha256()
    with Path(path).open('rb') as f:
        for part in iter(lambda:f.read(1024*1024),b''):h.update(part)
    return h.hexdigest()


def _write(path,value):
    with Path(path).open('x',encoding='utf8') as f:
        json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())


def create_copy(source,workspace):
    """Read only source bytes; bootstrap/SQLite operate solely on the new copy."""
    source=Path(source).absolute()
    for p in (source,*source.parents):
        if p.is_symlink() or p.is_junction():raise CaseError('Источник не должен быть ссылкой/junction.')
    source=source.resolve(strict=True);workspace=outside(workspace)
    if not source.is_file():raise CaseError('Укажите существующий файл SQLite.')
    if any(Path(str(source)+s).exists() for s in ('-journal','-wal','-shm')):
        raise CaseError('Источник с sidecar не копируется. Нужен завершённый проверенный снимок.')
    before=(source.stat().st_size,source.stat().st_mtime_ns,digest(source))
    private_directory(workspace,exclusive=True)
    target=workspace/'messages.sqlite3';shutil.copyfile(source,target)
    if digest(target)!=before[2] or before!=(source.stat().st_size,source.stat().st_mtime_ns,digest(source)):
        raise CaseError('Источник изменился во время копирования; рабочая копия не принята.')
    control=workspace/'control';private_directory(control,exclusive=True)
    descriptor=bootstrap_store(target,profile_dir=control)
    _write(workspace/'workspace.json',dict(format=1,storage_id=descriptor.storage_id,
        source_path=str(source),source_sha256=before[2],source_size=before[0],source_mtime_ns=before[1],database='messages.sqlite3',
        restore_history_known=True))
    return workspace


def registered_database(workspace, storage_id, registration):
    """Resolve only the initial database or a managed local restore candidate."""
    from uuid import UUID
    if registration.storage_id != storage_id:
        raise CaseError('Регистрация относится к другому хранилищу.')
    path = Path(registration.active.path)
    original = workspace / 'messages.sqlite3'
    if path != original:
        parent = workspace / 'control' / 'restore-candidates' / storage_id
        try:
            attempt, filename = path.relative_to(parent).parts
            if str(UUID(attempt)) != attempt or filename != 'candidate.sqlite3':
                raise ValueError
        except ValueError:
            raise CaseError('Регистрация указывает за пределы рабочей копии.') from None
    for component in (path, *path.parents):
        if component.is_symlink() or component.is_junction():
            raise CaseError('Некорректная рабочая БД.')
    return path.resolve(strict=True)


class DesktopSession:
    def __init__(self,workspace,*,enable_cases=False,verification=None,verification_sha256=None):
        self.workspace=outside(workspace);check_private(self.workspace)
        meta=json.loads((self.workspace/'workspace.json').read_text(encoding='utf8'))
        if meta.get('format')!=1 or meta.get('database')!='messages.sqlite3':raise CaseError('Некорректная рабочая папка.')
        registration=load_registration(self.workspace/'control')
        database=registered_database(self.workspace,meta['storage_id'],registration)
        self._manager=managed_open(meta['storage_id'],profile_dir=self.workspace/'control',timeout=0)
        self.store=self._manager.__enter__();self.closed=False
        self._close_error=None
        self.verification={};self.verification_warning='Сверка не загружена'
        try:
            active=Path(self.store.storage_identity()['active']['path']).resolve()
            if active!=database:raise CaseError('Регистрация указывает не на рабочую копию.')
            self.active_database=active
            if enable_cases:
                self.store.enable_cases(self.workspace/('before-cases-'+str(uuid4())+'.sqlite3'))
            self.schema_version=self.store._connection.execute('PRAGMA user_version').fetchone()[0]
            if self.schema_version not in (4,5,7,8,9,10,11):raise CaseError('Окно поддерживает снимки v4/v5/v7/v8/v9/v10; сначала выполните явные прежние миграции.')
            self.enabled=self.schema_version in (5,7,8,9,10,11)
            if verification is not None:
                if not verification_sha256 or digest(verification)!=verification_sha256:raise CaseError('Хеш файла сверки не подтверждён.')
                values=json.loads(Path(verification).read_text(encoding='utf8'))
                if not isinstance(values,list):raise CaseError('Некорректный файл сопоставления сверки.')
                for value in values:
                    key=tuple(value['key'].get(f) for f in ('source_system','identity_namespace','chat_id','source_message_id'))
                    if len(value['key'])!=4 or key in self.verification:raise CaseError('Повторный или неполный ключ сверки.')
                    self.verification[key]=value
                self.verification_warning='Статусы сверки показываются только при совпадении ключа, ревизии, текста и автора'
        except BaseException:
            self.close();raise

    def close(self):
        if self._close_error is not None:raise self._close_error
        if not self.closed:
            try:self._manager.__exit__(None,None,None)
            except BaseException as error:
                self._close_error=error;raise
            self.closed=True

    def retry_close(self):
        """Explicitly retry a failed cleanup without reviving the Store."""
        if not isinstance(self._close_error, ManagedCleanupError):
            self.close()
            return
        pending = self._close_error.pending_close
        if pending is not None:
            pending.retry_close()
        self._close_error = None
        self.closed = True

    def __enter__(self):return self
    def __exit__(self,*args):self.close()

    def messages(self):
        return [self.store.get_message(k) for k in self.store.list_message_keys()]

    def verification_text(self,record):
        v=record.current_version
        key=(record.source_system,record.identity_namespace,record.chat_id,record.source_message_id)
        proof=self.verification.get(key)
        if proof is None:return 'Сверка не загружена' if not self.verification else 'Нет сопоставления сверки'
        if (proof.get('baseline_revision')!=v.revision or proof.get('saved_text')!=v.text or proof.get('saved_author')!=v.author_name):
            return 'Сверка не соответствует текущей версии'
        fields=[]
        for f,name in [('id','ID'),('text','Текст'),('author','Автор')]:
            value=proof.get('combined_'+f+'_status',proof.get(f+'_status'))
            expected={'id':'confirmed','text':'matches','author':'confirmed_matches'}[f]
            fields.append(name+(': подтверждено' if value==expected else ': расхождение' if value=='difference' else ': не подтверждено'))
        return '; '.join(fields)

    def cases(self):
        return self.store.case_snapshot() if self.enabled else dict(revision=0,groups={},numbers={},eligible_cases=(),decisions=[],undoable=())
