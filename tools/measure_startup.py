"""Windows perf_counter uses a common clock across processes. Do not flush OS caches."""
import json
from pathlib import Path
import subprocess
import sys
import time
from statistics import median
from math import ceil

target, pack, output = map(Path, sys.argv[1:4])
output.mkdir(parents=True, exist_ok=False)
cmd = [sys.executable, str(target), str(pack)] if target.suffix == ".py" else [str(target)]
samples = []
for i in range(21):
    report = output / f"{i}.json"
    args = [*cmd, "--demo-quota", "--preferences", str(output/"prefs.ini"),
            "--startup-report", str(report)]
    start = time.perf_counter_ns()
    subprocess.run(args, timeout=20, check=True)
    result = json.loads(report.read_text("utf8"))
    assert result["track"] == "idle"
    samples.append(round((result["ready_ns"]-start)/1e6, 2))
    print(i, samples[-1], flush=True)
warm = sorted(samples[1:])
data = dict(first_ms=samples[0], repeat_ms=samples[1:], median_ms=median(warm),
            p95_ms=warm[ceil(len(warm)*.95)-1])
(output/"summary.json").write_text(json.dumps(data, indent=2), "utf8")
print(data)
