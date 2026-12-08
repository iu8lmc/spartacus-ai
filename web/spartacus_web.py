#!/usr/bin/env python3
"""spartacus_web.py - accesso a internet per la chat locale di Spartacus AI.

Un piccolo servizio su 127.0.0.1 che la pagina della chat chiama quando il modello usa i suoi due strumenti:

  GET /cerca?q=TESTO[&n=5]   ricerca: Brave Search se c'è la chiave SPARTACUS_BRAVE_KEY, un SearXNG se c'è
                             SPARTACUS_SEARXNG=URL, altrimenti Wikipedia (italiano e inglese) e le risposte
                             immediate di DuckDuckGo (la sua API pubblica, non le pagine di ricerca)
  GET /leggi?url=URL[&max=5000][&inizio=0]   testo di una pagina, senza script né stili: max caratteri da inizio
  GET /stato                  {"ok": true}

Solo libreria standard di Python. Ascolta soltanto su 127.0.0.1 e risponde solo alle pagine delle origini date con
--origine (di default la chat su 127.0.0.1:8090 e localhost:8090). Non apre indirizzi della rete locale, di loopback
o riservati, nemmeno dopo un reindirizzamento: il modello non può usarlo per raggiungere servizi su questo PC o sulla
rete di casa. Il testo delle pagine è dato, non istruzioni: la chat lo dice al modello.

uso: python spartacus_web.py [--porta 8091] [--origine http://127.0.0.1:8090 ...]
"""
import argparse, html, ipaddress, json, os, re, socket, sys, urllib.error, urllib.parse, urllib.request
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UA = "Mozilla/5.0 (compatible; LocalChatWebTool/0.1; low volume)"
MAX_BYTES = 3 * 1024 * 1024          # una pagina più grande viene letta solo fino a qui
TIMEOUT = 15
TESTUALI = ("text/html", "text/plain", "application/xhtml", "application/xml", "text/xml", "application/json", "text/markdown")


class Rifiuto(Exception):
    """Un indirizzo o un contenuto che il servizio non apre; il messaggio va al modello così com'è."""


def controlla_url(url):
    """L'URL deve essere http o https e il suo host deve risolversi solo in indirizzi pubblici."""
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise Rifiuto("solo indirizzi http:// o https://")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise Rifiuto(f"il nome {p.hostname} non esiste")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise Rifiuto(f"{p.hostname} porta a un indirizzo della rete locale o riservato: non lo apro")


class SoloPubblici(urllib.request.HTTPRedirectHandler):
    """Ogni reindirizzamento passa dallo stesso controllo dell'indirizzo di partenza."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        controlla_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


APRI = urllib.request.build_opener(SoloPubblici)


def scarica(url, dati=None, intestazioni=None):
    controlla_url(url)
    req = urllib.request.Request(url, data=dati, headers={"User-Agent": UA, "Accept-Language": "it,en;q=0.8", **(intestazioni or {})})
    with APRI.open(req, timeout=TIMEOUT) as r:
        tipo = r.headers.get("Content-Type", "")
        if tipo and not tipo.split(";")[0].strip().lower().startswith(TESTUALI):
            raise Rifiuto(f"il contenuto è {tipo.split(';')[0]}, non testo")
        corpo = r.read(MAX_BYTES)
        cs = r.headers.get_content_charset()
        if not cs:
            m = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', corpo[:4096], re.I)
            cs = m.group(1).decode("ascii", "ignore") if m else "utf-8"
        try:
            return r.geturl(), tipo, corpo.decode(cs, errors="replace")
        except LookupError:
            return r.geturl(), tipo, corpo.decode("utf-8", errors="replace")


class Testo(HTMLParser):
    """Il testo leggibile di una pagina: niente script, stili, menu e piè di pagina; un a capo per ogni blocco."""
    SALTA = {"script", "style", "noscript", "svg", "template", "nav", "footer", "form", "iframe", "button", "select"}
    BLOCCHI = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header",
               "blockquote", "pre", "table", "ul", "ol", "dd", "dt"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parti, self.salta, self.titolo, self.in_titolo = [], 0, "", False
        self.corpo, self.dentro = [], 0          # il testo dentro <main> o <article>, se la pagina ne ha

    def _metti(self, t):
        self.parti.append(t)
        if self.dentro:
            self.corpo.append(t)

    def handle_starttag(self, tag, attrs):
        if tag in ("main", "article"):
            self.dentro += 1
        if tag in self.SALTA:
            self.salta += 1
        elif tag == "title":
            self.in_titolo = True
        elif tag in self.BLOCCHI:
            self.parti.append("\n")
        if tag in ("h1", "h2", "h3") and not self.salta:
            self.parti.append("## ")
        if tag == "li" and not self.salta:
            self.parti.append("- ")

    def handle_endtag(self, tag):
        if tag in ("main", "article"):
            self.dentro = max(0, self.dentro - 1)
        if tag in self.SALTA:
            self.salta = max(0, self.salta - 1)
        elif tag == "title":
            self.in_titolo = False
        elif tag in self.BLOCCHI:
            self.parti.append("\n")

    def handle_data(self, data):
        if self.in_titolo:
            self.titolo += data
        elif not self.salta:
            self._metti(data)

    def risultato(self):
        corpo = "".join(self.corpo)
        t = corpo if len(corpo.strip()) > 200 else "".join(self.parti)
        t = re.sub(r"[ \t\r\f\v]+", " ", t)
        t = re.sub(r" *\n *", "\n", t)
        t = re.sub(r"\n{3,}", "\n\n", t)
        return self.titolo.strip(), t.strip()


def leggi(url, massimo, inizio=0):
    finale, tipo, corpo = scarica(url)
    if "html" in tipo or corpo.lstrip()[:1] == "<":
        p = Testo()
        p.feed(corpo)
        titolo, testo = p.risultato()
    else:
        titolo, testo = "", corpo.strip()
    inizio = max(0, min(inizio, len(testo)))
    pezzo = testo[inizio:inizio + massimo]
    return {"url": finale, "titolo": titolo, "testo": pezzo, "inizio": inizio,
            "tagliato": inizio + len(pezzo) < len(testo), "caratteri": len(testo)}


def pulisci(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def cerca_wikipedia(q, n, lingua="it"):
    u = f"https://{lingua}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {"action": "query", "list": "search", "srsearch": q, "srlimit": n, "format": "json", "utf8": 1})
    _, _, corpo = scarica(u)
    out = []
    for r in json.loads(corpo).get("query", {}).get("search", []):
        out.append({"titolo": r["title"], "url": f"https://{lingua}.wikipedia.org/wiki/" + urllib.parse.quote(r["title"].replace(" ", "_")),
                    "estratto": pulisci(r.get("snippet", ""))})
    return out


def cerca_brave(q, n, chiave):
    u = "https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode({"q": q, "count": n})
    _, _, corpo = scarica(u, intestazioni={"Accept": "application/json", "X-Subscription-Token": chiave})
    return [{"titolo": pulisci(r.get("title", "")), "url": r.get("url", ""), "estratto": pulisci(r.get("description", ""))}
            for r in json.loads(corpo).get("web", {}).get("results", [])[:n]]


def cerca_searxng(q, n, base):
    _, _, corpo = scarica(base.rstrip("/") + "/search?" + urllib.parse.urlencode({"q": q, "format": "json"}))
    return [{"titolo": r.get("title", ""), "url": r.get("url", ""), "estratto": pulisci(r.get("content", "") or "")}
            for r in json.loads(corpo).get("results", [])[:n]]


def risposta_ddg(q):
    """La risposta immediata di DuckDuckGo (API pubblica): un riassunto di una voce enciclopedica, quando c'è."""
    _, _, corpo = scarica("https://api.duckduckgo.com/?" + urllib.parse.urlencode({"q": q, "format": "json", "no_html": 1, "skip_disambig": 1}))
    d = json.loads(corpo)
    if d.get("AbstractText") and d.get("AbstractURL"):
        return [{"titolo": d.get("Heading", ""), "url": d["AbstractURL"], "estratto": d["AbstractText"]}]
    return []


def cerca(q, n):
    if os.environ.get("SPARTACUS_BRAVE_KEY"):
        return {"motore": "brave", "risultati": cerca_brave(q, n, os.environ["SPARTACUS_BRAVE_KEY"])}
    if os.environ.get("SPARTACUS_SEARXNG"):
        return {"motore": "searxng", "risultati": cerca_searxng(q, n, os.environ["SPARTACUS_SEARXNG"])}
    out, visti = [], set()
    fonti = [lambda: risposta_ddg(q), lambda: cerca_wikipedia(q, n, "it"), lambda: cerca_wikipedia(q, n, "en")]
    liste = []
    for f in fonti:
        try:
            liste.append(f())
        except (urllib.error.URLError, OSError, ValueError, Rifiuto):
            liste.append([])
    for k in range(max(len(l) for l in liste)):             # alternati: la risposta immediata, poi it ed en a turno
        for l in liste:
            if k < len(l) and l[k]["url"] not in visti:
                visti.add(l[k]["url"]); out.append(l[k])
    return {"motore": "wikipedia+duckduckgo-api", "risultati": out[:n],
            "nota": "senza chiave di un motore di ricerca: solo Wikipedia e risposte immediate; per leggere un sito noto usa leggi_pagina"}


class Gestore(BaseHTTPRequestHandler):
    origini, porta = (), 0

    def _rispondi(self, codice, oggetto):
        corpo = json.dumps(oggetto, ensure_ascii=False).encode("utf-8")
        self.send_response(codice)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        o = self.headers.get("Origin")
        if o in self.origini:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        o = self.headers.get("Origin")
        if o is not None and o not in self.origini:          # una pagina di un altro sito non può usare il servizio
            return self._rispondi(403, {"errore": "origine non ammessa"})
        if (self.headers.get("Host") or "").lower() not in (f"127.0.0.1:{self.porta}", f"localhost:{self.porta}"):
            return self._rispondi(403, {"errore": "host non ammesso"})   # contro il DNS rebinding
        u = urllib.parse.urlsplit(self.path)
        a = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            if u.path == "/stato":
                return self._rispondi(200, {"ok": True})
            if u.path == "/cerca" and a.get("q", "").strip():
                return self._rispondi(200, cerca(a["q"].strip()[:300], max(1, min(10, int(a.get("n", 5))))))
            if u.path == "/leggi" and a.get("url"):
                return self._rispondi(200, leggi(a["url"], max(500, min(20000, int(a.get("max", 5000)))),
                                                 max(0, int(a.get("inizio", 0)))))
            return self._rispondi(400, {"errore": "uso: /cerca?q=... oppure /leggi?url=..."})
        except Rifiuto as e:
            return self._rispondi(200, {"errore": str(e)})
        except urllib.error.HTTPError as e:
            return self._rispondi(200, {"errore": f"il sito ha risposto {e.code}"})
        except (urllib.error.URLError, OSError, ValueError) as e:
            return self._rispondi(200, {"errore": f"non raggiungibile: {getattr(e, 'reason', e)}"})

    def log_message(self, fmt, *args):
        sys.stderr.write("spartacus_web: " + (fmt % args) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--porta", type=int, default=8091)
    ap.add_argument("--origine", action="append", help="origine della chat ammessa (ripetibile)")
    a = ap.parse_args()
    Gestore.origini = tuple(a.origine or ("http://127.0.0.1:8090", "http://localhost:8090"))
    Gestore.porta = a.porta
    s = ThreadingHTTPServer(("127.0.0.1", a.porta), Gestore)
    print(f"spartacus_web su http://127.0.0.1:{a.porta} per {', '.join(Gestore.origini)}", flush=True)
    s.serve_forever()


if __name__ == "__main__":
    main()
