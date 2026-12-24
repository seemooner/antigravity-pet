$ErrorActionPreference='Stop'
$here=Split-Path $PSScriptRoot
$python=Resolve-Path "$here/../antigravity-pet/.venv/Scripts/pythonw.exe"
Start-Process -FilePath $python.Path -ArgumentList ('"'+$PSScriptRoot+'\review_v19_rig_polish.py"') -WorkingDirectory $here -WindowStyle Normal


