"""Validate V1.9 installed results before writing the private release summary."""
import hashlib
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
folder = root / "acceptance"
read = lambda p: json.loads(p.read_text("utf-8-sig"))
lines = lambda p: [json.loads(line) for line in p.read_text("utf8").splitlines()]
manifest = read(root/"build.json")
version = manifest["version"]
archive = root/f"AntigravityPet-{version}.zip"
with archive.open("rb") as f:
    digest = hashlib.file_digest(f,"sha256").hexdigest().upper()
assert digest == Path(str(archive)+".sha256").read_text().split()[0]
sweep = read(folder/"sweep.json")
assert sweep["version"] == version and sweep["backend"] == "windows"
report = dict(version=version,sha256=digest,bytes=archive.stat().st_size,styles={})
for key in ("original","rainbow","carbon","volt","soda"):
    tracks = [t for t in sweep["rows"] if t["costume"]==key]
    assert len(set(t["action"] for t in tracks))==23
    assert sum(t["frames"] for t in tracks)==2924
    playback = read(folder/f"{key}.json")
    assert playback["version"]==version and playback["backend"]=="windows"
    assert {s["dpr"] for s in playback["screens"]}=={1.25,1.5}
    dr = root/(sys.argv[3] if len(sys.argv)>3 else "dual")/key
    drags = lines(dr/"cross.jsonl")
    trace = lines(dr/"trace.jsonl")
    presses = [x["gesture"] for x in trace if x["event"]=="press"]
    assert len(presses)==len(drags)==8 and presses==[x["gesture"] for x in trace if x["event"]=="release"]
    assert not any(x["event"]=="dock_phase" for x in trace)
    assert max(d["error_px"] for d in drags)<=2
    assert lines(dr/"diagnostics.jsonl")[-1]["code"]==0
    report["styles"][key]=dict(tracks=len(tracks),frames=sum(t["frames"] for t in tracks),
        drags=len(drags),max_error_px=max(d["error_px"] for d in drags),
        screens=[dict(scale=s["dpr"],fps=round(s["fps"],2),p95_ms=round(s["p95_ms"],2)) for s in playback["screens"]])
Path(sys.argv[2]).write_text(json.dumps(report,indent=2)+"\n","utf8")
print("PASS", version, digest)
