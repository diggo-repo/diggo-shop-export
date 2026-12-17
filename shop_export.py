#!/usr/bin/env python3
"""Export giornaliero del catalogo di un negozio Common Ground verso diggo (27/11/2026).

Gira sul computer DEL NEGOZIO (Mac), con la chiave API Common Ground DEL NEGOZIO. Ogni volta:
  1. chiede a Common Ground l'export dei propri annunci (API Admin: itemInventoryExport, tipo "listings");
  2. aspetta che il lavoro sia pronto (jobs) e scarica il file (jobDownloadUrl);
  3. lo comprime e lo carica su diggo (funzione shop-export-upload) con il token di caricamento del negozio.

Le chiavi NON stanno in questo file ne' in altri file: si leggono dal Portachiavi di macOS.
  - "diggo-cg-secret"  : la secret API di Common Ground del negozio (sk-…). Resta sul computer del negozio: diggo
                         non la riceve mai. Serve solo per l'export.
  - "diggo-shop-token" : il token di caricamento dato da diggo (dse_…). Puo' solo caricare file per questo negozio.
Salvarle (una volta):
    security add-generic-password -a "$USER" -s diggo-cg-secret -w        # la chiede senza mostrarla
    security add-generic-password -a "$USER" -s diggo-shop-token -w

Chiamate a Common Ground: 1 per avviare l'export, 1 ogni 30 s per vedere se e' pronto (di solito pochi minuti),
1 per il link del file. Poi l'ARRICCHIMENTO (30/11/2026, si salta con --no-enrich), sempre con la chiave del negozio:
  4. link audio veri: items(ids) -> data.tracklist[].uri, SOLO per i dischi che il registro locale non conosce ancora
     (o senza audio da piu' di 30 giorni), dai piu' recenti, al massimo --max-audio-calls chiamate per giro (50 dischi
     a chiamata, una ogni ~2,2 s: sotto il limite di 30/min dell'API Admin). Il primo giro su tutto il catalogo si
     completa in piu' giorni; i dischi non ancora coperti diggo li ricostruisce come prima;
  5. (solo con --with-collections, spento dal 30/11) dischi delle collection del negozio: collectionsConnection +
     collectionItems (le collection oltre --max-collection-items dischi, es. «Latest Arrivals», si saltano).
     diggo costruisce le collection dalle categorie dell'export: la colonna non serve.
Il risultato va in tre colonne in fondo al CSV (diggo_image dal 2/12: copertina dall API, se l export non ce l ha): diggo_audio (JSON [[posizione, link], ...]; "[]" = nessun audio;
vuota = non ancora chiesto) e diggo_collections (id delle collection separati da ";").
Solo librerie standard di Python 3 (niente da installare).

Uso:
    python3 shop_export.py --check            # prova le due chiavi (1 chiamata a CG, 1 a diggo), non esporta
    python3 shop_export.py                    # export completo + caricamento
    python3 shop_export.py --min-hours 6      # (avvio automatico) solo se l'ultimo export e' di piu' di 6 ore fa
    python3 shop_export.py --once-a-day       # solo se oggi non e' gia' stato fatto
    python3 shop_export.py --dry-run          # export e download, senza caricare (il file resta in locale)
    python3 shop_export.py --from-file X.csv  # carica un file gia' scaricato (niente chiamate a CG, niente arricchimento)
    python3 shop_export.py --no-enrich        # solo l'export, senza link audio e collection
    python3 shop_export.py --max-audio-calls 0   # link audio per TUTTI i dischi mancanti (primo giro: ~2.600 chiamate, ~1,5 h)
Il log non stampa mai chiavi, token o link firmati.
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

csv.field_size_limit(2**31 - 1)  # descrizioni e tracklist lunghe: il limite standard (128 KB per campo) non basta
CG_ADMIN = os.environ.get("CG_ADMIN_URL", "https://api-admin.common-ground.io/graphql")  # env solo per i test
DIGGO_UPLOAD = os.environ.get("DIGGO_UPLOAD_URL", "https://zbrptrllrwebiavqifuv.supabase.co/functions/v1/shop-export-upload")
UA = "diggo-shop-export/1.0"
# Cartella di lavoro (registro dei link audio, ultima copia dell'export). Sul Mac in Application Support; sul cloud
# (modello GitHub diggo-shop-export, 2/12/2026) la sceglie il workflow con DIGGO_WORKDIR, salvata nella cache tra un giro e l'altro.
WORKDIR = Path(os.environ["DIGGO_WORKDIR"]) if os.environ.get("DIGGO_WORKDIR") else \
    Path.home() / "Library" / "Application Support" / "diggo-export"
POLL_SECONDS = int(os.environ.get("POLL_SECONDS", "30"))  # env solo per i test
POLL_MAX = 60  # 30 minuti
LAST_OK = WORKDIR / "last_ok.txt"  # data e ora dell'ultimo export riuscito da questo Mac (--min-hours, --once-a-day)
# Solo annunci pubblicati e disponibili: sono gli unici che diggo usa (file piu' piccolo). --all per tutto.
DEFAULT_FILTERS = {"stock": "inStock", "status": "published"}
AUDIO_REGISTRY = WORKDIR / "audio_registry.json"  # item -> {"t": [[pos, link]], "d": data}: cosa e' gia' stato chiesto
AUDIO_BATCH = 50
AUDIO_RECHECK_DAYS = 30
CALL_GAP = float(os.environ.get("CALL_GAP", "2.2"))  # secondi tra due chiamate dell'arricchimento (30/min = 2 s)


def log(msg):
    print(f"{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def secret(service, env):
    """Dal Portachiavi di macOS; in alternativa da una variabile d'ambiente (prove su altri computer)."""
    if os.environ.get(env):
        return os.environ[env].strip()
    try:
        out = subprocess.run(["security", "find-generic-password", "-a", os.environ.get("USER", ""), "-s", service, "-w"],
                             capture_output=True, text=True, timeout=20)
    except FileNotFoundError:
        out = None
    if not out or out.returncode != 0 or not out.stdout.strip():
        sys.exit(f"Manca la chiave '{service}' nel Portachiavi del Mac, oppure il secret {env} del workflow GitHub "
                 f"(vedi l'uso in testa al file).")
    return out.stdout.strip()


def clean_token(t):
    """Il token copiato da SQL Editor puo' portarsi dietro virgolette o spazi: si tolgono. Se la forma resta sbagliata,
    si dice cosa non va (lunghezza e inizio, mai il token)."""
    t = t.strip().strip('"\'').strip()
    if not re.fullmatch(r"dse_[0-9a-f]{64}", t):
        sys.exit(f"Il token diggo non ha la forma attesa (dse_ + 64 caratteri, 68 in tutto): ne ha {len(t)} e inizia con "
                 f"'{t[:4]}'. Ricopialo da SQL Editor (solo il valore, senza virgolette).")
    return t


def http(url, data=None, headers=None, method=None, timeout=120, tries=3):
    for attempt in range(1, tries + 1):
        req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            body = e.read()[:300]
            if e.code in (429, 500, 502, 503, 504) and attempt < tries:
                time.sleep(20 * attempt)
                continue
            return e.code, body
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < tries:
                time.sleep(20 * attempt)
                continue
            raise SystemExit(f"Rete non raggiungibile ({url.split('/')[2]}): {e}")


def cg(query, variables, key):
    status, body = http(CG_ADMIN, json.dumps({"query": query, "variables": variables}).encode(),
                        {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}, "POST")
    if status != 200:
        raise SystemExit(f"Common Ground ha risposto {status}: {body[:200]!r}")
    data = json.loads(body)
    if data.get("errors"):
        raise SystemExit(f"Common Ground: {'; '.join(e.get('message', '?') for e in data['errors'])[:300]}")
    return data["data"]


def diggo(payload, token):
    status, body = http(DIGGO_UPLOAD, json.dumps(payload).encode(),
                        {"Content-Type": "application/json", "x-diggo-shop-token": token}, "POST")
    try:
        data = json.loads(body)
    except ValueError:
        data = {}
    if status != 200 or not data.get("ok"):
        raise SystemExit(f"diggo ha risposto {status}: {data.get('error') or body[:200]!r}")
    return data


def export_from_cg(key, filters):
    job = cg("mutation($f:InventoryFilters){ itemInventoryExport(exportType: listings, filtersV2: $f){ _id status } }",
             {"f": filters}, key)["itemInventoryExport"]
    job_id = job["_id"]
    log(f"Export avviato su Common Ground (lavoro {job_id[-6:]})")
    for i in range(POLL_MAX):
        time.sleep(POLL_SECONDS)
        jobs = cg("query{ jobs(page:1){ jobs{ _id status completion results{ message fileSizeString } } } }", {}, key)
        mine = next((j for j in jobs["jobs"]["jobs"] if j["_id"] == job_id), None)
        if not mine:
            continue
        if mine["status"] == "complete":
            log(f"Export pronto ({(mine.get('results') or {}).get('fileSizeString') or '?'})")
            break
        if mine["status"] == "failed":
            raise SystemExit(f"Export fallito su Common Ground: {(mine.get('results') or {}).get('message')}")
        if i % 4 == 3:
            log(f"…in corso ({mine.get('completion') or 0:.0f}%)")
    else:
        raise SystemExit("Export non pronto dopo 30 minuti: riprovo domani (o lancia a mano).")
    url = cg("query($id:ID!){ jobDownloadUrl(jobRef:$id) }", {"id": job_id}, key)["jobDownloadUrl"]
    status, body = http(url, timeout=600)
    if status != 200:
        raise SystemExit(f"Download del file non riuscito ({status})")
    return body


def to_csv_bytes(raw):
    """Il file di CG e' un CSV; se arriva zippato o compresso, si estrae."""
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
            return z.read(name)
    if raw[:2] == b"\x1f\x8b":
        return gzip.decompress(raw)
    return raw


# ----------------------------------------------------------------- arricchimento (link audio + collection)
class Paced:
    """Chiamate a CG distanziate di almeno CALL_GAP secondi (limite dell'API Admin: 30 al minuto)."""
    def __init__(self, key):
        self.key, self.last, self.calls = key, 0.0, 0

    def __call__(self, query, variables):
        wait = self.last + CALL_GAP - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.last = time.monotonic()
        self.calls += 1
        return cg(query, variables, self.key)


def export_items(csv_bytes):
    """Item dell'export (pubblicati, ReleaseItem), dal piu' recente per data di messa in vendita."""
    newest = {}
    for r in csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig"))):
        item = (r.get("item_id") or "").strip()
        if not item or (r.get("listing_status") or "").strip() != "published" \
                or (r.get("item_type") or "").strip() not in ("", "ReleaseItem"):
            continue
        av = (r.get("listing_available_date") or "").strip()
        if av > newest.get(item, ""):
            newest[item] = av
        newest.setdefault(item, "")
    return sorted(newest, key=lambda i: newest[i], reverse=True)


def load_registry():
    try:
        return json.loads(AUDIO_REGISTRY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_registry(reg):
    WORKDIR.mkdir(parents=True, exist_ok=True)
    tmp = AUDIO_REGISTRY.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg), encoding="utf-8")
    os.replace(tmp, AUDIO_REGISTRY)


def needs_audio(entry, today):
    if entry is None:
        return True
    if entry.get("t"):
        return False  # con audio: vale per sempre
    try:
        return (today - dt.date.fromisoformat(entry.get("d", ""))).days >= AUDIO_RECHECK_DAYS
    except ValueError:
        return True


def enrich_audio(call, items, max_calls, max_minutes=0):
    """Link audio dei dischi che il registro non conosce. Ritorna il registro aggiornato.
    max_minutes (17/12/2026): tempo massimo per questa fase. Scaduto, si salva il registro e si carica l'export: i
    dischi rimasti si chiedono al giro dopo. Su GitHub il giro ha un limite di 4 ore e se viene interrotto la memoria
    (registro) non si salva: il primo giro di VM (~2.600 chiamate) superava le 4 ore e ripartiva sempre da zero."""
    reg, today = load_registry(), dt.date.today()
    todo = [i for i in items if needs_audio(reg.get(i), today)]
    batches = [todo[i:i + AUDIO_BATCH] for i in range(0, len(todo), AUDIO_BATCH)]
    if max_calls:
        batches = batches[:max_calls]
    log(f"Link audio: {len(todo)} dischi da chiedere, {len(batches)} chiamate in questo giro "
        f"({len(items) - len(todo)} gia' nel registro)")
    # 2/12: nella stessa chiamata anche la copertina (data.images / thumb): niente chiamate in piu'. Serve ai dischi che
    # nell'export non hanno item_image_link (Kagoshima: 108 disponibili senza copertina al 2/12).
    q = "query($ids:[String!]){ items(ids:$ids){ id data { tracklist { position uri } images { uri } thumb } } }"
    deadline = time.monotonic() + max_minutes * 60 if max_minutes else None
    for n, ids in enumerate(batches, 1):
        if deadline and time.monotonic() > deadline:
            save_registry(reg)
            log(f"Tempo dell'arricchimento finito ({max_minutes:g} min): fatte {n - 1}/{len(batches)} chiamate, "
                f"i dischi rimasti si chiedono al prossimo giro")
            break
        got = {str(it["id"]): it for it in (call(q, {"ids": ids})["items"] or [])}
        for i in ids:
            it = got.get(i)
            tracks = [[t.get("position") or "", t["uri"]] for t in ((it or {}).get("data") or {}).get("tracklist") or []
                      if t.get("uri")]
            data = (it or {}).get("data") or {}
            img = next((im.get("uri") for im in data.get("images") or [] if (im or {}).get("uri")), None) or data.get("thumb")
            # item non restituito da CG (es. tolto nel frattempo): si segna "senza audio", si riprova tra 30 giorni
            reg[i] = {"t": tracks, "d": today.isoformat(), **({"i": img} if img else {})}
        if n % 20 == 0 or n == len(batches):
            save_registry(reg)
            log(f"…link audio {n}/{len(batches)}")
    save_registry(reg)
    return reg


def enrich_collections(call, max_items):
    """Dischi di ogni collection del negozio: {item_id: [id collection, ...]}."""
    member = {}
    cols, page = [], 1
    while True:
        res = call("query($p:Int){ collectionsConnection(page:$p, perPage:50){ collections{ id title } "
                   "pagination{ hasMore } } }", {"p": page})["collectionsConnection"]
        cols += res["collections"]
        if not (res.get("pagination") or {}).get("hasMore"):
            break
        page += 1
    q = ("query($id:Int,$p:Int){ collectionItems(id:$id, pagination:{page:$p, limit:120}, randomise:false)"
         "{ items{ id } pagination{ count hasMore capped } } }")
    for c in cols:
        ids, page, skipped = [], 1, False
        while True:
            res = call(q, {"id": c["id"], "p": page})["collectionItems"] or {}
            pag = res.get("pagination") or {}
            if page == 1 and ((pag.get("count") or 0) > max_items or pag.get("capped")):
                skipped = True
                break
            ids += [str(it["id"]) for it in res.get("items") or []]
            if not pag.get("hasMore") or len(ids) > max_items:
                break
            page += 1
        if skipped or len(ids) > max_items:
            log(f"Collection {c['id']} «{c['title']}»: oltre {max_items} dischi, saltata")
            continue
        for i in ids:
            member.setdefault(i, []).append(c["id"])
        log(f"Collection {c['id']} «{c['title']}»: {len(ids)} dischi")
    return member


def add_columns(csv_bytes, reg, member):
    """Aggiunge diggo_audio, diggo_collections e diggo_image in fondo a ogni riga (stesso valore per tutte le copie)."""
    src = io.StringIO(csv_bytes.decode("utf-8-sig"))
    rd = csv.reader(src)
    out = io.StringIO()
    wr = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n")
    header = next(rd)
    col = header.index("item_id")
    wr.writerow(header + ["diggo_audio", "diggo_collections", "diggo_image"])
    with_audio = 0
    for row in rd:
        item = row[col].strip() if col < len(row) else ""
        e = reg.get(item)
        audio = json.dumps(e["t"], separators=(",", ":")) if e is not None else ""
        with_audio += bool(e and e["t"])
        wr.writerow(row + [audio, ";".join(str(x) for x in member.get(item, [])), (e or {}).get("i") or ""])
    log(f"Colonne diggo aggiunte (righe con link audio: {with_audio})")
    return out.getvalue().encode("utf-8")


def enrich(csv_bytes, key, max_audio_calls, max_collection_items, with_collections=False, max_minutes=0):
    call = Paced(key)
    items = export_items(csv_bytes)
    reg = enrich_audio(call, items, max_audio_calls, max_minutes)
    # 30/11: le collection di diggo restano sulle categorie dell'export (sql/076 annullata): niente chiamate inutili
    member = enrich_collections(call, max_collection_items) if with_collections else {}
    log(f"Arricchimento: {call.calls} chiamate a Common Ground")
    return add_columns(csv_bytes, reg, member)


# Colonne interne del negozio che diggo non usa (costo, fornitore, commenti privati, chi ha caricato l'annuncio): si
# tolgono PRIMA dell'invio (17/12/2026). Confronto per prefisso: copre anche varianti (es. listing_supplier_code).
PRIVATE_COLUMNS = ("listing_cost", "listing_supplier", "listing_private_comment", "listing_created_by")


def strip_private(csv_bytes):
    """Riscrive il CSV senza le colonne interne del negozio. Se il file non si legge come CSV, lo lascia com'e'."""
    try:
        rd = csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig")))
        header = next(rd)
    except (UnicodeDecodeError, StopIteration, csv.Error):
        return csv_bytes
    keep = [i for i, h in enumerate(header) if not h.strip().lower().startswith(PRIVATE_COLUMNS)]
    if len(keep) == len(header):
        return csv_bytes
    out = io.StringIO()
    wr = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n")
    wr.writerow([header[i] for i in keep])
    for row in rd:
        wr.writerow([row[i] if i < len(row) else "" for i in keep])
    log(f"Tolte {len(header) - len(keep)} colonne interne del negozio (costo, fornitore, commenti privati, autore)")
    return out.getvalue().encode("utf-8")


def upload(csv_bytes, token):
    rows = max(csv_bytes.count(b"\n") - 1, 0)  # righe meno l'intestazione (approssimato: i campi a capo contano)
    gz = gzip.compress(csv_bytes, compresslevel=9)
    sha = hashlib.sha256(gz).hexdigest()
    log(f"Carico su diggo: {rows} righe, {len(gz) / 1048576:.1f} MB compressi")
    start = diggo({"action": "start", "bytes": len(gz), "sha256": sha, "rows": rows}, token)
    status, body = http(start["signed_url"], gz, {"Content-Type": "application/gzip", "x-upsert": "false"}, "PUT",
                        timeout=900)
    if status not in (200, 201):
        raise SystemExit(f"Caricamento del file non riuscito ({status}): {body[:200]!r}")
    diggo({"action": "done", "upload_id": start["upload_id"]}, token)
    log(f"Fatto: caricamento n. {start['upload_id']}")


def last_ok():
    """Quando e' arrivato a diggo l'ultimo export da questo Mac (None se mai). Formato vecchio: solo la data."""
    try:
        txt = LAST_OK.read_text().strip()
    except OSError:
        return None
    try:
        return dt.datetime.fromisoformat(txt)
    except ValueError:
        return None


def keep_local(csv_bytes):
    WORKDIR.mkdir(parents=True, exist_ok=True)
    path = WORKDIR / f"export_{dt.date.today().isoformat()}.csv"
    path.write_bytes(csv_bytes)
    for old in sorted(WORKDIR.glob("export_*.csv"))[:-3]:  # tiene gli ultimi 3
        old.unlink()
    return path


def main():
    ap = argparse.ArgumentParser(description="Export del catalogo Common Ground verso diggo")
    ap.add_argument("--check", action="store_true", help="prova le chiavi, non esporta")
    ap.add_argument("--dry-run", action="store_true", help="esporta e scarica, ma non carica")
    ap.add_argument("--from-file", help="carica questo CSV senza chiamare Common Ground")
    ap.add_argument("--all", action="store_true", help="tutti gli annunci (anche non pubblicati / esauriti)")
    ap.add_argument("--no-enrich", action="store_true", help="senza link audio e collection")
    ap.add_argument("--max-audio-calls", type=int, default=400,
                    help="chiamate per i link audio in questo giro (50 dischi l'una; 0 = senza limite)")
    ap.add_argument("--with-collections", action="store_true",
                    help="chiede anche i dischi delle collection CG (colonna diggo_collections; spento dal 30/11)")
    ap.add_argument("--max-collection-items", type=int, default=3000,
                    help="le collection con piu' dischi di cosi' si saltano (es. Latest Arrivals = tutto l'inventario)")
    ap.add_argument("--max-enrich-minutes", type=float,
                    default=float(os.environ.get("DIGGO_MAX_ENRICH_MINUTES") or (120 if os.environ.get("GITHUB_ACTIONS") == "true" else 0)),
                    help="tempo massimo per link audio e copertine in questo giro (0 = senza limite; su GitHub 120)")
    ap.add_argument("--once-a-day", action="store_true",
                    help="non fa niente se oggi un export da questo Mac e' gia' arrivato a diggo")
    ap.add_argument("--min-hours", type=float, default=0,
                    help="(avvio automatico) non fa niente se l'ultimo export riuscito da questo Mac e' di meno di N ore fa")
    args = ap.parse_args()

    last = last_ok()
    if args.once_a_day and last and last.date() == dt.date.today():
        log("Export di oggi gia' fatto da questo Mac: niente da fare.")
        return
    if args.min_hours and last and dt.datetime.now() - last < dt.timedelta(hours=args.min_hours):
        log(f"Ultimo export alle {last.strftime('%H:%M')} del {last.strftime('%d/%m')}: niente da fare "
            f"(si rifa' dopo {args.min_hours:g} ore).")
        return

    token = None if args.dry_run else clean_token(secret("diggo-shop-token", "DIGGO_SHOP_TOKEN"))
    if args.check:
        key = secret("diggo-cg-secret", "CG_SECRET")
        cg("{ __typename }", {}, key)
        log("Common Ground: chiave ok")
        log(f"diggo: token ok (negozio {diggo({'action': 'ping'}, token)['shop_id']})")
        return
    if args.from_file:
        csv_bytes = to_csv_bytes(Path(args.from_file).read_bytes())
    else:
        key = secret("diggo-cg-secret", "CG_SECRET")
        csv_bytes = to_csv_bytes(export_from_cg(key, {} if args.all else DEFAULT_FILTERS))
        if not args.no_enrich:
            try:
                csv_bytes = enrich(csv_bytes, key, args.max_audio_calls, args.max_collection_items,
                                   args.with_collections, args.max_enrich_minutes)
            except SystemExit as e:  # l'export vale anche senza arricchimento: si carica comunque
                log(f"Arricchimento non riuscito ({e}): carico l'export senza le colonne diggo")
        log(f"Copia locale: {keep_local(csv_bytes)}")
    if args.dry_run:
        rows = max(csv_bytes.count(b"\n") - 1, 0)
        log(f"Prova senza caricamento: {rows} righe")
        return
    upload(strip_private(csv_bytes), token)
    if not args.from_file:
        WORKDIR.mkdir(parents=True, exist_ok=True)
        LAST_OK.write_text(dt.datetime.now().isoformat(timespec="seconds"))


if __name__ == "__main__":
    main()
