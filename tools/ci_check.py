"""Run each offline suite in a fresh interpreter, including on asset-free CI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    **{"test_dock_stars.DockTests.test_" + name: "requires local wardrobe assets" for name in (
        "all_costumes_manual_and_random", "hover_focus_and_screen_removal",
        "drag_without_ring_and_lost_grab", "ring_click_and_drag",
        "hold_then_release_at_shared_edge", "independent_reset")},
    **{"test_v20_integration." + name: "Local V1.9 assets not present" for name in (
        "ClassicLayersTests.test_classic_supported_and_renders_real_pack",
        "ClassicLayersTests.test_compact_layers_match_full_canvas",
        "PetV20IntegrationTests.test_five_costumes_two_sizes_preserve_life_continuity",
        "PetV20IntegrationTests.test_original_grab_lifecycle_no_scale_jump",
        "PetV20IntegrationTests.test_mid_action_grab_rigged_and_original_handoff",
        "PetV20IntegrationTests.test_quiet_follow_cursor_dock_hide_mood_and_move_clamp",
        "PetV20IntegrationTests.test_live_entry_map_and_settle_y_suppression_plus_hide_timer")},
}


def accepted(result, allow_assets):
    return (result.wasSuccessful() and result.testsRun > len(result.skipped)
            and all(allow_assets and test.id() in ALLOWED and ALLOWED[test.id()] == reason
                    for test, reason in result.skipped))


def suite(pattern):
    sys.path.insert(0, str(ROOT))
    tests = unittest.defaultTestLoader.discover("tests", pattern)
    result = unittest.TextTestRunner().run(tests)
    for test, reason in result.skipped:
        print("Skipped", test.id(), reason)
    return 0 if accepted(result, pattern == "test*.py") else 1


def main():
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as work:
        env = dict(os.environ, PET_VERIFY_ROOT=work, LOCALAPPDATA=work, APPDATA=work,
                   TEMP=work, TMP=work, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1",
                   PYTHONDONTWRITEBYTECODE="1", PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
        env.pop("PYTHONPATH", None)
        for scale in ("all", "1.0", "1.25", "1.5", "2.0"):
            env["QT_SCALE_FACTOR"] = "1.0" if scale == "all" else scale
            pattern = "test*.py" if scale == "all" else "test_phase2_rendering.py"
            print("Suite", scale, flush=True)
            subprocess.run([sys.executable, "-B", __file__, pattern], cwd=ROOT, env=env, check=True)
        for name in ("test_phase1_packaging", "test_legacy_runtime_cleanup"):
            script = ("$ErrorActionPreference='Stop'; "
                      "[Console]::OutputEncoding=$OutputEncoding=[Text.UTF8Encoding]::new($false); "
                      f"& './tests/{name}.ps1'")
            result = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                     "-Command", script], cwd=ROOT, env=env, check=True,
                                    stdout=subprocess.PIPE, encoding="utf8")
            print(result.stdout)
            if not any(line.startswith("PASS:") for line in result.stdout.splitlines()):
                raise SystemExit(f"Missing PASS marker for {name}")


if __name__ == "__main__":
    sys.exit(suite(sys.argv[1]) if len(sys.argv) == 2 else main())
