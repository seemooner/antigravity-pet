from pathlib import Path
import sys

ROOT = (Path(sys.executable).parent / "assets" if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent / "out")
