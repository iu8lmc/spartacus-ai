#!/usr/bin/env python3
"""spartacus_pc.py - accesso al PC per la chat locale di Spartacus AI.

Un piccolo servizio su 127.0.0.1 che la pagina della chat chiama quando il modello usa i suoi strumenti sul PC.
Vede soltanto le cartelle date con --radice (ripetibile); fuori da queste risponde con un rifiuto.

  GET  /stato                                   {"ok": true, "radici": [...]}
  GET  /elenca?percorso=P                       le voci di una cartella (nome, tipo, dimensione, data)
  GET  /cerca?cartella=P&nome=*.txt&testo=T     file per nome (modello con * e ?) e, se c'è, per testo contenuto
  GET  /leggi?percorso=P&inizio=0&max=6000      testo di un file (non binario), da un carattere in poi
  POST /scrivi    {"percorso", "contenuto", "aggiungi": false}   scrive un file di testo; la versione di prima va in --copie
  POST /esegui    {"comando", "cartella", "secondi": 120}         un comando PowerShell; uscita, testo e codice

La pagina della chat chiede all'utente un clic di conferma prima di ogni /scrivi e /esegui. Il servizio accetta
richieste solo dalle origini date con --origine, solo con l'intestazione X-Spartacus e solo se l'host chiamato è
127.0.0.1 o localhost: una pagina di un altro sito aperta nel browser non può usarlo.

uso: python spartacus_pc.py --radice D:\\ --radice E:\\ [--porta 8092] [--origine http://127.0.0.1:8090 ...] [--copie DIR]
"""
import argparse, datetime, fnmatch, json, os, shutil, subprocess, sys, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SALTA_DIR = {"$recycle.bin", "system volume information", ".git", "node_modules", "__pycache__", "$windows.~bt", "windowsapps"}


class Rifiuto(Exception):
    pass


class Pc:
    def __init__(self, radici, copie):
        self.radici = [os.path.normcase(os.path.realpath(r)) for r in radici if os.path.isdir(r)]
        self.copie = copie

    def dentro(self, p):
        """Il percorso reale, se sta in una delle radici; altrimenti Rifiuto."""
        if not p:
            raise Rifiuto("manca il percorso")
        r = os.path.realpath(os.path.expandvars(os.path.expanduser(p)))
        n = os.path.normcase(r)
        for rad in self.radici:
            try:
                if os.path.commonpath([n, rad]) == rad:
                    return r
            except ValueError:            # dischi diversi
                pass
        raise Rifiuto(f"{p} è fuori dalle cartelle permesse: {', '.join(self.radici)}")

    def elenca(self, p, massimo=300):
        d = self.dentro(p)
        if not os.path.isdir(d):
            raise Rifiuto(f"{d} non è una cartella")
        voci = []
        with os.scandir(d) as it:
            for e in it:
                try:
                    st = e.stat()
                    voci.append({"nome": e.name, "tipo": "cartella" if e.is_dir() else "file",
                                 "byte": None if e.is_dir() else st.st_size,
                                 "modificato": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")})
                except OSError:
                    voci.append({"nome": e.name, "tipo": "?", "byte": None, "modificato": ""})
        voci.sort(key=lambda v: (v["tipo"] != "cartella", v["nome"].lower()))
        return {"percorso": d, "voci": voci[:massimo], "totale": len(voci)}

    def cerca(self, cartella, nome="*", testo="", massimo=50, secondi=20):
        d = self.dentro(cartella)
        nome, testo, t0, out, visti = (nome or "*").lower(), (testo or "").lower(), time.time(), [], 0
        for base, dirs, files in os.walk(d):
            dirs[:] = [x for x in dirs if x.lower() not in SALTA_DIR]
            for f in files:
                if time.time() - t0 > secondi or len(out) >= massimo:
                    return {"risultati": out, "completa": False, "file_visti": visti}
                visti += 1
                if not fnmatch.fnmatch(f.lower(), nome):
                    continue
                p = os.path.join(base, f)
                if testo:
                    try:
                        if os.path.getsize(p) > 2_000_000:
                            continue
                        with open(p, "rb") as fh:
                            b = fh.read()
                        if b"\0" in b[:8192] or testo not in decodifica(b).lower():
                            continue
                    except OSError:
                        continue
                try:
                    out.append({"percorso": p, "byte": os.path.getsize(p)})
                except OSError:
                    pass
        return {"risultati": out, "completa": True, "file_visti": visti}

    def leggi(self, p, inizio=0, massimo=6000):
        f = self.dentro(p)
        if os.path.isdir(f):
            raise Rifiuto(f"{f} è una cartella: usa elenca_cartella")
        if not os.path.isfile(f):
            raise Rifiuto(f"{f} non esiste")
        with open(f, "rb") as fh:
            b = fh.read(20_000_000)
        if b"\0" in b[:8192]:
            raise Rifiuto(f"{f} è un file binario ({os.path.getsize(f)} byte): non lo leggo come testo")
        t = decodifica(b)
        return {"percorso": f, "testo": t[inizio:inizio + massimo], "inizio": inizio, "caratteri": len(t),
                "tagliato": inizio + massimo < len(t)}

    def scrivi(self, p, contenuto, aggiungi=False):
        f = self.dentro(p)
        if os.path.isdir(f):
            raise Rifiuto(f"{f} è una cartella")
        self.dentro(os.path.dirname(f) or f)
        copia = None
        if os.path.exists(f):
            os.makedirs(self.copie, exist_ok=True)
            copia = os.path.join(self.copie, datetime.datetime.now().strftime("%Y%m%d-%H%M%S_") + os.path.basename(f))
            shutil.copy2(f, copia)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "a" if aggiungi else "w", encoding="utf-8", newline="") as fh:
            fh.write(contenuto)
        return {"percorso": f, "byte": os.path.getsize(f), "copia_precedente": copia}

    def esegui(self, comando, cartella, secondi=120):
        d = self.dentro(cartella)
        if not os.path.isdir(d):
            raise Rifiuto(f"{d} non è una cartella")
        pre = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; "
               "$PSDefaultParameterValues['*:Encoding']='utf8'; ")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", pre + comando], cwd=d,
                               capture_output=True, timeout=max(5, min(600, secondi)), stdin=subprocess.DEVNULL)
            out, err, code = decodifica(r.stdout), decodifica(r.stderr), r.returncode
        except subprocess.TimeoutExpired as e:
            out, err, code = decodifica(e.stdout or b""), decodifica(e.stderr or b"") + f"\n[fermato dopo {secondi} s]", None
        taglia = lambda s, n: s if len(s) <= n else s[:n] + f"\n[... tagliato: {len(s)} caratteri in tutto]"
        return {"cartella": d, "uscita": code, "testo": taglia(out, 8000), "errori": taglia(err, 3000)}


def decodifica(b):
    for cs in ("utf-8-sig", "cp1252"):
        try:
            return b.decode(cs)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", errors="replace")


class Gestore(BaseHTTPRequestHandler):
    origini, pc, porta = (), None, 0

    def _intestazioni_cors(self):
        o = self.headers.get("Origin")
        if o in self.origini:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Spartacus")
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Vary", "Origin")

    def _rispondi(self, codice, oggetto):
        corpo = json.dumps(oggetto, ensure_ascii=False).encode("utf-8")
        self.send_response(codice)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self._intestazioni_cors()
        self.end_headers()
        self.wfile.write(corpo)

    def _ammessa(self):
        """Solo la pagina della chat: origine ammessa (o nessuna), host locale, intestazione X-Spartacus."""
        o = self.headers.get("Origin")
        host = (self.headers.get("Host") or "").lower()
        if o is not None and o not in self.origini:
            return "origine non ammessa"
        if host not in (f"127.0.0.1:{self.porta}", f"localhost:{self.porta}"):
            return "host non ammesso"
        if self.headers.get("X-Spartacus") != "1":
            return "manca l'intestazione X-Spartacus"
        return None

    def do_OPTIONS(self):
        if self.headers.get("Origin") not in self.origini:
            self.send_response(403); self.end_headers(); return
        self.send_response(204)
        self._intestazioni_cors()
        self.end_headers()

    def _esegui(self, fn):
        no = self._ammessa()
        if no:
            return self._rispondi(403, {"errore": no})
        try:
            return self._rispondi(200, fn())
        except Rifiuto as e:
            return self._rispondi(200, {"errore": str(e)})
        except (OSError, ValueError, KeyError) as e:
            return self._rispondi(200, {"errore": f"{type(e).__name__}: {e}"})

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        a = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        rotte = {
            "/stato": lambda: {"ok": True, "radici": self.pc.radici},
            "/elenca": lambda: self.pc.elenca(a.get("percorso", "")),
            "/cerca": lambda: self.pc.cerca(a.get("cartella", ""), a.get("nome", "*"), a.get("testo", "")),
            "/leggi": lambda: self.pc.leggi(a.get("percorso", ""), max(0, int(a.get("inizio", 0))),
                                            max(500, min(20000, int(a.get("max", 6000))))),
        }
        if u.path not in rotte:
            return self._rispondi(404, {"errore": "percorso sconosciuto"})
        return self._esegui(rotte[u.path])

    def do_POST(self):
        u = urllib.parse.urlsplit(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            b = json.loads(self.rfile.read(min(n, 5_000_000)) or b"{}")
        except ValueError:
            return self._rispondi(400, {"errore": "corpo JSON non valido"})
        if u.path == "/scrivi":
            return self._esegui(lambda: self.pc.scrivi(b["percorso"], str(b.get("contenuto", "")), bool(b.get("aggiungi"))))
        if u.path == "/esegui":
            return self._esegui(lambda: self.pc.esegui(str(b["comando"]), b.get("cartella", ""), int(b.get("secondi", 120))))
        return self._rispondi(404, {"errore": "percorso sconosciuto"})

    def log_message(self, fmt, *args):
        sys.stderr.write("spartacus_pc: " + (fmt % args) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--porta", type=int, default=8092)
    ap.add_argument("--radice", action="append", required=True, help="cartella che il modello può vedere (ripetibile)")
    ap.add_argument("--origine", action="append", help="origine della chat ammessa (ripetibile)")
    ap.add_argument("--copie", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "copie"),
                    help="dove va la versione precedente di un file sovrascritto")
    a = ap.parse_args()
    Gestore.origini = tuple(a.origine or ("http://127.0.0.1:8090", "http://localhost:8090"))
    Gestore.pc, Gestore.porta = Pc(a.radice, a.copie), a.porta
    s = ThreadingHTTPServer(("127.0.0.1", a.porta), Gestore)
    print(f"spartacus_pc su http://127.0.0.1:{a.porta}, cartelle: {', '.join(Gestore.pc.radici)}", flush=True)
    s.serve_forever()


if __name__ == "__main__":
    main()
