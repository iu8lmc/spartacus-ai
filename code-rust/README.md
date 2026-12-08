# spartacus-code (Rust)

Versione in Rust di Spartacus Code: un modello migliora un file dalla riga di comando, e la modifica si vede come diff
prima di essere scritta. Stessa funzione della versione Python in `../code`, in un unico eseguibile senza Python.

## Compilare

Serve Rust (rustup). Dalla cartella del progetto:

```powershell
cargo build --release
.\target\release\spartacus-code.exe --help
```

## Shell interattiva

```powershell
spartacus-code                  # apre la sessione
spartacus-code --motore claude  # stessa sessione, motore Claude (chiede conferma)
```

Nella sessione scrivi la richiesta e il modello può usare cinque strumenti:

- `list_dir`: elenca una cartella;
- `read_file`: legge un file di testo;
- `search`: cerca un testo nei file, senza distinguere maiuscole (salta `target`, `.git`, `node_modules`);
- `write_file`: scrive un file. Mostra il diff e chiede conferma. Prima salva l'originale nei backup;
- `run_command`: esegue un comando (PowerShell su Windows). Mostra il comando e chiede conferma.

Comandi della sessione: `/motore locale|claude`, `/reset` (azzera la conversazione), `/annulla` (riporta il file dell'ultima modifica com'era, con conferma), `/test [comando|off]` (comando lanciato dopo ogni modifica riuscita; rilevato da Cargo.toml, package.json o pyproject.toml), `/aiuto`, `/esci`.

Dopo ogni modifica riuscita, se c'è un comando di test, il programma lo lancia (chiede conferma, salvo `--si`) e rimanda l'esito al modello, che può correggere. `read_file` legge a pagine di circa 4.500 caratteri con i numeri di riga; per i file lunghi il modello chiama di nuovo con `da`.

`search` accetta un'espressione regolare (`regex`) e un filtro per estensione (`estensioni`, es. "rs,toml"), e rispetta le regole semplici del `.gitignore` della cartella di lavoro (nomi, cartelle e asterischi; le negazioni `!` e i percorsi a più livelli non sono gestiti).

Permessi. Ogni scrittura e ogni comando chiedono `[s/N/a]`: `s` approva questa volta, `a` approva sempre. Per i comandi, `a` salva una regola per il prefisso (le prime due parole per git, cargo, npm, pip, dotnet, go; altrimenti la prima), solo per questa cartella di lavoro. Un comando che concatena altri comandi (`;`, `&`, `|`, `>`, `$(...)`) non può essere coperto da una regola e viene chiesto ogni volta. Per le scritture, `a` vale per tutta la sessione, solo dentro la cartella di lavoro. `/permessi` mostra le regole, `/permessi revoca` le cancella. Le regole sono in `%LOCALAPPDATA%\spartacus-code\permessi.json`.

- Le letture e le ricerche non chiedono conferma. Le scritture e i comandi la chiedono sempre, salvo `--si`.
- Con il motore claude il contenuto dei file letti esce dal PC: lo script lo segnala e chiede conferma prima di passarci.
- Quando la conversazione supera l'80% del budget (24.000 caratteri con il motore locale, 300.000 con Claude), i messaggi più vecchi vengono riassunti dal modello stesso e sostituiti da un unico riassunto; i messaggi recenti restano intatti. Il riassunto lo scrive il modello, quindi può perdere dettagli: per un lavoro lungo e preciso, ricontrolla o usa `/reset` e riparti con `SPARTACUS.md`.
- Il limite di strumenti per richiesta è 12 passi.

## Uso dei comandi singoli

```powershell
spartacus-code ask  --file ..\web\spartacus_chat.py "cosa fa questa funzione?"
spartacus-code edit --file prova.py "aggiungi una docstring alla funzione"
```

- `ask` risponde e non scrive nulla.
- `edit` mostra il diff e scrive solo dopo un «s». Prima salva l'originale in
  `%LOCALAPPDATA%\spartacus-code\copie` (cambiabile con `--copie`).
- `--si` salta le conferme.
- `--motore locale` (predefinito): la chat di Spartacus su `127.0.0.1:8090`. Il file resta sul PC.
- `--motore claude`: l'API di Anthropic, modello `claude-sonnet-5-5` (cambiabile con `--modello`).
  Il file **esce dal PC** e lo script chiede conferma prima di inviarlo. La chiave va nella variabile
  `ANTHROPIC_API_KEY` della sessione, mai in un file.

## Scelte di progetto

- Nessuna pila TLS propria: le chiamate HTTP passano per `curl`, che è incluso in Windows 10 e 11 e in Linux e macOS.
  Così l'eseguibile resta piccolo e non porta librerie di rete.
- Le dipendenze sono due: `serde_json` (JSON) e `similar` (diff).
- Il file da modificare deve essere UTF-8 di testo, fino a 300 KB. I file binari sono rifiutati.
- La fine riga dell'originale (LF o CRLF) viene mantenuta.

## Limiti

- Il modello restituisce il file intero: su file lunghi può tagliarlo o cambiare parti non richieste. Il diff serve
  proprio a vederlo prima di scrivere.
- La qualità dipende dal modello. Con il motore locale è il Qwen4 Q3_K_XL, che su conteggi precisi sbaglia (vedi
  `../README.md`): usare il comando per modifiche da rivedere, non per misure.

## Stato

La shell interattiva è stata provata sul motore locale (lettura, rifiuto e approvazione di scrittura e comando) e sul motore Claude con una chiamata reale, anche con uno strumento. 
Provato sul motore locale: domanda, rifiuto dei binari, errore senza chiave, rifiuto di scrittura senza «s»,
scrittura con backup e fine riga CRLF conservata, `--si`. 
