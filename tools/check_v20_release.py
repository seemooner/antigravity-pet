"""Release checks for the personal 2.0.0-local Windows build."""
from pathlib import Path
from statistics import median, linear_regression
from datetime import datetime
import csv
import hashlib
import json
import sys
import zipfile

if __package__:
    from .audit_v20 import STYLES, audit, lines, require, trial
else:
    from audit_v20 import STYLES, audit, lines, require, trial

VERSION = "2.0.0-local"


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package(root):
    app = root/"installed"/VERSION
    archive = root/f"AntigravityPet-{VERSION}.zip"
    digest = sha(archive)
    require(digest == Path(str(archive)+".sha256").read_text().split()[0].lower(), "archive hash")
    manifest = read(app/"build.json")
    require(manifest["version"] == VERSION and len(manifest["assets"]) == 15, "manifest")
    for name, expected in manifest["assets"].items():
        require(sha(app/"assets"/name) == expected, name)
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        require(len(names) == len(set(names)) == 855, "inventory")
        expected = {row["file"]:row["sha256"].lower() for row in json.loads(z.read("SHA256.json").decode("utf-8-sig"))}
        require(len(expected) == 848 and z.read("VERSION.txt").decode().strip() == VERSION, "version")
        for name in names:
            with z.open(name) as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
            require(actual == sha(root/"package"/name), name)
            if name.startswith("AntigravityPet/"):
                rel = name.split("/", 1)[1]
                require(expected[rel] == actual == sha(app/rel), rel)
    return digest


def performance(screen):
    times = screen["intervals_ms"]
    require(3.95 <= screen["seconds"] <= 4.25 and 55 <= screen["fps"] <= 65
            and 0 < screen["p95_ms"] <= 25 and 0 < min(times) and max(times) <= 50
            and abs(sum(times)-1000*screen["seconds"]) <= 60, "playback budget")


def trace_check(folder, screens):
    trace = lines(folder/"trace.jsonl")
    events = [e for e in trace if e["event"] in ("press", "release")]
    log = lines(folder/"diagnostics.jsonl")
    require(log[0]["monotonic_ns"] <= trace[0]["monotonic_ns"] <= trace[-1]["monotonic_ns"]
            <= log[-1]["monotonic_ns"], "trace time")
    for i, row in enumerate(lines(folder/"cross.jsonl")):
        for event, key in zip(events[2*i:2*i+2], ("start", "target")):
            x, y = row[key]
            monitor, = [s for s in screens if s["bounds"]["x"] <= x <
                        s["bounds"]["x"]+s["bounds"]["width"]]
            b = monitor["bounds"]
            offset = 128 if key == "target" else 0
            require(b["y"] <= y < b["y"]+b["height"], "vertical bounds")
            for axis, point in (("x", x), ("y", y)):
                logical = b[axis]+(point-b[axis])/monitor["scale"]
                require(abs(event[axis]+offset-logical) <= 2, "trace geometry")


def playback_reports(root, *, dual_check=True):
    folder = root/"acceptance"
    displays = read(root/"dual/original/screens.json") if dual_check else None
    report = {}
    for style in (*STYLES, "sweep"):
        first, last = lines(folder/f"{style}-log.jsonl")
        with (folder/f"{style}.csv").open(encoding="utf-8-sig") as f:
            samples = list(csv.DictReader(f))
        stamps = [datetime.fromisoformat(s["time"]) for s in samples]
        require(len(samples) >= 10 and all(a < b for a,b in zip(stamps, stamps[1:]))
                and abs((stamps[0]-datetime.fromisoformat(first["utc"])).total_seconds()) < 3
                and abs((stamps[-1]-datetime.fromisoformat(last["utc"])).total_seconds()) < 3
                and max(float(s["rssMiB"]) for s in samples) < 256, "process samples")
        data = read(folder/f"{style}.json")
        if style == "sweep":
            require(all(0 < r["p95_work_ms"] <= 16.67 for r in data["rows"]), "frame work")
            continue
        require(f"costume={style}" in (folder/f"{style}.ini").read_text().splitlines(), style)
        dual = root/"dual"/style
        if dual_check:
            require(read(dual/"screens.json") == displays, "display mismatch")
            trace_check(dual, displays)
        for screen in data["screens"]:
            performance(screen)
        report[style] = [dict(dpr=s["dpr"], fps=round(s["fps"], 2), p95_ms=s["p95_ms"])
                         for s in data["screens"]]
    return report


def trend(rows, key, cap, growth):
    values = [r[key] for r in rows]
    require(len(values) >= 60 and all(0 < v <= cap for v in values), key)
    first, last = median(values[:30]), median(values[-30:])
    slope = linear_regression(range(len(values)), values).slope * len(values)
    require(last-first <= growth and slope <= growth, f"{key} growth")
    return dict(first=first, last=last, peak=max(values), fitted_change=round(slope, 3))


def repeat(root, baseline=None):
    folder = root/"repeat"
    start, end = lines(folder/"trial-log.jsonl")
    previous = baseline or lines(root/"trial-log.jsonl")[0]
    summary = read(folder/"trial/summary.json")
    rows = lines(folder/"trial/samples.jsonl")
    gui = lines(folder/"gui.jsonl")
    require(start["event"] == "startup" and end["event"] == "window_close"
            and start["pid"] == end["pid"] == summary["pid"] != previous["pid"]
            and all(start[k] == previous[k] for k in ("version","exe_sha256","manifest_sha256")),
            "repeat build")
    count = trial(rows, summary, one_hour=True)
    require(len(gui) >= 675 and all(r["pid"] == start["pid"] for r in gui)
            and all(0 < b["time"]-a["time"] < 30 for a,b in zip(gui, gui[1:]))
            and gui[-1]["time"]-gui[0]["time"] >= 3580, "GUI sample coverage")
    result = dict(cycles=count, seconds=summary["seconds"], required_seconds=3600)
    for key, cap, growth in (("handles", 650, 20), ("private", 128, 12),
                             ("ws", 192, 24), ("gdi", 150, 8), ("user", 150, 8)):
        result[key] = trend(gui if key in ("gdi", "user") else rows, key, cap, growth)
    return result


def promoted(root, release):
    name = f"AntigravityPet-{VERSION}.zip"
    digest = sha(release/name)
    require(digest == (release/(name+".sha256")).read_text().split()[0].lower(), "release digest")
    with zipfile.ZipFile(root/name) as original, zipfile.ZipFile(release/name) as final:
        require(original.namelist() == final.namelist(), "release inventory")
        for member in final.namelist():
            if member == "LOCAL-CANDIDATE.md":
                require(final.read(member) == (release/"package"/member).read_bytes(), "readme")
                continue
            with original.open(member) as a, final.open(member) as b:
                require(hashlib.file_digest(a, "sha256").digest() ==
                        hashlib.file_digest(b, "sha256").digest(), member)
    check = read(release/"verify.json")
    require(check["self_test"] == "passed" and check["verified_files"] == 848
            and check["version"] == VERSION and check["frames"] == 2924
            and check["tracks"] == 23, "release self-test")
    require("Reinstall refused" in (release/"archive-check.log").read_text(), "install protection")
    return digest


if __name__ == "__main__":
    root = Path(sys.argv[1])
    report = audit(root)
    require(report["version"] == VERSION, "wrong release")
    report["playback"] = playback_reports(root)
    report["tested_archive"] = package(root)
    report["sha256"] = promoted(root, Path(sys.argv[3]))
    require((root/"upgrade.log").read_text().splitlines() ==
            ["Active "+v for v in (VERSION, "1.9.1-local", VERSION)], "rollback")
    first = lines(root/"trial/samples.jsonl")
    report["initial_private"] = trend(first, "private", 128, 12)
    report["initial_ws"] = trend(first, "ws", 192, 24)
    # Retain the original handle warning. An independent full-length run must pass.
    report["initial_handle_segments"] = [trend(rows, "handles", 650, 20)
                                         for rows in (first[:451], first[451:])]
    report["repeat"] = repeat(root)
    Path(sys.argv[2]).write_text(json.dumps(report, indent=2)+"\n", "utf8")
    print("PASS", VERSION, report["sha256"])
