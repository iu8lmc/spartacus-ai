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

## Routing degli esperti (8 dicembre 2026, corretto lo stesso giorno)

**Correzione.** Una prima versione di questa sezione dava il 75,3% di ripetizione tra token consecutivi, l'86,4% di hit
con 44 esperti per strato e il 61,1% di coppie strato-token senza miss. Quei numeri venivano da una traccia di
`ffn_moe_topk` letta male: i record hanno lunghezza variabile (il tensore è una vista non contigua) e la generazione
aveva l'MTP, con passi di 2 token. Non valgono.

Numeri rifatti con i logit del router (`ffn_moe_logits`, prova del pre-gating qui sotto; controllo: router applicato
all'ingresso salvato = logit salvati, errore relativo 7,7e-7). Q4_K_XL, 4 domande, 396 token generati, 40 strati,
8 esperti per strato, cache LRU simulata per strato sulle 4 domande di seguito, primi 20 token per strato esclusi:

- **ripetizione con il token precedente: 47,8%** (con gli ultimi 2 token 55,9%, con gli ultimi 4 64,5%; contata con due
  script diversi: 47,7% e 47,8%);
- LRU con 22 / 41 / 44 / 88 esperti per strato: 65,5% / 77,7% / 79,0% / 90,8% di hit, 110 / 72 / 67 / 29 miss per token;
- con 41 esperti per strato solo il 27,4% delle coppie strato-token non ha miss.

## Costo di un miss (sweep della cache, binario installato, senza MTP, 8 dicembre 2026)

Secondo giro di 4 domande da 150 token (il primo è riscaldamento). Miss per token dalla LRU simulata qui sopra (la cache
vera usa un'altra politica, quindi sono stime):

| Cache | Esperti per strato | token/s | ms per token | miss per token (LRU) |
|---|---|---|---|---|
| 500 MiB | ~7 | 32,6 | 30,7 | 257 |
| 1000 MiB | ~14 | 35,4 | 28,2 | 140 |
| 2000 MiB | ~28 | 40,1 | 24,9 | 95 |
| 3000 MiB | ~41 | 41,9 | 23,9 | 72 |

Un miss costa circa 0,04–0,06 ms (le tre coppie di punti con 41 esperti danno 0,042, 0,063 e 0,037). Estrapolando a
zero miss restano circa 19–21 ms per token, cioè circa 47–51 token/s senza MTP: a 3000 MiB i miss pesano circa 3–4 ms
su 24. La prima versione di questa sezione (0,18 ms per miss, tetto 64 token/s) usava i miss della traccia letta male.
Il tempo per token è dominato dal costo fisso, non dai miss.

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
somma un esperto mancato allo strato dopo: entrambi cambiano le risposte (qualità misurata nella
sezione qui sotto). Le misure di velocità dei due motori non sono identiche: `strata-poly` conta (generati - 1) / tempo di
decodifica, llama.cpp il proprio `predicted_per_second`.

### Qualità delle opzioni di PolyStrata (risposte forzate, 8 dicembre 2026)

Metodo: il Q4_K_XL senza opzioni scrive 4 risposte da 150 token a temperatura 0 con i 40 token più probabili di ogni
passo (riferimento). Ogni configurazione riscrive le stesse risposte forzate (`--follow`); per ogni passo si calcolano
la KL sui 40 token del riferimento e se il token più probabile è lo stesso. 600 passi per configurazione. Una seconda
passata identica del riferimento misura il rumore. Le due medie sono state ricalcolate con un secondo programma
indipendente.

| Configurazione | KL media | stesso token più probabile |
|---|---|---|
| Q4_K_XL, seconda passata (rumore) | 0,011 | 96,8% |
| Q4_K_XL, `--defer-rank 4` | 0,048 | 94,0% |
| Q4_K_XL, `--tail-skip 4` | 0,059 | 92,7% |
| Q4_K_XL, `--tail-skip 4 --defer-rank 4` | 0,052 | 93,2% |
| esperti Q3_K ricavati dal Q4 | 0,078 | 91,3% |
| esperti Q3_K, `--tail-skip 4 --defer-rank 4` | 0,107 | 89,8% |

## Qwen4-35B-A3B UD-Q3_K_XL di Unsloth (8 dicembre 2026)

Il 3 bit pubblicato da Unsloth (Apache-2.0), fatto dai pesi originali. La seconda parte del file è identica byte per
byte a quella del Q4_K_XL (stesso SHA-256). Con llama.cpp b12966 e MTP n-max 1 fa 55,8 token/s (meno dei 60,0 del Q3
ricavato dal Q4), ma su `strata-poly` senza opzioni la sua qualità è molto migliore: KL 0,040 contro 0,078.

## Ricerca automatica delle opzioni (`tools/spartacus_autopoly.py`, 8 dicembre 2026)

Q3_K_XL su `strata-poly`. Il profilo degli esperti si costruisce su 8 domande diverse da quelle di prova; poi un giro di
riscaldamento e le 4 domande di prova; per ogni configurazione velocità e qualità con il metodo qui sopra. La ricerca
cambia un'opzione alla volta e tiene la modifica se guadagna almeno 1 token/s con KL non oltre 0,07. Partenza
`--tail-skip 4 --defer-rank 4`:

| Passo | token/s | KL | esito |
|---|---|---|---|
| partenza (ripetuta: 77,15 e 76,77) | 77,2 | 0,063 | rumore di 0,4 token/s |
| `--threads` 8 / 12 / 16 (default 22) | 77,2 / 77,2 / 77,3 | 0,060–0,062 | nessun effetto |
| `--window` 4 / 6 | 74,2 / **78,8** | 0,059 / 0,060 | 6 tenuta |
| `--expert-swaps` 32 / 128 / 256 (default 64) | 77,8 / 74,6 / 75,0 | 0,054–0,062 | peggio |
| `--lock-experts` | **83,2** | 0,056 | tenuta |
| `--cold-lut` | 82,2 | 0,058 | scartata |
| `--vram-pool` | **85,9** | 0,059 | tenuta |
| `--tail-skip` 2 / 3 / 5 / 6 | 90,3 / 85,7 / 69,6 / 77,4 | 0,070 / 0,059 / 0,053 / 0,052 | 2 tenuta, al limite |
| `--defer-rank 6` | 85,7 | 0,078 | oltre il limite |
| `--kv q8_0` | 86,6 | 0,071 | oltre il limite |
| `--cold-q2-lut` (esperti in RAM a 2 bit) | 95,8 | 0,079 | oltre il limite |

Il valore di 69,6 con `--tail-skip 5` non è spiegato.

### Conferma: tre giri ripetuti a turno

| Configurazione | giri (token/s) | media | dev. std | KL | stesso token |
|---|---|---|---|---|---|
| Q3_K_XL senza opzioni | 55,6 / 57,0 / 54,7 | 55,8 | 1,2 | 0,040 | 94,2% |
| `--window 6 --lock-experts --vram-pool` | 64,5 / 72,6 / 71,1 | 69,4 | 4,3 | 0,042 | 93,3% |
| + `--tail-skip 4 --defer-rank 4` | 78,5 / 87,3 / 80,4 | **82,1** | 4,6 | 0,061 | 93,2% |
| + `--tail-skip 2 --defer-rank 4` | 87,2 / 87,9 / 85,0 | 86,7 | 1,5 | 0,080 | 90,8% |

Medie e deviazioni ricalcolate a parte in Python. Le tre opzioni senza perdita danno +24% senza cambiare la qualità
(KL 0,042 contro 0,040). Oltre gli 80 token/s si arriva solo con `--tail-skip`. Con `--tail-skip 2` la KL della
conferma (0,080) supera il limite di 0,07 che nella ricerca era stato appena rispettato (0,070): anche la misura di
qualità varia tra una prova e l'altra. Entro il limite resta `--tail-skip 4`, 82,1 token/s, con giri da 78,5 a 87,3.

### Seconda conferma: cinque candidati, tre giri a turno

Tutti con `--window 6 --lock-experts --vram-pool`; stesso metodo della conferma precedente.

| Configurazione | giri (token/s) | media | dev. std | KL | stesso token |
|---|---|---|---|---|---|
| `--tail-skip 4 --defer-rank 4` | 82,1 / 77,5 / 79,6 | 79,7 | 2,3 | 0,054 | 93,2% |
| `--tail-skip 3 --defer-rank 4` | 85,4 / 88,6 / 85,8 | **86,6** | 1,7 | 0,062 | 92,8% |
| `--tail-skip 3` | 88,3 / 82,1 / 85,0 | 85,1 | 3,1 | 0,071 | 91,8% |
| `--tail-skip 4 --defer-rank 4 --cold-q2-lut` | 77,2 / 81,3 / 85,6 | 81,4 | 4,2 | 0,065 | 91,2% |
| `--skip-weight 0.05 --defer-rank 4` | 72,9 / 72,7 / 77,0 | 74,2 | 2,4 | 0,050 | 93,5% |

`--tail-skip 4 --defer-rank 4`, la configurazione della chat fino a questa prova, scende sotto 80 in due giri su tre.
`--tail-skip 3 --defer-rank 4` è stata misurata poi in altri tre giri (85,4 e 84,4 in una serie di due, 83,9 in una
prova a parte): **sei giri su sei sopra 80, da 83,9 a 88,6, media 85,8** (514,5 / 6, contata due volte). Il prezzo è
la qualità: KL 0,062 in questa serie e 0,071 nella successiva, cioè al limite di 0,07, contro 0,040 del Q3_K_XL senza
opzioni; il token più probabile resta uguale al riferimento nel 91–93% dei passi. Su una singola domanda la velocità
scende fino a 77,2.

## Contesto da 1.048.576 token (BasinKV, 8 dicembre 2026)

Il Qwen4-35B-A3B dichiara `context_length` 1.048.576 nel GGUF. Su 8 GB la cache KV di un milione di token non sta in
VRAM: `strata-poly --basinkv` tiene nella scheda solo 2.048 token per strato di attenzione e il resto in RAM bloccata
(int8), con un indice che sceglie i blocchi vecchi da riportare nella scheda. Misure sulle 4 domande brevi (un giro,
`--tail-skip 3 --defer-rank 4 --window 6 --lock-experts --vram-pool`):

| Contesto | KV nella scheda | esperti in VRAM | token/s |
|---|---|---|---|
| 16.384, KV normale | – | 2.238 | 83,9 |
| 262.144, BasinKV `wht_int4` + `sphere` | 92,5 MiB | 2.251 | 76,4 |
| 1.048.576, BasinKV `wht_int4` + `sphere` | 237,2 MiB | 2.156 | 73,0 |
| 1.048.576, BasinKV `int8` + `quest` (default) | 765,3 MiB | 1.805 | 71,1 |

In una serie a turno di due giri: 85,4 contro 67,1 token/s (KL 0,071 e 0,077). Il contesto lungo costa quindi circa il
15–20% della velocità anche sulle domande brevi, perché l'indice toglie spazio agli esperti nella scheda.

Lettura di prompt lunghi (ago nel pagliaio: una parola d'ordine in un testo di registrazioni di magazzino, domanda in
fondo, server OpenAI di PolyStrata, BasinKV `int8` + `quest`):

| Token del prompt | lettura | velocità di lettura | risposta |
|---|---|---|---|
| 30.432 | 21,2 s | 1.436 token/s | giusta |
| 202.761 | 355,2 s | 571 token/s | giusta |
| 1.033.280 | 7.230 s (2 ore) | 143 token/s | giusta |

La lettura rallenta con la lunghezza perché ogni pezzo del prompt rilegge dalla RAM tutta la storia già letta: da
202.761 a 1.033.280 token il prompt è 5,1 volte più lungo e la lettura dura 20,4 volte di più. Il milione di token funziona, ma leggerlo tutto in una volta
richiede due ore; in una conversazione che cresce poco alla volta si rilegge solo la parte nuova. Durante la lettura
del milione: RAM usata 66,7 GiB su 127,9.

## La chat sul motore veloce

`web/spartacus_chat.py` serve la pagina della chat sulla porta 8090 e passa `/v1/*`, `/props` e `/health` al server
OpenAI di PolyStrata (`terminal/serve/server.py --engine strata`, porta 8190), con il Q3_K_XL. Con la prima
configurazione (`--window 6 --lock-experts --vram-pool --tail-skip 4 --defer-rank 4`), attraverso la chat, risposte da
200 token: 77,8 / 80,7 / 81,4 token/s, e 71,4 su una risposta da 62 token; primo token in circa 0,4 s. Chiamate agli
strumenti in streaming, ricerca e lettura di una pagina provate nella pagina vera.

Ora la chat usa due configurazioni nello stesso server, una caricata alla volta (`switch_on_request` di PolyStrata):
`spartacus-veloce` (16.384 token, `--tail-skip 3 --defer-rank 4`) e `spartacus-lungo` (1.048.576 token, BasinKV).
Il proxy (`--veloce`, `--lungo`) manda ogni richiesta al veloce e la passa al lungo quando non ci sta: per una stima
dalla lunghezza, oppure quando il veloce risponde che il prompt supera il contesto. A `/props` dichiara il contesto
lungo, così la pagina accorcia le conversazioni solo oltre il milione di token.

Prova sul motore vero, attraverso la porta della chat: una domanda breve va al veloce; la domanda da 30.432 token
passa al lungo, con la risposta giusta dopo 31,5 s (circa 10 s di cambio di motore più la lettura); la domanda breve
successiva torna al veloce, primo pezzo dopo 10,2 s. Risposte da 200 token sul veloce, stessa domanda tre volte: 78,2 /
76,2 / 72,4 token/s, cioè meno dei giri misurati con `strata-poly` da solo (83,9–88,6): la differenza non è spiegata.

## Domande italiane nel formato della chat (8 dicembre 2026)

Le misure precedenti usano 4 domande inglesi senza il formato della chat. Sulle domande che l'utente fa davvero
(italiano, template del Qwen4 con il ragionamento spento, 200 token) la stessa configurazione veloce va più piano:
la bozza viene accettata meno spesso (88–105 token su 175–231 proposti). Chat accesa, porta 8090, tre giri di 4
domande: 80,6 / 79,0 / 78,4, media 79,3 token/s; il registro del motore dà gli stessi valori domanda per domanda.

Varianti misurate attraverso lo stesso server senza spegnere la chat (ogni richiesta nomina una configurazione di
prova e il server la carica; profilo copiato da capo prima di ogni blocco; una domanda di riscaldamento; tre giri a
turno):

| Variante | giri (token/s) | media |
|---|---|---|
| come la chat (`--window 6`, profilo della chat) | 82,8 / 82,3 / 80,2 | 81,8 |
| profilo costruito su 8 domande italiane, `--window 6` | 84,5 / 78,2 / 84,5 | 82,4 |
| profilo italiano, `--window 8` | 81,5 / 83,6 / 81,7 | 82,3 |
| profilo italiano, `--window 4` | 84,1 / 83,8 / 84,8 | **84,2** |

Con il profilo italiano e `--window 4` tutte le 12 risposte stanno sopra 80 (da 80,3 a 87,0). La finestra conta
anche per `--tail-skip`, che toglie un esperto quando tutti i token della finestra lo mettono dal quarto posto in
giù, quindi la qualità va misurata. Risposte forzate sul riferimento Q4 (le 4 domande inglesi, 600 passi), due
ripetizioni con il profilo copiato da capo:

| Configurazione | KL | stesso token |
|---|---|---|
| chat com'era (`--window 6`, profilo della chat) | 0,0691 / 0,0741 (media 0,072) | 91,7% / 91,2% |
| profilo italiano, `--window 6` | 0,0659 / 0,0638 (media 0,065) | 93,0% / 92,7% |
| profilo italiano, `--window 4` | 0,0673 / 0,0690 (media 0,068) | 92,7% / 92,3% |

La variante con finestra 4 non perde qualità rispetto alla chat di prima; il profilo italiano la migliora un poco
(più esperti utili nella scheda, quindi meno esperti saltati). La differenza tra le righe è dello stesso ordine della
variazione tra due ripetizioni. La chat ora usa il profilo italiano e `--window 4` (`strata-spartacus-veloce.json`).

Chat accesa dopo il cambio, stesse 4 domande italiane, due serie di tre giri: 79,0 / 82,7 / 85,0 e 79,9 / 84,0 /
86,4 token/s, **media 82,8** (496,96 / 6), quattro giri su sei sopra 80; risposte singole da 69,3 a 93,1, 18 su 24
sopra 80. Prima del cambio: 79,3 (80,6 / 79,0 / 78,4).

## Auto-miglioramento: il modello riscrive la politica degli esperti (`tools/spartacus_evolve.py`, 8 dicembre 2026)

Il modello della chat (Qwen4 Q3_K_XL sul motore veloce) riceve la politica attuale, i risultati dei tentativi
precedenti e la forma dei dati, e scrive nuove versioni della funzione che sceglie quali esperti stanno nella scheda.
Misura sotto `--window 6 --lock-experts --vram-pool` (senza perdita): una risposta di riscaldamento, poi le 4 domande di
prova, diverse dalle 8 da cui si contano gli esperti. Una versione resta se batte di almeno 1 token/s la politica
attuale misurata nello stesso ciclo.

| Ciclo | politica attuale | candidati misurati (token/s) | tenuto |
|---|---|---|---|
| 1 | 72,4 | 73,0 / 72,3 | no |
| 2 | 70,7 | 76,2 / 71,9 | sì, 76,2 |
| 3 | 72,2 | 74,5 / 75,0 / 75,0 / 75,0 | sì, 75,0 |

Su 12 candidati chiesti, 4 sono stati rifiutati dal controllo prima di girare: usavano `_` come nome di variabile, che
la prima versione del controllo vietava insieme ai nomi pericolosi come `__class__`. Ora `_` da solo è ammesso. Il
vincitore del ciclo 2 (76,2) misurato di nuovo nel ciclo 3 dà 72,2: una parte del suo vantaggio era rumore.

Conferma a turno, tre giri, la politica di partenza (i conteggi così come sono) contro quella tenuta:

| Configurazione | politica | giri (token/s) | media |
|---|---|---|---|
| senza perdita | di partenza | 68,8 / 68,2 / 73,5 | 70,2 |
| senza perdita | tenuta | 71,4 / 72,3 / 73,3 | 72,3 |
| veloce (`--tail-skip 3 --defer-rank 4`) | di partenza | 90,6 / 84,8 / 84,1 | 86,5 |
| veloce (`--tail-skip 3 --defer-rank 4`) | tenuta | 89,5 / 82,3 / 86,5 | 86,1 |

Senza perdita la politica tenuta vince due giri su tre, +2,1 token/s di media: le differenze per giro sono +2,5,
+4,1 e −0,2, troppo variabili con tre giri per dire che il guadagno è sicuro. Nella configurazione veloce non c'è
guadagno. La chat continua quindi a usare il profilo di prima. La configurazione veloce resta sopra 80 in tutti e
sei questi giri (da 82,3 a 90,6).

## Pre-gating, la prova "Costas" (8 dicembre 2026) - scartata

Idea: come in un segnale con sincronismo noto, sapere in anticipo quali esperti userà uno strato, così il processore
parte senza aspettare il router della scheda (in `strata-poly` l'attesa del router vale circa 4 ms su 12,9 per token).
Il motore di prova salva l'ingresso dell'attenzione, l'ingresso della FFN e i logit del router di ogni strato
(`LLAMA_PREGATE_DUMP`); `analizza.py` applica il router dello strato a ingressi precedenti. Q4_K_XL, 4 domande,
396 token generati, 15.840 coppie strato-token:

| Previsione | esperti veri trovati (8 previsti) | con 16 previsti | peso del router coperto (8 / 16) |
|---|---|---|---|
| A: router sull'ingresso dell'attenzione dello stesso strato | 51,4% | 68,6% | 58,3% / 73,3% |
| B: router sull'ingresso FFN dello strato prima | 60,5% | 77,4% | 66,7% / 80,9% |
| T: esperti del token precedente | 47,7% | - | 52,3% |

Una taratura per strato (un fattore per ognuna delle 2048 componenti, imparato su 2 domande e provato sulle altre 2)
cambia meno di un punto (B con 8 previsti: da 60,8% a 61,7%). Per far partire il processore prima servirebbe indovinare
circa 9 esperti su 10; con 16 candidati se ne trovano meno di 8 su 10 e metà del lavoro sarebbe sprecato. Strada chiusa
in questa forma.
