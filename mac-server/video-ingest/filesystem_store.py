"""Create-only, durable MP4 storage in a private persistent Docker volume."""
import hashlib
import os
from pathlib import Path
import shutil
import tempfile


def save_file(root, bucket, key, source, expected_sha256):
    root=Path(root).resolve()
    if not bucket or '/' in bucket or bucket in {'.','..'}:
        raise ValueError('invalid bucket')
    parts=key.split('/')
    if not key or any(p in {'','.','..'} for p in parts):
        raise ValueError('invalid object path')
    destination=(root/bucket/key).resolve()
    if not destination.is_relative_to(root): raise ValueError('object escapes storage')
    destination.parent.mkdir(parents=True,exist_ok=True)
    fd,temporary=tempfile.mkstemp(prefix='.pending-',dir=destination.parent)
    try:
        with os.fdopen(fd,'wb') as output, Path(source).open('rb') as input_file:
            shutil.copyfileobj(input_file,output)
            output.flush(); os.fsync(output.fileno())
        if hashlib.sha256(Path(temporary).read_bytes()).hexdigest()!=expected_sha256:
            raise ValueError('source content changed during storage')
        try:
            # Hard link is atomic and refuses to overwrite an existing object.
            os.link(temporary,destination)
        except FileExistsError:
            if hashlib.sha256(destination.read_bytes()).hexdigest()!=expected_sha256:
                raise ValueError('Existing recording object has different content')
        # Persist both the file entry and newly created directory hierarchy before
        # publishing a reference. Docker volume storage supplies POSIX semantics.
        directory=destination.parent
        while True:
            directory_fd=os.open(directory,os.O_RDONLY)
            try: os.fsync(directory_fd)
            finally: os.close(directory_fd)
            if directory==root: break
            directory=directory.parent
        return destination
    finally:
        Path(temporary).unlink(missing_ok=True)
