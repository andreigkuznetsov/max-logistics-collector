"""Approved assets remain byte-for-byte identical; source archive is not needed."""
from hashlib import sha256
import json,struct
from max_logistics_collector.app_identity import resource_bytes


def test_approved_png_ico_integrity_and_multisize_frames():
    inventory=json.loads(resource_bytes('data/identity/provenance.json'))
    assert inventory['source_archive']=='loading-quality-logo-final.zip'
    for name,row in inventory['files'].items():
        raw=resource_bytes('data/identity/'+name)
        assert len(raw)==row['bytes'] and sha256(raw).hexdigest()==row['sha256']
        if name.endswith('.png'):
            assert raw.startswith(b'\x89PNG\r\n\x1a\n')
            assert struct.unpack_from('>II',raw,16)==(row['width'],row['height'])
            assert raw[25]==row['png_color_type']
            # The approved 16px image is indexed PNG with tRNS, not RGBA.
            # Preserve the supplied bytes instead of converting its palette.
            if raw[25]==3:
                offset=8;chunks=[]
                while offset<len(raw):
                    length=struct.unpack_from('>I',raw,offset)[0]
                    chunks.append(raw[offset+4:offset+8]);offset+=length+12
                assert b'tRNS' in chunks
            else:assert raw[25]==6
        else:
            reserved,kind,count=struct.unpack_from('<HHH',raw)
            assert (reserved,kind)==(0,1) and count>=4
            sizes={(raw[6+i*16] or 256,raw[7+i*16] or 256) for i in range(count)}
            assert {(16,16),(32,32),(48,48),(256,256)}<=sizes
