"""Offline provenance evidence, never an automatic legal clearance."""
from pathlib import Path
import hashlib
import json
import sys
from zipfile import ZipFile

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def audit(archive, originals, registry):
    actual = digest(archive)
    if actual != Path(str(archive)+".sha256").read_text("ascii").split()[0].lower():
        raise ValueError("ZIP digest mismatch")
    records = json.loads(registry.read_text("utf8"))["tracks"]
    by_hash = {row["sha256"]:row for row in records}
    with ZipFile(archive) as z:
        prefix="AntigravityPet/"
        index=json.loads(z.read(prefix+"assets/index.json"))
        manifest=json.loads(z.read(prefix+"build.json"))
        for name,expected in manifest["assets"].items():
            with z.open(prefix+"assets/"+name) as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=expected:
                    raise ValueError("Asset hash mismatch")
        rows=[]
        for track,item in index["tracks"].items():
            sha=item["source_sha256"]
            record=by_hash[sha]
            path=originals/record["file"]
            rows.append(dict(track=track,source=record["file"],sha256=sha,
                             original_matches=path.is_file() and digest(path)==sha,
                             frames=len(item["frames"]),registered_frames=record["frames"],
                             distribution=record["distribution"]))
        if len({x["sha256"] for x in rows})!=len(records) or len(rows)!=len(records):
            raise ValueError("Source registry is not one-to-one")
        return dict(zip_sha256=actual,version=manifest["version"],entries=len(z.namelist()),
                    assets=manifest["assets"],tracks=rows,packages=manifest["packages"],
                    notices=[n for n in z.namelist() if n.startswith(prefix+"notices/")],
                    loose_art=[n for n in z.namelist() if n.lower().endswith((".png",".webp",".jpg",".psd"))])

if __name__=="__main__":
    print(json.dumps(audit(Path(sys.argv[1]),Path(sys.argv[2]),Path("docs/materials-local.json")),indent=2))
