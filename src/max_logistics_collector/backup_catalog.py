"""B2 publication of verified B1 copies. No restore, activation or scheduler."""
from dataclasses import dataclass
from datetime import UTC, datetime
from .app_identity import load_identity
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import threading
from uuid import UUID, uuid4

from . import backup
from .private_files import private_directory, check_private, PrivateDirectoryError
from .storage.errors import ManualAuthorTimestampError, StorageError
from .storage.sqlite import _check_sidecars

class CatalogError(StorageError):
    """Fixed safe diagnostic; never interpolate private metadata or IO errors."""

@dataclass(frozen=True)
class BackupPublication:
    backup_id: str
    generation: int
    latest: str
    previous: str | None
    cleanup_warning: bool = False

_RUN_FIELDS=('run_id','source_system','identity_namespace','chat_id','adapter','status',
             'requested_from','requested_to','coverage','coverage_reason')
_M_KEYS={'format','backup_id','storage_id','source_generation','created_at','verified_at',
         'schema_version','application_version','sqlite_version','trigger','trigger_run_id',
         'status','coverage','coverage_reason','coverage_evidence','file_size','sha256',
         'validation_report_sha256','restore_lineage','base_index','index_generation'}

def _uuid(value):
    if not isinstance(value,str) or str(UUID(value))!=value:
        raise CatalogError('Canonical backup UUID required')
    return value

def _hash(raw): return hashlib.sha256(raw).hexdigest()

def _json(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(',',':')).encode('ascii')

def _pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise CatalogError('Duplicate metadata key')
        result[key]=value
    return result

def _load(path):
    check_private(path)
    with path.open('rb') as stream:
        raw=stream.read(16*1024*1024+1)
    if len(raw)>16*1024*1024: raise CatalogError('Backup metadata exceeds supported size')
    return json.loads(raw,object_pairs_hook=_pairs),raw

def _write(path,value):
    with path.open('xb') as stream:
        stream.write(_json(value)); stream.flush(); os.fsync(stream.fileno())
    check_private(path)

def _replace_index(root,index,*,initial=False):
    temporary=root/f'.index-{uuid4()}.tmp'
    _write(temporary,index)
    if initial: os.rename(temporary,root/'index.json')
    else: os.replace(temporary,root/'index.json')
    # Retain incomplete temps on failure; they are never candidates for latest.

def _time(): return datetime.now(UTC).isoformat(timespec='microseconds').replace('+00:00','Z')

def _check_time(value):
    if not isinstance(value,str) or not value.endswith('Z'):
        raise CatalogError('Invalid backup time')
    if datetime.fromisoformat(value).isoformat(timespec='microseconds').replace('+00:00','Z')!=value:
        raise CatalogError('Noncanonical backup time')

def _index(value,storage_id):
    if not isinstance(value,dict) or set(value)!={'version','generation','storage_id','latest','previous','retired_ids'}:
        raise CatalogError('Invalid backup index')
    if type(value['version']) is not int or value['version']!=1 or value['storage_id']!=storage_id:
        raise CatalogError('Unsupported backup index')
    g=value['generation']
    if type(g) is not int or g<0: raise CatalogError('Invalid index generation')
    retired=value['retired_ids']
    if not isinstance(retired,list) or len(retired)!=len(set(retired)):
        raise CatalogError('Invalid retired attempt ledger')
    for attempt in retired: _uuid(attempt)
    if len(retired)!=max(0,g-2): raise CatalogError('Incomplete retired attempt ledger')
    for ref in (value['latest'],value['previous']):
        if ref is not None:
            if not isinstance(ref,dict) or set(ref)!={'backup_id','manifest_sha256'}:
                raise CatalogError('Invalid backup reference')
            _uuid(ref['backup_id'])
            if ref['backup_id'] in retired: raise CatalogError('Retired attempt is active')
            digest=ref['manifest_sha256']
            if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
                raise CatalogError('Invalid manifest hash')
    if ((g==0)!=(value['latest'] is None) or
        (g<2)!=(value['previous'] is None) or
        value['latest'] is not None and value['latest']==value['previous'] or
        value['previous'] is not None and value['latest']['backup_id']==value['previous']['backup_id']):
        raise CatalogError('Contradictory backup index')
    return value

def _context(view,timeout,*,read_only=False):
    view._check_active(); owner=view._owner
    if threading.get_ident()!=owner._thread: raise CatalogError('Managed owner thread required')
    if isinstance(timeout,bool) or not isinstance(timeout,(float,int)) or not math.isfinite(timeout) or timeout<=0:
        raise CatalogError('Positive finite deadline required')
    if view._connection.in_transaction: raise CatalogError('Committed idle source required')
    deadline=backup._Deadline(timeout)
    parent=owner._profile_root/'backups'
    root=parent/owner._descriptor.storage_id
    if read_only:
        for path in (parent,root):
            if path.is_symlink() or path.is_junction():raise CatalogError('Backup links are not supported')
            if path.exists():check_private(path)
    else:
        private_directory(parent)
        private_directory(root)
    return owner,root,deadline

def _runs(connection):
    return [dict(zip(_RUN_FIELDS,row)) for row in connection.execute(
        'SELECT id,source_system,identity_namespace,chat_id,adapter,status,requested_from,requested_to,coverage_status,coverage_reason FROM runs ORDER BY id')]

def _trigger(trigger,run_id,runs):
    if trigger not in ('initial','run','manual-retry'): raise CatalogError('Invalid backup trigger')
    if trigger=='initial':
        if run_id is not None: raise CatalogError('Initial backup has no run')
        return None,'unknown',None
    if type(run_id) is not int or run_id<=0: raise CatalogError('Succeeded trigger run required')
    run=next((r for r in runs if r['run_id']==run_id),None)
    if run is None or run['status']!='succeeded': raise CatalogError('Succeeded trigger run required')
    return run['status'],run['coverage'],run['coverage_reason']

def _validate_attempt(view,owner,folder,deadline,expected_ref=None,*,metadata_only=False):
    deadline.check(); check_private(folder)
    manifest,raw=_load(folder/'manifest.json')
    if not isinstance(manifest,dict) or set(manifest)!=_M_KEYS: raise CatalogError('Invalid backup manifest')
    _uuid(manifest['backup_id'])
    if folder.name not in (manifest['backup_id'],'.attempt-'+manifest['backup_id']):
        raise CatalogError('Backup identity mismatch')
    if expected_ref is not None and _hash(raw)!=expected_ref['manifest_sha256']:
        raise CatalogError('Manifest hash mismatch')
    if (type(manifest['format']) is not int or manifest['format']!=1 or
        manifest['storage_id']!=owner._descriptor.storage_id or
        type(manifest['source_generation']) is not int or manifest['source_generation']<1 or
        (owner._descriptor.generation is not None and manifest['source_generation']>owner._descriptor.generation) or
        type(manifest['schema_version']) is not int or manifest['schema_version'] not in (1,2,3,4,5,7,8,9,10,11) or
        manifest['restore_lineage'] is not None or
        not isinstance(manifest['application_version'],str) or not manifest['application_version'] or
        not isinstance(manifest['sqlite_version'],str) or not manifest['sqlite_version']):
        raise CatalogError('Unsupported backup manifest')
    _check_time(manifest['created_at']); _check_time(manifest['verified_at'])
    if manifest['created_at']>manifest['verified_at']: raise CatalogError('Invalid backup time order')
    base=_index(manifest['base_index'],manifest['storage_id'])
    if type(manifest['index_generation']) is not int or manifest['index_generation']!=base['generation']+1:
        raise CatalogError('Invalid manifest generation')
    report,report_raw=_load(folder/'validation.json')
    if (not isinstance(report,dict) or set(report)!={'format','checks','data_sha256'} or
        type(report['format']) is not int or report['format']!=1 or
        report['checks']!=['schema','integrity','foreign_keys','history','values','reopen'] or
        not isinstance(report['data_sha256'],str) or len(report['data_sha256'])!=64 or
        _hash(report_raw)!=manifest['validation_report_sha256']):
        raise CatalogError('Invalid validation report')
    if metadata_only:
        return manifest,{'backup_id':manifest['backup_id'],'manifest_sha256':_hash(raw)}
    database=folder/'database.sqlite3'; check_private(database); _check_sidecars(database)
    digest=hashlib.sha256()
    with database.open('rb') as stream:
        while block:=stream.read(65536): deadline.check(); digest.update(block)
    if (type(manifest['file_size']) is not int or manifest['file_size']!=database.stat().st_size or
        digest.hexdigest()!=manifest['sha256']): raise CatalogError('Backup file hash mismatch')
    with backup._owned_connection(owner,database,'ro',deadline) as connection:
        backup._validate(connection,report['data_sha256'],deadline)
        if connection.execute('PRAGMA user_version').fetchone()[0]!=manifest['schema_version']:
            raise CatalogError('Backup schema version does not match manifest')
        runs=_runs(connection)
    if _json(runs)!=_json(manifest['coverage_evidence']):
        raise CatalogError('Coverage does not match snapshot values and JSON types')
    status,coverage,reason=_trigger(manifest['trigger'],manifest['trigger_run_id'],runs)
    if (status,coverage,reason)!=(manifest['status'],manifest['coverage'],manifest['coverage_reason']):
        raise CatalogError('Trigger metadata mismatch')
    deadline.check()
    return manifest,{'backup_id':manifest['backup_id'],'manifest_sha256':_hash(raw)}

def _publication_index(manifest,ref):
    base=manifest['base_index']
    return {'version':1,'storage_id':manifest['storage_id'],
            'generation':manifest['index_generation'],'latest':ref,
            'previous':base['latest'],
            'retired_ids':base['retired_ids']+([base['previous']['backup_id']] if base['previous'] else [])}


def _read(view,owner,root,deadline,*,metadata_only=False):
    value,_=_load(root/'index.json'); value=_index(value,owner._descriptor.storage_id)
    expected=value
    for name in ('latest','previous'):
        ref=value[name]
        if ref is not None:
            manifest,_=_validate_attempt(view,owner,root/ref['backup_id'],deadline,ref,metadata_only=metadata_only)
            if _publication_index(manifest,ref)!=expected:
                raise CatalogError('Contradictory index publication history')
            expected=manifest['base_index']
    return value

def _result(index,backup_id,warning=False):
    return BackupPublication(backup_id,index['generation'],index['latest']['backup_id'],
        index['previous']['backup_id'] if index['previous'] else None,warning)

def _safe_call(operation):
    try: return operation()
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error,StorageError,PrivateDirectoryError) as exc:
        from .managed import ManagedCleanupError
        if isinstance(exc,(CatalogError,ManagedCleanupError,backup.BackupTimeoutError,ManualAuthorTimestampError)): raise
        raise CatalogError('Backup catalog operation failed; inspect safely and retry by attempt ID') from None

def read_catalog(view,*,timeout=30.0):
    def operation():
        owner,root,deadline=_context(view,timeout)
        return _read(view,owner,root,deadline)
    return _safe_call(operation)

def _delete_retired(root,ref):
    """Only a previously indexed third copy, never orphan/source/evidence paths."""
    folder=root/ref['backup_id']
    if (folder/'restore.pin').exists() or (folder/'restore.pin').is_symlink(): return
    # Unexpected contents fail closed; no recursive directory deletion.
    if {p.name for p in folder.iterdir()}!={'database.sqlite3','manifest.json','validation.json'}:
        raise CatalogError('Retired backup retained')
    check_private(folder)
    for name in ('database.sqlite3','manifest.json','validation.json'):
        check_private(folder/name)
    for name in ('database.sqlite3','manifest.json','validation.json'): (folder/name).unlink()
    folder.rmdir()

def publish_backup(view,backup_id,*,trigger='initial',run_id=None,timeout=30.0):
    def operation():
        _uuid(backup_id)
        if trigger not in ('initial','run','manual-retry'):
            raise CatalogError('Invalid backup trigger')
        if trigger=='initial' and run_id is not None or trigger!='initial' and (type(run_id) is not int or run_id<=0):
            raise CatalogError('Invalid trigger run identifier')
        owner,root,deadline=_context(view,timeout)
        index_path=root/'index.json'
        if not index_path.exists():
            if any(root.iterdir()): raise CatalogError('Missing index in nonempty catalog')
            empty={'version':1,'generation':0,'storage_id':owner._descriptor.storage_id,'latest':None,'previous':None,'retired_ids':[]}
            _replace_index(root,empty,initial=True)
        current=_read(view,owner,root,deadline)
        for name in ('latest','previous'):
            ref=current[name]
            if ref and ref['backup_id']==backup_id:
                manifest,_=_validate_attempt(view,owner,root/backup_id,deadline,ref)
                if (manifest['trigger'],manifest['trigger_run_id'])!=(trigger,run_id):
                    raise CatalogError('Attempt ID request conflict')
                return _result(current,backup_id)  # COMMITTED retry, no rotation
        if backup_id in current['retired_ids']:
            raise CatalogError('Attempt was published and retired; no rotation performed')
        folder=root/backup_id; staging=root/('.attempt-'+backup_id)
        if folder.exists() and staging.exists(): raise CatalogError('Ambiguous backup attempt')
        if not folder.exists() and not staging.exists():
            # Reject invalid run trigger before creating any attempt/source backup.
            _trigger(trigger,run_id,_runs(view._connection))
            application_version=load_identity().version
            if not application_version:
                raise CatalogError('Application version is unavailable')
            created=_time(); private_directory(staging,exclusive=True)
            remaining=deadline.until-backup.time.monotonic(); deadline.check()
            verified=view.backup_to(staging/'database.sqlite3',timeout=remaining)
            with backup._owned_connection(owner,verified.path,'ro',deadline) as connection:
                evidence=_runs(connection)
            status,coverage,reason=_trigger(trigger,run_id,evidence)
            report={'format':1,'checks':['schema','integrity','foreign_keys','history','values','reopen'],
                    'data_sha256':verified.data_sha256}
            _write(staging/'validation.json',report)
            manifest={'format':1,'backup_id':backup_id,'storage_id':owner._descriptor.storage_id,
                'source_generation':owner._descriptor.generation,'created_at':created,'verified_at':_time(),
                'schema_version':verified.schema_version,'application_version':application_version,
                'sqlite_version':sqlite3.sqlite_version,'trigger':trigger,'trigger_run_id':run_id,
                'status':status,'coverage':coverage,'coverage_reason':reason,'coverage_evidence':evidence,
                'file_size':verified.size_bytes,'sha256':verified.sha256,'validation_report_sha256':_hash(_json(report)),
                'restore_lineage':None,'base_index':current,'index_generation':current['generation']+1}
            _write(staging/'manifest.json',manifest)
        active_folder=folder if folder.exists() else staging
        manifest,ref=_validate_attempt(view,owner,active_folder,deadline)
        if (manifest['trigger'],manifest['trigger_run_id'])!=(trigger,run_id) or manifest['base_index']!=current:
            raise CatalogError('Unpublished attempt conflicts with current index or request')
        if active_folder==staging: os.rename(staging,folder)
        deadline.check()
        proposed={'version':1,'storage_id':current['storage_id'],'generation':current['generation']+1,
                  'latest':ref,'previous':current['latest'],
                  'retired_ids':current['retired_ids']+([current['previous']['backup_id']] if current['previous'] else [])}
        # No gate release between validation, publication and post-publication read.
        _replace_index(root,proposed)
        confirmed=_read(view,owner,root,deadline)
        if confirmed!=proposed: raise CatalogError('Index publication is unconfirmed')
        warning=False
        if current['previous']:
            try:
                deadline.check(); _delete_retired(root,current['previous'])
            except (OSError,CatalogError,PrivateDirectoryError,backup.BackupTimeoutError): warning=True
        return _result(confirmed,backup_id,warning)
    return _safe_call(operation)
