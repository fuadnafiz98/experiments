# End-to-end WSL client benchmark against an existing, running ConfinerLab engine.
# Starts isolated temporary workloads only when -Load is specified.
param([switch]$Load)
$ErrorActionPreference = 'Stop'
$dir = Join-Path $PSScriptRoot ("results-" + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path $dir | Out-Null
function Invoke-Lab {
    $result = & wsl.exe -d ConfinerLab --exec @args
    if ($LASTEXITCODE -ne 0) { throw "WSL command failed with $LASTEXITCODE" }
    $result
}
$client = @('docker','--host','unix:///var/run/docker.sock')
Invoke-Lab @client version | Set-Content (Join-Path $dir 'version.txt')
function Measure-List([string]$phase) {
    $runs = foreach ($i in 1..10) {
        $clock = [Diagnostics.Stopwatch]::StartNew()
        $rows = @(Invoke-Lab @client ps -a --no-trunc --format '{{.ID}}|{{.Names}}|{{.State}}|{{.Status}}|{{.Image}}|{{.Ports}}')
        $clock.Stop()
        $app = Get-Process -Name Confiner -ErrorAction SilentlyContinue | Select-Object -First 1
        [pscustomobject]@{
            Phase=$phase
            Trial=$i
            Containers=$rows.Count
            ClientMs=$clock.ElapsedMilliseconds
            AppWorkingSetMiB=[math]::Round($app.WorkingSet64/1MB,2)
            Responding=$app.Responding
            HostFreeMiB=[math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1024)
        }
    }
    $runs | Export-Csv (Join-Path $dir "$phase.csv") -NoTypeInformation
}
Measure-List 'idle'
if ($Load) {
    $linuxPath = Invoke-Lab wslpath -a $PSScriptRoot
    Invoke-Lab /usr/bin/python3 -V
    $digest = 'alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f'
    Invoke-Lab @client pull $digest
    foreach ($suite in 'LoadTest','ComposeTest') {
        $job = Start-Job -ArgumentList $linuxPath,$suite -ScriptBlock {
            param($folder,$name)
            & wsl.exe -d ConfinerLab --exec /usr/bin/env -u DOCKER_CONTEXT DOCKER_HOST=unix:///var/run/docker.sock /usr/bin/python3 -B "$folder/$name.py"
            if ($LASTEXITCODE -ne 0) { throw "$name failed" }
        }
        try {
            $i = 0
            do {
                Measure-List "$suite-$i"
                $i++
                Start-Sleep -Seconds 2
            } while ($job.State -in 'Running','NotStarted')
        } finally {
            $job | Wait-Job | Out-Null
            $job | Receive-Job | Set-Content (Join-Path $dir "$suite.csv")
            $job | Remove-Job
        }
    }
}
Write-Host "Measurements saved to $dir"
