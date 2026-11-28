def unpack_lz4_block(data, limit):
    result=bytearray()
    pos=0
    def length(value):
        nonlocal pos
        if value==15:
            while True:
                n=data[pos]
                pos+=1
                value+=n
                if n!=255:
                    break
        return value
    while pos<len(data):
        tag=data[pos]
        pos+=1
        literal=length(tag>>4)
        if pos+literal>len(data) or len(result)+literal>limit:
            raise ValueError('literal bound')
        result.extend(data[pos:pos+literal])
        pos+=literal
        if pos==len(data):
            return bytes(result)
        distance=data[pos] | data[pos+1]<<8
        pos+=2
        if not 0<distance<=len(result):
            raise ValueError('invalid offset')
        count=4+length(tag&15)
        if len(result)+count>limit:
            raise ValueError('output bound')
        seed=bytes(result[-distance:])
        result.extend((seed*((count+distance-1)//distance))[:count])
    raise ValueError('empty block')
