import hashlib, io, json, tarfile
from pathlib import Path
runtime_sha='0a2e95175bb8e35882a06cdee240d05c66d70053659e3233f3c33598b8c31d02'
legacy_decoder_sha='42327d09cc8d65c019abddce1fa348a21b6fcfde415cba1dac5df6fc19169fcc'
region_decoder_sha='fcf21a9603437c8a813d357e38f1b00629db55c385f9e186e6b23f286018160e'
tsa_sha='ecbf1bc9f1d743361f5636f4d8eb13ce53d09c99bdd0afadeaf5fc2b7d857528'
cfg_sha='9483a5b3386c373ed7b4cf35ad281b4e030120bac9f5ec56e2d2a507f8bc0edf'

def sha(data): return hashlib.sha256(data).hexdigest()
def digest(path): return sha(path.read_bytes())
def require(ok,message):
    if not ok: raise RuntimeError(message)

def supports_native(decoder):
    digest = sha(decoder)
    require(digest in (legacy_decoder_sha, region_decoder_sha), 'Unknown Goodix decoder')
    return digest == region_decoder_sha


def unpack(work, blob, decoder):
    supports_native(decoder)
    require(sha(blob)==runtime_sha, 'different runtime')
    root=work/'private-root'
    work.chmod(0o755)
    with tarfile.open(fileobj=io.BytesIO(blob),mode='r:gz') as tar:
        index=json.load(tar.extractfile('private-root/manifest.json'))
        require(index['device']=='TB324ZC .262 B','wrong backup')
        for rel,info in index['files'].items():
            if rel.endswith(('.csv','.cfgb','libgdix_tsd.so')):continue
            member=tar.getmember('private-root/'+rel)
            require(member.isfile() and 0<member.size<3000000 and not rel.startswith('/') and '..' not in Path(rel).parts,'bad member')
            path=root/rel
            path.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
            data=tar.extractfile(member).read()
            require(sha(data)==info['sha256'],'different Bionic file')
            with path.open('xb') as f:f.write(data)
            path.chmod(0o555 if path.name=='linker64' else 0o444)
    for parent in root.rglob('*'):
        if parent.is_dir():parent.chmod(0o755)
    root.chmod(0o755)
    with (work/'helper').open('xb') as f:f.write(decoder)
    (work/'helper').chmod(0o555)
    require(digest(work/'helper')==sha(decoder),'decoder readback')
    require(digest(root/'vendor/lib64/libgdix_tsa.so')==tsa_sha and
            sha((root/'vendor/firmware/goodix_config.bin').read_bytes()[84:3420])==cfg_sha,'different panel input')
    return index['device']


def sandbox(work, native=False):
    lib='/work/private-root'
    libs=lib+'/apex/com.android.runtime/lib64/bionic:'+lib+'/system/lib64:'+lib+'/vendor/lib64'
    return ['/usr/bin/setpriv','--no-new-privs','/usr/bin/bwrap','--unshare-all','--die-with-parent','--new-session',
            '--uid','65534','--gid','65534','--cap-drop','ALL','--ro-bind',str(work),'/work','--proc','/proc',
            '--dev','/dev','--tmpfs','/tmp','--chdir','/work','--clearenv','--setenv','LD_LIBRARY_PATH',libs,
            '--',lib+'/apex/com.android.runtime/bin/linker64','/work/helper','-','native-stream' if native else 'stream']
