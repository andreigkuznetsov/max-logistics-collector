import struct
LIMIT=512*1024

def msgpack(data, Binary, *, binary_keys=False):
    """Decode only generic MessagePack values. No extension callbacks or construction."""
    key_types = (str, int, Binary) if binary_keys else (str, int)
    view = memoryview(data)
    pos = 0
    nodes = 0
    def take(n):
        nonlocal pos
        if n > LIMIT or pos + n > len(view):
            raise ValueError('length')
        chunk = view[pos:pos+n]
        pos += n
        return chunk
    def number(n, signed=False):
        return int.from_bytes(take(n), 'big', signed=signed)
    def value(depth=0):
        nonlocal nodes
        nodes += 1
        if depth > 24 or nodes > 18000:
            raise ValueError('budget')
        c = number(1)
        if c < 128:
            return c
        if c >= 224:
            return c - 256
        if 160 <= c < 192:
            return bytes(take(c & 31)).decode('utf-8')
        if c in (0xc0, 0xc2, 0xc3):
            return {0xc0:None, 0xc2:False, 0xc3:True}[c]
        if 0xcc <= c <= 0xcf:
            return number(1 << (c-0xcc))
        if 0xd0 <= c <= 0xd3:
            return number(1 << (c-0xd0), True)
        if c in (0xca,0xcb):
            return struct.unpack('>f' if c==0xca else '>d',take(4 if c==0xca else 8))[0]
        if c in (0xd9,0xda,0xdb):
            return bytes(take(number(1 << (c-0xd9)))).decode('utf-8')
        if c in (0xc4,0xc5,0xc6):
            return Binary(bytes(take(number(1 << (c-0xc4)))))
        if c in (0xc7,0xc8,0xc9) or 0xd4<=c<=0xd8:
            size=number(1 << (c-0xc7)) if c<=0xc9 else 1 << (c-0xd4)
            kind=number(1,signed=True)
            return Binary(bytes(take(size)),kind)
        if 0x80<=c<=0x9f or 0xdc<=c<=0xdf:
            is_map=c<0x90 or c>=0xde
            size=c & 15 if c<0xa0 else number(2 if c%2==0 else 4)
            if size>7000:
                raise ValueError('container')
            if not is_map:
                return [value(depth+1) for _ in range(size)]
            result={}
            for _ in range(size):
                k=value(depth+1)
                v=value(depth+1)
                if type(k) not in key_types or k in result:
                    raise ValueError('invalid_or_duplicate_map_key')
                result[k]=v
            return result
        raise ValueError('unsupported')
    result=value()
    if pos!=len(view) or not isinstance(result,(list,dict)):
        raise ValueError('not an entire container')
    return result
