param([string]$EditorData = 'C:\Program Files\Unity\Hub\Editor\2022.3.62f3c1\Editor\Data')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$env:DOTNET_CLI_HOME = Join-Path $projectRoot 'Artifacts/dotnet-home'
$env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = '1'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
$env:DOTNET_ADD_GLOBAL_TOOLS_TO_PATH = 'false'
$env:NUGET_PACKAGES = Join-Path $projectRoot 'Artifacts/nuget'
Push-Location $projectRoot
try {
    & dotnet build 'Tools/UnityCompileChecks/UnityCompileChecks.csproj' --configuration Release --configfile 'Tools/CoreChecks/NuGet.Config' "-p:UnityData=$EditorData" --verbosity minimal
    if ($LASTEXITCODE -ne 0) { throw 'Unity API compile check failed.' }
    Write-Output 'Unity API syntax compilation passed. This is not a Unity import, Play Mode run, or build.'
} finally { Pop-Location }
