from dataclasses import dataclass
import json
from pathlib import Path
import sys

from .lz4_block import unpack_lz4_block


@dataclass(frozen=True)
class Binary:
    data: bytes
    extension: int | None = None

# The generic reader is reused through an isolated copy of its function in
# wire_read.py. It preserves regular bin and ext distinctly.
from .wire_read import msgpack

LIMIT = 512*1024

def frame(data, *, binary_keys=False):
    if not isinstance(data,bytes) or len(data)<10:
        return None,'unexpected_frame',None
    n=int.from_bytes(data[6:10],'big')
    head={'seq':int.from_bytes(data[2:4],'big'),'code':int.from_bytes(data[4:6],'big'),
          'flags':n>>24}
    if n & 0xffffff != len(data)-10:
        return head,'length_mismatch',None
    payload=data[10:]
    if len(payload)>LIMIT:
        return head,'input_limit',None
    if not payload:
        return head,'empty',None
    try:
        if head['flags']:
            payload=unpack_lz4_block(payload,LIMIT)
        return head,'lz4_msgpack' if head['flags'] else 'msgpack',msgpack(payload,Binary,binary_keys=binary_keys)
    except (ValueError,IndexError,RecursionError,UnicodeError,TypeError):
        return head,'decode_failed',None

def varint(data):
    if not data or len(data)>10 or data[-1]>=128 or any(x<128 for x in data[:-1]):
        return None
    return sum((x&127)<<(7*i) for i,x in enumerate(data))

def numbers(v):
    if type(v) is int:
        return {'integer':v}
    if type(v) is str and v.isascii() and v.lstrip('-').isdigit() and len(v)<30:
        return {'decimal':int(v)}
    if not isinstance(v,Binary):
        return {}
    data=v.data
    result={}
    for name, chunk in [('all',data),('without_first',data[1:]),('without_last',data[:-1])]:
        if not 1<=len(chunk)<=10:
            continue
        n=varint(chunk)
        if n is not None:
            result[name+'_uleb']=n
            result[name+'_zigzag']=(n>>1)^-(n&1)
        for order in ('little','big'):
            for signed in (False,True):
                result[f'{name}_{order}_{signed}']=int.from_bytes(chunk,order,signed=signed)
    # Standard MessagePack fixed-width integer, if the first byte declares it
    # and the following bytes fit the type exactly.
    types={0xcc:(1,False),0xcd:(2,False),0xce:(4,False),0xcf:(8,False),
           0xd0:(1,True),0xd1:(2,True),0xd2:(4,True),0xd3:(8,True)}
    if data and data[0] in types:
        size,signed=types[data[0]]
        if len(data)==size+1:
            result['nested_msgpack_integer']=int.from_bytes(data[1:],'big',signed=signed)
    return result

def representation(v):
    if isinstance(v,Binary):
        return {'wire_type':'bin' if v.extension is None else 'ext','type':v.extension,
                'bytes':len(v.data),'nested_msgpack_integer':'nested_msgpack_integer' in numbers(v)}
    return {'wire_type':type(v).__name__}

def same_value(v, key):
    return [k for k,n in numbers(v).items() if n==key]

def identity(v):
    if isinstance(v,Binary):
        return ('binary',v.extension,v.data.hex())
    if type(v) in (int,str):
        return (type(v).__name__,v)
    return None
