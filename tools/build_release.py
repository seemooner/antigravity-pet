"""Build the Windows release without publishing it."""
import argparse, json, shutil, subprocess, sys, tempfile, os, re
from pathlib import Path
root=Path(__file__).resolve().parents[1]
os.chdir(root)
sys.path.insert(0,str(root))
from diagnostics import VERSION
from tools import build_manifest, collect_runtime_notices
parser=argparse.ArgumentParser()
parser.add_argument("--iscc",default="ISCC.exe")
args=parser.parse_args()
assert re.fullmatch(r"\d+\.\d+\.\d+",VERSION)
ver=tuple(map(int,VERSION.split(".")))+(0,)
out=root/"out"/("release-"+VERSION)
out.mkdir(exist_ok=True)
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
    shutil.copytree(base,assets)
    run(sys.executable,"tools/compact_wardrobe.py",base,assets)
    shutil.copytree(root/"out/v19-poses",assets/"v19-poses")
    collect_runtime_notices.main(app/"notices")
    shutil.copyfile("packaging/ORIGINAL-LICENSE.txt",app/"notices/ORIGINAL-LICENSE.txt")
    (app/"build.json").write_text(json.dumps(build_manifest.snapshot(assets,VERSION,"wardrobe-v1"),indent=2,sort_keys=True),encoding="utf8")
    run(app/"AntigravityPet.exe","--self-test-report",out/"self.json")
    report=json.loads((out/"self.json").read_text())
    profile=build_manifest.profile_for(VERSION,"wardrobe-v1")
    expected=dict(version=VERSION,status="ok",tracks=profile["tracks"],frames=profile["frames"],
                  canvas=build_manifest.ASSET_SPEC["canvas"],pose_map=True)
    if any(report.get(key)!=value for key,value in expected.items()):
        raise RuntimeError("Unexpected motion pack in release self-test")
    run(args.iscc,"/Q","/DRelease="+VERSION,"/DPayload="+str(app),"/O"+str(out),"installer/AntigravityPet.iss")
