"""Copy license notices shipped by the isolated candidate's runtime dependencies."""
from importlib import metadata
from pathlib import Path
import shutil
import sys


def main(destination):
    for name in ("PySide6-Essentials", "shiboken6", "lz4", "tzdata", "pyinstaller"):
        distribution = metadata.distribution(name)
        folder = destination / name
        folder.mkdir(parents=True, exist_ok=True)
        for entry in distribution.files or ():
            if ".." in entry.parts or Path(*entry.parts).is_absolute():
                continue
            if any(term in entry.name.lower() for term in ("license", "licence", "copying", "notice")):
                source = distribution.locate_file(entry)
                if source.is_file() and source.suffix.lower() in ("", ".txt", ".md", ".rst"):
                    target = folder / Path(*entry.parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, target)
    templates = Path(__file__).resolve().parents[1] / "packaging"
    for name in ("PySide6-Essentials", "shiboken6"):
        if metadata.version(name) != "6.9.2" or "LGPL-3.0-only" not in (metadata.metadata(name).get("License") or ""):
            raise ValueError(f"Review Qt notices for {name} before packaging")
    qt = destination / "qt-6.9.2"
    qt.mkdir(exist_ok=True)
    for name in ("LGPL-3.0-only.txt", "GPL-3.0-only.txt", "NOTICE.md"):
        shutil.copyfile(templates / qt.name / name, qt / name)
    shutil.copyfile(templates / "CHARACTER.md", destination / "CHARACTER.md")
    for name in ("LICENSE.txt", "LICENSE"):
        source = Path(sys.base_prefix) / name
        if source.is_file():
            shutil.copyfile(source, destination / "Python-LICENSE.txt")
            break


if __name__ == "__main__":
    main(Path(sys.argv[1]))
