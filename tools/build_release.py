"""Build the Windows release without publishing it."""
import argparse, ctypes, json, shutil, subprocess, sys, tempfile, os, re
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path
root = Path(__file__).resolve().parents[1]
PUBLISHER = "E0AB19C8D38CBF9C44709925122A7A02F8C70CB7"


@contextmanager
def lock_readonly(path):
    """Hold a read-only handle that denies write and delete until ISCC finishes."""
    if sys.platform != "win32":
        with Path(path).open("rb") as handle:
            yield handle
        return
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    # GENERIC_READ | FILE_SHARE_READ (no write/delete share) | OPEN_EXISTING
    handle = kernel32.CreateFileW(str(path), 0x80000000, 0x00000001, None, 3, 0x80, None)
    invalid = ctypes.c_void_p(-1).value
    if not handle or handle == invalid:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield handle
    finally:
        kernel32.CloseHandle(handle)


def run_verified_iscc(path, *args, runner=subprocess.run):
    with lock_readonly(path):
        verify_iscc(path)
        return runner((path, *args), check=True)


def resolve_iscc(explicit=None):
    if explicit is not None:
        candidate = Path(explicit)
    else:
        candidate = root / "out/toolchain/inno-6.7.3/ISCC.exe"
        if not os.path.lexists(candidate):
            for entry in os.get_exec_path():
                directory = Path(entry.strip('"'))
                if not directory.is_absolute() or directory.resolve() == Path.cwd().resolve():
                    continue
                candidate = directory / "ISCC.exe"
                if os.path.lexists(candidate):
                    break
            else:
                raise FileNotFoundError("ISCC.exe not found in local toolchain or PATH")
    path = candidate.resolve(strict=True)
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def verify_iscc(path):
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = (
        "$ErrorActionPreference='Stop'; "
        "$s=Get-AuthenticodeSignature -LiteralPath $env:PET_ISCC; "
        "Write-Output $s.Status.ToString(); Write-Output $s.SignerCertificate.Thumbprint"
    )
    result = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-Command", script],
                            env=dict(os.environ, PET_ISCC=str(path)), check=True,
                            capture_output=True, text=True, timeout=60)
    if result.stdout.splitlines() != ["Valid", PUBLISHER]:
        raise RuntimeError(f"Untrusted ISCC signature or publisher: {path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--iscc")
    parser.add_argument("--mode", choices=("split", "full"), default="split")
    parser.add_argument("--release")
    parser.add_argument("--channel", choices=("stable", "beta"), default="stable")
    parser.add_argument("--out-dir", type=Path)
    args = parser.parse_args()
    iscc = resolve_iscc(args.iscc)
    verify_iscc(iscc)
    destination = args.out_dir.resolve() if args.out_dir else None
    os.chdir(root)
    sys.path.insert(0, str(root))
    from diagnostics import VERSION
    from tools import build_manifest, collect_runtime_notices, build_wardrobe_pack
    VERSION = args.release or VERSION
    split = args.mode == "split"
    layout = "core-v1" if split else "wardrobe-v1"
    if not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", VERSION):
        parser.error("expected numeric release x.y.z")
    profile = build_manifest.profile_for(VERSION, layout)
    name = f"AntigravityPet-{VERSION}" + ("-Core" if split else "") + "-Setup-x64"
    ver=tuple(map(int,VERSION.split(".")))+(0,)
    out = destination or root / "out" / ("release-" + VERSION) / args.mode
    if out.is_relative_to((root / "out/release-2.6.0").resolve()) or (out.exists() and any(out.iterdir())):
        parser.error("use a new or empty release directory")
    out.mkdir(parents=True, exist_ok=True)
    def run(*cmd):
        subprocess.run(cmd,check=True)
    base=root/"out/v184-final/package/AntigravityPet/assets"
    for f in (base/"frames.bin",root/"out/v19-poses/0.png",root/"out/v19-polish/carbon/frames.bin"):
        if not f.is_file():raise FileNotFoundError(f)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        tmp=Path(tmp)
        fields=dict(CompanyName="seemooner",FileDescription="Antigravity Pet",InternalName="AntigravityPet",OriginalFilename="AntigravityPet.exe",ProductName="Antigravity Pet",ProductVersion=VERSION,FileVersion=VERSION,LegalCopyright="Copyright 2026 seemooner and contributors")
        items=",".join(f"StringStruct({k!r},{v!r})" for k,v in fields.items())
        info=tmp/"version.txt"
        info.write_text(f"VSVersionInfo(ffi=FixedFileInfo(filevers={ver},prodvers={ver},mask=63,flags=0,OS=262148,fileType=1,subtype=0,date=(0,0)),kids=[StringFileInfo([StringTable('040904B0',[{items}])]),VarFileInfo([VarStruct('Translation',[1033,1200])])])",encoding="utf8")
        icon=root/"branding/antigravity.ico"
        run(sys.executable,"-m","PyInstaller","--onedir","--windowed","--noupx","--name","AntigravityPet","--distpath",tmp/"dist","--workpath",tmp/"build","--specpath",tmp,"--icon",icon,"--version-file",info,"--add-data",str(icon)+";branding","--collect-data","tzdata",root/"pet_v01.py")
        app=tmp/"dist/AntigravityPet"
        assets=app/"assets"
        assets.mkdir()
        for filename in build_manifest.ASSET_SPEC["base_files"]:
            shutil.copyfile(base / filename, assets / filename)
        compact = tmp / "compact" if split else assets
        run(sys.executable, "tools/compact_wardrobe.py", base, compact)
        (compact / "v19-poses").mkdir()
        for i in range(4):
            shutil.copyfile(root / f"out/v19-poses/{i}.png", compact / f"v19-poses/{i}.png")
        if split:
            archive = build_wardrobe_pack.build(compact, out)
        collect_runtime_notices.main(app/"notices")
        shutil.copyfile("packaging/ORIGINAL-LICENSE.txt",app/"notices/ORIGINAL-LICENSE.txt")
        (app/"build.json").write_text(json.dumps(build_manifest.snapshot(assets, VERSION, layout, wardrobe_root=compact, channel=args.channel),indent=2,sort_keys=True),encoding="utf8")
        run(app/"AntigravityPet.exe","--self-test-report",out/"self.json")
        report=json.loads((out/"self.json").read_text())
        expected=dict(version=VERSION,status="ok",tracks=profile["tracks"],frames=profile["frames"],
                      canvas=build_manifest.ASSET_SPEC["canvas"],pose_map=True)
        if any(report.get(key)!=value for key,value in expected.items()):
            raise RuntimeError("Unexpected motion pack in release self-test")
        probe = tmp / "probe"
        probe.mkdir()
        if split:
            run(app / "AntigravityPet.exe", "--import-wardrobe-pack", archive,
                "--preferences", probe / "import.ini", "--import-report", probe / "import.json")
            shutil.copyfile(probe / "import.json", out / "import.json")
            result = json.loads((out / "import.json").read_text())
            if any(result["before"][key] != "missing" or result["after"][key] != "external"
                   for key in build_wardrobe_pack.STYLES):
                raise RuntimeError("Unexpected external wardrobe sources")
        run(app / "AntigravityPet.exe", "--wardrobe-report", out / "wardrobe.json",
            "--preferences", probe / "trial.ini", "--demo-quota")
        result = json.loads((out / "wardrobe.json").read_text())
        costumes = {"original", *build_wardrobe_pack.STYLES}
        if (result["version"] != VERSION or result["backend"] != "windows"
                or {row["costume"] for row in result["rows"]} != costumes
                or len(result["rows"]) != len(costumes) * profile["tracks"]):
            raise RuntimeError("Incomplete wardrobe sweep")
        run_verified_iscc(iscc, "/Q", "/DRelease="+VERSION, "/DOutputName="+name,
                          "/DPayload="+str(app), "/O"+str(out), "installer/AntigravityPet.iss")
        if destination:
            app.rename(out / "Payload")


if __name__ == "__main__":
    main()
