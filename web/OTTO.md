# Spartacus · verifica del 20 dicembre 2026

Avvio normale con avvia_spartacus.ps1. La pagina in uso è D:\AI\ssdram\ui\index.html con assistente.js nella stessa cartella. La copia precedente è in spartacus/web/copie/prima_otto_20261220.html. Il launcher usa la pagina su D anche con il vecchio motore.

## Uso

- Ragionamento automatico sceglie spento, breve o approfondito con regole sul testo. Le preferenze già salvate hanno priorità.
- Memoria e documenti contiene una nota condivisa tra chat nella memoria locale del browser. Si elimina svuotando il campo. Non inserire segreti. La cronologia esistente resta separata e può contenere informazioni citate nelle risposte.
- Si possono selezionare fino a 40 file UTF-8 per un totale di 4 MiB. La ricerca lessicale propone fino a quattro brani con file e numero. Il numero identifica il segmento di 1150 caratteri, con passo di 1000. Rimuovi documenti o ricarica la pagina per svuotare l'indice. I file selezionati restano disponibili anche passando a una nuova chat nella stessa pagina.
- Ricontrolla richiede una seconda generazione allo stesso modello senza strumenti. Se interrotta resta la prima risposta. Non verifica autonomamente la verità delle fonti.
- La stima del contesto tramite Messages è approssimata. Con strumenti o formati non compatibili resta la stima per dimensione. Il proxy riprova sul lungo se il motore segnala il superamento del contesto.

## Verifiche dalla radice

    python -B spartacus/web/test_contesto.py
    python -B motore/replay_esperti.py
    node spartacus/web/valuta_otto.cjs

L'ultimo comando usa la chat locale sulla porta 8090 e riscrive risultati_otto.json con dati sintetici. Esegue le funzioni JavaScript della pagina e richieste reali al modello, senza simulare i clic. Il confronto senza informazioni e con informazioni misura il recupero dei dati. Non misura l'intelligenza generale.

## Esperimenti sulle risorse

Per provare i profili adattivi su un nuovo avvio del motore usare in PowerShell

    $env:SPARTACUS_ADATTIVO='1'
    .\avvia_spartacus.ps1

Tornare al comportamento standard impostando la variabile a 0 prima del successivo avvio a motore spento. Un motore già in esecuzione mantiene il profilo caricato. Le copie vengono scritte in motore/poly-serve/adattivo-8190. Sotto 24 GiB disponibili il profilo omette il blocco degli esperti in RAM e lascia gestire al sistema le pagine del file su disco. La riserva GPU è calcolata all'avvio sulla GPU 0. La memoria riportata dal driver può superare il budget del processo. Nella prova con 831 MiB riservati il motore ha caricato 1878 esperti contro 2094 con 512 MiB. Per questo la modalità resta facoltativa.

Il replay usa solo i 596 batch con un token su tutti i 40 strati di traccia_probs.bin. Prevede gli 8 esperti con probabilità maggiore per strato prima di aggiornare le frequenze. Il decadimento è 0,90 per passo. Esclude il prefill, ignora i costi di trasferimento e non modifica il routing CUDA. La copertura teorica non è la velocità della chat.
