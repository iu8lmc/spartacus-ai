# Risultati misurati

Ogni numero è di una o più misure sulla stessa macchina (RTX 3060 Ti 8 GB, 127 GB di RAM, Windows 11), target Qwen4-35B-A3B
(quantizzazione UD-Q4_K_XL). Quando la differenza tra due configurazioni è più piccola del rumore (2–3 token/s tra
ripetizioni identiche) lo scrivo esplicitamente. Nessun numero qui è un risultato di letteratura.

## Velocità di decodifica (token/s)

| Configurazione | Risultato | Note |
|---|---|---|
| Motore installato (b12966), cache 3000, quota 0,95, MTP n-max 1 | 46,6–46,9 | riferimento |
| Motore upstream più recente, stessa configurazione | 44,6 (42,8–46,2) | pari entro il rumore (−4%) |
| Installato, cache 2700 / 2900 / 3100 MiB | 49,8 / 50,0 / 50,1 | 4 domande ciascuna, differenze nel rumore |
| Installato, cache 3075 MiB | 49,5 | 4 domande |
| Quota 0,8 / 1,0 (cache 3000) | circa −1 / −8 | 1,0 è chiaramente peggio |
| `ngram-mod` insieme a MTP | 46,4 (44,3–48,3) | nel rumore, nessun guadagno |

## Prove negative (non integrate)

- **Testa MTP ridotta** (solo i primi K token del vocabolario nel drafter): velocità 39–44 token/s, accettazione
  scende da 73,6% a 35–47%. Peggio della base.
- **Drafter DFlash2 di Qwen4** (checkpoint `Qwen/Qwen4-35B-A3B` drafter, Apache-2.0), convertito in GGUF e integrato
  nel nostro motore. Accettazione e velocità, cache 2200 MiB, base MTP 46,7 token/s / 74%:
  - media dei flussi hyper-connection: 37,3 token/s, 22,8%;
  - lettura `mixed` al livello L: 42,3 / 31,2% (una prova successiva con la stessa configurazione: 43,2 / 20,7%: il
    rumore è grande);
  - convenzione tap di TaDaMoo (`next`): 33,6 / 10,8%;
  - blocco di 8 token invece di 4 (`--spec-draft-n-max 7`): accettazione 7–10%.
  Nessuna variante supera la base.
- **PR #30971 di llama.cpp** (MoE adattivo): non applicabile al codice attuale (14 file in conflitto), compilazione
  bloccata dal passo di download dell'interfaccia web. Non misurata.

## Verifica del drafter DFlash2 (lato numerico)

- **Forward PyTorch vs motore, strato per strato** (prima chiamata reale di bozza, blocco di 4 token, stesso
  ingresso): errore relativo 0,17%, 0,11%, 0,13%, 0,13%, 0,51% per gli strati 0–4. Il grafo del nostro motore calcola
  quindi lo stesso drafter della nostra implementazione di riferimento.
- **Selettore**: letto il kernel di riferimento NVIDIA (`dflash2CandidateSelector.cu`). Punteggio
  `logit_unario(c) + <P[prev] ⊙ z, S[c]>`, percorso greedy; il nostro grafo e il passo in `speculative.cpp` seguono la
  stessa formula. Nessuna differenza trovata leggendo il codice; non verificato con un test numerico dedicato.
- **Maschera del blocco**: causale per il checkpoint (`is_causal: true`). Provata anche la non causale: nessun cambio.
- **Riga 1 (il token successivo)**: top-1 57% con la media dei flussi, 34% con la convenzione `next`. Le righe
  successive calano rapidamente (57% → 30% → 20%): causa non trovata.

## Determinismo

Tre generazioni alla stessa richiesta a temperatura 0 (senza drafter; drafter con media dei flussi; drafter con
convenzione `next`) danno testi coerenti e diversi: tra due run con drafter 57 token su 64 differiscono. Non è
corruzione dell'output (i testi sono corretti), ma è una divergenza numerica molto più ampia di quanto mi aspettassi.
Non è spiegata.

## Entropia di Shannon dei pesi degli esperti (8 dicembre 2026)

Sei tensori di esperti (Q4_K) letti dal GGUF: entropia di ordine 0 di 7,76–7,77 bit per byte su 8. Una codifica senza
perdite risparmierebbe circa il 3% dei byte trasferiti: i pesi quantizzati sono quasi casuali, non c'è ridondanza da
sfruttare.

## Bozza fermata dall'entropia (DFlash2, 8 dicembre 2026) - scartata

Regola: si smette di proporre token quando l'entropia dei punteggi del selettore supera una soglia
(`LLAMA_DFLASH_ENT_TAU`). Cache 2200 MiB, 4 domande da 150 token, medie:

| Soglia (nats) | token/s | accettazione |
|---|---|---|
| disattivata | 30,7 | 26% |
| 1,0 | 27,4 | 57% (81 bozze invece di 250) |
| 2,0 | 26,1 | 30% |
| 3,0 | 30,8 | 26% (non scatta mai) |

Le bozze diventano più precise ma molto più corte, e la verifica costa lo stesso: nessun guadagno.

## Routing degli esperti (traccia di `ffn_moe_topk`, 8 dicembre 2026)

Una generazione di 66 token, 40 strati, 8 esperti per strato:
- **ripetizione tra token consecutivi: 75,3%** (contata con due metodi);
- cache LRU simulata sulla traccia: 83,0% / 86,4% / 88,4% di hit con 22 / 44 / 88 esperti per strato;
- un predittore «come il token precedente» non recupera nessun miss: quegli esperti sono già in una LRU;
- con circa 41 esperti per strato, **il 61,1% delle coppie strato-token non ha nessun miss**.

## Costo di un miss (sweep della cache, binario installato, senza MTP, 8 dicembre 2026)

Secondo giro di 4 domande da 150 token (il primo è riscaldamento):

| Cache | token/s | ms per token | miss per token (LRU simulata) |
|---|---|---|---|
| 500 MiB | 32,6 | 30,7 | 288 |
| 1000 MiB | 35,4 | 28,2 | 68 |
| 2000 MiB | 40,1 | 24,9 | 50 |
| 3000 MiB | 41,9 | 23,9 | 44 |

Un miss costa circa 0,18–0,19 ms (due coppie di punti concordano). Estrapolando a zero miss: circa 15,7 ms per token
(circa 64 token/s senza MTP). Leggere un esperto dalla RAM a 35 GB/s richiederebbe circa 0,05 ms: il costo di un miss
non è dominato dai byte. Gli slot per strato in tabella sono calcolati sullo strato 0 e sovrastimano di circa il 10%.

## Dove aspetta la scheda (strumento `tools/spartacus_tune.py`, 8 dicembre 2026)

Cache 3000 MiB, senza MTP, argomenti del lanciatore (`-fa on -c 8192`), quota dei miss calcolati sul processore:

| `--moe-cache-cpu-share` | token/s | GPU occupata (nvidia-smi, 200 ms) |
|---|---|---|
| 0,95 | 43,6 | 59,7% |
| 0,5 | 37,3 | 68,2% |
| 0 (tutti i miss caricati in scheda) | 33,1 | 74,7% |

Nella configurazione migliore la scheda lavora circa 13,7 ms su 22,9 e aspetta circa 9 ms per token. Caricare i miss in
scheda costa più che calcolarli sul processore. L'attesa viene dalla sincronizzazione scheda–processore a ogni strato,
che avviene anche negli strati senza miss.

## Esperti a Q3_K (8 dicembre 2026)

File di prova ricavato dal UD-Q4_K_XL con `llama-quantize --allow-requantize --tensor-type-file`: solo i tensori
`ffn_{gate,up,down}_exps` portati a Q3_K, senza imatrix; tutto il resto invariato. Binario llama.cpp b12966, cache
3000 MiB, quota 0,95, 12 thread, 4 domande da 150 token dopo un giro di riscaldamento (`tools/spartacus_tune.py`):

| File | MTP | token/s (media di 4) | accettazione MTP |
|---|---|---|---|
| Q4_K_XL | no | 43,6 | - |
| Q4_K_XL | n-max 1 | 49,6 | 78,7% |
| esperti Q3_K | no | 46,5 | - |
| esperti Q3_K | n-max 1 | 60,0 | 81,0% |

Qualità contro il Q4_K_XL (`llama-perplexity --kl-divergence`, 12 blocchi da 512 token di testo misto inglese,
spagnolo, francese e italiano): PPL x1,011 ± 0,011, KL media 0,096 (mediana 0,022, 99° percentile 1,05), stesso
token più probabile 87,3% ± 0,6%. Un Q3 ricavato dai pesi originali con imatrix avrebbe probabilmente qualità migliore:
non misurato.

## PolyStrata `strata-poly` sulla RTX 3060 Ti (8 dicembre 2026)

Motore di [simplexai-labs/PolyStrata](https://github.com/simplexai-labs/PolyStrata) (MIT), compilato dai sorgenti con
MSVC e CUDA 13.5 per sm_86 (`-DSTRATA_ENABLE_CUDA=ON -DSTRATA_BUILD_TESTS=OFF`). Modo `--tokens`, 4 domande da 150
token, due giri con lo stesso `--expert-profile`, riportato il secondo. Impostazioni di default del motore (MTP
incorporato, finestra 8, 22 thread), salvo dove indicato:

| File e opzioni | token/s (media di 4) | min-max | bozze accettate |
|---|---|---|---|
| Q4_K_XL, default | 47,3 | 45,5-49,2 | 76,8% |
| Q4_K_XL, `--threads 12` | 46,9 | 44,0-49,5 | - |
| esperti Q3_K, default | 60,5 | 57,6-62,5 | 70,2% |
| Q4_K_XL, `--tail-skip 4 --defer-rank 4` | 60,5 | 57,0-63,2 | - |
| esperti Q3_K, `--tail-skip 4 --defer-rank 4` | 74,8 | 70,9-79,0 | 77,5% |

Senza opzioni con perdita `strata-poly` è alla pari con llama.cpp (47,3 contro 49,6 sul Q4, 60,5 contro 60,0 sul Q3).
`--tail-skip 4` non calcola gli esperti fuori VRAM che ogni token mette dal quinto posto in giù, e `--defer-rank 4`
somma un esperto mancato allo strato dopo: entrambi cambiano le risposte, e la loro qualità su questo modello non è
ancora misurata. Le misure di velocità dei due motori non sono identiche: `strata-poly` conta (generati - 1) / tempo di
decodifica, llama.cpp il proprio `predicted_per_second`.
