# Perché la velocità è limitata dai dati, non dai calcoli

Stime, non misure. Ogni formula è scritta per poter essere verificata.

**1. Limite di banda.** Il modello attiva circa 3 miliardi di parametri per token (il nome A3B). Con circa 4,5 bit per
peso, in quantizzazione Q4 occorrono circa 1,7 GB di pesi letti per token. Con 448 GB/s della 3060 Ti il limite
teorico dei soli calcoli è superiore a 200 token/s. Il limite reale è il trasferimento: gli esperti non in VRAM stanno
in RAM e passano per il bus a ogni token. Il costo fisso misurato di circa 24 ms per token (scheda ↔ processore, 40
passaggi per token) domina quindi, non la matematica.

**2. Speculazione e numero atteso di token per passo.** Con accettazione indipendente α per token e k bozze, il numero
atteso di token accettati per passo è (1 − α^(k+1)) / (1 − α). Con α = 0,74 e k = 1 si ottiene 1,74, vicino ai
1,66 osservati con MTP. Per arrivare a 80 token/s con un passo da 24 ms servono circa 1,9 token per passo: la
speculazione non arriva a 80 da sola, serve anche ridurre il costo fisso.

**3. Idea (non implementata): lunghezza della bozza dall'entropia.** Quando la distribuzione del token successivo ha
entropia H bassa, la bozza è più probabile che venga accettata. Scegliere k in base a H stimata (già disponibile dai
logit del drafter) evita bozze inutili quando H è alta. Da verificare: la correlazione tra H e accettazione sui nostri
dati.

**4. Idea (non implementata): previsione del routing degli esperti.** Se si prevede quali esperti serviranno al token
successivo, si possono caricarli prima e aumentare la frazione di pesi già in VRAM. È il tema di letteratura
«Speculating Experts» (arXiv 2603.19289) e «Prefetch-Steered Routing» (arXiv 2610.34721). Non l'ho ancora provato.

**Cosa non si può dimostrare oggi:** che 80 token/s siano raggiungibili su 8 GB con questo modello. La stima attuale
più prudente, con i dati misurati, è 50–57 token/s.
