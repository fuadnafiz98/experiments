# Windows PowerShell 5.1 or later. No Docker API calls during sampling.
param(
    [ValidateSet('baseline','candidate')] [string]$Trial = 'baseline',
    [ValidateRange(2,60)] [int]$Minutes = 6
)
$ErrorActionPreference = 'Stop'
$file = Join-Path $PSScriptRoot "$Trial-$(Get-Date -Format yyyyMMdd-HHmmss).csv"
$clock = [Diagnostics.Stopwatch]::StartNew()
$announced = $false
Write-Host "Sampling to $file. Leave the test engine stopped for 60 seconds."
while ($clock.Elapsed.TotalMinutes -lt $Minutes) {
    if (!$announced -and $clock.Elapsed.TotalSeconds -ge 60) {
        Write-Host 'Start the test engine now. Note when it is ready and any symptoms.'
        $announced = $true
    }
    $mem = Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory
    $cpu = Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter "Name='_Total'"
    $disk = Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk -Filter "Name='_Total'"
    $vm = Get-Process -Name 'vmmem*' -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum
    [pscustomobject]@{
        Time = (Get-Date).ToString('o')
        Seconds = [int]$clock.Elapsed.TotalSeconds
        CpuPct = $cpu.PercentProcessorTime
        AvailableMB = $mem.AvailableMBytes
        PageReadsPerSec = $mem.PageReadsPersec
        DiskQueue = $disk.CurrentDiskQueueLength
        DiskBytesPerSec = $disk.DiskBytesPersec
        VmWorkingSetMiB = [math]::Round($vm.Sum / 1MB)
        SystemDriveFreeGiB = [math]::Round((Get-PSDrive -Name ($env:SystemDrive.TrimEnd(':'))).Free / 1GB, 1)
    } | Export-Csv -Path $file -NoTypeInformation -Append
    Start-Sleep -Seconds 3
}
Write-Host "Saved $file"
