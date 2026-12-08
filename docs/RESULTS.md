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
