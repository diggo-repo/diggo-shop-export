# diggo — export del catalogo (per i negozi su Common Ground)

Questo repository manda a **diggo** il catalogo del tuo negozio su Common Ground, **due volte a settimana**
(lunedi' e giovedi' mattina), dal cloud di GitHub: **il tuo computer puo' restare spento**.

Cosa fa a ogni giro, con la **tua** chiave API di Common Ground:
1. chiede a Common Ground l'export dei tuoi annunci pubblicati e disponibili;
2. per i dischi nuovi legge i link delle anteprime audio e la copertina (poche chiamate);
3. comprime il file e lo carica su diggo con il **token di caricamento** che ti ha dato diggo.

**Le chiavi restano tue.** Le salvi come *secret* del tuo repository privato: GitHub le cifra, nessuno le vede piu'
(nemmeno diggo), le cambi o cancelli quando vuoi. Il token diggo puo' solo mandare l'export del tuo negozio.

---

## Installazione (una volta, ~15 minuti, tutto dal browser)

**1. Account GitHub** — se non ce l'hai, crealo gratis su github.com.

**2. La tua copia privata** — in questa pagina: **Use this template → Create a new repository**.
Nome a piacere (es. `diggo-export`), visibilita' **Private** → *Create repository*.

**3. Le due chiavi** — nel TUO nuovo repository: **Settings → Secrets and variables → Actions → New repository
secret**, due volte:

| Name | Secret |
|---|---|
| `CG_SECRET` | la chiave API di Common Ground (`sk-…`), da `admin.common-ground.io/profile/api` |
| `DIGGO_SHOP_TOKEN` | il token diggo (`dse_…`, 68 caratteri), che ti ha dato diggo |

Incolla solo il valore, senza virgolette o spazi.

**4. Prova delle chiavi** — scheda **Actions** → *Export verso diggo* → **Run workflow** → spunta
*Solo prova delle chiavi* → **Run workflow**. Dopo un minuto: spunta verde; aprendo il giro, nel passo
*Prova delle chiavi* trovi `Common Ground: chiave ok` e `diggo: token ok (negozio N)`.
(Se Actions chiede di abilitare i workflow: *I understand… enable them*.)

**5. Primo export** — di nuovo **Run workflow**, questa volta **senza** la spunta. Il primo giro legge i link audio di
tutto il catalogo e puo' durare da qualche minuto a un'ora e mezza (negozi grandi). Alla fine, nel passo
*Export verso diggo*: `Fatto: caricamento n. …`. Scrivi a diggo che e' partito.

**6. Fatto.** Da qui parte da solo il lunedi' e il giovedi' mattina. Se un giro fallisce, GitHub ti manda una email.

---

## Se qualcosa non va

| Messaggio nel giro | Cosa fare |
|---|---|
| `Manca la chiave … oppure il secret CG_SECRET / DIGGO_SHOP_TOKEN` | aggiungere il secret mancante (passo 3) |
| `Il token diggo non ha la forma attesa` | reinserire `DIGGO_SHOP_TOKEN`: solo il valore `dse_…` |
| `diggo ha risposto 401` | token sbagliato o revocato: chiederne uno nuovo a diggo |
| `Common Ground ha risposto 401/403` | chiave CG cambiata o revocata: aggiornare `CG_SECRET` |
| `Export non pronto dopo 30 minuti` | Common Ground lento: rilanciare piu' tardi con *Run workflow* |

- **Cambiare giorni od orario**: in `.github/workflows/export.yml`, riga `cron` (orario in UTC).
- **Fermare l'export**: scheda Actions → *Export verso diggo* → **⋯ → Disable workflow**.
- **Lo script** viene preso a ogni giro dal modello pubblico `diggo-repo/diggo-shop-export` (ramo `stable`): gli
  aggiornamenti di diggo arrivano da soli. Usa la chiave solo per export, link audio e copertine dei tuoi dischi.

## Cosa arriva a diggo

Gli annunci pubblicati e disponibili (dati del disco, prezzo, stock, condizioni, categorie, posizione in magazzino), piu'
i link delle anteprime audio e le copertine. **Le colonne interne del negozio non partono**: costo, fornitore, commenti
privati e autore dell'annuncio vengono tolti dallo script prima dell'invio. Nessun dato dei clienti, nessun ordine.

## Chiamate a Common Ground

Per ogni giro: 1 per avviare l'export, 1 ogni 30 s finche' e' pronto (di solito pochi minuti), 1 per il file;
poi, solo per i dischi nuovi, 1 chiamata ogni 50 dischi (una ogni ~2 s, sotto il limite dell'API Admin).
