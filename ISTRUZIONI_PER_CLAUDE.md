# Istruzioni per il Claude del negozio — export verso diggo dal cloud di GitHub

> Il titolare dice a Claude: *«Leggi ISTRUZIONI_PER_CLAUDE.md e aiutami a installare l'export verso diggo.»*

Obiettivo: il negozio ha una **copia privata** di questo modello nel **suo** account GitHub, con due *secret*
(`CG_SECRET`, `DIGGO_SHOP_TOKEN`); un workflow GitHub Actions manda l'export del catalogo a diggo il lunedi' e il
giovedi'. Il computer del negozio non serve. I passi per il titolare sono nel `README.md` (si fa tutto dal browser).

## Regole

- **Non leggere, stampare o scrivere in file la chiave di Common Ground o il token diggo.** Li incolla il titolare
  nei *secret* del repository (Settings → Secrets and variables → Actions). Se il token e' arrivato in un file di
  testo, non aprirlo: lo apre il titolare, lo incolla nel secret e poi cancella il file.
- Non usare `gh secret set` o comandi che facciano passare le chiavi dalla chat o dal terminale: i secret si inseriscono
  dal sito di GitHub.
- Il repository deve restare **Private**.
- Non modificare lo script: lo prende il workflow dal modello di diggo. Se un giro fallisce, leggi il log del giro
  (scheda Actions) e riporta al titolare il messaggio; per i problemi che non si risolvono cambiando un secret,
  il titolare scrive a diggo.

## Cosa puoi fare per aiutare

- Guidare il titolare nei passi 1-6 del README, uno alla volta, aspettando conferma.
- Se il titolare usa `gh` (GitHub CLI) gia' collegato al suo account: creare la copia dal modello
  (`gh repo create <nome> --template diggo-repo/diggo-shop-export --private`) e, dopo che lui ha inserito i secret dal
  sito, lanciare i giri (`gh workflow run "Export verso diggo"`, con `-f solo_prova=true` per la prova) e leggerne
  l'esito (`gh run list`, `gh run view --log`).
- Spiegare il log: righe utili `Common Ground: chiave ok`, `diggo: token ok (negozio N)`, `Link audio: …`,
  `Fatto: caricamento n. …`.
