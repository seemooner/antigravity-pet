"""Compare byte-exact, independently decodable frames without modifying the pack."""
from pathlib import Path
import ctypes as c
from io import BytesIO
from time import perf_counter_ns
from math import ceil
import json
import sys

from PIL import Image
from lz4 import block
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack

def compare(pack, dll):
    lib = c.CDLL(str(dll.resolve()))
    for f in (lib.ZSTD_compress, lib.ZSTD_decompress, lib.ZSTD_compressBound):
        f.restype = c.c_size_t
    ptr, size = c.c_void_p, c.c_size_t
    lib.ZSTD_compressBound.argtypes = [size]
    lib.ZSTD_compress.argtypes = [ptr,size,ptr,size,c.c_int]
    lib.ZSTD_decompress.argtypes = [ptr,size,ptr,size]
    results = {key: [] for key in ('LZ4','Zstd3','WebP')}
    def check(key, data, decode):
        start = perf_counter_ns()
        decoded = decode()
        elapsed = (perf_counter_ns()-start)/1e6
        if decoded != raw:
            raise ValueError(f"{key} pixel mismatch {name} {i}")
        results[key].append((len(data),elapsed))
    with pack.path.open("rb") as stream:
        for name,track in pack.tracks.items():
            for i in sorted({0,len(track.frames)//2,len(track.frames)-1}):
                pos,count,x,y,w,h,duration=track.frames[i]
                raw = pack.decode(name,i)
                if not raw:
                    continue
                stream.seek(pos)
                data = stream.read(count)
                check('LZ4',data,lambda: block.decompress(data,uncompressed_size=len(raw)))
                buf=c.create_string_buffer(lib.ZSTD_compressBound(len(raw)))
                n=lib.ZSTD_compress(buf,len(buf),raw,len(raw),3)
                if n>len(buf): raise ValueError("Zstd compression failed")
                data=buf.raw[:n]
                def unpack():
                    dest=c.create_string_buffer(len(raw))
                    if lib.ZSTD_decompress(dest,len(dest),data,len(data))!=len(raw):
                        raise ValueError("Zstd decompression failed")
                    return dest.raw
                check('Zstd3',data,unpack)
                out=BytesIO()
                Image.frombytes("RGBA",(w,h),raw).save(out,"WEBP",lossless=True,exact=True,method=4)
                data=out.getvalue()
                check('WebP',data,lambda: Image.open(BytesIO(data)).convert("RGBA").tobytes())
    return {key:dict(samples=len(rows),bytes=sum(n for n,t in rows),
                     p95_ms=round(sorted(t for n,t in rows)[ceil(.95*len(rows))-1],4))
            for key,rows in results.items()}

if __name__=="__main__":
    print(json.dumps(compare(MotionPack(sys.argv[1]),Path(sys.argv[2])),indent=2))
