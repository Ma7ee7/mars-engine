# Build Mars 0.4.1 with MSVC, using profile-guided optimisation.
# Usage: .\build.ps1 [-Scalar | -Avx512] [-NoPgo] [-ProfileNet path] [-Tag name -Define MACRO]
# -Avx512 needs a CPU with AVX512-VNNI and writes ..\bin\Mars-0.4.1-avx512.exe.
# Output: ..\bin\Mars-0.4.1.exe (network ..\bin\mars-0.4.ksn4 must be next to it).
param([switch]$Scalar, [switch]$Avx512, [switch]$NoPgo, [string]$ProfileNet, [string]$Tag, [string]$Define)
$ErrorActionPreference = 'Stop'
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -products * -latest -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vs) { throw 'Visual Studio Build Tools with the C++ x64 toolset not found' }
$bin = Join-Path (Split-Path $PSScriptRoot) 'bin'
$out = Join-Path $PSScriptRoot 'build'
New-Item -ItemType Directory -Force $out, $bin | Out-Null
$name = if ($Scalar) { 'Mars-0.4.1-scalar' } elseif ($Avx512) { 'Mars-0.4.1-avx512' } else { 'Mars-0.4.1' }
$arch = if ($Scalar) { '' } elseif ($Avx512) { '/arch:AVX512 /DMARS_USE_AVX512 /favor:AMD64 /Ob3' } else { '/arch:AVX2 /favor:AMD64 /Ob3' }
if ($Tag) { $name += "-$Tag" }  # a test build: never overwrites the released one
if ($Define) { $arch += " /D$Define" }
$net = if ($ProfileNet) { (Resolve-Path $ProfileNet).Path } else { Join-Path $bin 'mars-0.4.ksn4' }
$exe = Join-Path $bin "$name.exe"

function Invoke-Compile([string]$linkExtra) {
    $bat = Join-Path $out 'build.cmd'
    @"
@call "$vs\VC\Auxiliary\Build\vcvars64.bat" >nul
@cl /nologo /std:c++17 /O2 /GL /EHsc /MT /DNDEBUG $arch /Fo"$out\$name.obj" /Fe"$exe" "$PSScriptRoot\main.cpp" /link /LTCG $linkExtra
"@ | Set-Content -Encoding ascii $bat
    cmd /c $bat
    if ($LASTEXITCODE -ne 0) { throw 'compile failed' }
}

if ($NoPgo -or -not (Test-Path $net)) {
    Invoke-Compile ''
} else {
    $pgd = Join-Path $out "$name.pgd"
    Remove-Item "$out\$name*.pgc", $pgd -ErrorAction SilentlyContinue
    Invoke-Compile "/GENPROFILE:PGD=`"$pgd`""
    # The instrumented binary needs pgort140.dll from the toolset while it is being trained.
    $tools = Get-ChildItem "$vs\VC\Tools\MSVC" | Sort-Object Name -Descending | Select-Object -First 1
    $oldPath = $env:PATH
    $env:PATH = "$($tools.FullName)\bin\Hostx64\x64;$env:PATH"
    $env:VCPROFILE_PATH = $out  # where the training run writes its .pgc counts
    try {
        & $exe $net bench 13 1 64
        if ($LASTEXITCODE -ne 0) { throw 'PGO training run failed' }
        & $exe $net verify 2
        if ($LASTEXITCODE -ne 0) { throw 'PGO verify run failed' }
    } finally { $env:PATH = $oldPath; Remove-Item Env:VCPROFILE_PATH }
    Invoke-Compile "/USEPROFILE:PGD=`"$pgd`""
}
Write-Host "Built $exe"
