#!/usr/bin/env python3
"""Spartacus AI - autoregolazione di llama-server.

Prova una griglia di configurazioni (cache degli esperti, quota dei mancati-cache al processore,
thread, MTP), per ognuna avvia il server, fa un giro di riscaldamento, misura la velocita' di
generazione e l'occupazione della scheda video, poi chiude il server. Alla fine stampa una tabella
e salva la configurazione migliore.

Esempio:
  python spartacus_tune.py --bin D:/llama/llama-server.exe --model model.gguf \
      --grid "cache=2500,3000;share=0.95;threads=12;mtp=0,1"

Ogni misura oscilla di circa 2-3 token/s: differenze piu' piccole vanno ripetute prima di crederci.
"""
import argparse
import itertools
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request

PROMPTS = [
    "Explain in three short sentences why the sky is blue.",
    "Describe how a heat pump works in simple terms.",
    "List four practical tips to save energy at home, one sentence each.",
    "Describe the water cycle in simple terms, in about five sentences.",
]


def vram():
    """Memoria video usata e totale in MiB (prima scheda)."""
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total",
                          "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout
    used, total = (int(x) for x in out.strip().splitlines()[0].split(","))
    return used, total


def http_json(url, payload=None, timeout=600):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_ready(port, proc, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if proc.poll() is not None:
            return False
        try:
            if http_json(f"http://127.0.0.1:{port}/health", timeout=3).get("status") == "ok":
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def parse_grid(text):
    keys, values = [], []
    for part in text.split(";"):
        k, v = part.split("=")
        keys.append(k.strip())
        values.append([x.strip() for x in v.split(",")])
    return [dict(zip(keys, combo)) for combo in itertools.product(*values)]


def server_args(a, cfg):
    cmd = [a.bin, "-m", a.model, "--host", "127.0.0.1", "--port", str(a.port)] + a.base_args.split()
    cmd += ["-t", str(cfg.get("threads", 12))]
    share = cfg.get("share")
    if share is not None:
        cmd += ["--moe-cache-cpu-share", str(share)]
    cache = int(float(cfg.get("cache", 0)))
    if cache > 0:
        cmd += ["--moe-cache-mib", str(cache)]
    mtp = int(float(cfg.get("mtp", 0)))
    if mtp > 0:
        cmd += ["--spec-type", "draft-mtp", "--spec-draft-n-max", str(mtp)]
    if cfg.get("extra"):
        cmd += cfg["extra"].split()
    return cmd


def one_round(port, n_predict):
    speeds, drafted, accepted = [], 0, 0
    for p in PROMPTS:
        r = http_json(f"http://127.0.0.1:{port}/completion",
                      {"prompt": p, "n_predict": n_predict, "temperature": 0})
        t = r.get("timings", {})
        speeds.append(float(t.get("predicted_per_second", 0.0)))
        drafted += int(t.get("draft_n", 0) or 0)
        accepted += int(t.get("draft_n_accepted", 0) or 0)
    return speeds, drafted, accepted


def measure(a, cfg, log_path):
    used0, total = vram()
    env = os.environ.copy()
    extra_path = [os.path.dirname(os.path.abspath(a.bin))] + [p for p in a.extra_path.split(";") if p]
    env["PATH"] = os.pathsep.join(extra_path + [env.get("PATH", "")])
    for kv in (cfg.get("env") or "").split():
        k, v = kv.split("=", 1)
        env[k] = v
    cmd = server_args(a, cfg)
    res = {"config": cfg, "others_mib": used0}
    with open(log_path, "w", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
        try:
            if not wait_ready(a.port, proc, a.load_timeout):
                res["error"] = "il server non e' partito (vedi log)"
                return res
            used1, _ = vram()
            res["server_mib"] = used1 - used0
            res["spill_risk"] = res["server_mib"] > a.server_vram_max
            for _ in range(a.warmup):
                one_round(a.port, a.n_predict)
            sampler = subprocess.Popen(["nvidia-smi", "--query-gpu=utilization.gpu",
                                        "--format=csv,noheader,nounits", "-lms", "200"],
                                       stdout=subprocess.PIPE, text=True)
            try:
                speeds, drafted, accepted = one_round(a.port, a.n_predict)
            finally:
                sampler.terminate()
                util_txt, _ = sampler.communicate(timeout=10)
            util = [int(x) for x in util_txt.split() if x.strip().isdigit()]
            res["speeds"] = [round(s, 2) for s in speeds]
            res["mean"] = round(statistics.mean(speeds), 2)
            res["gpu_util_mean"] = round(statistics.mean(util), 1) if util else None
            if drafted:
                res["draft_acceptance"] = round(accepted / drafted, 3)
        except Exception as e:  # una configurazione che fallisce non ferma la serie
            res["error"] = repr(e)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            for _ in range(15):  # aspetta che la memoria video torni libera
                if vram()[0] <= used0 + 100:
                    break
                time.sleep(1)
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bin", required=True, help="percorso di llama-server")
    ap.add_argument("--model", required=True)
    ap.add_argument("--grid", required=True, help='es. "cache=2500,3000;share=0.95;threads=12;mtp=0,1"')
    ap.add_argument("--base-args", default="-lm mmap -fa on -c 8192 -np 1 -rea off -ngl 99 --cpu-moe")
    ap.add_argument("--extra-path", default="", help="cartelle da aggiungere al PATH, separate da ;")
    ap.add_argument("--port", type=int, default=8097)
    ap.add_argument("--n-predict", type=int, default=150)
    ap.add_argument("--warmup", type=int, default=1, help="giri di riscaldamento scartati")
    ap.add_argument("--load-timeout", type=int, default=600)
    ap.add_argument("--server-vram-max", type=int, default=6650,
                    help="oltre questa memoria video del server (MiB) segnala rischio di travaso")
    ap.add_argument("--out", default="tune_results.jsonl")
    ap.add_argument("--best", default="tune_best.json")
    a = ap.parse_args()

    results = []
    for i, cfg in enumerate(parse_grid(a.grid)):
        log_path = os.path.splitext(a.out)[0] + f"_server_{i}.log"
        r = measure(a, cfg, log_path)
        results.append(r)
        with open(a.out, "a", encoding="utf-8") as f:
            f.write(json.dumps(r) + "\n")
        print(json.dumps(r), flush=True)

    ok = [r for r in results if "mean" in r and not r.get("spill_risk")]
    print("\nconfigurazione | media token/s | singole | GPU occupata % | accettazione | MiB server")
    for r in results:
        print(f'{r["config"]} | {r.get("mean", "-")} | {r.get("speeds", r.get("error", "-"))} | '
              f'{r.get("gpu_util_mean", "-")} | {r.get("draft_acceptance", "-")} | {r.get("server_mib", "-")}')
    if ok:
        best = max(ok, key=lambda r: r["mean"])
        with open(a.best, "w", encoding="utf-8") as f:
            json.dump(best, f, indent=2)
        print(f"\nmigliore: {best['config']} -> {best['mean']} token/s (salvata in {a.best})")
    else:
        print("\nnessuna configurazione valida")
        sys.exit(1)


if __name__ == "__main__":
    main()
