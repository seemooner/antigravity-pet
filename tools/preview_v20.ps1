$ErrorActionPreference='Stop'
$project=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python=(Resolve-Path (Join-Path $project '../antigravity-pet/.venv/Scripts/pythonw.exe')).Path
Start-Process -FilePath $python -WindowStyle Hidden -WorkingDirectory $project -ArgumentList ('"'+$project+'\preview_v20.py"')
