"""spartacus code: chiede a un modello di migliorare un file e mostra la modifica prima di scriverla.

Due motori:
  locale  (predefinito): la chat di Spartacus su 127.0.0.1:8090. Il codice resta su questo PC.
  claude:  l'API di Anthropic. Il file esce dal PC: prima di ogni invio chiede conferma (--si la salta).
           La chiave sta nella variabile d'ambiente ANTHROPIC_API_KEY, mai nel repository.

Comandi:
  spartacus-code ask  --file F "domanda"        risponde, non scrive nulla
  spartacus-code edit --file F "cosa cambiare"  mostra il diff e scrive solo dopo un sì; copia dell'originale in --copie

Opzioni: --motore locale|claude, --modello NOME, --si, --copie DIR, --motore-url URL
"""
import argparse, datetime, difflib, json, os, re, shutil, sys, urllib.error, urllib.request
from pathlib import Path

LIMITE = 300_000                      # byte: oltre, il file è troppo grande per un'unica richiesta
CLAUDE_URL = "https://api.anthropic.com/v1/messages"
CLAUDE_MODELLO = "claude-sonnet-5-5"  # cambiabile con --modello
LOCALE_URL = "http://127.0.0.1:8090/v1/chat/completions"
SISTEMA = ("Sei un assistente di programmazione. Rispondi in italiano. Quando ti chiedono di modificare un file, "
           "restituisci il file completo modificato in un unico blocco di codice (```), senza altro codice. "
           "Non cambiare nulla che non serve alla richiesta.")


def leggi(percorso: str) -> tuple[str, bool]:
    """Il testo del file e se usa CRLF. Rifiuta file grandi, binari o non UTF-8."""
    p = Path(percorso)
    if not p.is_file():
        sys.exit(f"File non trovato: {p}")
    dati = p.read_bytes()
    if len(dati) > LIMITE:
        sys.exit(f"File troppo grande ({len(dati)} byte, il limite è {LIMITE}).")
    if b"\x00" in dati:
        sys.exit("File binario: non lo modifico.")
    try:
        testo = dati.decode("utf-8")
    except UnicodeDecodeError:
        sys.exit("File non UTF-8: non lo modifico.")
    return testo, b"\r\n" in dati


def messaggi(richiesta: str, nome: str, testo: str) -> list[dict]:
    return [{"role": "system", "content": SISTEMA},
            {"role": "user", "content": f"File: {nome}\n\n```\n{testo}\n```\n\nRichiesta: {richiesta}"}]


def chiama_locale(msg: list[dict], url: str) -> str:
    corpo = {"model": "x", "messages": msg, "max_tokens": 6000, "temperature": 0.2,
             "chat_template_kwargs": {"enable_thinking": False}}
    req = urllib.request.Request(url, data=json.dumps(corpo).encode(), headers={"Content-Type": "application/json"})
    try:
        d = json.load(urllib.request.urlopen(req, timeout=1800))
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"Il motore locale non risponde ({e}). La chat di Spartacus è accesa?")
    return d["choices"][0]["message"].get("content") or ""


def chiama_claude(msg: list[dict], modello: str) -> str:
    chiave = os.environ.get("ANTHROPIC_API_KEY", "")
    if not chiave:
        sys.exit("Manca ANTHROPIC_API_KEY nell'ambiente. Nulla è stato inviato.")
    sistema = msg[0]["content"]
    corpo = {"model": modello, "max_tokens": 8000, "system": sistema,
             "messages": [m for m in msg if m["role"] == "user"]}
    req = urllib.request.Request(CLAUDE_URL, data=json.dumps(corpo).encode(), method="POST",
                                 headers={"x-api-key": chiave, "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"})
    try:
        d = json.load(urllib.request.urlopen(req, timeout=600))
    except urllib.error.HTTPError as e:
        sys.exit(f"L'API di Claude ha risposto con errore {e.code}: {e.read()[:300].decode('utf-8', 'replace')}")
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"Non riesco a raggiungere l'API di Claude ({e}).")
    return "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")


def conferma_invio(nome: str, byte: int, modello: str, si: bool) -> None:
    """Il codice esce dal PC: chiedo ogni volta, a meno che non sia stato dato --si."""
    print(f"ATTENZIONE: il file {nome} ({byte} byte) verrà inviato ad Anthropic (modello {modello}).")
    if si:
        return
    if input("Inviare? [s/N] ").strip().lower() not in ("s", "si", "sì", "y", "yes"):
        sys.exit("Annullato. Nulla è stato inviato.")


def estrai_file(risposta: str) -> str | None:
    """Il blocco di codice più lungo della risposta: è il file modificato."""
    blocchi = re.findall(r"```[^\n]*\n(.*?)```", risposta, re.S)
    return max(blocchi, key=len) if blocchi else None


def run(args) -> int:
    testo, crlf = leggi(args.file)
    p = Path(args.file)
    if args.motore == "claude":
        conferma_invio(p.name, len(testo.encode("utf-8")), args.modello, args.si)
        risposta = chiama_claude(messaggi(args.richiesta, p.name, testo), args.modello)
    else:
        risposta = chiama_locale(messaggi(args.richiesta, p.name, testo), args.motore_url)

    if args.comando == "ask":
        print(risposta)
        return 0

    nuovo = estrai_file(risposta)
    if nuovo is None:
        print("Il modello non ha restituito un file. Risposta:\n" + risposta)
        return 1
    nuovo = nuovo.rstrip("\r\n") + ("\n" if testo.endswith("\n") else "")   # stessa fine riga dell'originale
    if crlf:
        nuovo = nuovo.replace("\r\n", "\n").replace("\n", "\r\n")
    if nuovo == testo:
        print("Nessuna modifica proposta.")
        return 0
    diff = list(difflib.unified_diff(testo.splitlines(True), nuovo.splitlines(True),
                                     f"{p.name} (attuale)", f"{p.name} (proposta)"))
    sys.stdout.write("".join(diff) if diff else "")
    print(f"\n{sum(1 for r in diff if r.startswith('+') and not r.startswith('+++'))} righe aggiunte, "
          f"{sum(1 for r in diff if r.startswith('-') and not r.startswith('---'))} tolte.")
    if not args.si and input("Scrivere la modifica? [s/N] ").strip().lower() not in ("s", "si", "sì", "y", "yes"):
        print("Non scritto.")
        return 0
    copie = Path(args.copie)
    copie.mkdir(parents=True, exist_ok=True)
    stampa = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    copia = copie / f"{p.stem}.{stampa}{p.suffix}"
    shutil.copyfile(p, copia)
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(nuovo)
    print(f"Scritto. Originale salvato in {copia}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="spartacus-code", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("comando", choices=["ask", "edit"])
    ap.add_argument("--file", required=True)
    ap.add_argument("richiesta")
    ap.add_argument("--motore", choices=["locale", "claude"], default="locale")
    ap.add_argument("--modello", default=CLAUDE_MODELLO)
    ap.add_argument("--si", action="store_true", help="non chiede conferma (scrittura o invio)")
    ap.add_argument("--copie", default=str(Path(__file__).resolve().parent / "copie"))
    ap.add_argument("--motore-url", default=LOCALE_URL)
    args = ap.parse_args()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())


def cli() -> None:
    """Punto d'ingresso del comando installato (spartacus-code)."""
    sys.exit(main())
