"""Append-only diagnostic admissions. Inspect never writes or resets a marker."""
from contextlib import contextmanager
from datetime import UTC,datetime
from hashlib import sha256
from pathlib import Path
import json,re

from .access import session_gate
from .private_files import private_directory,check_private

MAX_TOTAL=4
LIMIT_STOPS={'time_limit','scroll_limit','copy_limit','unique_limit','cancelled','AuthRequired','manual_auth_required'}


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    path=Path(path)
    if path.is_symlink() or path.is_junction():raise ValueError('attempt_link')
    check_private(path)
    value=json.loads(path.read_text(encoding='utf8'))
    if not isinstance(value,dict):raise ValueError('attempt_object_required')
    return value


def _result(path):
    value=read(path)
    if value.get('coverage')!='unknown' or value.get('checked')!=[] or not isinstance(value.get('status'),str):
        raise ValueError('attempt_result_invalid')
    return value


def _state(root):
    policy=read(root/'attempt-policy.json') if (root/'attempt-policy.json').exists() else dict(format=1,total_limit=1)
    limit=policy.get('total_limit')
    directed=(policy.get('format')==2 and limit is None and policy.get('mode')=='directed_recovery'
              and isinstance(policy.get('user_instruction'),str) and bool(policy['user_instruction'].strip()))
    if not directed and (policy.get('format')!=1 or type(limit) is not int or not 1<=limit<=MAX_TOTAL):
        raise ValueError('attempt_policy_invalid')
    marker=root/'live-attempt.json';entries={}
    if 'legacy' in policy and (not isinstance(policy['legacy'],dict) or not marker.exists()):
        raise ValueError('legacy_materials_missing')
    if marker.exists():
        old=read(marker)
        if not isinstance(old.get('started'),str) or not re.fullmatch('[0-9a-f]{40}',old.get('source_commit','')):
            raise ValueError('legacy_marker_invalid')
        path=root/'attempts/live-01/result.json'
        result=_result(path) if path.exists() else None
        pin=policy.get('legacy')
        if (directed or limit>1) and (not pin or pin.get('marker_sha256')!=digest(marker) or not path.exists() or
                pin.get('result_sha256')!=digest(path)):
            raise ValueError('legacy_attempt_not_pinned')
        entries[1]=dict(name='live-01',number=1,source_commit=old['source_commit'],
            state='completed_legacy' if result else 'registered_without_completion',result=result)
    records=root/'attempt-records'
    if records.exists():
        check_private(records)
        for path in records.iterdir():
            match=re.fullmatch(r'live-(\d{2,})\.json',path.name)
            if not match:raise ValueError('attempt_record_name')
            number=int(match[1]);record=read(path)
            if number in entries or record.get('number')!=number or not re.fullmatch('[0-9a-f]{40}',record.get('source_commit','')):
                raise ValueError('attempt_record_invalid')
            directory=root/'attempts'/f'live-{number:02}'
            completion=directory/'completion.json';result=None
            if completion.exists():
                finished=read(completion)
                if finished.get('source_commit')!=record['source_commit'] or finished.get('result_sha256')!=digest(directory/'result.json'):
                    raise ValueError('attempt_completion_invalid')
                result=_result(directory/'result.json')
            entries[number]=dict(name=directory.name,number=number,source_commit=record['source_commit'],
                state='completed' if result else 'registered_without_completion',result=result)
    ordered=[entries[n] for n in sorted(entries)]
    if sorted(entries)!=list(range(1,len(entries)+1)) or limit is not None and len(entries)>limit:
        raise ValueError('attempt_sequence_invalid')
    directories={p.name for p in (root/'attempts').iterdir()}
    if directories!={v['name'] for v in ordered}:raise ValueError('attempt_directory_mismatch')
    for entry in ordered:check_private(root/'attempts'/entry['name'])
    return dict(state='valid',live_started=bool(ordered),attempts_registered=len(ordered),
        allowed_total=limit,remaining=None if directed else limit-len(ordered),attempts=ordered,
        repeat_policy='directed_recovery' if directed else 'finite')


def attempt_state(root,*,strict=False):
    root=Path(root)
    try:return _state(root)
    except (ValueError,KeyError,TypeError,OSError) as error:
        if strict:raise ValueError('attempt_state_requires_inspection') from error
        # Damaged state is never reported as an unused/ready stand.
        observed=((root/'live-attempt.json').exists() or (root/'attempt-records').exists() or
                  ((root/'attempts').exists() and any((root/'attempts').iterdir())))
        return dict(state='invalid',live_started=True if observed else None,attempts_registered=None,remaining=None,
                    attempts=[],inspection_required=True,error_type=type(error).__name__)


def _permit(root,number,source_commit,previous):
    policy=read(root/'attempt-policy.json')
    directed=policy.get('format')==2 and policy.get('mode')=='directed_recovery'
    path=root/'attempt-permits'/f'live-{number:02}.json';permit=read(path)
    if (permit.get('format')!=1 or permit.get('number')!=number or permit.get('source_commit')!=source_commit or
            permit.get('restart_from_chat_entry') is not True or
            any(not isinstance(permit.get(k),str) or not permit[k].strip() for k in ('diagnosis','verified_fix'))):
        raise ValueError('attempt_permit_invalid')
    previous_path=root/'attempts'/previous['name']/'result.json'
    if permit.get('previous_result_sha256')!=digest(previous_path):raise ValueError('attempt_previous_changed')
    reason=previous['result'].get('stop_reason')
    if directed and reason in ('cancelled','AuthRequired','manual_auth_required'):
        raise ValueError('attempt_operator_participation_required')
    if not directed and reason in LIMIT_STOPS:
        renewed=permit.get('time_limit_authorization',{})
        if (not isinstance(renewed,dict) or previous['result'].get('stop_reason')!='time_limit' or number not in (3,4) or
                renewed.get('attempt_number')!=number or renewed.get('source_commit')!=source_commit or
                renewed.get('previous_result_sha256')!=digest(previous_path) or
                renewed.get('restart_from_chat_entry') is not True or
                not isinstance(renewed.get('user_instruction'),str) or not renewed['user_instruction'].strip()):
            raise ValueError('attempt_cannot_continue_after_limit_or_cancel')
    if number>=3 and not directed and previous['source_commit']==source_commit:
        raise ValueError('attempt_requires_verified_new_fix')
    if directed:
        experiment=permit.get('experiment')
        for n in range(2,number):
            record=read(root/'attempt-records'/f'live-{n:02}.json')
            if record['source_commit']!=source_commit:continue
            if (not isinstance(experiment,dict) or not isinstance(experiment.get('hypothesis'),str)
                    or not experiment['hypothesis'].strip() or not isinstance(experiment.get('changed_conditions'),dict)
                    or not experiment['changed_conditions']):raise ValueError('attempt_requires_verified_new_fix')
            old_path=root/'attempt-permits'/f'live-{n:02}.json'
            old=read(old_path)
            if digest(old_path)!=record.get('permit_sha256'):raise ValueError('attempt_history_permit_changed')
            if old.get('experiment')==experiment:raise ValueError('attempt_requires_verified_new_fix')
    proofs=permit.get('proofs')
    if not isinstance(proofs,list) or len(proofs)<2:raise ValueError('attempt_proofs_required')
    for proof in proofs:
        target=root/proof['path']
        if not target.resolve().is_relative_to(root) or target.is_symlink() or target.is_junction():
            raise ValueError('attempt_proof_outside_stand')
        check_private(target)
        if digest(target)!=proof['sha256']:raise ValueError('attempt_proof_changed')
    return digest(path)


@contextmanager
def registered_attempt(root,source_commit):
    root=Path(root)
    # Held for registration AND the complete worker lifetime, across processes.
    with session_gate(profile_dir=root,mode='maintenance',timeout=0):
        state=attempt_state(root,strict=True)
        if state['remaining'] is not None and not state['remaining']:raise ValueError('attempt_limit')
        if any(v['state']=='registered_without_completion' for v in state['attempts']):
            raise ValueError('attempt_unfinished_requires_inspection')
        number=state['attempts_registered']+1;permit_hash=None
        if number>1:permit_hash=_permit(root,number,source_commit,state['attempts'][-1])
        records=root/'attempt-records';private_directory(records)
        record=dict(number=number,source_commit=source_commit,started=datetime.now(UTC).isoformat(),permit_sha256=permit_hash)
        with (records/f'live-{number:02}.json').open('x',encoding='utf8') as stream:
            json.dump(record,stream);stream.flush()
            import os
            os.fsync(stream.fileno())
        attempt=root/'attempts'/f'live-{number:02}';private_directory(attempt,exclusive=True)
        yield attempt


def finish_attempt(attempt,source_commit):
    from .refresh_diagnostic import write_json
    attempt=Path(attempt);result=_result(attempt/'result.json')
    if result.get('worker_reaped') is False:raise ValueError('worker_cleanup_unconfirmed')
    write_json(attempt/'completion.json',dict(source_commit=source_commit,result_sha256=digest(attempt/'result.json')))
