"""Candidate identity and opt-in, low-volume lifecycle diagnostics."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

VERSION = "2.7.0"
FROZEN = getattr(sys, "frozen", False)
MANIFEST = Path(sys.executable).with_name("build.json")
CHANNEL = "stable"
if FROZEN:
    _build = json.loads(MANIFEST.read_text("utf8"))
    VERSION = _build["version"]
    if _build.get("channel") == "beta":
        CHANNEL = "beta"
TITLE = f"Antigravity Pet {VERSION}"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Journal:
    def __init__(self, path=None):
        self.path = path
        self.lock = threading.Lock()

    def emit(self, event, **fields):
        if not self.path:
            return
        try:
            with self.lock, self.path.open("a", encoding="utf8") as stream:
                print(json.dumps(dict(event=event, utc=datetime.now(timezone.utc).isoformat(),
                                      monotonic_ns=time.perf_counter_ns(), pid=os.getpid(),
                                      **fields)), file=stream)
        except OSError:
            # Losing diagnostic storage must not take down a running pet.
            pass

    def start(self):
        self.path.touch()
        self.emit("startup", version=VERSION,
                  manifest_sha256=digest(MANIFEST) if FROZEN else None,
                  exe_sha256=digest(Path(sys.executable)) if FROZEN else None)
        original = sys.excepthook
        thread_original = threading.excepthook

        def exception(kind, value, traceback):
            self.emit("exception", kind=kind.__name__)
            original(kind, value, traceback)

        def thread_exception(args):
            self.emit("exception", kind=args.exc_type.__name__, worker=True)
            thread_original(args)

        sys.excepthook = exception
        threading.excepthook = thread_exception


journal = Journal()
