# Run from an elevated PowerShell session to register the Windows boot task.
# powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\register_startup.ps1
[CmdletBinding()]
param(
    [string] $PythonPath = '',
    [switch] $RunWorker
)

$ErrorActionPreference = 'Stop'
$factoryRoot = Split-Path -Parent $PSScriptRoot
if (!$PythonPath) {
    $PythonPath = Join-Path $factoryRoot '.venv\Scripts\python.exe'
}
$python = (Resolve-Path -LiteralPath $PythonPath).ProviderPath
if (!(Test-Path -LiteralPath (Join-Path $factoryRoot 'npu_worker\app.py') -PathType Leaf)) {
    throw 'The native worker source is missing from npu_worker\app.py.'
}

if ($RunWorker) {
    $workerDirectory = Join-Path $factoryRoot 'npu_worker'
    $worker = Start-Process -FilePath $python -WorkingDirectory $factoryRoot -WindowStyle Hidden -Wait -PassThru `
        -ArgumentList '-X utf8 -m uvicorn npu_worker.app:app --host 0.0.0.0 --port 8001 --workers 1' `
        -RedirectStandardOutput (Join-Path $workerDirectory 'startup.stdout.log') `
        -RedirectStandardError (Join-Path $workerDirectory 'startup.stderr.log')
    exit $worker.ExitCode
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$windowsPrincipal = [Security.Principal.WindowsPrincipal]::new($identity)
if (!$windowsPrincipal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Administrator elevation is required to register the Windows boot trigger.'
}

$taskName = 'AI Income Factory - Native NPU Worker'
$taskPath = '\'
$arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "{0}" -RunWorker -PythonPath "{1}"' -f $PSCommandPath, $python
$taskAction = New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') `
    -Argument $arguments -WorkingDirectory $factoryRoot
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = 'PT30S'
# Run before user sign-in with the current account's limited privilege and no stored password.
$taskPrincipal = New-ScheduledTaskPrincipal -UserId $identity.User.Value -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -StartWhenAvailable -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval ([TimeSpan]::FromMinutes(1)) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

$existing = Get-ScheduledTask -TaskName $taskName -TaskPath $taskPath -ErrorAction SilentlyContinue
if ($existing -and !($existing.Actions.Arguments -like "*-File `"$PSCommandPath`" -RunWorker*")) {
    throw "The task '$taskName' already exists and points to a different script."
}
Register-ScheduledTask -TaskName $taskName -TaskPath $taskPath -Action $taskAction -Trigger $trigger `
    -Principal $taskPrincipal -Settings $settings -Description 'Starts the Windows-native OpenVINO worker on port 8001 at boot.' -Force | Out-Null
Get-ScheduledTask -TaskName $taskName -TaskPath $taskPath
