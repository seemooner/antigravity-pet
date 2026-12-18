"""Build the internal ZIP and check every member against the staging tree."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import hashlib
import sys


def package(root, target):
    files = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}
    required = {"Install.ps1","Verify.ps1","Menu.ps1","Manage.ps1","VERSION.txt",
                "SHA256.json","AntigravityPet/AntigravityPet.exe","AntigravityPet/build.json"}
    if not required.issubset(files):
        raise ValueError("Incomplete package")
    with ZipFile(target, "x", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, file in sorted(files.items()):
            archive.write(file, name)
    with ZipFile(target) as archive:
        if sorted(files) != sorted(archive.namelist()):
            raise ValueError("Archive inventory changed")
        for name, file in files.items():
            with archive.open(name) as payload, file.open("rb") as original:
                if hashlib.file_digest(payload, "sha256").digest() != hashlib.file_digest(original, "sha256").digest():
                    raise ValueError(f"Archive mismatch: {name}")
    print(f"Verified {len(files)} archive entries")


if __name__ == "__main__":
    package(Path(sys.argv[1]), Path(sys.argv[2]))
