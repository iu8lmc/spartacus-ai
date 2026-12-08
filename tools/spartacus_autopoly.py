"""Spartacus autopoly: the engine looks for its own fastest settings, under a quality limit.

It drives strata-poly (github.com/simplexai-labs/PolyStrata) on this machine. For every candidate setting it
measures two things on the same test prompts:

- speed: tokens per second, the mean over the test prompts;
- quality: the reference answer (greedy, from the reference model with no option that changes answers) is
  forced token by token, and at every step the 40 most likely tokens of the candidate are compared with the
  reference's: KL divergence and how often the most likely token is the same.

The expert cache is trained on separate prompts (--train), so that the test prompts are not the ones the cache
was chosen for: a cache trained on the test prompts makes every number look better than in real use.

The search is coordinate descent: one option at a time, each value tried on top of the best setting so far; a
value is kept when it is faster by at least --min-gain token/s and its KL stays within --kl-max. Every
measurement goes to <out>/autopoly.jsonl; the best setting to <out>/best.json. Run it again after a change of
model, engine or machine and it starts from that best setting.

usage:
  python spartacus_autopoly.py --exe strata-poly.exe --model M.gguf --test test_ids.txt --train train_ids.txt \
      --ref-model REF.gguf --out results --kl-max 0.06 [--extra-path DIR;DIR] [--only lossless]
A prompt file has one prompt a line, as comma-separated token ids.
"""
import argparse, json, math, os, shutil, subprocess, sys, time

K = 40  # most likely tokens compared at each step

# option name -> values to try; "on" is a flag with no value. Lossless here means "should not change answers":
# the quality check decides, these names only choose the order of the search.
LOSSLESS = [
    ("--threads", ["8", "12", "16"]),
    ("--window", ["4", "6", "12"]),
    ("--expert-swaps", ["32", "128", "256"]),
    ("--lock-experts", ["on"]),
    ("--cold-lut", ["on"]),
    ("--vram-pool", ["on"]),
]
LOSSY = [
    ("--tail-skip", ["2", "3", "4", "5", "6"]),
    ("--defer-rank", ["6", "4"]),
    ("--kv", ["q8_0"]),
    ("--cold-q2-lut", ["on"]),
]


def args_of(setting):
    a = []
    for k, v in sorted(setting.items()):
        a += [k] if v == "on" else [k, v]
    return a


class Engine:
    def __init__(self, exe, extra_path, n_new):
        self.exe, self.n_new = exe, n_new
        self.env = dict(os.environ)
        if extra_path:
            self.env["PATH"] = extra_path + os.pathsep + self.env.get("PATH", "")

    def run(self, model, ids, opts, profile, follow=None, tops=False):
        a = [self.exe, "--model", model, "--tokens", ids, "--max-new", str(self.n_new), "--expert-profile", profile]
        if tops:
            a += ["--top-probs", str(K)]
        if follow:
            a += ["--follow", follow]
        p = subprocess.run(a + opts, capture_output=True, text=True, env=self.env, timeout=1800)
        speed, steps = None, []
        for line in p.stderr.splitlines():
            if "generated" in line and "tok/s" in line:
                w = line.split()
                for i in range(len(w) - 1):
                    if w[i + 1] == "tok/s" and i >= 2 and w[i - 1] == "tokens" and w[i - 3] == "generated":
                        speed = float(w[i])
            elif line.startswith("top "):
                d = {}
                for kv in line.split()[1:]:
                    t, pr = kv.split(":")
                    d[int(t)] = float(pr)
                steps.append(d)
        out = p.stdout.strip().splitlines()
        if speed is None:
            raise RuntimeError("strata-poly gave no speed: " + p.stderr[-500:])
        return speed, (out[-1] if out else ""), steps


def kl_stats(ref_steps, steps):
    kls, same = [], 0
    for P, Q in zip(ref_steps, steps):
        floor = min(Q.values())
        kls.append(max(0.0, sum(p * math.log(p / Q.get(t, floor)) for t, p in P.items() if p > 0)))
        same += max(P, key=P.get) == max(Q, key=Q.get)
    return kls, same


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True)
    ap.add_argument("--model", required=True, help="first shard of the model to tune")
    ap.add_argument("--ref-model", help="reference model for quality (default: --model with no options)")
    ap.add_argument("--test", required=True)
    ap.add_argument("--train", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--kl-max", type=float, default=0.06)
    ap.add_argument("--min-gain", type=float, default=1.0, help="token/s a change must gain to be kept")
    ap.add_argument("--n-new", type=int, default=150)
    ap.add_argument("--extra-path", default="")
    ap.add_argument("--only", choices=["all", "lossless", "lossy"], default="all")
    ap.add_argument("--start", default="", help='JSON of a starting setting, e.g. {"--tail-skip": "4"}')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    eng = Engine(a.exe, a.extra_path, a.n_new)
    test = [l.strip() for l in open(a.test) if l.strip()]
    train = [l.strip() for l in open(a.train) if l.strip()]
    log = open(os.path.join(a.out, "autopoly.jsonl"), "a", encoding="utf-8")

    # 1. the expert cache, trained on the training prompts with the plain engine
    base_prof = os.path.join(a.out, "train.profile")
    if not os.path.exists(base_prof):
        for ids in train:
            eng.run(a.model, ids, [], base_prof)
        print(f"cache trained on {len(train)} prompts", flush=True)

    def profile_copy():
        p = os.path.join(a.out, "run.profile")
        shutil.copyfile(base_prof, p)
        return p

    # 2. the reference answers and their probabilities
    ref_path = os.path.join(a.out, "reference.json")
    if os.path.exists(ref_path):
        ref = json.load(open(ref_path))
    else:
        ref = []
        prof = profile_copy()
        for ids in test:
            _, gen, steps = eng.run(a.ref_model or a.model, ids, [], prof, tops=True)
            ref.append({"gen": gen, "steps": [{str(k): v for k, v in d.items()} for d in steps]})
        json.dump(ref, open(ref_path, "w"))
    ref_steps = [[{int(k): v for k, v in d.items()} for d in r["steps"]] for r in ref]

    seen = {}

    def measure(setting, tag=""):
        key = json.dumps(setting, sort_keys=True) + tag
        if key in seen:
            return seen[key]
        opts = args_of(setting)
        prof = profile_copy()
        t0 = time.time()
        try:
            eng.run(a.model, train[0], opts, prof)  # warm-up, not counted
            speeds = [eng.run(a.model, ids, opts, prof)[0] for ids in test]
            prof = profile_copy()
            kls, same, n = [], 0, 0
            for ids, r, rs in zip(test, ref, ref_steps):
                _, _, steps = eng.run(a.model, ids, opts, prof, follow=r["gen"], tops=True)
                k, s = kl_stats(rs, steps)
                kls += k; same += s; n += len(k)
        except Exception as e:  # an option this engine or card does not take
            res = {"setting": setting, "error": str(e)[-300:]}
            print("  error:", setting, str(e)[-160:], flush=True)
            log.write(json.dumps(res) + "\n"); log.flush()
            seen[key] = res
            return res
        kls.sort()
        res = {"setting": setting, "speed": round(sum(speeds) / len(speeds), 2), "speeds": speeds,
               "kl_mean": round(sum(kls) / n, 4), "kl_median": round(kls[n // 2], 4),
               "same_top1": round(100 * same / n, 1), "steps": n, "seconds": round(time.time() - t0)}
        print(f"  {res['speed']:6.2f} tok/s  KL {res['kl_mean']:.4f}  top-1 {res['same_top1']:5.1f}%  {opts}", flush=True)
        log.write(json.dumps(res) + "\n"); log.flush()
        seen[key] = res
        return res

    best_path = os.path.join(a.out, "best.json")
    setting = json.loads(a.start) if a.start else (json.load(open(best_path))["setting"] if os.path.exists(best_path) else {})
    best = measure(setting)
    if "error" in best:
        sys.exit("the starting setting does not run")
    again = measure(setting, tag=" (again)")  # the same setting twice: how much the numbers move by themselves
    noise = abs(again["speed"] - best["speed"]) if "error" not in again else float("nan")
    dims = (LOSSLESS if a.only in ("all", "lossless") else []) + (LOSSY if a.only in ("all", "lossy") else [])
    print(f"start: {best['speed']} tok/s, KL {best['kl_mean']}; repeated: {again.get('speed')} tok/s, "
          f"KL {again.get('kl_mean')} (speed noise {noise:.2f})", flush=True)
    for name, values in dims:
        print(name, flush=True)
        for v in values:
            cand = dict(best["setting"]); cand[name] = v
            r = measure(cand)
            if "error" in r:
                continue
            if r["speed"] >= best["speed"] + a.min_gain and r["kl_mean"] <= a.kl_max:
                best = r
                json.dump(best, open(best_path, "w"), indent=1)
                print(f"  kept: {best['speed']} tok/s", flush=True)

    # 3. the frontier: for each quality level, the fastest setting measured
    rows = [r for k, r in seen.items() if "error" not in r and not k.endswith("(again)")]
    print("\nfastest setting within each KL limit:")
    for lim in (0.015, 0.03, 0.06, 0.1, 1e9):
        ok = [r for r in rows if r["kl_mean"] <= lim]
        if ok:
            r = max(ok, key=lambda r: r["speed"])
            print(f"  KL <= {lim if lim < 1e9 else 'any':<6} {r['speed']:6.2f} tok/s  KL {r['kl_mean']:.4f}  "
                  f"top-1 {r['same_top1']}%  {args_of(r['setting'])}")
    json.dump(best, open(best_path, "w"), indent=1)


if __name__ == "__main__":
    main()
