# Reflex e X-Ray

Scaricare [reflex-demo.html](../reflex-demo.html) e aprirlo nel browser. Funziona offline.
La demo simula una seconda passata su sequenze Q4 forzate. Con soglia 0,15 sulle probabilita
recupera 16 scelte e ne perde 6. Il tempo totale passa da 33,45 a 70,37 secondi.

## Variante integrata a passata singola

Applicare la [patch](../patches/reflex-poly.patch) con git apply su PolyStrata
491871330d1a7310b876d231c2f68f75e749dadc e ricompilare strata-poly.
Include anche gli adattamenti locali di residenza e margine VRAM della build Stabile.
Nel percorso di generazione a sessione singola con --tail-skip 3 --defer-rank 4
impostare SPARTACUS_REFLEX_GAP=0.4. Lasciarlo assente per disattivare.
La differenza tra i due logit maggiori prima del campionamento determina
se portare tail-skip a 4 nella finestra successiva. Questo conserva ulteriori
contributi CPU. Nessun token emesso viene ricalcolato. Il log riporta guarded e calls.
La scansione dei logit avviene sulla CPU e disattiva la scelta greedy sulla GPU.

Su RTX 3060 Ti, Qwen4 35B A3B Q3_K_XL, 150 passi forzati per prompt,
ordine alternato, processi separati, una prova per condizione.

|Prompt|Off top 1 Q4|On top 1 Q4|Off tok/s|On tok/s|Finestre protette|
|---|---:|---:|---:|---:|---:|
|1|133|137|74.46|72.07|11/72|
|2|134|130|75.38|69.82|8/70|
|3|137|139|74.50|75.33|10/71|
|4|139|139|82.18|80.97|6/63|

543 contro 545 su 600. Il campione non dimostra un miglioramento generale.
Due turni liberi su server locale hanno attivato 6/68 e 3/45 finestre.

## Ambiente locale Windows

tools/windows contiene una copia della struttura di avvio da collocare in E:/ssdram
con questo repository in E:/ssdram/spartacus. Richiede i percorsi locali del launcher,
modelli, profili, ambienti Python e toolkit CUDA esterni. Collocare la build modificata
in motore/recency/reflex/strata-poly.exe e la build Stabile in motore/recency/stable.
La UI attiva va in D:/AI/ssdram/ui. A motore fermo eseguire ./avvia_spartacus.ps1 -Reflex.
Il profilo lungo rimane invariato. tools/reflex.py rigenera la demo con i dati
di riferimento locali in motore/autopoly e la build Stabile.
