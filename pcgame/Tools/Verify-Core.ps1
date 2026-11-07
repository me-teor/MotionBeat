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
    & dotnet restore 'Tools/CoreChecks/CoreChecks.csproj' --configfile 'Tools/CoreChecks/NuGet.Config' --verbosity quiet
    if ($LASTEXITCODE -ne 0) { throw 'Core restore failed.' }
    & dotnet run --project 'Tools/CoreChecks/CoreChecks.csproj' --configuration Release --no-restore
    if ($LASTEXITCODE -ne 0) { throw 'Core checks failed.' }
} finally { Pop-Location }
