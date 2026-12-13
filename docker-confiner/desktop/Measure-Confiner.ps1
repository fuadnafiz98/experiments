# Measure only the GUI process. WSL and engine usage are separate.
$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot 'Confiner.exe'
$results = foreach ($run in 1..3) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $app = Start-Process -FilePath $exe -PassThru
    try {
        if (!$app.WaitForInputIdle(15000)) { throw 'No idle window within 15 seconds' }
        $ready = $timer.ElapsedMilliseconds
        $app.Refresh()
        $before = $app.TotalProcessorTime
        $timer.Restart()
        Start-Sleep -Seconds 15
        $app.Refresh()
        $cpu = ($app.TotalProcessorTime - $before).TotalMilliseconds
        [pscustomobject]@{
            Run = $run
            InputIdleMs = $ready
            CpuPctOneCore = [math]::Round(100 * $cpu / $timer.ElapsedMilliseconds, 3)
            WorkingSetMiB = [math]::Round($app.WorkingSet64 / 1MB, 2)
            PrivateMiB = [math]::Round($app.PrivateMemorySize64 / 1MB, 2)
        }
    } finally {
        if (!$app.HasExited) { [void]$app.CloseMainWindow() }
        $app.Dispose()
    }
}
$results | Export-Csv (Join-Path $PSScriptRoot "ui-$(Get-Date -Format yyyyMMdd-HHmmss).csv") -NoTypeInformation
$results
