# Cria (ou recria) a tarefa agendada do Windows que renova o token do Garmin.
# Roda: ao entrar no Windows (2 min depois, para a internet conectar) e todo dia às 07:00 e 19:00.
# Se o PC estiver desligado no horário, roda assim que ligar.
# Uso, na pasta app-treinos-backend:
#   powershell -ExecutionPolicy Bypass -File scripts\agendar_token_garmin.ps1

$pasta = Split-Path -Parent $PSScriptRoot
$pyw = (Get-Command pyw -ErrorAction SilentlyContinue).Source
if (-not $pyw) { Write-Host "Nao achei o pyw (vem junto com o Python). Reinstale o Python marcando 'py launcher'."; exit 1 }

$acao = New-ScheduledTaskAction -Execute $pyw -Argument "scripts\enviar_token_garmin.py" -WorkingDirectory $pasta
$aoEntrar = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$aoEntrar.Delay = "PT2M"
$manha = New-ScheduledTaskTrigger -Daily -At 7am
$noite = New-ScheduledTaskTrigger -Daily -At 7pm
$config = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
          -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
$quem = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName "Treinos - token do Garmin" -Action $acao -Trigger $aoEntrar, $manha, $noite `
    -Settings $config -Principal $quem -Description "Renova o acesso do app de treinos ao Garmin (scripts\enviar_token_garmin.py)." -Force | Out-Null

Write-Host "Tarefa criada. Rodando agora uma vez para testar..."
Start-ScheduledTask -TaskName "Treinos - token do Garmin"
Start-Sleep -Seconds 15
Get-Content (Join-Path $pasta "enviar_token_garmin.log") -Tail 3 -ErrorAction SilentlyContinue
