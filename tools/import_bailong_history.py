"""CLI to preview or import legacy Bailong SQLite AG quota snapshots into AntigravityPet."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from legacy_history_import import import_bailong_history, preview_bailong_history


def default_target() -> Path:
    local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    return local_app / "AntigravityPet" / "quota-history-v2.json"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_db", type=Path, help="Path to Bailong quota-snapshots.sqlite3")
    parser.add_argument("--target", type=Path, default=default_target(), help="Target quota-history-v2.json path")
    parser.add_argument("--min-interval", type=int, default=300, help="Downsample interval in seconds (0=all)")
    parser.add_argument("--dry-run", action="store_true", help="Preview only without writing target")
    args = parser.parse_args(argv)

    if args.dry_run:
        preview = preview_bailong_history(args.source_db, args.target, min_interval_seconds=args.min_interval)
        payload = {"dry_run": True, "target": str(args.target), **asdict(preview)}
    else:
        result = import_bailong_history(args.source_db, args.target, min_interval_seconds=args.min_interval)
        payload = {
            "dry_run": False,
            "target": str(result.target_path),
            "added_snapshots": result.added_snapshots,
            **asdict(result.preview),
        }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
