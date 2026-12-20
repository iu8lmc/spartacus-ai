# Spartacus AI

[Reflex: esperimento e risultati](docs/REFLEX.md) | [X-Ray: scarica il file HTML e aprilo offline](reflex-demo.html)

Un motore di inferenza locale per modelli MoE su una scheda da 8 GB, costruito come fork di llama.cpp, con gli
strumenti che usiamo per misurarlo. Non commerciale.

**Stato, onesto:**
- Velocità misurata del modello Qwen4-35B-A3B su RTX 3060 Ti 8 GB, nostro fork di llama.cpp e Q4_K_XL: circa
  46–50 token/s.
- Con il motore `strata-poly` di [PolyStrata](https://github.com/simplexai-labs/PolyStrata) (MIT), il UD-Q3_K_XL e le
  opzioni trovate dalla ricerca automatica (`--tail-skip 3 --defer-rank 4 --window 6 --lock-experts --vram-pool`):
  **86,0 token/s di media, dodici giri su dodici sopra 80** (da 82,3 a 90,6, con due profili degli esperti diversi).
  `--tail-skip` salta alcuni esperti e cambia un poco le risposte: KL 0,062–0,071, al limite di 0,07 che ci siamo
  dati, contro 0,040 senza opzioni. Senza opzioni che cambiano le risposte: 69,4 token/s. L'obiettivo di 80 token/s è
  quindi raggiunto in ogni giro, ma solo con un'opzione che costa qualità; su una singola domanda si scende fino a 69,2.
  Nella chat, su domande italiane da 200 token, con un profilo degli esperti costruito su domande italiane e
  `--window 4`: **82,8 token/s di media**, quattro giri su sei sopra 80 (da 79,0 a 86,4), stessa qualità di prima
  (KL 0,068 contro 0,072).
- Contesto: fino a 1.048.576 token con BasinKV di PolyStrata (KV in RAM), circa 71 token/s sulle domande brevi. Prova
  della parola nascosta in un testo lungo, risposta giusta a 30 mila, 200 mila e 1.033.280 token; leggere il milione
  in una volta richiede 2 ore. La chat usa il contesto lungo solo quando serve (vedi `docs/RESULTS.md`).
- Il drafter DFlash2 è integrato ma **non migliora** la velocità (vedi `docs/RESULTS.md`).
- Auto-regolazione: `tools/spartacus_tune.py` (llama.cpp) e `tools/spartacus_autopoly.py` (strata-poly) provano da
  soli le impostazioni, misurano velocità e qualità e tengono la migliore.
- Auto-miglioramento del codice, in piccolo: con `tools/spartacus_evolve.py` il modello locale riscrive una funzione
  del motore, la politica che sceglie quali esperti tenere nella scheda. Il codice viene controllato, eseguito a parte
  e misurato, e resta solo se è più veloce. Prima prova (3 cicli, 8 candidati misurati): la politica tenuta dà 72,3
  contro 70,2 token/s nella configurazione senza perdita (tre giri a turno, differenza non ancora sicura) e nessun
  guadagno in quella veloce. Il resto del motore non si riscrive da solo.
- Dove va il tempo con llama.cpp (vedi `docs/RESULTS.md`): circa 72 miss di cache per token a circa 0,04–0,06 ms
  l'uno (3–4 ms su 24), il resto è costo fisso; la scheda è ferma circa il 40% del tempo ad aspettare il processore.

## Cosa c'è nel repository

- `patches/0001-…patch`: le modifiche al fork di llama.cpp (commit base `c0bdc415b`, licenza MIT). Contengono la
  diagnostica del drafter (dump per strato e per chiamata di bozza), gli esperimenti di tap, la bozza fermata
  dall'entropia (`LLAMA_DFLASH_ENT_TAU`), la traccia del routing degli esperti (`LLAMA_MOE_TRACE=<file>`: i record
  hanno lunghezza variabile, vedi `docs/RESULTS.md`) e il dump del pre-gating (`LLAMA_PREGATE_DUMP=<file>`). Tutto è
  attivo solo con variabili d'ambiente: nessuna modifica attiva di default.
- `tools/spartacus_tune.py`: autoregolazione. Esempio:
  `python tools/spartacus_tune.py --bin <llama-server> --model <modello.gguf> --grid "cache=2500,3000;share=0.95;threads=12;mtp=0,1"`.
  Per ogni configurazione avvia il server, fa un giro di riscaldamento, misura token/s e occupazione della scheda,
  segnala il rischio di travaso della memoria video e salva la configurazione migliore.
- `tools/spartacus_autopoly.py`: la stessa idea per `strata-poly`: costruisce il profilo degli esperti su domande
  separate, misura velocità e qualità (KL contro un riferimento) e cambia un'opzione alla volta.
- `tools/spartacus_evolve.py`: il ciclo di auto-miglioramento. Il modello, attraverso un server compatibile OpenAI,
  scrive nuove versioni di `policy(counts, per_prompt)`; ogni versione passa un controllo della sintassi (una sola
  funzione, nessun import, solo nomi e funzioni di una lista bianca), gira in un Python separato con un limite di tempo
  e viene misurata con `strata-poly` su domande diverse da quelle da cui impara. Tutti i tentativi finiscono in
  `evolve.jsonl`.
- `tools/pregate_analizza.py`, `tools/pregate_calibra.py`: la prova del pre-gating (prevedere gli esperti prima del
  router) sui dati di `LLAMA_PREGATE_DUMP`.
- `web/`: la chat locale con internet (ricerca e lettura di pagine) e accesso al PC (file e comandi PowerShell, con
  conferma per scritture e comandi), e `spartacus_chat.py` per usarla con il server di PolyStrata. Vedi `web/README.md`.
- `tools/ref_forward.py`: forward PyTorch del drafter DFlash2 (CPU), usato come riferimento.
- `tools/compare_layers.py`: confronto strato per strato tra il forward e il motore.
- `tools/align_test.py`: test di allineamento tra feature e token.
- `tools/leggi_gguf.py`: lettura delle intestazioni GGUF.
- `docs/RESULTS.md`: tutte le misure, comprese le prove negative.
- `docs/MATH.md`: il limite di banda, le formule della speculazione, due idee non ancora provate.

## Cosa non c'è

- Nessun peso di modello (né GGUF né safetensors): sono troppo grandi e hanno le loro licenze. Il drafter è Apache-2.0
  e il target è Apache-2.0, quindi li potete scaricare voi dalle pagine ufficiali.
- Nessun codice di Basalt o TaDaMoo: la loro licenza vieta l'uso commerciale senza accordo, e questo progetto non lo
  copia.

## Come riprodurre (in sintesi)

1. Clonare `ggml-org/llama.cpp` al commit `c0bdc415b`, applicare `patches/0001-…patch`, compilare con CUDA.
2. Scaricare i modelli dalle pagine ufficiali e impostare le variabili `SPARTACUS_*` usate in `tools/ref_forward.py`.
3. Avviare il server con `--spec-type draft-dflash2` e `LLAMA_DFLASH_DUMP`/`LLAMA_DFLASH_LAYER_DUMP` per il dump.

## Licenza

MIT, come llama.cpp. Il copyright di llama.cpp resta degli autori di ggml (vedi `LICENSE`). I file nuovi sono di
Spartacus AI contributors.
