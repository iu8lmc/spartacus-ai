"""spartacus_chat: serve la pagina della chat sulla porta 8090 e passa le richieste al motore.

La pagina resta la stessa (la cartella ui accanto a questo file, o quella data con --ui) e parla sempre con la propria porta: questo programma
le serve i file e inoltra /v1/*, /props e /health al motore scelto, per esempio il server OpenAI di PolyStrata
sulla porta 8190. Le risposte in streaming passano un pezzo alla volta. Un rifiuto per contesto pieno viene
riscritto nella forma di llama.cpp (exceed_context_size_error con n_prompt_tokens), che la pagina sa gestire.

Ascolta solo su 127.0.0.1 e rifiuta richieste con un Host o un'Origin diversi dalla propria porta.

uso: python spartacus_chat.py [--porta 8090] [--motore http://127.0.0.1:8190] [--ui <cartella della pagina>]
"""
import argparse
import http.client
import json
import mimetypes
import re
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

INOLTRA = ("/v1/", "/props", "/health")
TIPI = {".html": "text/html; charset=utf-8", ".md": "text/markdown; charset=utf-8", ".js": "text/javascript",
        ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png",
        ".ico": "image/x-icon"}


class Gestore(BaseHTTPRequestHandler):
    porta = 8090
    motore = ("127.0.0.1", 8190)
    ui = Path(".")

    def _ammessa(self):
        host_ok = (self.headers.get("Host") or "").lower() in (f"127.0.0.1:{self.porta}", f"localhost:{self.porta}")
        o = self.headers.get("Origin")
        origine_ok = o is None or o in (f"http://127.0.0.1:{self.porta}", f"http://localhost:{self.porta}")
        if host_ok and origine_ok:
            return True
        self._invia(403, b'{"error":{"code":403,"message":"richiesta non ammessa"}}', "application/json")
        return False

    def _invia(self, codice, corpo, tipo):
        self.send_response(codice)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def _file(self):
        rel = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path).lstrip("/") or "index.html"
        p = (self.ui / rel).resolve()
        if self.ui not in p.parents and p != self.ui or not p.is_file():
            return self._invia(404, b"non trovato", "text/plain; charset=utf-8")
        tipo = TIPI.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        self._invia(200, p.read_bytes(), tipo)

    def _inoltra(self, metodo):
        corpo = None
        if metodo == "POST":
            corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        c = http.client.HTTPConnection(*self.motore, timeout=None)
        try:
            c.request(metodo, self.path, body=corpo, headers={"Content-Type": "application/json"})
            r = c.getresponse()
        except OSError as e:
            msg = json.dumps({"error": {"code": 503, "message": f"il motore non risponde: {e}"}}).encode()
            return self._invia(503, msg, "application/json")
        tipo = r.getheader("Content-Type") or "application/json"
        if r.status >= 400:
            testo = r.read()
            m = re.search(rb"prompt \((\d+) tokens\).*?context \((\d+)\)", testo)
            if r.status == 400 and m:                  # la forma di llama.cpp, che la pagina sa accorciare
                testo = json.dumps({"error": {"code": 400, "type": "exceed_context_size_error",
                                              "n_prompt_tokens": int(m.group(1)), "n_ctx": int(m.group(2)),
                                              "message": testo.decode("utf-8", "replace")}}).encode()
                tipo = "application/json"
            c.close()
            return self._invia(r.status, testo, tipo)
        self.send_response(r.status)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()                             # HTTP/1.0: la fine della risposta e' la chiusura
        try:
            while True:
                pezzo = r.read1(65536)
                if not pezzo:
                    break
                self.wfile.write(pezzo)
                self.wfile.flush()
        except OSError:                                # la pagina ha fermato la risposta: si chiude anche verso il motore
            pass
        finally:
            c.close()

    def do_GET(self):
        if not self._ammessa():
            return
        if self.path.startswith(INOLTRA):
            return self._inoltra("GET")
        self._file()

    def do_POST(self):
        if not self._ammessa():
            return
        if self.path.startswith("/v1/"):
            return self._inoltra("POST")
        self._invia(404, b"non trovato", "text/plain; charset=utf-8")

    def log_message(self, fmt, *args):
        sys.stderr.write("spartacus_chat: " + (fmt % args) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--porta", type=int, default=8090)
    ap.add_argument("--motore", default="http://127.0.0.1:8190")
    ap.add_argument("--ui", default=str(Path(__file__).resolve().parent / "ui"))
    a = ap.parse_args()
    u = urllib.parse.urlsplit(a.motore)
    Gestore.porta, Gestore.motore, Gestore.ui = a.porta, (u.hostname, u.port or 80), Path(a.ui).resolve()
    s = ThreadingHTTPServer(("127.0.0.1", a.porta), Gestore)
    print(f"spartacus_chat su http://127.0.0.1:{a.porta}, pagina da {Gestore.ui}, motore {a.motore}", flush=True)
    s.serve_forever()


if __name__ == "__main__":
    main()
