# spartacus-code.ps1 - riga di comando di Spartacus Code (PowerShell).
# Esempi:
#   .\spartacus-code.ps1 ask  --file ..\web\spartacus_chat.py "cosa fa questa funzione?"
#   .\spartacus-code.ps1 edit --file ..\web\spartacus_chat.py "aggiungi un commento alla funzione chiama_locale"
#   .\spartacus-code.ps1 edit --motore claude --file prova.py "rendi più sicura la lettura del file"   (invia ad Anthropic, chiede conferma)
# Il motore locale usa la chat di Spartacus (porta 8090) e non manda nulla fuori dal PC.
# Per il motore claude serve la variabile ANTHROPIC_API_KEY nell'ambiente di questa sessione:
#   $env:ANTHROPIC_API_KEY = "..."   (la chiave resta solo in questa finestra, non va salvata nel repository)
param([Parameter(ValueFromRemainingArguments = $true)] $Args)
$script = Join-Path $PSScriptRoot 'spartacus_code.py'
$python = 'E:\ssdram\motore\venv_conv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }
& $python -I -X utf8 $script @Args
exit $LASTEXITCODE
