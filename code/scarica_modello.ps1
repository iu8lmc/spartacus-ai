# Scarica il modello Qwen4-35B-A3B (UD-Q3_K_XL, GGUF) da Hugging Face e ne verifica l'impronta SHA-256.
#
# Licenza del modello: Apache-2.0 (pagina ufficiale unsloth/Qwen4-35B-A3B-GGUF, non richiede accesso).
#
# Uso:
#   .\scarica_modello.ps1                       # scarica in %LOCALAPPDATA%\spartacus-code\modelli
#   .\scarica_modello.ps1 -Cartella D:\modelli  # cartella scelta
#
# Lo script riprende un download interrotto e non sovrascrive un file già verificato.

param(
    [string]$Cartella = (Join-Path $env:LOCALAPPDATA "spartacus-code\modelli")
)

$ErrorActionPreference = "Stop"

$base = "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/resolve/main/UD-Q3_K_XL"

# Nome del file, dimensione attesa in byte e SHA-256 (presi dall'elenco dei file del repository ufficiale).
$file = @(
    @{ Nome = "Qwen4-35B-A3B-UD-Q3_K_XL-00001-of-00002.gguf"; Byte = 19360743520; Sha256 = "8f74f0d5a9dda914c5dc2046249002d529cdbb84155559514921779d68b61810" },
    @{ Nome = "Qwen4-35B-A3B-UD-Q3_K_XL-00002-of-00002.gguf"; Byte = 11520258240; Sha256 = "419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4" }
)

$curl = Get-Command curl.exe -ErrorAction SilentlyContinue
if (-not $curl) {
    throw "curl.exe non trovato. Serve Windows 10 o 11, oppure installa curl."
}

New-Item -ItemType Directory -Force -Path $Cartella | Out-Null
$spazio = (Get-PSDrive -Name ([System.IO.Path]::GetPathRoot((Resolve-Path $Cartella).Path)[0])).Free
$serve = ($file | Measure-Object -Property Byte -Sum).Sum
if ($spazio -lt ($serve * 1.05)) {
    throw ("Spazio insufficiente: servono circa {0:N1} GB liberi, ce ne sono {1:N1} GB." -f ($serve / 1GB), ($spazio / 1GB))
}

foreach ($f in $file) {
    $percorso = Join-Path $Cartella $f.Nome

    # Se il file esiste già ed è integro, non lo riscarica.
    if ((Test-Path $percorso) -and ((Get-Item $percorso).Length -eq $f.Byte)) {
        $h = (Get-FileHash -Algorithm SHA256 -Path $percorso).Hash.ToLower()
        if ($h -eq $f.Sha256) {
            Write-Host "Già presente e integro: $($f.Nome)"
            continue
        }
        Write-Host "Impronta non corrispondente, lo riscarico: $($f.Nome)"
        Remove-Item $percorso
    }

    Write-Host "Scarico $($f.Nome) (circa $([math]::Round($f.Byte / 1GB, 1)) GB). Se si interrompe, rilancia lo script: riprende da dove era."
    # -C - riprende un download parziale; -L segue i reindirizzamenti di Hugging Face.
    & $curl.Source -L -C - --fail --retry 5 --retry-delay 10 -o $percorso "$base/$($f.Nome)"
    if ($LASTEXITCODE -ne 0) {
        throw "Download fallito per $($f.Nome) (codice $LASTEXITCODE). Rilancia lo script per riprendere."
    }

    if ((Get-Item $percorso).Length -ne $f.Byte) {
        throw "Dimensione inattesa per $($f.Nome): il file è incompleto. Rilancia lo script."
    }

    $h = (Get-FileHash -Algorithm SHA256 -Path $percorso).Hash.ToLower()
    if ($h -ne $f.Sha256) {
        Remove-Item $percorso
        throw "Impronta SHA-256 errata per $($f.Nome): file eliminato. Non usarlo."
    }
    Write-Host "Verificato: $($f.Nome)"
}

# llama.cpp carica il primo shard e trova da solo il secondo, se sono nella stessa cartella.
$primo = Join-Path $Cartella $file[0].Nome
Write-Host ""
Write-Host "Modello pronto. Percorso da usare nella configurazione (primo shard):"
Write-Host "  $primo"
