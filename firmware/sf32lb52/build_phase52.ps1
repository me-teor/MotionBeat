# Phase 5.2 固件构建脚本 — 可移植版本
#
# 环境变量配置（必须预先设置）：
#   SIFLI_SDK_ROOT  — SiFli SDK 安装根目录（如 D:\software\SiFiliSDK\SiFli-SDK\v2.5.1）
#   SIFLI_LINK      — ASCII Junction 路径（如 C:\sifli_link → %USERPROFILE%\.sifli）
#
# 可选环境变量（有默认值）：
#   SIFLI_ENV_HASH  — SDK 环境哈希（默认从标准路径推断）
#   BOARD           — 目标板型（默认 sf32lb52-lcd_52d）
#   JOBS            — 并行编译数（默认 8）

# ── 环境检查 ──

$sdkRoot = $env:SIFLI_SDK_ROOT
if (-not $sdkRoot) {
    Write-Host "ERROR: SIFLI_SDK_ROOT is not set." -ForegroundColor Red
    Write-Host "       Point it to the SiFli-SDK version directory, e.g. D:\software\SiFiliSDK\SiFli-SDK\v2.5.1"
    exit 1
}
if (-not (Test-Path $sdkRoot)) {
    Write-Host "ERROR: SIFLI_SDK_ROOT '$sdkRoot' does not exist." -ForegroundColor Red
    exit 1
}

$linkRoot = $env:SIFLI_LINK
if (-not $linkRoot) {
    Write-Host "ERROR: SIFLI_LINK is not set." -ForegroundColor Red
    Write-Host "       Set it to the ASCII junction path, e.g. C:\sifli_link"
    Write-Host "       Create junction: mklink /J C:\sifli_link %USERPROFILE%\.sifli"
    exit 1
}
if (-not (Test-Path $linkRoot)) {
    Write-Host "ERROR: SIFLI_LINK '$linkRoot' does not exist." -ForegroundColor Red
    Write-Host "       Create junction: mklink /J $linkRoot %USERPROFILE%\.sifli"
    exit 1
}

$board = if ($env:BOARD) { $env:BOARD } else { 'sf32lb52-lcd_52d' }
$jobs  = if ($env:JOBS)  { $env:JOBS  } else { 8 }

# ── 推断环境哈希（如果未显式设置） ──

$envHash = $env:SIFLI_ENV_HASH
if (-not $envHash) {
    $envDefault = Join-Path $linkRoot 'envs\default'
    if (Test-Path $envDefault) {
        $hashDir = Get-ChildItem $envDefault -Directory | Select-Object -First 1
        if ($hashDir) { $envHash = $hashDir.Name }
    }
    if (-not $envHash) {
        Write-Host "ERROR: Cannot infer SIFLI_ENV_HASH from '$envDefault'." -ForegroundColor Red
        Write-Host "       Set SIFLI_ENV_HASH explicitly."
        exit 1
    }
}

# ── 工具链路径 ──

$pythonEnv = "$linkRoot\envs\default\$envHash\python"
$gccBin    = "$linkRoot\tools\arm-none-eabi-gcc\14.2.1\bin"
$sconsBin  = "$pythonEnv\Scripts"
$sftoolBin = "$linkRoot\tools\sftool\0.2.5"
$sdkExeBin = "$linkRoot\tools\sdk-exe\0.1.1"
$cmakeBin  = "$linkRoot\tools\cmake\3.30.2\bin"
$ninjaBin  = "$linkRoot\tools\ninja\1.13.2"
$sdkTools  = "$sdkRoot\tools"

# ── 验证关键路径存在 ──

$criticalPaths = @{
    'Python env'  = $pythonEnv
    'ARM GCC'     = $gccBin
    'SCons'       = $sconsBin
    'SDK tools'   = $sdkTools
}
foreach ($name in $criticalPaths.Keys) {
    $p = $criticalPaths[$name]
    if (-not (Test-Path $p)) {
        Write-Host "ERROR: $name path not found: $p" -ForegroundColor Red
        exit 1
    }
}

# ── 设置环境变量 ──

$env:SIFLI_SDK_PATH             = $sdkRoot
$env:SIFLI_SDK                  = $sdkRoot
$env:SIFLI_SDK_VERSION          = '2.5'
$env:SIFLI_SDK_PROFILE          = 'default'
$env:SIFLI_SDK_PYTHON_ENV_PATH  = $pythonEnv
$env:CONAN_HOME                 = "$linkRoot\envs\default\$envHash\conan"
$env:ENV_ROOT                   = $pythonEnv
$env:PKGS_ROOT                  = "$linkRoot\rt-pkg"
$env:PKGS_DIR                   = "$linkRoot\rt-pkg"
$env:RTT_CC                     = 'gcc'
$env:RTT_EXEC_PATH              = $gccBin
$env:PYTHONPATH                 = "$sdkRoot\tools\build"
$env:LEGACY_ENV                 = '1'

$sdkPaths = "$sconsBin;$sdkExeBin;$sftoolBin;$cmakeBin;$ninjaBin;$gccBin;$sdkTools"
$env:PATH = "$sdkPaths;$env:PATH"

# ── 环境信息输出 ──

Write-Host "=== SDK Environment ===" -ForegroundColor Cyan
Write-Host "SIFLI_SDK       = $env:SIFLI_SDK"
Write-Host "SIFLI_LINK      = $linkRoot"
Write-Host "RTT_EXEC_PATH   = $env:RTT_EXEC_PATH"
Write-Host "Board           = $board"
Write-Host "Jobs            = $jobs"
Write-Host ""

Write-Host "=== Tool Versions ===" -ForegroundColor Cyan
$pyVer = & "$pythonEnv\python.exe" --version 2>&1
Write-Host "Python: $pyVer"
$sconsVer = & "$sconsBin\scons.exe" --version 2>&1 | Select-Object -First 1
Write-Host "SCons: $sconsVer"
$armVer = & "$gccBin\arm-none-eabi-gcc.exe" --version 2>&1 | Select-Object -First 1
Write-Host "ARM GCC: $armVer"
Write-Host ""

# ── 定位项目目录（脚本自身位置向上推导） ──

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = Join-Path $scriptDir 'project'
if (-not (Test-Path $projectDir)) {
    Write-Host "ERROR: project directory not found at $projectDir" -ForegroundColor Red
    exit 1
}

Set-Location $projectDir
Write-Host "=== Build Directory ===" -ForegroundColor Cyan
Get-Location
Write-Host ""

# ── 执行构建 ──

Write-Host "=== Starting Build: scons --board=$board -j$jobs --keep-going ===" -ForegroundColor Cyan
Write-Host "Build started at: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
$sconsOutput = & "$sconsBin\scons.exe" --board=$board -j$jobs --keep-going 2>&1
$buildResult = $LASTEXITCODE

$sconsOutput | ForEach-Object { Write-Host $_ }
Write-Host ""
Write-Host "Build finished at: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
Write-Host "=== Build Exit Code: $buildResult ===" -ForegroundColor $(if ($buildResult -eq 0) {'Green'} else {'Red'})

# ── 检查关键产物 ──

Write-Host ""
Write-Host "=== Build Artifacts ===" -ForegroundColor Cyan
$buildDir = Join-Path $projectDir "build_${board}_hcpu"

$artifacts = @(
    'bootloader\bootloader.elf',
    'bootloader\bootloader.bin',
    'main.elf',
    'main.bin',
    'main.map',
    'ftab\ftab.elf',
    'ftab\ftab.bin'
)

foreach ($art in $artifacts) {
    $fullPath = Join-Path $buildDir $art
    if (Test-Path $fullPath) {
        $size = (Get-Item $fullPath).Length
        Write-Host "  OK       $art ($size bytes)" -ForegroundColor Green
    } else {
        Write-Host "  MISSING  $art" -ForegroundColor Yellow
    }
}

exit $buildResult
