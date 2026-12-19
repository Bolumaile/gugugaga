"""Optional, bounded PNG read cache; source frames remain authoritative."""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import uuid
import zipfile

PACK_NAME='_frames.zip'
MAX_BYTES=512*1024*1024
READ_BUFFER=2*1024*1024

def signature(directory,paths):
    names={p.name for p in paths}
    with os.scandir(directory) as entries:
        stats={e.name:e.stat() for e in entries if e.name in names}
    return [[p.name,stats[p.name].st_size,stats[p.name].st_mtime_ns] for p in paths]

@contextmanager
def frame_reader(directory,paths):
    """Stream one contiguous file; never retain the whole archive in memory."""
    with ExitStack() as resources:
        yield _open_reader(directory,paths,resources)


def _open_reader(directory,paths,resources):
    archive=None
    try:
        path=Path(directory)/PACK_NAME
        if path.is_file() and path.stat().st_size<=MAX_BYTES:
            # ZIP reads each member's header separately. Read neighbouring
            # frames together, especially on USB drives under concurrent load.
            stream=resources.enter_context(path.open('rb',buffering=READ_BUFFER))
            archive=resources.enter_context(zipfile.ZipFile(stream))
            info=archive.getinfo('manifest.json')
            if info.compress_type!=zipfile.ZIP_STORED or info.file_size>65536 or info.flag_bits&1:
                raise ValueError('Invalid cache manifest')
            manifest=json.loads(archive.read('manifest.json'))
            expected=signature(directory,paths)
            if manifest!=expected or len(archive.infolist())!=len(expected)+1:
                raise ValueError('Stale cache')
            if set(archive.namelist())!={'manifest.json',*(row[0] for row in expected)}:
                raise ValueError('Unexpected cache members')
            for name,size,_ in expected:
                info=archive.getinfo(name)
                if info.compress_type!=zipfile.ZIP_STORED or info.file_size!=size or info.flag_bits&1:
                    raise ValueError('Invalid cache member')
    except (OSError,ValueError,KeyError,zipfile.BadZipFile):
        resources.close()
        archive=None
    def read(path):
        if archive is not None:
            try:return archive.read(path.name)
            except (OSError,ValueError,KeyError,zipfile.BadZipFile):pass
        return path.read_bytes()
    return read

def build_pack(directory,paths):
    """Atomically build a reproducible acceleration cache, never alter PNGs."""
    directory=Path(directory);paths=list(paths)
    before=signature(directory,paths)
    if sum(row[1] for row in before)+65536>MAX_BYTES:
        return False
    target=directory/PACK_NAME
    stage=directory/(PACK_NAME+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with zipfile.ZipFile(stage,'w',compression=zipfile.ZIP_STORED) as archive:
            archive.writestr('manifest.json',json.dumps(before))
            for path in paths:archive.writestr(path.name,path.read_bytes())
        if signature(directory,paths)!=before:
            raise ValueError('Sequence changed while building its read cache')
        if stage.stat().st_size>MAX_BYTES:
            raise ValueError('Read cache exceeds its size bound')
        stage.replace(target)
    finally:
        if stage.exists():stage.unlink()
    return True
