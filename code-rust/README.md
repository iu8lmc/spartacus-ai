# spartacus-code (Rust)

Versione in Rust di Spartacus Code: un modello migliora un file dalla riga di comando, e la modifica si vede come diff
prima di essere scritta. Stessa funzione della versione Python in `../code`, in un unico eseguibile senza Python.

## Compilare

Serve Rust (rustup). Dalla cartella del progetto:

```powershell
cargo build --release
.\target\release\spartacus-code.exe --help
```

## Uso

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

Provato sul motore locale: domanda, rifiuto dei binari, errore senza chiave, rifiuto di scrittura senza «s»,
scrittura con backup e fine riga CRLF conservata, `--si`. **Non provato:** il motore claude con una chiave reale.
