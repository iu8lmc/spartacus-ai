# Memoria e controlli locali di Spartacus

Avviare dalla radice con .\avvia_spartacus.ps1 -Stabile e scegliere Ragionamento automatico. Le preferenze manuali del browser vengono rispettate. La UI attiva è D:\AI\ssdram\ui. La versione precedente di index.html e assistente.js è in spartacus/web/copie/pre_memoria_20261220.

## Memoria

Correggi e ricorda apre un modulo con la domanda. Inserire esplicitamente la risposta corretta. Memoria e documenti permette di aggiungere, modificare ed eliminare fino a 100 schede. Una domanda identica aggiorna la scheda. La disattivazione di Usa ricordi e correzioni sospende la ricerca. La vecchia nota globale è indipendente.

Il browser conserva le schede in localStorage, chiave spartacus-ricordi-v1, in chiaro e separatamente dalla cronologia. Usare lo stesso browser, indirizzo e porta. Non salvare segreti. Eliminare una scheda non rimuove risposte già presenti nella cronologia e cancellare una chat non cancella le schede. Cancellare i dati del sito può rimuoverle entrambe.

Una corrispondenza esatta prevale. Altrimenti la ricerca confronta la domanda corrente con le domande salvate, fino a due schede con similarità coseno almeno 0,65. Può sbagliare o tralasciare un ricordo. Il motore mantiene gli stessi pesi. In assenza di MiniLM viene usata una ricerca lessicale, indicata nella risposta. Il proxy calcola i vettori sulla CPU e li restituisce alla pagina. Non serve una connessione a Internet per questo calcolo.

## Risposte

Rapido, Bilanciato e Approfondito regolano il ragionamento in base a testo, richieste precedenti, documenti e ricordi. In automatico le richieste approfondite attivano una seconda lettura. Ricontrolla sempre forza la revisione anche sulle altre richieste, eccetto i calcoli semplici risolti localmente. Il profilo CUDA rimane quello scelto all'avvio. La scelta del motore lungo continua a dipendere dal contesto.

Controlli deterministici per singole operazioni intere con due operandi fino a 12 cifre e divisioni esatte, sintassi per richieste esplicite di solo JSON e identificativi dei brani locali nel formato [file §numero]. Un errore di JSON o riferimento attiva al massimo una riscrittura, poi un secondo controllo. Se fallisce rimane la bozza con un avviso. Il controllo dei riferimenti non stabilisce se la fonte supporti l'affermazione.

## Componenti e test

- MiniLM multilingue quantizzato da https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/tree/2c4055b12046f11709e9df2c122e59ffbdc2f900
- motore/memoria contiene tokenizer.json, model_quantized.onnx, ambiente Python 3.14 isolato e requirements.txt. SHA-256 ONNX verificato 66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc.
- Il test live usa Chrome in un profilo temporaneo, un server isolato e una copia della pagina senza conoscenza.md né servizi web o PC. Registra soltanto esempi sintetici. Eseguirlo a motore spento per non condividere la GPU.

    node spartacus/web/test_memoria.cjs
    python -B spartacus/web/test_contesto.py
    motore/memoria/venv/Scripts/python.exe -B -X utf8 motore/recency/test_memoria_live.py
