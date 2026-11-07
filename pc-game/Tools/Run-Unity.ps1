param(
    [ValidateSet('Setup','EditTests','PlayTests','VisualTests','Build')]
    [string]$Task = 'Setup',
    [string]$EditorPath = 'C:\Program Files\Unity\Hub\Editor\2022.3.62f3c1\Editor\Unity.exe',
    [int]$TimeoutSeconds = 600
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path -LiteralPath $EditorPath)) { throw "Unity Editor missing: $EditorPath" }
$artifacts = Join-Path $projectRoot 'Artifacts'
New-Item -ItemType Directory -Path $artifacts -Force | Out-Null
$log = Join-Path $artifacts ('unity-' + $Task.ToLowerInvariant() + '.log')
$isTest = $Task -in @('EditTests','PlayTests','VisualTests')
$resultName = switch ($Task) { 'EditTests' { 'editmode-results.xml' }; 'PlayTests' { 'playmode-results.xml' }; 'VisualTests' { 'visual-results.xml' } }
$resultPath = if ($isTest) { Join-Path $artifacts $resultName } else { $null }
# Reject an editor that still owns the project instead of launching a second instance.
$lockPath = Join-Path $projectRoot 'Temp/UnityLockfile'
if (Test-Path -LiteralPath $lockPath) {
    try { $lockProbe = [System.IO.File]::Open($lockPath, 'Open', 'ReadWrite', 'None'); $lockProbe.Dispose() }
    catch { throw 'This project is already open in Unity. Close its editor and wait for exit before retrying.' }
}
$arguments = @('-batchmode', '-silent-crashes', '-projectPath', ('"' + $projectRoot + '"'), '-logFile', ('"' + $log + '"'))
if ($Task -ne 'VisualTests') { $arguments += '-nographics' }
switch ($Task) {
    'Setup' { $arguments += @('-quit', '-executeMethod', 'MotionBeat.Editor.ProjectSetup.Generate') }
    'Build' { $arguments += @('-quit', '-executeMethod', 'MotionBeat.Editor.ProjectSetup.BuildWindows') }
    'EditTests' { $arguments += @('-runTests', '-testPlatform', 'EditMode', '-testResults', ('"' + (Join-Path $artifacts 'editmode-results.xml') + '"')) }
    'PlayTests' { $arguments += @('-runTests', '-testPlatform', 'PlayMode', '-testFilter', 'MotionBeat.Tests.WorkflowPlayTests', '-testResults', ('"' + $resultPath + '"')) }
    'VisualTests' { $arguments += @('-runTests', '-testPlatform', 'PlayMode', '-testFilter', 'MotionBeat.Tests.VisualSmokeTests', '-testResults', ('"' + $resultPath + '"')) }
}
$startedUtc = [DateTime]::UtcNow
$process = Start-Process -FilePath $EditorPath -ArgumentList $arguments -PassThru -WindowStyle Hidden
$process.Id | Set-Content -LiteralPath (Join-Path $artifacts ('unity-' + $Task.ToLowerInvariant() + '.pid'))
$completedAt = $null
$forcedCleanup = $false
while (-not $process.WaitForExit(1000)) {
    if ($isTest -and (Test-Path -LiteralPath $resultPath) -and
        (Get-Item -LiteralPath $resultPath).LastWriteTimeUtc -ge $startedUtc) {
        try {
            [xml]$saved = Get-Content -LiteralPath $resultPath -Raw
            if ($saved.'test-run'.result -and $null -eq $completedAt) { $completedAt = [DateTime]::UtcNow }
        } catch { } # A partially written report does not indicate test completion.
    }
    if ($null -ne $completedAt -and ([DateTime]::UtcNow - $completedAt).TotalSeconds -gt 30) {
        $process.Kill(); $process.WaitForExit(); $forcedCleanup = $true
        Write-Warning 'The fresh test report is complete, but Unity shutdown stalled. Only this runner was terminated.'
        break
    }
    if (([DateTime]::UtcNow - $startedUtc).TotalSeconds -gt $TimeoutSeconds) {
        $process.Kill(); $process.WaitForExit()
        throw "Unity timed out. Inspect $log"
    }
}
Write-Output "Unity task: $Task; exit: $($process.ExitCode); log: $log"
if ($process.ExitCode -ne 0 -and -not $forcedCleanup) {
    if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 55 }
    throw 'Unity task failed.'
}
if ($Task -eq 'Setup' -and -not (Test-Path -LiteralPath (Join-Path $artifacts 'setup-result.json'))) {
    throw 'Unity did not produce a setup result.'
}
if ($isTest) {
    if ((Get-Item -LiteralPath $resultPath).LastWriteTimeUtc -lt $startedUtc) { throw 'No fresh test report was produced.' }
    [xml]$results = Get-Content -LiteralPath $resultPath -Raw
    $run = $results.'test-run'
    Write-Output "Tests: $($run.total); passed: $($run.passed); failed: $($run.failed); result: $($run.result)"
    if ($run.result -ne 'Passed' -or [int]$run.failed -gt 0 -or [int]$run.total -eq 0) { throw 'Unity tests did not pass.' }
    @{ task = $Task; total = [int]$run.total; passed = [int]$run.passed; failed = [int]$run.failed;
        forcedShutdownCleanup = $forcedCleanup; exitCode = $process.ExitCode; utc = [DateTime]::UtcNow.ToString('o') } |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $artifacts ($Task.ToLowerInvariant() + '-summary.json'))
}
