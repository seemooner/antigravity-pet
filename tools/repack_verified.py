"""Repack a local ZIP with Deflate and verify every extracted file byte for byte."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
from zipfile import ZIP_DEFLATED, ZipFile

def inventory(archive):
    result = {}
    for entry in archive.infolist():
        if entry.filename in result:
            raise ValueError("Duplicate ZIP entry")
        with archive.open(entry) as stream:
            result[entry.filename] = hashlib.file_digest(stream, "sha256").digest()
    return result

def repack(source, output):
    with ZipFile(source) as original:
        expected = inventory(original)
        with ZipFile(output, "x", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for entry in original.infolist():
                with original.open(entry) as src, archive.open(entry.filename, "w") as dst:
                    shutil.copyfileobj(src,dst,1024*1024)
    with ZipFile(output) as checked:
        if inventory(checked) != expected:
            raise ValueError("Changed package contents")
    with output.open("rb") as stream:
        digest=hashlib.file_digest(stream,"sha256").hexdigest()
    return dict(entries=len(expected),original_bytes=source.stat().st_size,
                compressed_bytes=output.stat().st_size,sha256=digest)

if __name__ == "__main__":
    print(json.dumps(repack(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
