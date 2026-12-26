"""Derive cold-start ABI bounds from the audited same-device Bionic ELF, not the record sizes."""
from hashlib import sha256
import io
import re
import struct
import tarfile

RUNTIME = '0a2e95175bb8e35882a06cdee240d05c66d70053659e3233f3c33598b8c31d02'
TSA = 'ecbf1bc9f1d743361f5636f4d8eb13ce53d09c99bdd0afadeaf5fc2b7d857528'
CONFIG = '9483a5b3386c373ed7b4cf35ad281b4e030120bac9f5ec56e2d2a507f8bc0edf'


def checked(data, digest):
    if sha256(data).hexdigest()!=digest:
        raise ValueError('not the audited .262 B input: '+digest)
    return data


def parse(s):
    checked(s,TSA)
    shoff = struct.unpack_from('<Q',s,40)[0]
    sections = [struct.unpack_from('<IIQQQQIIQQ',s,shoff+64*i)
                for i in range(struct.unpack_from('<H',s,60)[0])]
    dyn, = (h for h in sections if h[1]==11)
    st = sections[dyn[6]][4]
    symbols = []
    for at in range(dyn[4], dyn[4]+dyn[5], dyn[9]):
        n,kind,_,index,va,size = struct.unpack_from('<IBBHQQ',s,at)
        name = s[st+n:s.index(b'\0',st+n)].decode()
        symbols.append((name, va, size, index, kind & 15))
    _,base,length,index,_ = next(x for x in symbols if x[0]=='gpstCfg')
    section = sections[index]
    off = section[4]+base-section[3]
    references = {}
    for h in sections:
        if h[1]!=4: continue
        for at in range(h[4], h[4]+h[5], h[9]):
            addr,reloc,addend = struct.unpack_from('<QQq',s,at)
            if base<=addr<base+length:
                if (reloc&0xffffffff)!=257 or addend or addr in references:
                    raise ValueError('not a direct data reference')
                references[addr]=symbols[reloc>>32]
    rows=[]
    for i in range(0,length,12):
        tag,clear,reserved,ptr = struct.unpack_from('<BBHQ',s,off+i)
        symbol,va,size,_,kind = references.get(base+i+4,('-',0,0,0,0))
        if reserved or ptr or bool(clear)!=bool(size) or (size and kind!=1) or size>255:
            raise ValueError('unsupported TSA entry '+hex(tag))
        rows.append((tag,clear,size,symbol))
    if len(rows)!=72 or len(set(r[0] for r in rows))!=72:
        raise ValueError('unexpected TSA configuration ABI')
    return rows


def inputs(blob):
    with tarfile.open(fileobj=io.BytesIO(checked(blob,RUNTIME)),mode='r:gz') as tar:
        read=lambda name: tar.extractfile('private-root/vendor/'+name).read()
        rows=parse(read('lib64/libgdix_tsa.so'))
        binary=read('firmware/goodix_config.bin')
        if bytes(int(x,16) for x in re.findall(rb'0x([0-9a-fA-F]{2})',read('firmware/goodix_config.cfgb')))!=binary:
            raise ValueError('text and binary differ')
        f=checked(binary[84:3420],CONFIG)
    blocks={};i=64
    for _ in range(f[61]):
        n,tag=f[i:i+2]
        if n<2 or i+n>len(f)-4 or tag in blocks:
            raise ValueError('invalid config record')
        blocks[tag]=(n,i);i+=n
    if i!=len(f)-4 or len(blocks)!=83 or f[58]&1:
        raise ValueError('not a full cold-start profile')
    return rows,blocks


def header(blob):
    rows,blocks=inputs(blob)
    return ''.join('{0x%02x,%d,%d,%d}, /* %s */\n'%(tag,clear,size,blocks.get(tag,(0,0))[0],name)
                   for tag,clear,size,name in rows).encode('ascii')
