"""Audit the frozen V2 wardrobe trial and mixed-DPI drag evidence offline."""
from configparser import ConfigParser
import csv
from math import ceil, isclose, isfinite
import hashlib
import json
from pathlib import Path
from statistics import median
import sys

STYLES = ("rainbow", "carbon", "volt", "original", "soda")
ACTIONS = ("wave_both", "stretch_rub", "drink", "desk", "wave", "happy", "shy")


def require(ok, context):
    if not ok:
        raise ValueError(context)


def lines(path):
    return [json.loads(line) for line in path.read_text("utf8").splitlines()]


def trial(rows, summary, *, one_hour=False):
    if one_hour:
        # The frozen program reports completion against its fixed two-hour target.
        require(summary["seconds"] >= 3600 and rows[-1]["seconds"] >= 3600, "short repeat")
    else:
        require(summary["complete"] is True and summary["seconds"] >= 7200, "incomplete trial")
    require(len(rows) == summary["cycles"] and len(rows) >= 35, "missing samples")
    previous = 0
    for i, row in enumerate(rows):
        require(row["cycles"] == i+1 and row["pid"] == summary["pid"]
                and 0 < row["seconds"] - previous <= 10.511
                and row["costume"] == STYLES[i % 5] and row["action"] == ACTIONS[i % 7],
                f"invalid cycle {i+1}")
        previous = row["seconds"]
    require(abs(previous - summary["seconds"]) < .006, "duration mismatch")
    for key in ("private", "ws", "handles"):
        values = [r[key] for r in rows]
        require(summary[key] == dict(peak=max(values), first30=median(values[:30]),
                                     last30=median(values[-30:])), key)
    return len(rows)


def drags(events):
    pairs = [(e["event"], e["gesture"]) for e in events if e["event"] in ("press", "release")]
    require(len(pairs) == 16 and len({g for _, g in pairs}) == 8 and
            all(a == "press" and b == "release" and x == y
                for (a, x), (b, y) in zip(pairs[::2], pairs[1::2])), "unpaired drag")
    require(not any(e["event"] == "dock_phase" for e in events), "false docking")
    return len(pairs)//2


def geometry(screens, rows):
    require(len(screens) == 2 and len(rows) == 8, "incomplete geometry")
    left, right = sorted(screens, key=lambda screen: screen["bounds"]["x"])
    seam = right["bounds"]["x"]
    require(left["bounds"]["x"] + left["bounds"]["width"] == seam
            and left["scale"] != right["scale"], "display layout")
    errors = []
    for i, row in enumerate(rows):
        x, y = row["target"]
        a, b, c, d = row["rect"]
        size = round(256 * (right if x >= seam else left)["scale"])
        error = max(abs(x-(a+c)//2), abs(y-(b+d)//2))
        require(error == row["error_px"] <= 2 and c-a == d-b == row["size"] == size,
                f"drop geometry {i+1}")
        if i < 6:
            require((row["start"][0] < seam) != (x < seam), "no crossing")
        else:
            require(x == seam + (-5 if i == 6 else 5), "missing seam probe")
        errors.append(error)
    return max(errors)


def playback(data, scales):
    screens = data.get("screens", [])
    require(len(screens) == len(scales) > 0 and {s["dpr"] for s in screens} == scales, "missing display")
    for s in screens:
        times = s["intervals_ms"]
        require(times and all(isfinite(t) and t >= 0 for t in times)
                and s["seconds"] > 0 and len(times)+1 == s["paints"]
                and isclose(s["fps"], s["paints"]/s["seconds"])
                and s["p95_ms"] == sorted(times)[ceil(len(times)*.95)-1], "invalid playback")


def sweep(rows, tracks):
    expected = {(style, name): len(track["frames"]) for style in STYLES
                for name, track in tracks.items()}
    require(len(rows) == len(expected) == 115 and sum(expected.values()) == 14620
            and {(r["costume"], r["action"]): r["frames"] for r in rows} == expected
            and all(r["over_budget"] == 0 for r in rows), "incomplete or late sweep")


def acceptance(folder, app, start, scales):
    tracks = json.loads((app/"assets/index.json").read_text("utf8"))["tracks"]
    for style in ("sweep", *STYLES):
        data = json.loads((folder/f"{style}.json").read_text("utf8"))
        require(data.get("version") == start["version"] and data.get("backend") == "windows", style)
        first, last = lines(folder/f"{style}-log.jsonl")
        require(first["event"] == "startup" and last["event"] == "window_close"
                and first["pid"] == last["pid"] and all(first[k] == start[k] for k in
                ("version", "exe_sha256", "manifest_sha256")), f"{style} diagnostics")
        with (folder/f"{style}.csv").open(encoding="utf-8-sig") as stream:
            samples = list(csv.DictReader(stream))
        require(samples and all(0 < float(row[k]) < float("inf") for row in samples
                                for k in ("privateMiB", "rssMiB")), f"{style} samples")
        if style == "sweep":
            sweep(data["rows"], tracks)
        else:
            playback(data, scales)


def resources(summary):
    # Flag large changes for review. These are not product limits.
    return [key for key in ("handles", "private", "ws")
            if summary[key]["last30"] > 1.05 * summary[key]["first30"]
            or summary[key]["peak"] > 2 * summary[key]["first30"]]


def audit(root):
    summary = json.loads((root/"trial/summary.json").read_text("utf8"))
    count = trial(lines(root/"trial/samples.jsonl"), summary)
    start, end = lines(root/"trial-log.jsonl")
    require(start["event"] == "startup" and end["event"] == "window_close"
            and start["pid"] == end["pid"] == summary["pid"], "unexpected lifecycle")
    app = root/"installed"/start["version"]
    for file, key in (("AntigravityPet.exe", "exe_sha256"), ("build.json", "manifest_sha256")):
        with (app/file).open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == start[key], file)
    report = (root/"dual.log").read_text("utf-8-sig").splitlines()
    total = worst = 0
    for style in STYLES:
        folder = root/"dual"/style
        screens = json.loads((folder/"screens.json").read_text("utf8"))
        worst = max(worst, geometry(screens, lines(folder/"cross.jsonl")))
        config = ConfigParser()
        config.read(folder/"settings.ini", encoding="utf-8-sig")
        require(config.get("appearance", "costume") == style, style)
        log = lines(folder/"diagnostics.jsonl")
        require(log[0]["event"] == "startup" and all(log[0][k] == start[k] for k in
                ("version", "exe_sha256", "manifest_sha256")) and
                log[-1]["event"] == "event_loop_exit" and log[-1]["code"] == 0
                and log[0]["pid"] == log[-1]["pid"], f"{style} build or exit")
        total += drags(lines(folder/"trace.jsonl"))
        require(f"PASS {style} 8 paired drags, no false docking" in report, style)
    acceptance(root/"acceptance", app, start, {s["scale"] for s in screens})
    return dict(resource_review=resources(summary), version=start["version"], cycles=count, seconds=summary["seconds"], drags=total, max_error_px=worst)


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1])), indent=2))
