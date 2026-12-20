# avvia_spartacus.ps1 - La chat sulla porta 8090 con il motore veloce: PolyStrata (strata-poly) e Qwen4-35B-A3B UD-Q3_K_XL.
# Al posto di avvia_qwen4.ps1 (llama.cpp con il Q4, circa 50 token/s): usarne uno solo alla volta, perche' tutti e due
# usano la porta 8090 e la scheda video. Per tornare indietro: fermare questo e lanciare avvia_qwen4.ps1.
# Misure dell'8 dicembre 2026 (RTX 3060 Ti 8 GiB), tre giri ripetuti, 4 domande da 150 token, riferimento il Q4 senza opzioni:
#   Q3_K_XL senza opzioni 55,8 token/s, KL 0,040; + finestra 6, esperti bloccati in RAM, memoria a pool 69,4, KL 0,042;
#   + --tail-skip 4 --defer-rank 4: 82,1 token/s e, in una seconda serie, 79,7; KL 0,054-0,061.
#   + --tail-skip 3 --defer-rank 4 (questa configurazione): 85,4 / 88,6 / 85,8 token/s, media 86,6, KL 0,062 (0,071 in una
#   seconda misura), stesso token 92,8%. Le due opzioni finali cambiano un poco le risposte.
# Due motori nello stesso server di PolyStrata (127.0.0.1:8190), uno caricato alla volta (switch_on_request):
#   spartacus-veloce: contesto 16.384 token, la configurazione qui sopra (poly-serve\strata-spartacus-veloce.json);
#   spartacus-lungo: contesto 1.048.576 token con BasinKV, KV in RAM (poly-serve\strata-spartacus-lungo.json): circa 71
#   token/s su domande brevi; lettura del prompt 1436 token/s a 30K e 571 token/s a 200K (ago nel pagliaio trovato).
# spartacus_chat.py su 127.0.0.1:8090 serve la pagina D:\AI\ssdram\ui, manda le richieste al veloce e passa al lungo quando
# una richiesta non sta in 16K: il cambio di motore richiede qualche decina di secondi.
param([int]$Porta = 8090, [int]$PortaMotore = 8190, [switch]$Stabile, [switch]$Reflex,
      [ValidateSet('base','90','half32','adaptive')][string]$Recenza = 'base',
      [ValidateSet('off','d2','d3','diretto')][string]$Sovrapposizione = 'off')
$Sovrapposizione = $Sovrapposizione.ToLowerInvariant()
if ($Sovrapposizione -ne 'off') { $Stabile = [switch]::new($true) }
if ($Reflex) {
    if ($Sovrapposizione -ne 'off' -or $Recenza -ne 'base') { throw 'Reflex richiede Recenza base e Sovrapposizione off' }
    $Stabile = [switch]::new($true)
}
$Recenza = $Recenza.ToLowerInvariant()
$occupata = Get-NetTCPConnection -LocalPort $Porta -State Listen -ErrorAction SilentlyContinue
if ($occupata) { "La porta $Porta e' gia' in uso (processo $($occupata[0].OwningProcess)): fermare prima l'altra chat."; exit 1 }

# il motore: il server di PolyStrata, se non gira gia'
$salute = "http://127.0.0.1:$PortaMotore/health"
$pronto = $false
try { $pronto = (Invoke-RestMethod -Uri $salute -TimeoutSec 3).status -eq "ok" } catch {}
if ($pronto -and ($Stabile -or $Recenza -ne 'base')) {
    throw "Motore gia attivo sulla porta $PortaMotore. Per cambiare profilo occorre un nuovo avvio."
}

# servizi internet e PC della chat, come in avvia_qwen4.ps1 (stesse cartelle, stesse conferme)
$web = "E:\ssdram\spartacus\web\spartacus_web.py"
if ((Test-Path $web) -and -not (Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'spartacus_web\.py' })) {
    Start-Process -FilePath python -ArgumentList @('-I', $web, '--porta', '8091', '--origine', "http://127.0.0.1:$Porta", '--origine', "http://localhost:$Porta") -WindowStyle Hidden
    "Servizio internet della chat avviato su http://127.0.0.1:8091"
}
$pc = "E:\ssdram\spartacus\web\spartacus_pc.py"
if ((Test-Path $pc) -and -not (Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'spartacus_pc\.py' })) {
    $radici = @([Environment]::GetFolderPath('MyDocuments'), [Environment]::GetFolderPath('Desktop'), 'E:\', 'D:\')
    $argPc = @('-I', $pc, '--porta', '8092', '--origine', "http://127.0.0.1:$Porta", '--origine', "http://localhost:$Porta")
    foreach ($r in $radici) { $argPc += @('--radice', $r) }
    Start-Process -FilePath python -ArgumentList $argPc -WindowStyle Hidden
    "Servizio PC della chat avviato su http://127.0.0.1:8092 (cartelle: $($radici -join ', '))"
}

if (-not $pronto) {
    $configMotore = 'E:\ssdram\motore\poly-serve\strata-spartacus-veloce.json'
    if ($env:SPARTACUS_ADATTIVO -eq '1') {
        $profilo = & python -I "$PSScriptRoot\motore\profili_adattivi.py" $PortaMotore
        if ($LASTEXITCODE -eq 0 -and $profilo -and (Test-Path -LiteralPath $profilo)) {
            $configMotore = $profilo
        } else { Write-Warning 'Misure non disponibili. Uso il profilo originale.' }
    }
    if ($Stabile -or $Recenza -ne 'base') {
        $profilo = & python -I "$PSScriptRoot\motore\recency\config.py" $configMotore $Recenza $PortaMotore ([int]$Stabile.IsPresent) $Sovrapposizione
        if ($LASTEXITCODE -ne 0 -or !$profilo -or !(Test-Path -LiteralPath $profilo)) {
            throw 'Creazione profilo sperimentale fallita'
        }
        $configMotore = $profilo
    }
    if ($Reflex) {
        $configMotore = & python -I "$PSScriptRoot\spartacus\tools\reflex_config.py" $configMotore "$PSScriptRoot\motore\recency\reflex\strata-poly.exe"
        if ($LASTEXITCODE -ne 0 -or !$configMotore) { throw 'Profilo Reflex non disponibile' }
    }
    "Profilo motore $configMotore"
    $env:PATH = "E:\ssdram\veloce\cuda13\toolkit\bin;E:\ssdram\veloce\cuda13\toolkit\bin\x64;" + $env:PATH
    Start-Process -FilePath "E:\ssdram\motore\venv_conv\Scripts\python.exe" -WorkingDirectory "E:\ssdram\polystrata_src\terminal" `
        -ArgumentList @("serve/server.py", "--engine", "strata", "--config", $configMotore,
                        "--host", "127.0.0.1", "--port", "$PortaMotore", "--no-api-key") `
        -RedirectStandardOutput "E:\ssdram\motore\poly-serve\server.out" -RedirectStandardError "E:\ssdram\motore\poly-serve\server.err" -WindowStyle Hidden
    "Carico il modello (circa un minuto) ..."
    for ($i = 0; $i -lt 90 -and -not $pronto; $i++) {
        Start-Sleep -Seconds 2
        try { $pronto = (Invoke-RestMethod -Uri $salute -TimeoutSec 3).status -eq "ok" } catch {}
    }
    if (-not $pronto) { "Il motore non e' partito: vedere E:\ssdram\motore\poly-serve\server.err"; exit 1 }
}
"Motore pronto su http://127.0.0.1:$PortaMotore; chat su http://127.0.0.1:$Porta"
$pythonChat = Join-Path $PSScriptRoot 'motore\memoria\venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $pythonChat)) { $pythonChat = 'python' }
& $pythonChat -I "E:\ssdram\spartacus\web\spartacus_chat.py" --porta $Porta --motore "http://127.0.0.1:$PortaMotore" --ui "D:\AI\ssdram\ui" --veloce spartacus-veloce --lungo spartacus-lungo
