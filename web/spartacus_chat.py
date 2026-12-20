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
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

INOLTRA = ("/v1/", "/props", "/health")
TIPI = {".html": "text/html; charset=utf-8", ".md": "text/markdown; charset=utf-8", ".js": "text/javascript",
        ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png",
        ".ico": "image/x-icon"}


class Vettori:
    """MiniLM locale su CPU. Nessun testo utente viene scritto sul server."""
    lock = threading.Lock()
    session = None

    @classmethod
    def calcola(cls, testi):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        with cls.lock:
            if cls.session is None:
                root = Path(__file__).resolve().parents[2] / "motore" / "memoria"
                tok = Tokenizer.from_file(str(root / "tokenizer.json"))
                tok.enable_truncation(max_length=128)
                tok.enable_padding(pad_id=tok.token_to_id("<pad>"), pad_token="<pad>")
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = 3
                opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
                cls.tok = tok
                cls.session = ort.InferenceSession(str(root / "model_quantized.onnx"), opts,
                                                   providers=["CPUExecutionProvider"])
            enc = cls.tok.encode_batch(testi)
            ids = np.asarray([x.ids for x in enc], dtype=np.int64)
            mask = np.asarray([x.attention_mask for x in enc], dtype=np.int64)
            data = dict(input_ids=ids, attention_mask=mask, token_type_ids=np.zeros_like(ids))
            out = cls.session.run(None, {k.name:data[k.name] for k in cls.session.get_inputs()})[0]
            vec = (out * mask[:, :, None]).sum(axis=1)
            return (vec / np.maximum(np.linalg.norm(vec,axis=1,keepdims=True),1e-9)).round(6).tolist()


class Gestore(BaseHTTPRequestHandler):
    porta = 8090
    motore = ("127.0.0.1", 8190)
    ui = Path(".")
    veloce, lungo = "", ""                             # nomi dei due modelli del server di PolyStrata (switch_on_request)
    contesto_veloce, contesto_lungo = 16384, 1048576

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

    def _chiedi(self, metodo, corpo):
        c = http.client.HTTPConnection(*self.motore, timeout=None)
        c.request(metodo, self.path, body=corpo, headers={"Content-Type": "application/json"})
        return c, c.getresponse()

    def _conta(self, d):
        """Stima con il tokenizer del server per chat testuali compatibili con Messages."""
        messaggi = d.get("messages")
        if not isinstance(messaggi, list) or not messaggi or d.get("tools") or d.get("functions"):
            return None
        richiesta = {"model": self.veloce, "messages": []}
        for i, m in enumerate(messaggi):
            if not isinstance(m, dict) or set(m) != {"role", "content"} or not isinstance(m["content"], str):
                return None
            if i == 0 and m["role"] == "system":
                richiesta["system"] = m["content"]
            elif m["role"] in ("user", "assistant"):
                richiesta["messages"].append(m)
            else:
                return None
        if not richiesta["messages"]:
            return None
        c = http.client.HTTPConnection(*self.motore, timeout=3)
        try:
            c.request("POST", "/v1/messages/count_tokens", json.dumps(richiesta, ensure_ascii=False).encode(),
                      {"Content-Type": "application/json"})
            r = c.getresponse()
            if r.status == 200:
                n = json.loads(r.read())["input_tokens"]
                if type(n) is int and n > 0:
                    return n
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            pass
        finally:
            c.close()
        return None

    def _scegli(self, corpo):
        """Con due motori: il lungo per una richiesta che non sta nel contesto del veloce, il veloce per le altre."""
        if not self.lungo or not self.path.startswith("/v1/chat/completions"):
            return corpo, False
        try:
            d = json.loads(corpo)
        except ValueError:
            return corpo, False
        if not isinstance(d, dict):
            return corpo, False
        limite = d.get("max_completion_tokens", d.get("max_tokens"))
        uscita = limite if type(limite) is int and limite > 0 else self.contesto_veloce // 5
        # Evita una seconda chiamata per i turni brevi. Il template Messages
        # può differire da Chat Completions, quindi lasciamo un margine.
        n = self._conta(d) if len(corpo) + uscita >= self.contesto_veloce // 2 else None
        if n is None:
            dimensione = len(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode())
            lunga = dimensione / 3 + max(uscita, self.contesto_veloce / 5) > self.contesto_veloce
        else:
            lunga = n + uscita + 128 > self.contesto_veloce
        d["model"] = self.lungo if lunga else self.veloce
        return json.dumps(d).encode(), lunga

    def _inoltra(self, metodo):
        corpo = None
        if metodo == "POST":
            corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            corpo, lunga = self._scegli(corpo)
        try:
            c, r = self._chiedi(metodo, corpo)
            if self.lungo and metodo == "POST" and r.status == 400 and not lunga:
                testo = r.read()
                if re.search(rb"exceeds the context", testo):  # non sta nel veloce: si passa al motore lungo
                    c.close()
                    d = json.loads(corpo); d["model"] = self.lungo
                    c, r = self._chiedi(metodo, json.dumps(d).encode())
                else:
                    c.close()
                    return self._invia(400, testo, r.getheader("Content-Type") or "application/json")
        except OSError as e:
            msg = json.dumps({"error": {"code": 503, "message": f"il motore non risponde: {e}"}}).encode()
            return self._invia(503, msg, "application/json")
        tipo = r.getheader("Content-Type") or "application/json"
        if metodo == "GET" and self.lungo and self.path.startswith("/props") and r.status == 200:
            d = json.loads(r.read()); c.close()             # la pagina accorcia le conversazioni al contesto che legge qui
            d.setdefault("default_generation_settings", {})["n_ctx"] = self.contesto_lungo
            if "n_ctx" in d:
                d["n_ctx"] = self.contesto_lungo
            return self._invia(200, json.dumps(d).encode(), "application/json")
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
        if self.path == "/memoria/vettori":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536 or self.headers.get_content_type() != "application/json":
                    raise ValueError()
                testi = json.loads(self.rfile.read(size))
                if not isinstance(testi, list) or not 1 <= len(testi) <= 16 or not all(
                        isinstance(t, str) and 0 < len(t) <= 1600 for t in testi):
                    raise ValueError()
            except ValueError:
                return self._invia(400, b'{"error":"testi non validi"}', "application/json")
            try:
                payload = json.dumps(Vettori.calcola(testi)).encode()
            except Exception as exc:
                self.log_message("MiniLM: %s", type(exc).__name__)
                return self._invia(503, b'{"error":"MiniLM non disponibile"}', "application/json")
            return self._invia(200, payload, "application/json")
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
    ap.add_argument("--veloce", default="", help="nome del modello veloce nel server di PolyStrata")
    ap.add_argument("--lungo", default="", help="nome del modello con il contesto lungo (vuoto: un solo modello)")
    ap.add_argument("--contesto-veloce", type=int, default=16384)
    ap.add_argument("--contesto-lungo", type=int, default=1048576)
    a = ap.parse_args()
    u = urllib.parse.urlsplit(a.motore)
    Gestore.porta, Gestore.motore, Gestore.ui = a.porta, (u.hostname, u.port or 80), Path(a.ui).resolve()
    Gestore.veloce, Gestore.lungo = a.veloce, a.lungo
    Gestore.contesto_veloce, Gestore.contesto_lungo = a.contesto_veloce, a.contesto_lungo
    s = ThreadingHTTPServer(("127.0.0.1", a.porta), Gestore)
    print(f"spartacus_chat su http://127.0.0.1:{a.porta}, pagina da {Gestore.ui}, motore {a.motore}", flush=True)
    s.serve_forever()


if __name__ == "__main__":
    main()
