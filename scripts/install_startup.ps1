$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$taskName = 'Luca Assistente Financeiro'
$pythonw = Join-Path $projectRoot '.venv\Scripts\pythonw.exe'

if (-not (Test-Path $pythonw)) {
    Write-Host 'Ambiente Python do Luca não encontrado.' -ForegroundColor Yellow
    Write-Host 'Execute iniciar.bat uma vez para instalar as dependências e depois tente novamente.'
    exit 1
}

$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $pythonw -Argument '-m app.service' -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Days 3650) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Inicia o painel local e o bot Telegram do Luca no logon do Windows.' -Force | Out-Null
Write-Host "Inicialização automática instalada para: $user" -ForegroundColor Green
Write-Host 'O Luca será iniciado em segundo plano sempre que esta conta entrar no Windows.'

try {
    Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2 | Out-Null
    Write-Host 'O Luca já está em execução. A tarefa será usada no próximo logon.' -ForegroundColor Cyan
} catch {
    Start-ScheduledTask -TaskName $taskName
    Write-Host 'Tarefa iniciada agora. O painel ficará disponível em http://127.0.0.1:8000.' -ForegroundColor Cyan
}
