import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.summarize_v05_trial import outcome, rows


class DiagnosticsTests(unittest.TestCase):
    def test_exit_evidence(self):
        clean = {"about_to_quit", "event_loop_exit"}
        self.assertEqual(outcome(clean, 0), "normal")
        self.assertEqual(outcome(clean | {"exit_request"}, 0), "requested")
        self.assertEqual(outcome({"exception"}, 1), "exception_observed")
        self.assertEqual(outcome({"exit_request"}, 1), "undetermined")
        self.assertEqual(outcome({}, 0), "undetermined")
        self.assertEqual(outcome({}, None), "undetermined")
        self.assertEqual(outcome({}, None, True), "running_at_last_sample")

    def test_uncaught_exception_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trial.jsonl"
            result = subprocess.run([sys.executable, "-c", """
import sys
from pathlib import Path
from diagnostics import Journal
Journal(Path(sys.argv[1])).start()
raise RuntimeError("private value")
""", str(path)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            events = list(rows(path))
            self.assertEqual([r["event"] for r in events], ["startup", "exception"])
            self.assertEqual(events[-1]["kind"], "RuntimeError")
            self.assertNotIn("private value", json.dumps(events))
