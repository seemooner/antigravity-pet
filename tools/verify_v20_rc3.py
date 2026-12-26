"""Validate RC3 and explicitly distinguish RC2-only mixed-display evidence."""
import hashlib
from audit_v20 import acceptance
from check_v20_release import (Path, VERSION, lines, package, playback_reports, read,
                               repeat, require, sha, trend, audit, json, sys)


def verify(root, old):
    app = root/"installed"/VERSION
    meta = read(app/"build.json")
    base = read(old/"build.json")
    require(meta["assets"] == base["assets"] and meta["packages"] == base["packages"], "asset drift")
    changed = {k for k in meta["sources"] if meta["sources"][k] != base["sources"].get(k)}
    require(changed == {"pet_v01.py", "wardrobe_trial.py"}, "unexpected changes")
    for k, v in meta["sources"].items():
        require(sha(Path(k)) == v, k)
    original = b"".join(line for line in Path("pet_v01.py").read_bytes().splitlines(True)
                        if b'parser.add_argument("--trial-seconds"' not in line)
    require(hashlib.sha256(original.replace(b", seconds=args.trial_seconds", b"")).hexdigest()
            == base["sources"]["pet_v01.py"], "non-test changes")
    prior = audit(old)
    playback_reports(old)
    status = read(root/"verify.json")
    require(status["self_test"] == "passed" and status["verified_files"] == 848
            and "Reinstall refused" in (root/"archive-check.log").read_text(), "installer")
    start = lines(root/"repeat/trial-log.jsonl")[0]
    require(start["version"] == VERSION and sha(app/"AntigravityPet.exe") == start["exe_sha256"]
            and sha(app/"build.json") == start["manifest_sha256"], "installed binary")
    rows = lines(root/"repeat/trial/samples.jsonl")
    scales = {s[2] for s in rows[0]["screens"]}
    acceptance(root/"acceptance", app, start, scales)
    result = dict(version=VERSION, sha256=package(root), playback=playback_reports(root, dual_check=False),
                  previous_build_dual_drags=prior["drags"], previous_build_trial_seconds=prior["seconds"])
    require(read(root/"repeat/trial/summary.json")["complete"] is True and
            (root/"observe.exit").read_text().strip() == "0", "repeat exit")
    control = lines(root/"idle-control/idle.jsonl")
    require(control[-1]["event"] == "event_loop_exit" and control[-1]["code"] == 0, "idle exit")
    result["repeat"] = repeat(root, control[0])
    idle = lines(root/"idle-control/metrics.jsonl")
    require(len(idle) == 720, "idle coverage")
    result["idle"] = {key:trend(idle,key,cap,growth) for key,cap,growth in
                      (("handles",650,20),("gdi",150,8),("user",150,8))}
    require(all(r["widgets"] == rows[0]["widgets"] and r["windows"] == rows[0]["windows"]
                for r in rows), "Qt object counts changed")
    return result


if __name__ == "__main__":
    result = verify(Path(sys.argv[1]), Path(sys.argv[2]))
    Path(sys.argv[3]).write_text(json.dumps(result, indent=2)+"\n", "utf8")
    print("PASS", VERSION, result["sha256"])
