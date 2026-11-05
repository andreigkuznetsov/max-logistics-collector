"""Descriptor format 2. Format 1 remains readable without implicit migration."""
from dataclasses import dataclass, asdict
import json
import re
from pathlib import Path
from uuid import UUID
from . import managed

@dataclass(frozen=True)
class DescriptorV2(managed.Descriptor):
    switch: dict | None = None
    activation: dict | None = None

_FIELDS={'operation_id','attempt_id','backup_id','ready_sha256','request_sha256',
         'expected_sha256','expected_generation','previous','candidate'}

def transition(value):
    if not isinstance(value,dict) or set(value)!=_FIELDS:raise ValueError('transition keys')
    for name in ('operation_id','attempt_id','backup_id'):
        if not isinstance(value[name],str) or str(UUID(value[name]))!=value[name]:raise ValueError('UUID')
    for name in ('ready_sha256','request_sha256','expected_sha256'):
        if not isinstance(value[name],str) or not re.fullmatch('[0-9a-f]{64}',value[name]):raise ValueError('hash')
    if type(value['expected_generation']) is not int or value['expected_generation']<1:raise ValueError('generation')
    for name in ('previous','candidate'):reference(value[name])
    identity=lambda ref:(ref['volume_serial'],ref['file_id'])
    if identity(value['previous'])==identity(value['candidate']):raise ValueError('same physical file')
    return value


def reference(value):
    shadow={'format':1,'storage_id':'00000000-0000-0000-0000-000000000000','generation':1,
            'phase':'active','profile':managed.POLICY,'active':value,'switch':None}
    result=managed._decode(json.dumps(shadow).encode()).active
    if ':' in result.path[2:] or '..' in Path(result.path).parts or str(Path(result.path))!=result.path:
        raise ValueError('noncanonical reference')
    return result


def receipt(value):
    if not isinstance(value,dict) or set(value)!=_FIELDS|{'outcome','completed_generation'}:raise ValueError('receipt')
    base={k:v for k,v in value.items() if k in _FIELDS};transition(base)
    if (value['outcome'] not in ('activated','cancelled') or
        type(value['completed_generation']) is not int or value['completed_generation']!=base['expected_generation']+2):
        raise ValueError('receipt outcome')
    return value


def decode_control(raw):
    try:
        if len(raw)>65536:raise ValueError('too large')
        data=json.loads(raw.decode('utf-8'),object_pairs_hook=managed._unique_object)
        if isinstance(data,dict) and type(data.get('format')) is int and data['format']==1:
            return managed._decode(raw)
        if not isinstance(data,dict) or set(data)!={'format','storage_id','generation','phase','profile','active','switch','activation'}:
            raise ValueError('descriptor keys')
        if type(data['format']) is not int or data['format']!=2:raise ValueError('format')
        shadow={k:v for k,v in data.items() if k!='activation'}
        shadow.update(format=1,phase='active',switch=None)
        base=managed._decode(json.dumps(shadow).encode())
        reference(data['active'])
        last=data['activation']
        if last is not None:
            receipt(last)
            expected=last['candidate'] if last['outcome']=='activated' else last['previous']
            if data['active']!=expected:raise ValueError('receipt active mismatch')
        if data['phase']=='switch_pending':
            switch=transition(data['switch'])
            if base.generation!=switch['expected_generation']+1 or data['active']!=switch['previous']:
                raise ValueError('pending mismatch')
            if last is not None and last['completed_generation']>switch['expected_generation']:raise ValueError('prior receipt')
        elif data['phase']=='active':
            if data['switch'] is not None:raise ValueError('active switch')
            if last is not None and last['completed_generation']!=base.generation:raise ValueError('active generation')
        else:raise ValueError('phase')
        return DescriptorV2(**{**data,'active':base.active})
    except (ValueError,TypeError,KeyError,AttributeError,UnicodeError,RecursionError) as exc:
        raise managed.RegistrationError('Invalid, unsupported or ambiguous control descriptor') from exc
