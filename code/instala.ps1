# instala.ps1 - installa Spartacus Code da un file .whl locale o da un indirizzo (es. una release su GitHub).
# Uso:
#   .\instala.ps1 -Sorgente .\dist\spartacus_code-0.1.0-py3-none-any.whl
#   .\instala.ps1 -Sorgente https://github.com/iu8lmc/spartacus-ai/releases/download/v0.1.0/spartacus_code-0.1.0-py3-none-any.whl
# Crea un ambiente Python separato in %LOCALAPPDATA%\spartacus-code e vi installa il comando spartacus-code.
# Non modifica il PATH: per usare il comando da ovunque, aggiungi a mano la cartella mostrata alla fine.
param([Parameter(Mandatory = $true)][string]$Sorgente)
$ErrorActionPreference = 'Stop'
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) { throw 'Python non trovato nel PATH.' }
$dir = Join-Path $env:LOCALAPPDATA 'spartacus-code'
if (-not (Test-Path (Join-Path $dir 'Scripts\python.exe'))) { & $py -m venv $dir }
$file = $Sorgente
if ($Sorgente -match '^https://') {
    $file = Join-Path $env:TEMP ([IO.Path]::GetFileName($Sorgente))
    Invoke-WebRequest -Uri $Sorgente -OutFile $file -UseBasicParsing
}
& (Join-Path $dir 'Scripts\python.exe') -m pip install --upgrade $file
if ($LASTEXITCODE -ne 0) { throw 'Installazione non riuscita.' }
Write-Host "Installato. Comando: $(Join-Path $dir 'Scripts\spartacus-code.exe')"
Write-Host "Per usarlo ovunque, aggiungi questa cartella al PATH: $(Join-Path $dir 'Scripts')"
