# Spartacus AI

Un motore di inferenza locale per modelli MoE su una scheda da 8 GB, costruito come fork di llama.cpp, con gli
strumenti che usiamo per misurarlo. Non commerciale.

**Stato, onesto:**
- Velocità misurata del modello Qwen4-35B-A3B su RTX 3060 Ti 8 GB: circa 46–50 token/s.
- Obiettivo dichiarato: 80 token/s. **Non raggiunto e non dimostrato raggiungibile** con i dati attuali (vedi
  `docs/MATH.md`).
- Il drafter DFlash2 è integrato ma **non migliora** la velocità (vedi `docs/RESULTS.md`).
- Auto-regolazione: `tools/spartacus_tune.py` prova da solo le impostazioni su qualunque scheda NVIDIA, misura e tiene
  la migliore. Un sistema che riscrive il proprio codice **non esiste**: lo strumento sceglie le impostazioni, non
  modifica il motore.
- Dove va il tempo (vedi `docs/RESULTS.md`): circa 44 miss di cache per token a circa 0,18 ms l'uno, e una scheda
  ferma circa il 40% del tempo ad aspettare il processore a ogni strato.

## Cosa c'è nel repository

- `patches/0001-…patch`: le modifiche al fork di llama.cpp (commit base `c0bdc415b`, licenza MIT). Contengono la
  diagnostica del drafter (dump per strato e per chiamata di bozza), gli esperimenti di tap, la bozza fermata
  dall'entropia (`LLAMA_DFLASH_ENT_TAU`) e la traccia del routing degli esperti (`LLAMA_MOE_TRACE=<file>`). Tutto è
  attivo solo con variabili d'ambiente: nessuna modifica attiva di default.
- `tools/spartacus_tune.py`: autoregolazione. Esempio:
  `python tools/spartacus_tune.py --bin <llama-server> --model <modello.gguf> --grid "cache=2500,3000;share=0.95;threads=12;mtp=0,1"`.
  Per ogni configurazione avvia il server, fa un giro di riscaldamento, misura token/s e occupazione della scheda,
  segnala il rischio di travaso della memoria video e salva la configurazione migliore.
- `web/`: la chat locale con internet (ricerca e lettura di pagine) e accesso al PC (file e comandi PowerShell, con
  conferma per scritture e comandi). Vedi `web/README.md`.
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
