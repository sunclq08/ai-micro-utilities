[CmdletBinding()]
param(
    [Parameter(Mandatory)] [ValidateSet('Recover', 'Watch', 'Notify')] [string] $Mode,
    [Parameter(Mandatory)] [string] $DockerPath,
    [string] $ExpectedDate
)

$ErrorActionPreference = 'Stop'
$factoryRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $factoryRoot 'docker\docker-compose.yml'
$journalDirectory = Join-Path $factoryRoot 'logs'
$journal = Join-Path $journalDirectory 'factory-operations.log'
$eventSource = 'AI Income Factory Operations'
$eventSourceInstalled = Test-Path -LiteralPath "HKLM:\SYSTEM\CurrentControlSet\Services\EventLog\Application\$eventSource"
$encoding = [Text.UTF8Encoding]::new($false)
if (!(Test-Path -LiteralPath $journalDirectory)) { New-Item -ItemType Directory -Path $journalDirectory -Force | Out-Null }

function Get-JournalEntries {
    if (Test-Path -LiteralPath $journal -PathType Leaf) {
        foreach ($line in Get-Content -LiteralPath $journal -Encoding utf8 -Tail 160) {
            try { ConvertFrom-Json -InputObject $line -ErrorAction Stop } catch { continue }
        }
    }
}

function Write-Record {
    param([string] $Kind, [string] $Status, [string] $ScheduleDate, [string] $Detail, [int] $EventId = 0)
    $key = "$Kind/$ScheduleDate/$Status"
    $events = @(Get-JournalEntries)
    if ($Kind -eq 'watch' -and !$EventId -and @($events | Where-Object { $_.key -eq $key }).Count) { return }
    if ($EventId -and @($events | Where-Object { $_.key -eq $key -and ($_.windowsEvent -or !$eventSourceInstalled) }).Count) { return }

    $written = $false
    if ($EventId -and $eventSourceInstalled) {
        try {
            Write-EventLog -LogName Application -Source $eventSource -EventId $EventId -EntryType Warning `
                -Message "[$ScheduleDate KST] $Detail" -ErrorAction Stop
            $written = $true
        } catch {
            Write-Warning "Application event was unavailable. The alert is recorded in $journal."
        }
    }
    $record = [ordered]@{
        at = [DateTimeOffset]::UtcNow.ToString('o'); key = $key; kind = $Kind; status = $Status
        scheduleDate = $ScheduleDate; detail = $Detail; eventId = $EventId; windowsEvent = $written
        windowsSession = (Get-Process -Id $PID).SessionId
    }
    $json = $record | ConvertTo-Json -Compress
    [IO.File]::AppendAllText($journal, $json + [Environment]::NewLine, $encoding)
    Write-Output $json
}

function Invoke-FactoryDocker {
    param([string[]] $Arguments, [int] $TimeoutSec = 15)
    $commandLine = foreach ($argument in $Arguments) {
        if ($argument -match '["\r\n]') { throw 'Unexpected quoting in a Docker argument.' }
        if ($argument -match '\s') { '"' + $argument + '"' } else { $argument }
    }
    $processInfo = [Diagnostics.ProcessStartInfo]::new()
    $processInfo.FileName = $DockerPath
    $processInfo.Arguments = $commandLine -join ' '
    $processInfo.WorkingDirectory = $factoryRoot
    $processInfo.UseShellExecute = $false
    $processInfo.CreateNoWindow = $true
    $processInfo.RedirectStandardOutput = $true
    $processInfo.RedirectStandardError = $true
    $processInfo.StandardOutputEncoding = $encoding
    $processInfo.StandardErrorEncoding = $encoding
    $child = [Diagnostics.Process]::Start($processInfo)
    try {
        $stdout = $child.StandardOutput.ReadToEndAsync()
        $stderr = $child.StandardError.ReadToEndAsync()
        if (!$child.WaitForExit($TimeoutSec * 1000)) {
            $child.Kill()
            throw "Docker command timed out after $TimeoutSec seconds."
        }
        $outText = $stdout.GetAwaiter().GetResult().Trim()
        if ($child.ExitCode -ne 0) {
            $detail = $stderr.GetAwaiter().GetResult().Trim()
            if (!$detail) { $detail = $outText }
            if ($detail.Length -gt 700) { $detail = $detail.Substring(0, 700) }
            throw "Docker exited $($child.ExitCode). $detail"
        }
        return $outText
    } finally {
        $child.Dispose()
    }
}

function Test-FactoryEngine {
    try {
        $versionText = Invoke-FactoryDocker -Arguments @('--context', 'desktop-linux', 'info', '--format', '{{.ServerVersion}}') -TimeoutSec 6
        return [bool]$versionText
    } catch {
        return $false
    }
}

function Start-FactoryStack {
    if (!(Test-FactoryEngine)) {
        for ($attempt = 1; $attempt -le 2; $attempt++) {
            try { Invoke-FactoryDocker -Arguments @('desktop', 'start', '--detach', '--timeout', '12') -TimeoutSec 15 | Out-Null }
            catch { Write-Warning $_.Exception.Message }
            $deadline = [DateTime]::UtcNow.AddSeconds(60)
            do {
                if (Test-FactoryEngine) { break }
                Start-Sleep -Seconds 3
            } while ([DateTime]::UtcNow -lt $deadline)
            if (Test-FactoryEngine) { break }
        }
        if (!(Test-FactoryEngine)) { throw 'Docker Desktop Linux engine did not become reachable.' }
    }

    $prefix = @('--context', 'desktop-linux', 'compose', '-f', $composeFile)
    Invoke-FactoryDocker -Arguments ($prefix + @('up', '-d', '--no-build', '--wait', '--wait-timeout', '110', 'n8n', 'ollama')) -TimeoutSec 125 | Out-Null
    return Invoke-FactoryDocker -Arguments ($prefix + @('exec', '-T', 'n8n', 'python3', '-B', '-X', 'utf8',
        '/opt/ai-income-factory/scripts/health_check.py', '--container', '--wait', '30')) -TimeoutSec 45
}

$seoul = [TimeZoneInfo]::FindSystemTimeZoneById('Korea Standard Time')
$seoulNow = [TimeZoneInfo]::ConvertTime([DateTimeOffset]::UtcNow, $seoul)
$currentDay = $seoulNow.ToString('yyyy-MM-dd')

if ($Mode -eq 'Recover') {
    try {
        $health = Start-FactoryStack
        Write-Record -Kind recover -Status healthy -ScheduleDate $currentDay -Detail ($health -replace '\r?\n', ' | ')
    } catch {
        Write-Record -Kind recover -Status recovery_failed -ScheduleDate $currentDay -Detail $_.Exception.Message -EventId 4204
        exit 1
    }
    $watchTask = Get-ScheduledTask -TaskName 'AI Income Factory - Watch Scheduled Run' -TaskPath '\' -ErrorAction SilentlyContinue
    if ($watchTask -and $watchTask.State -ne 'Running') {
        try { Start-ScheduledTask -InputObject $watchTask -ErrorAction Stop }
        catch { Write-Warning 'The post-recovery audit could not be started. Its schedule remains available.' }
    }
    exit 0
}

if ($Mode -eq 'Notify') {
    $entries = @(Get-JournalEntries)
    $shown = @($entries | Where-Object { $_.kind -eq 'shown' } | Select-Object -ExpandProperty detail)
    $latestRecover = $entries | Where-Object { $_.kind -eq 'recover' } | Select-Object -Last 1
    $pending = @($entries | Where-Object {
        $_.eventId -gt 0 -and $_.key -notin $shown -and ($_.kind -ne 'recover' -or $latestRecover.status -ne 'healthy')
    } | Select-Object -Last 3)
    if ($pending.Count -and (Get-Process -Id $PID).SessionId -gt 0) {
        $message = ($pending | ForEach-Object { '[' + $_.scheduleDate + '] ' + $_.detail }) -join "`r`n`r`n"
        $notifyShell = New-Object -ComObject WScript.Shell
        $null = $notifyShell.Popup($message, 18, 'AI Income Factory - Operational alert', 48)
        foreach ($entry in $pending) {
            Write-Record -Kind shown -Status displayed -ScheduleDate $entry.scheduleDate -Detail $entry.key
        }
    }
    exit 0
}

$day = $seoulNow.Date
if ($ExpectedDate) {
    $day = [DateTime]::ParseExact($ExpectedDate, 'yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
} elseif ($seoulNow.TimeOfDay.TotalMinutes -lt 140) {
    $day = $day.AddDays(-1)
}
$dayText = $day.ToString('yyyy-MM-dd')
$slot = [DateTime]::SpecifyKind($day.AddHours(2), [DateTimeKind]::Unspecified)
$slotUtc = [TimeZoneInfo]::ConvertTimeToUtc($slot, $seoul)
if ([DateTime]::UtcNow -lt $slotUtc.AddMinutes(20)) { throw 'The 02:20 KST grace period has not expired.' }

$prefix = @('--context', 'desktop-linux', 'compose', '-f', $composeFile)
try {
    $payload = Invoke-FactoryDocker -Arguments ($prefix + @('exec', '-T', 'n8n', 'node', '--disable-warning=ExperimentalWarning',
        '/opt/ai-income-factory/scripts/check_scheduled_run.cjs', $slotUtc.ToString('o'))) -TimeoutSec 18
    $run = ConvertFrom-Json -InputObject $payload
} catch {
    Write-Record -Kind watch -Status unavailable -ScheduleDate $dayText -Detail 'Cannot read the 02:00 n8n execution. Check Docker Desktop and n8n readiness.' -EventId 4202
    exit 2
}

switch ($run.outcome) {
    'pr_created' {
        Write-Record -Kind watch -Status pr_created -ScheduleDate $dayText -Detail "Execution $($run.execution) opened $($run.url)"
        exit 0
    }
    'already_has_pr' {
        Write-Record -Kind watch -Status already_has_pr -ScheduleDate $dayText -Detail "Execution $($run.execution) reconciled $($run.url)"
        exit 0
    }
    'missed' {
        Write-Record -Kind watch -Status missed -ScheduleDate $dayText -Detail 'No 02:00 KST scheduled execution was recorded by 02:20.' -EventId 4201
        exit 2
    }
    default {
        Write-Record -Kind watch -Status $run.outcome -ScheduleDate $dayText `
            -Detail "02:00 KST execution $($run.execution) did not open a new PR. Result: $($run.outcome). Last step: $($run.lastNode)." -EventId 4203
        exit 2
    }
}
