"""Read local usage metadata only and reconcile the counters without printing IDs."""
from pathlib import Path
import sys, json, time, sqlite3
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from token_audit import aggregate, read_one

folder = Path.home()/".gemini"/"antigravity"/"conversations"
paths = list(folder.glob("*.db"))
if not paths:
    raise SystemExit("No session databases")
rows = []
failed = 0
now = time.time()
for path in paths:
    try:
        rows.extend(read_one(path,now))
    except (ValueError, OSError, sqlite3.Error):
        failed += 1
a = aggregate(rows)
b = aggregate(reversed(rows))
clone = aggregate(rows+rows)
for metric in ("input","output","cache_read","cache_write","count"):
    total = sum(day.get(metric,0) for day in a["daily"].values())+a["undated"].get(metric,0)
    if not total == a.get(metric,0) == b.get(metric,0) == clone.get(metric,0):
        raise AssertionError(metric)
for field in ("daily","undated"):
    if not a[field]==b[field]==clone[field]:
        raise AssertionError(field)
print(json.dumps(dict(files=len(paths),failed=failed,rows=a.get("rows"),unique=a.get("unique"),
                      copied=a.get("copied_events",0),unusable=a.get("unusable",0),
                      ambiguous=a.get("ambiguous_events",0),conflicts=a.get("conflicting_ids",0),
                      undated=a["undated"].get("count",0),days=len(a["daily"]),
                      output_matches_parts=a.get("output_matches_parts"),
                      reversed_and_duplicated_totals_match=True),indent=2))
