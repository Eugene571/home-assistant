# Деплой на VPS с ПК: упаковать проект, отправить по SSH, запустить deploy/install.sh на сервере.
# Запуск из папки проекта (или откуда угодно):  powershell -ExecutionPolicy Bypass -File deploy\push.ps1
param(
  [string]$Ip = "79.174.85.163",
  [string]$User = "root",
  [string]$Key = "$env:USERPROFILE\.ssh\home_assistant_ssh",
  [switch]$SkipInstall   # только залить файлы, без install.sh
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
  if (-not (Test-Path -LiteralPath $Key)) { throw "Ключ не найден: $Key (укажите -Key <путь>)" }
  $archive = Join-Path $env:TEMP "home-assistant.tgz"
  if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive -Force }

  Write-Host "==> Упаковка $root" -ForegroundColor Green
  # .env едет с нами (секреты), кэши, логи, локальные dsh-home/data и SSH-ключи — нет
  tar --exclude=.git --exclude=__pycache__ --exclude=.pytest_cache --exclude="*.egg-info" `
      --exclude=logs --exclude=data --exclude=dsh-home --exclude=dsh/patches/generated `
      --exclude=workspace/inbox --exclude="home_assistant_ssh*" --exclude=.smoke-libs `
      -czf $archive .
  if ($LASTEXITCODE -ne 0) { throw "tar завершился с ошибкой $LASTEXITCODE" }
  "{0:N1} МБ" -f ((Get-Item $archive).Length / 1MB)

  Write-Host "==> Загрузка на $User@$Ip" -ForegroundColor Green
  scp -i $Key $archive "${User}@${Ip}:/tmp/home-assistant.tgz"
  if ($LASTEXITCODE -ne 0) { throw "scp завершился с ошибкой $LASTEXITCODE" }

  $remote = "mkdir -p /opt/home-assistant && tar -xzf /tmp/home-assistant.tgz -C /opt/home-assistant && rm -f /tmp/home-assistant.tgz"
  if (-not $SkipInstall) { $remote += " && cd /opt/home-assistant && bash deploy/install.sh" }
  Write-Host "==> На сервере: $remote" -ForegroundColor Green
  ssh -i $Key "${User}@${Ip}" $remote
  if ($LASTEXITCODE -ne 0) { throw "ssh завершился с ошибкой $LASTEXITCODE" }
  Write-Host "==> Готово. Логи на сервере: journalctl -u tg-assistant -f" -ForegroundColor Green
}
finally {
  Pop-Location
}
