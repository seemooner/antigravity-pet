[CmdletBinding()]
param([switch]$Live)
$ErrorActionPreference='Stop'
$project=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python=(Resolve-Path (Join-Path $project '../antigravity-pet/.venv/Scripts/pythonw.exe')).Path
$assets=(Resolve-Path (Join-Path $project 'out/v184-final/package/AntigravityPet/assets')).Path
$mode=if ($Live) {'live'} else {'demo'}
$root=[IO.Directory]::CreateDirectory((Join-Path $project "out/v190-preview-$mode")).FullName
$arguments=@(('"' + $project + '\pet_v01.py"'),('"'+$assets+'"'),'--preferences',('"'+$root+'\settings.ini"'),'--quota-history',('"'+$root+'\history.json"'))
if (!$Live) { $arguments+='--demo-quota' }
Start-Process -FilePath $python -WorkingDirectory $root -ArgumentList $arguments -WindowStyle Hidden

