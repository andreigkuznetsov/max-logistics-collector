"""B4 explicit activation. store.json is the only authority for active path."""
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
import re
import math
import sqlite3
from . import managed, backup, backup_catalog as catalog, restore_candidate as preparation
from .descriptor_control import DescriptorV2, decode_control, transition
from .access import session_gate, AccessBusyError
from .private_files import private_directory, check_private, PrivateDirectoryError
from .storage.errors import StorageError

class ActivationError(StorageError):pass

@dataclass(frozen=True)
class ActivationResult:
    operation_id: str
    storage_id: str
    state: str
    generation: int
    cleanup_warning: bool = False


def _safe(operation):
    try:return operation()
    except (ActivationError,managed.ManagedCleanupError,backup.BackupTimeoutError,AccessBusyError):raise
    except (sqlite3.Error,OSError,ValueError,TypeError,KeyError,AttributeError,StorageError,managed.RegistrationError,PrivateDirectoryError):
        raise ActivationError('Activation refused or outcome uncertain; inspect operation status') from None


def _deadline(timeout):
    if isinstance(timeout,bool) or not isinstance(timeout,(int,float)) or not math.isfinite(timeout) or timeout<=0:
        raise ActivationError('Positive finite timeout required')
    return backup._Deadline(timeout)


def _digest(value):return catalog._hash(catalog._json(value))

def _hash_arg(value):
    if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value):raise ActivationError('Explicit READY hash required')


@contextmanager
def _maintenance(storage_id,profile_dir,timeout):
    catalog._uuid(storage_id)
    if isinstance(timeout,bool) or not isinstance(timeout,(int,float)) or not math.isfinite(timeout) or timeout<0:
        raise ActivationError('Finite nonnegative gate timeout required')
    root=managed._root(profile_dir)
    with ExitStack() as resources:
        resources.enter_context(session_gate(mode='maintenance',profile_dir=root,timeout=min(timeout,5.0)))
        current=managed._load_control(root)
        if current.storage_id!=storage_id:raise ActivationError('Storage identity mismatch')
        owner=managed.PendingManagedClose()
        owner._profile_root=root;owner._storage_id=storage_id;owner._control=current
        owner._resources=resources.pop_all()
        try:yield owner
        except BaseException as original:
            try:owner._complete(initial=True)
            except BaseException as cleanup:
                raise BaseExceptionGroup('Activation and cleanup failed',[original,cleanup]) from None
            raise
        else:owner._complete(initial=True)


def _operation_folder(owner,operation_id,*,create=False):
    catalog._uuid(operation_id)
    path=owner._profile_root
    for name in ('activation-operations',owner._storage_id):
        path=path/name
        if create:private_directory(path)
        else:check_private(path)
    return path/operation_id


def _load_intent(owner,operation_id):
    path=_operation_folder(owner,operation_id);check_private(path)
    intent,_=catalog._load(path/'intent.json')
    if (not isinstance(intent,dict) or set(intent)!={'format','storage_id','transition'} or
        type(intent['format']) is not int or intent['format']!=1 or intent['storage_id']!=owner._storage_id):
        raise ActivationError('Invalid activation intent')
    transition(intent['transition'])
    if intent['transition']['operation_id']!=operation_id:raise ActivationError('Operation identity mismatch')
    return intent


def _pending(expected,switch):
    return DescriptorV2(2,expected.storage_id,expected.generation+1,'switch_pending',managed.POLICY,
                        expected.active,switch,getattr(expected,'activation',None))


def _finished(pending,outcome):
    switch=pending.switch
    active=switch['candidate'] if outcome=='activated' else switch['previous']
    last={**switch,'outcome':outcome,'completed_generation':pending.generation+1}
    return DescriptorV2(2,pending.storage_id,pending.generation+1,'active',managed.POLICY,
                        managed.FileReference(**active),None,last)


def _publish(owner,descriptor,previous):
    managed._publish(owner._profile_root,descriptor,previous=previous)
    confirmed=managed._load_control(owner._profile_root)
    if catalog._json(asdict(confirmed))!=catalog._json(asdict(descriptor)):
        raise ActivationError('Descriptor publication unconfirmed')
    owner._control=confirmed


def _state(current,switch):
    if current.phase=='switch_pending':
        if catalog._json(current.switch)!=catalog._json(switch):raise ActivationError('Different pending operation')
        return 'pending'
    last=getattr(current,'activation',None)
    if last is not None and last['operation_id']==switch['operation_id']:
        expected={**switch,'outcome':last['outcome'],'completed_generation':switch['expected_generation']+2}
        if catalog._json(last)!=catalog._json(expected):raise ActivationError('Contradictory activation receipt')
        return 'active' if last['outcome']=='activated' else 'cancelled'
    if _digest(asdict(current))==switch['expected_sha256']:return 'not_started'
    return 'not_current'


def _validate_ready(owner,attempt_id,ready_sha256,operation_id,deadline):
    catalog._uuid(attempt_id);_hash_arg(ready_sha256)
    folder=owner._profile_root/'restore-candidates'/owner._storage_id/attempt_id
    for path in (folder.parent.parent,folder.parent,folder):check_private(path)
    if preparation._exists(folder/'released.json'):raise ActivationError('Released candidate is not eligible')
    report,raw=catalog._load(folder/'ready.json');request,_=catalog._load(folder/'request.json')
    if catalog._hash(raw)!=ready_sha256 or not isinstance(report,dict) or report.get('state')!='READY':
        raise ActivationError('Expected registered READY required')
    if request.get('mode')!='registered' or request.get('confirm_data_loss') is not True:
        raise ActivationError('Registered rollback consent required')
    selection=preparation.BackupSelection(**request['selection'])
    if selection.expected_descriptor is None:raise ActivationError('IMPORT_READY cannot be activated')
    expected=decode_control(catalog._json(selection.expected_descriptor))
    if expected.phase!='active' or expected.storage_id!=owner._storage_id:raise ActivationError('Invalid expected registration')
    owner._descriptor=expected
    session=preparation.RestorePreparation(owner);owner._view=session
    canonical=session._request(selection,attempt_id)
    if catalog._json(request)!=catalog._json(canonical):raise ActivationError('READY request mismatch')
    _,manifest=session._check_selected(selection,request,deadline,pinned=True)
    reference,size,digest,data_hash=session._validate_candidate(folder,manifest,deadline)
    if catalog._json(report)!=catalog._json(session._ready_report(request,reference,size,digest,data_hash,manifest['schema_version'])):
        raise ActivationError('READY no longer matches candidate')
    switch={'operation_id':operation_id,'attempt_id':attempt_id,'backup_id':selection.backup_id,
            'ready_sha256':ready_sha256,'request_sha256':_digest(request),
            'expected_sha256':_digest(asdict(expected)),'expected_generation':expected.generation,
            'previous':asdict(expected.active),'candidate':reference}
    transition(switch);deadline.check()
    return expected,switch


def _cleanup(owner,switch,outcome,deadline=None):
    """Post-commit only. No SQLite or original source access; retain on error."""
    try:
        marker=_operation_folder(owner,switch['operation_id'])/'cleanup.json'
        receipt={'format':1,'transition_sha256':_digest(switch),'outcome':outcome}
        if preparation._exists(marker):
            saved,_=catalog._load(marker)
            if catalog._json(saved)!=catalog._json(receipt):raise ActivationError('Invalid cleanup receipt')
            return False  # completed once; never touch a later operation's pin
        if deadline is not None:deadline.check()
        folder=owner._profile_root/'restore-candidates'/owner._storage_id/switch['attempt_id']
        check_private(folder)
        request,_=catalog._load(folder/'request.json')
        if (_digest(request)!=switch['request_sha256'] or request.get('attempt_id')!=switch['attempt_id'] or
            request.get('origin_storage_id')!=owner._storage_id or request.get('mode')!='registered'):
            raise ActivationError('Cleanup request mismatch')
        released=folder/'released.json'
        if preparation._exists(released):
            value,_=catalog._load(released)
            if catalog._json(value)!=catalog._json(request):raise ActivationError('Foreign release marker')
        else:catalog._write(released,request)
        root=owner._profile_root/'backups';check_private(root)
        root=root/owner._storage_id;check_private(root)
        selected=root/switch['backup_id'];check_private(selected)
        pin=selected/'restore.pin'
        if deadline is not None:deadline.check()
        if preparation._exists(pin):
            value,_=catalog._load(pin)
            if catalog._json(value)!=catalog._json(request):raise ActivationError('Foreign pin retained')
            pin.unlink()
        if deadline is not None:deadline.check()
        catalog._write(marker,receipt)
        return False
    except (OSError,ValueError,TypeError,KeyError,StorageError,PrivateDirectoryError):return True


def _result(owner,switch,state,*,cleanup=False,deadline=None):
    warning=False
    if state in ('active','cancelled'):
        if cleanup:warning=_cleanup(owner,switch,'activated' if state=='active' else 'cancelled',deadline)
        else:
            try:
                marker,_=catalog._load(_operation_folder(owner,switch['operation_id'])/'cleanup.json')
                expected={'format':1,'transition_sha256':_digest(switch),'outcome':'activated' if state=='active' else 'cancelled'}
                warning=catalog._json(marker)!=catalog._json(expected)
            except (OSError,ValueError,TypeError,StorageError,PrivateDirectoryError):warning=True
    return ActivationResult(switch['operation_id'],owner._storage_id,state,owner._control.generation,warning)


def activate_candidate(storage_id,attempt_id,operation_id,ready_sha256,*,confirm_restore=False,
                       confirm_format_migration=False,profile_dir=None,timeout=30.0):
    """Start exactly one operation. A pending retry reports pending, never auto-completes."""
    def operation():
        if confirm_restore is not True:raise ActivationError('Explicit operation confirmation required')
        catalog._uuid(operation_id);catalog._uuid(attempt_id);_hash_arg(ready_sha256)
        deadline=_deadline(timeout)
        with _maintenance(storage_id,profile_dir,timeout) as owner:
            path=_operation_folder(owner,operation_id,create=True)
            existing=None
            if preparation._exists(path):
                existing=_load_intent(owner,operation_id)['transition']
                if (existing['attempt_id'],existing['ready_sha256'])!=(attempt_id,ready_sha256):
                    raise ActivationError('Operation parameters conflict')
                state=_state(owner._control,existing)
                if state in ('active','cancelled'):return _result(owner,existing,state,cleanup=True,deadline=deadline)
                if state=='pending':return _result(owner,existing,state)
                if state!='not_started':raise ActivationError('Operation superseded; no switch performed')
            if owner._control.phase!='active':raise ActivationError('Pending operation requires explicit complete/cancel')
            expected,switch=_validate_ready(owner,attempt_id,ready_sha256,operation_id,deadline)
            if catalog._json(asdict(owner._control))!=catalog._json(asdict(expected)):
                raise ActivationError('Stale expected descriptor')
            if expected.format==1 and confirm_format_migration is not True:
                raise ActivationError('Explicit format 1 to 2 migration confirmation required')
            if existing is not None and catalog._json(existing)!=catalog._json(switch):
                raise ActivationError('Operation intent changed')
            if existing is None:
                private_directory(path,exclusive=True)
                catalog._write(path/'intent.json',{'format':1,'storage_id':storage_id,'transition':switch})
            deadline.check();pending=_pending(expected,switch)
            _publish(owner,pending,owner._control)
            # Independent revalidation with every SQLite connection closed before active.
            expected2,switch2=_validate_ready(owner,attempt_id,ready_sha256,operation_id,deadline)
            if catalog._json(switch2)!=catalog._json(switch) or asdict(_pending(expected2,switch))!=asdict(owner._control):
                raise ActivationError('Pending context changed')
            deadline.check();_publish(owner,_finished(owner._control,'activated'),owner._control)
            return _result(owner,switch,'active',cleanup=True,deadline=deadline)
    return _safe(operation)


def complete_activation(storage_id,operation_id,*,confirm_restore=False,profile_dir=None,timeout=30.0):
    def operation():
        if confirm_restore is not True:raise ActivationError('Explicit completion confirmation required')
        deadline=_deadline(timeout)
        with _maintenance(storage_id,profile_dir,timeout) as owner:
            switch=_load_intent(owner,operation_id)['transition'];state=_state(owner._control,switch)
            if state in ('active','cancelled'):return _result(owner,switch,state,cleanup=True,deadline=deadline)
            if state!='pending':raise ActivationError('No matching pending activation')
            expected,checked=_validate_ready(owner,switch['attempt_id'],switch['ready_sha256'],operation_id,deadline)
            if catalog._json(checked)!=catalog._json(switch) or asdict(_pending(expected,switch))!=asdict(owner._control):
                raise ActivationError('Pending context changed')
            deadline.check();_publish(owner,_finished(owner._control,'activated'),owner._control)
            return _result(owner,switch,'active',cleanup=True,deadline=deadline)
    return _safe(operation)


def cancel_activation(storage_id,operation_id,*,confirm_cancel=False,profile_dir=None,timeout=30.0):
    def operation():
        if confirm_cancel is not True:raise ActivationError('Explicit cancellation confirmation required')
        deadline=_deadline(timeout)
        with _maintenance(storage_id,profile_dir,timeout) as owner:
            switch=_load_intent(owner,operation_id)['transition'];state=_state(owner._control,switch)
            if state=='active':raise ActivationError('Committed activation cannot be cancelled')
            if state=='cancelled':return _result(owner,switch,state,cleanup=True,deadline=deadline)
            if state!='pending':raise ActivationError('No matching pending activation')
            deadline.check();_publish(owner,_finished(owner._control,'cancelled'),owner._control)
            return _result(owner,switch,'cancelled',cleanup=True,deadline=deadline)
    return _safe(operation)


def activation_status(storage_id,operation_id,*,profile_dir=None,timeout=5.0):
    """Read authoritative control and bound intent; no SQLite, cleanup or fallback."""
    def operation():
        with _maintenance(storage_id,profile_dir,timeout) as owner:
            switch=_load_intent(owner,operation_id)['transition']
            return _result(owner,switch,_state(owner._control,switch))
    return _safe(operation)
