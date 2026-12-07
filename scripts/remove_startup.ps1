$ErrorActionPreference = 'Stop'
$taskName = 'Luca Assistente Financeiro'
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host 'Inicialização automática removida. O Luca não será mais iniciado no logon.' -ForegroundColor Green
} else {
    Write-Host 'A tarefa de inicialização automática não estava instalada.'
}
