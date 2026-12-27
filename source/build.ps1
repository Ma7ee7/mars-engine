# Build with MSVC. Usage: .\build.ps1 [-Scalar]
param([switch]$Scalar)
$ErrorActionPreference = 'Stop'
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -products * -latest -property installationPath
if (-not $vs) { throw 'Visual Studio Build Tools not found' }
$out = Join-Path $PSScriptRoot 'build'
New-Item -ItemType Directory -Force $out | Out-Null
$name = if ($Scalar) { 'Kestrel-V4-scalar' } else { 'Kestrel-V4' }
$arch = if ($Scalar) { '' } else { '/arch:AVX2' }
$bat = Join-Path $out 'build.cmd'
@"
@call "$vs\VC\Auxiliary\Build\vcvars64.bat" >nul
@cl /nologo /std:c++17 /O2 /GL /EHsc /MT /DNDEBUG $arch /Fo"$out\$name.obj" /Fe"$out\$name.exe" "$PSScriptRoot\main.cpp"
"@ | Set-Content -Encoding ascii $bat
cmd /c $bat
if ($LASTEXITCODE -ne 0) { throw "compile failed" }
