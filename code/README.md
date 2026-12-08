# Spartacus Code

Riga di comando per far migliorare un file a un modello, con la modifica mostrata prima di essere scritta.

## Installazione da riga di comando

```powershell
cd E:\ssdram\spartacus\code
python -m pip wheel . --no-deps -w dist          # costruisce dist\spartacus_code-0.1.0-py3-none-any.whl
.\instala.ps1 -Sorgente .\dist\spartacus_code-0.1.0-py3-none-any.whl
```

`instala.ps1` crea un ambiente Python in `%LOCALAPPDATA%\spartacus-code` e vi installa il comando `spartacus-code`.
Accetta anche un indirizzo https (per una release pubblicata), che scarica il file prima di installarlo. Non tocca il PATH:
per usare il comando da qualunque cartella, aggiungi a mano la cartella `Scripts` indicata a fine installazione.

## Uso (PowerShell)

```powershell
cd E:\ssdram\spartacus\code
.\spartacus-code.ps1 ask  --file ..\web\spartacus_chat.py "cosa fa questa funzione?"
.\spartacus-code.ps1 edit --file prova.py "aggiungi una docstring alla funzione"
```

- `ask` risponde e non scrive nulla.
- `edit` mostra il diff e scrive solo dopo un «s». Prima di scrivere salva l'originale in `copie\`.
- `--si` salta le conferme (per script, da usare con attenzione).

## Motori

- **locale** (predefinito): la chat di Spartacus su `127.0.0.1:8090`. Il file resta su questo PC.
- **claude**: l'API di Anthropic (`--motore claude`, modello `claude-sonnet-5-5`, cambiabile con `--modello`).
  - Il file **esce dal PC**. Lo script chiede conferma ogni volta, anche con `edit`, a meno che non si usi `--si`.
  - La chiave si passa con la variabile d'ambiente `ANTHROPIC_API_KEY` nella sessione corrente, per esempio
    `$env:ANTHROPIC_API_KEY = "..."`. Non va scritta in nessun file del repository.
  - Senza chiave lo script si ferma e non invia nulla.

## Limiti

- File fino a 300 KB, solo testo UTF-8 (i binari vengono rifiutati).
- Il modello restituisce il file completo: su file lunghi può tagliarlo o cambiare parti non richieste. Il diff serve
  proprio a vederlo prima di scrivere.
- La qualità dipende dal modello: con il motore locale è quella del Qwen4 Q3_K_XL.
- Non esegue il codice che modifica: i test restano a carico di chi usa lo strumento.

## Stato

Test fatti: domanda con il motore locale, rifiuto di scrittura senza «s», scrittura con copia dell'originale, fine riga
preservata, rifiuto di invio senza chiave. **Non testato:** il motore claude con una chiave reale.
