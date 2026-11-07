"""B3 maintenance preparation, no source SQLite open or descriptor activation."""
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field
import hashlib
import math
import os
from pathlib import Path
import threading
from uuid import uuid4

from . import backup, backup_catalog as catalog, managed
from .access import session_gate, _api, _open
from .private_files import private_directory, check_private
from .storage.errors import StorageError
from .storage.sqlite import _check_sidecars

class PreparationError(StorageError):
    """Safe fixed diagnostic; inspect exception groups only programmatically."""

@dataclass(frozen=True)
class BackupSelection:
    backup_id: str
    manifest_sha256: str
    index_generation: int
    created_at: str
    coverage_evidence: list = field(repr=False)
    expected_descriptor: dict | None = field(repr=False)

@dataclass(frozen=True)
class ReadyCandidate:
    attempt_id: str
    storage_id: str | None
    backup_id: str
    path: Path = field(repr=False)
    report_sha256: str


def _guard(operation):
    try:
        return catalog._safe_call(operation)
    except catalog.CatalogError:
        raise PreparationError('Backup preparation refused; original files preserved') from None


def _exists(path):
    """Only an explicit not-found result proves absence; propagate other errors."""
    try:os.lstat(path)
    except FileNotFoundError:return False
    return True


def _copy_file(source,target,deadline):
    with source.open('rb') as src, target.open('xb') as dst:
        while block:=src.read(65536):
            deadline.check();dst.write(block)
        dst.flush();os.fsync(dst.fileno())


def _file_state(path,deadline):
    check_private(path);_check_sidecars(path)
    api=_api();handle=_open(api,path,0x80000000,1,3)
    try:
        reference=managed._reference(api,handle,path)
        digest=hashlib.sha256();size=0
        with path.open('rb') as stream:
            while block:=stream.read(65536):
                deadline.check();digest.update(block);size+=len(block)
        return asdict(reference),size,digest.hexdigest()
    finally:api.CloseHandle(handle)


def _publish_ready(folder,report):
    temporary=folder/('.ready-'+str(uuid4())+'.tmp')
    catalog._write(temporary,report)
    os.rename(temporary,folder/'ready.json')  # Windows no overwrite


class RestorePreparation:
    def __init__(self,owner):
        self._owner=owner
        self._active=True
        self._registered=isinstance(owner._descriptor,managed.Descriptor)

    def _check_active(self):
        if not self._active or threading.get_ident()!=self._owner._thread:
            raise PreparationError('Active preparation owner thread required')

    def _deadline(self,timeout):
        self._check_active()
        if isinstance(timeout,bool) or not isinstance(timeout,(int,float)) or not math.isfinite(timeout) or timeout<=0:
            raise PreparationError('Positive finite timeout required')
        if self._registered:
            if managed._load(self._owner._profile_root)!=self._owner._descriptor:
                raise PreparationError('Registration changed; inspect again')
        else:_require_unregistered(self._owner._profile_root)
        return backup._Deadline(timeout)

    def _expected_descriptor(self):
        return asdict(self._owner._descriptor) if self._registered else None

    def _catalog_root(self):
        parent=self._owner._profile_root/'backups';check_private(parent)
        root=parent/self._owner._descriptor.storage_id;check_private(root)
        return root

    def _attempts(self):
        root=self._owner._profile_root/'restore-candidates';private_directory(root)
        root=root/self._owner._descriptor.storage_id;private_directory(root)
        return root

    def _index(self,root,deadline):
        deadline.check()
        # Validate both metadata chains, never the unselected database file.
        return catalog._read(self,self._owner,root,deadline,metadata_only=True)

    @staticmethod
    def _check_index_link(index,ref,manifest,*,pinned=False):
        publication=catalog._publication_index(manifest,ref)
        if index['latest']==ref:
            valid=publication==index
        elif index['previous']==ref:
            retired=publication['retired_ids']+([publication['previous']['backup_id']] if publication['previous'] else [])
            valid=(publication['generation']==index['generation']-1 and retired==index['retired_ids'])
        else:
            prefix=publication['retired_ids']
            valid=(pinned and ref['backup_id'] in index['retired_ids'] and
                   publication['generation']<index['generation']-1 and
                   index['retired_ids'][:len(prefix)]==prefix)
        if not valid:raise PreparationError('Selected backup contradicts catalog history')

    def _inspect(self,backup_id,deadline):
        catalog._uuid(backup_id);root=self._catalog_root()
        index=self._index(root,deadline)
        ref=next((index[n] for n in ('latest','previous') if index[n] and index[n]['backup_id']==backup_id),None)
        if ref is None:raise PreparationError('Selected backup is not currently published')
        manifest,_=catalog._validate_attempt(self,self._owner,root/backup_id,deadline,ref)
        self._check_index_link(index,ref,manifest)
        return BackupSelection(backup_id,ref['manifest_sha256'],index['generation'],manifest['created_at'],
                               manifest['coverage_evidence'],self._expected_descriptor())

    def inspect_backup(self,backup_id,*,timeout=30.0):
        """Explicit published ID; returns private date/coverage before consent."""
        return _guard(lambda:self._inspect(backup_id,self._deadline(timeout)))

    def _request(self,selection,attempt_id):
        catalog._uuid(attempt_id)
        if type(selection) is not BackupSelection:
            raise PreparationError('An inspected selection is required')
        catalog._uuid(selection.backup_id)
        if (type(selection.index_generation) is not int or selection.index_generation<1 or
            catalog._json(selection.expected_descriptor)!=catalog._json(self._expected_descriptor())):
            raise PreparationError('Selection registration mismatch')
        return {'format':1,'attempt_id':attempt_id,'confirm_data_loss':True,'selection':asdict(selection),
                'mode':'registered' if self._registered else 'import',
                'origin_storage_id':self._owner._descriptor.storage_id}

    def _check_selected(self,selection,request,deadline,*,pinned=False):
        root=self._catalog_root();index=self._index(root,deadline)
        if index['generation']<selection.index_generation:
            raise PreparationError('Catalog generation went backwards')
        ref={'backup_id':selection.backup_id,'manifest_sha256':selection.manifest_sha256}
        published=any(index[n]==ref for n in ('latest','previous'))
        if not published and not (pinned and selection.backup_id in index['retired_ids']):
            raise PreparationError('Selected backup is not published or pinned retired')
        folder=root/selection.backup_id
        manifest,_=catalog._validate_attempt(self,self._owner,folder,deadline,ref)
        self._check_index_link(index,ref,manifest,pinned=pinned)
        if manifest['index_generation']>selection.index_generation:
            raise PreparationError('Selection predates publication')
        if (manifest['created_at']!=selection.created_at or
            catalog._json(manifest['coverage_evidence'])!=catalog._json(selection.coverage_evidence)):
            raise PreparationError('Selection metadata changed')
        if pinned:
            pin,_=catalog._load(folder/'restore.pin')
            if catalog._json(pin)!=catalog._json(request):raise PreparationError('Backup pin belongs to another attempt')
        return folder,manifest

    def _validate_candidate(self,folder,manifest,deadline):
        database=folder/'candidate.sqlite3'
        reference,size,digest=_file_state(database,deadline)
        if (size,digest)!=(manifest['file_size'],manifest['sha256']):
            raise PreparationError('Candidate differs from selected backup')
        report,_=catalog._load(self._catalog_root()/manifest['backup_id']/'validation.json')
        for _ in range(2):
            with backup._owned_connection(self._owner,database,'ro',deadline) as connection:
                backup._validate(connection,report['data_sha256'],deadline)
        confirmed,new_size,new_hash=_file_state(database,deadline)
        if (confirmed,new_size,new_hash)!=(reference,size,digest):
            raise PreparationError('Candidate changed during validation')
        old_ref,_,_=_file_state(self._catalog_root()/manifest['backup_id']/'database.sqlite3',deadline)
        identity=lambda r:(r['volume_serial'],r['file_id'])
        old_identities=[identity(old_ref)]
        if self._registered:old_identities.append(identity(asdict(self._owner._descriptor.active)))
        if identity(reference) in old_identities:
            raise PreparationError('A new physical working file is required')
        return reference,size,digest,report['data_sha256']

    def prepare_backup(self,selection,attempt_id,*,confirm_data_loss=False,timeout=30.0):
        """Prepare a unique READY candidate; never change active descriptor."""
        def operation():
            deadline=self._deadline(timeout)
            if confirm_data_loss is not True:raise PreparationError('Explicit rollback data-loss consent required')
            request=self._request(selection,attempt_id);folder=self._attempts()/attempt_id
            if _exists(folder):
                check_private(folder);saved,_=catalog._load(folder/'request.json')
                if catalog._json(saved)!=catalog._json(request):raise PreparationError('Attempt request conflict')
                if _exists(folder/'released.json'):raise PreparationError('Attempt released; READY is invalid')
                selected,manifest=self._check_selected(selection,request,deadline,pinned=True)
                report,raw=catalog._load(folder/'ready.json')  # incomplete never overwritten/resumed
                reference,size,digest,data_hash=self._validate_candidate(folder,manifest,deadline)
                expected=self._ready_report(request,reference,size,digest,data_hash,manifest['schema_version'])
                if catalog._json(report)!=catalog._json(expected):raise PreparationError('READY report conflicts with candidate')
            else:
                selected,manifest=self._check_selected(selection,request,deadline)
                private_directory(folder,exclusive=True);catalog._write(folder/'request.json',request)
                catalog._write(selected/'restore.pin',request)
                _copy_file(selected/'database.sqlite3',folder/'candidate.sqlite3',deadline)
                reference,size,digest,data_hash=self._validate_candidate(folder,manifest,deadline)
                report=self._ready_report(request,reference,size,digest,data_hash,manifest['schema_version'])
                deadline.check();_publish_ready(folder,report)
                saved,raw=catalog._load(folder/'ready.json')
                if catalog._json(saved)!=catalog._json(report):raise PreparationError('READY publication unconfirmed')
            deadline.check()
            return ReadyCandidate(attempt_id,self._owner._descriptor.storage_id if self._registered else None,selection.backup_id,
                                  Path(reference['path']),catalog._hash(raw))
        return _guard(operation)

    @staticmethod
    def _ready_report(request,reference,size,digest,data_hash,schema_version=1):
        return {'format':1,'state':'READY' if request['mode']=='registered' else 'IMPORT_READY','request':request,'candidate':reference,
                'schema_version':schema_version,'file_size':size,'sha256':digest,'data_sha256':data_hash,
                'lineage':{'origin_storage_id':request['origin_storage_id'],
                           'backup_id':request['selection']['backup_id'],
                           'manifest_sha256':request['selection']['manifest_sha256']}}

    def release_preparation(self,selection,attempt_id,*,timeout=30.0):
        """Invalidate READY before releasing this attempt's persistent backup pin."""
        def operation():
            deadline=self._deadline(timeout);request=self._request(selection,attempt_id)
            folder=self._attempts()/attempt_id;check_private(folder)
            saved,_=catalog._load(folder/'request.json')
            if catalog._json(saved)!=catalog._json(request):raise PreparationError('Attempt request conflict')
            marker=folder/'released.json'
            if _exists(marker):
                saved,_=catalog._load(marker)
                if catalog._json(saved)!=catalog._json(request):raise PreparationError('Invalid release marker')
            else:catalog._write(marker,request)  # invalidate READY before unpin
            pin=self._catalog_root()/selection.backup_id/'restore.pin'
            if _exists(pin):
                saved,_=catalog._load(pin)
                if catalog._json(saved)!=catalog._json(request):raise PreparationError('Foreign or ambiguous backup pin retained')
                deadline.check();pin.unlink()
            deadline.check()
        return _guard(operation)


@dataclass(frozen=True)
class _ImportOrigin:
    storage_id: str
    generation: None = None  # unknown, never inferred from missing registration


def _require_unregistered(root):
    try:
        if _exists(root/'store.json'):
            raise PreparationError('Existing or ambiguous registration; import refused')
        # glob suppresses scan errors on Python 3.14; an unreadable directory
        # must never be mistaken for an empty, unregistered profile.
        if any(p.name.casefold().startswith('.store-') and p.name.casefold().endswith('.tmp')
               for p in root.iterdir()):
            raise PreparationError('Existing or ambiguous registration; import refused')
    except OSError:
        raise PreparationError('Registration absence could not be confirmed; import refused') from None


@contextmanager
def _preparation_context(storage_id,profile_dir,timeout,importing):
    _guard(lambda:catalog._uuid(storage_id))
    root=managed._root(profile_dir)
    with ExitStack() as resources:
        resources.enter_context(session_gate(mode='maintenance',profile_dir=root,timeout=timeout))
        if importing:
            _require_unregistered(root)
            descriptor=_ImportOrigin(storage_id)
        else:
            descriptor=managed._load(root)
            if descriptor.storage_id!=storage_id:raise PreparationError('Storage registration mismatch')
        owner=managed.PendingManagedClose();owner._resources=resources.pop_all()
        owner._descriptor=descriptor;owner._profile_root=root
        try:
            session=RestorePreparation(owner);owner._view=session
            yield session
        except BaseException as original:
            try:owner._complete(initial=True)
            except BaseException as cleanup:
                raise BaseExceptionGroup('Preparation and cleanup failed',[original,cleanup]) from None
            raise
        else:owner._complete(initial=True)


@contextmanager
def restore_preparation(storage_id,*,profile_dir=None,timeout=5.0):
    """Registered maintenance preparation; never opens the active SQLite DB."""
    with _preparation_context(storage_id,profile_dir,timeout,False) as session:
        yield session


@contextmanager
def restore_import_preparation(origin_storage_id,*,confirm_new_storage=False,profile_dir=None,timeout=5.0):
    """Explicit healthy-copy import after lost registration, no bootstrap here."""
    if confirm_new_storage is not True:
        raise PreparationError('Explicit new logical storage consent required')
    with _preparation_context(origin_storage_id,profile_dir,timeout,True) as session:
        yield session
