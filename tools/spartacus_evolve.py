"""Spartacus evolve: the model rewrites a piece of its own engine's code, and a change stays only if it measures faster.

The piece is the expert placement policy: a Python function that turns the expert use counts seen on training prompts
into the profile strata-poly reads (--expert-profile) to choose which experts sit in VRAM. The loop:

1. the local model (any OpenAI-compatible server, normally the chat's own engine) is shown the current policy, the
   scores of earlier attempts and the data it gets, and writes a new version of the function;
2. the code is checked before it runs: one function, a whitelist of syntax, names and builtins, no imports, no
   attribute that starts with "_"; then it runs in a separate Python with a time limit and only those builtins;
3. its profile is measured with strata-poly on test prompts that are not the training prompts (one warm-up answer,
   then the test prompts), against the current policy measured in the same cycle;
4. a candidate replaces the current policy only if it is faster by at least --min-gain token/s.

Placement does not change which experts are used, only where they run, so a lossless setting is the natural place
for it (the answers can still move a little, because the card and the processor round differently).
Every attempt, the rejected ones too, goes to <out>/evolve.jsonl; the current policy to <out>/policy.py and its
profile to <out>/best.profile.

usage:
  python spartacus_evolve.py --exe strata-poly.exe --model M.gguf --train train_ids.txt --test test_ids.txt \
      --out evolve --llm http://127.0.0.1:8090 --setting '{"--window": "6"}' \
      [--start-cmd "..."] [--stop-cmd "..."] [--cycles 3] [--per-cycle 4] [--extra-path DIR;DIR]
--start-cmd and --stop-cmd start and stop the model server (it needs the card that the measurements need too).
"""
import argparse, ast, json, math, os, re, shutil, subprocess, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from spartacus_autopoly import Engine, args_of  # noqa: E402

SAFE_BUILTINS = ["abs", "all", "any", "bool", "dict", "enumerate", "float", "int", "len", "list", "max", "min", "pow",
                 "range", "reversed", "round", "set", "sorted", "sum", "tuple", "zip"]
METHODS = {"append", "extend", "sort", "items", "keys", "values", "get", "index", "count", "copy", "insert", "pop"}
ALLOWED = (ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.Assign, ast.AugAssign, ast.For,
           ast.While, ast.If, ast.IfExp, ast.Expr, ast.Name, ast.Constant, ast.BinOp, ast.UnaryOp, ast.BoolOp,
           ast.Compare, ast.Call, ast.Attribute, ast.Subscript, ast.Slice, ast.List, ast.Tuple, ast.Dict, ast.Set,
           ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp, ast.comprehension, ast.keyword, ast.Lambda,
           ast.Pass, ast.Break, ast.Continue, ast.operator, ast.unaryop, ast.boolop, ast.cmpop, ast.expr_context)

IDENTITY = '''def policy(counts, per_prompt):
    """The training counts as they are."""
    return [[float(c) for c in layer] for layer in counts]
'''

RUNNER = r'''
import builtins, json, math, sys
d = json.loads(sys.stdin.read())
g = {"__builtins__": {n: getattr(builtins, n) for n in d["safe"]}, "math": math}
exec(d["code"], g)
out = g["policy"](d["counts"], d["per_prompt"])
L, E = len(d["counts"]), len(d["counts"][0])
assert isinstance(out, (list, tuple)) and len(out) == L, "policy must return one list per layer"
res = []
for row in out:
    assert len(row) == E, "policy must return one number per expert"
    r = [float(x) for x in row]
    assert all(math.isfinite(x) and x >= 0 for x in r), "numbers must be finite and not negative"
    res.append(r)
print(json.dumps(res))
'''


def check(code):
    """None if the code may run, else the reason it may not."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return f"syntax: {e}"
    body = [n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    if len(body) != 1 or not isinstance(body[0], ast.FunctionDef) or body[0].name != "policy":
        return "the code must be one function named policy"
    known = set(SAFE_BUILTINS) | {"math"}
    for n in ast.walk(tree):
        if isinstance(n, ast.arg):
            known.add(n.arg)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            known.add(n.id)
    for n in ast.walk(tree):
        if not isinstance(n, ALLOWED):
            return f"not allowed: {type(n).__name__}"
        if isinstance(n, ast.FunctionDef) and n is not body[0]:
            return "no nested functions"
        if isinstance(n, ast.Name):              # "_" alone is the usual throwaway name; "__x" and "_x" stay refused
            if n.id.startswith("_") and n.id != "_":
                return f"name {n.id}"
            if isinstance(n.ctx, ast.Load) and n.id not in known:
                return f"unknown name {n.id}"
        if isinstance(n, ast.arg) and n.arg.startswith("_") and n.arg != "_":
            return f"name {n.arg}"
        if isinstance(n, ast.Attribute):
            if n.attr.startswith("_"):
                return f"attribute {n.attr}"
            if not ((isinstance(n.value, ast.Name) and n.value.id == "math") or n.attr in METHODS):
                return f"attribute {n.attr}"
        if isinstance(n, ast.Constant):
            if isinstance(n.value, str) and len(n.value) > 2000:
                return "string too long"
            if isinstance(n.value, (int, float)) and not isinstance(n.value, bool) and abs(n.value) > 1e9:
                return "number too large"
    return None


def run_policy(code, counts, per_prompt, timeout=60):
    p = subprocess.run([sys.executable, "-I", "-c", RUNNER], capture_output=True, text=True, timeout=timeout,
                       input=json.dumps({"code": code, "counts": counts, "per_prompt": per_prompt,
                                         "safe": SAFE_BUILTINS}))
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip().splitlines()[-1] if p.stderr.strip() else "failed")
    return json.loads(p.stdout)


def read_profile(path, n_layer, n_expert):
    m = [[0] * n_expert for _ in range(n_layer)]
    if os.path.exists(path):
        for line in open(path):
            w = line.split()
            if len(w) == 3:
                il, e, n = int(w[0]), int(w[1]), int(w[2])
                if 0 <= il < n_layer and 0 <= e < n_expert:
                    m[il][e] = n
    return m


def write_profile(path, weights, total):
    s = sum(sum(r) for r in weights) or 1.0
    with open(path, "w") as f:
        for il, row in enumerate(weights):
            for e, x in enumerate(row):
                n = int(round(x * total / s))
                if n > 0:
                    f.write(f"{il} {e} {n}\n")


def ask(llm, messages, temperature=0.9):
    body = {"model": "x", "messages": messages, "max_tokens": 1800, "temperature": temperature,
            "chat_template_kwargs": {"enable_thinking": False}}
    req = urllib.request.Request(llm.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(req, timeout=600))
    text = d["choices"][0]["message"].get("content") or ""
    m = re.search(r"```(?:python)?\s*\n(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip() + "\n"


def wait_health(llm, seconds=300):
    t = time.time() + seconds
    while time.time() < t:
        try:
            if json.load(urllib.request.urlopen(llm.rstrip("/") + "/health", timeout=3)).get("status") == "ok":
                return True
        except Exception:  # noqa: BLE001 - not up yet
            pass
        time.sleep(3)
    return False


TASK = """You improve one function of a local AI engine. The engine runs a mixture-of-experts model on a graphics
card with little memory: {n_layer} layers, {n_expert} experts per layer; only some experts fit in the card's memory,
the others run on the processor, which is slower. Before an answer the engine fills the card with the experts that
have the highest weight per byte in a profile, and while it answers it adds the counts it sees.

Write `policy(counts, per_prompt)`, which returns that profile:
- counts: a list of {n_layer} lists of {n_expert} ints, how often each expert was used on {n_train} training prompts
  (the last layer is a small draft block that runs every token);
- per_prompt: a list of {n_train} such matrices, one per training prompt;
- return: a list of {n_layer} lists of {n_expert} numbers >= 0 (only their proportions matter).
The score is the decoding speed in tokens per second on DIFFERENT prompts (other topics), so a profile that only
memorizes the training prompts does not help: think of generalization (how many prompts use an expert, smoothing,
layer balance, the draft block).
Rules: plain Python, no imports (`math` is available), only basic builtins, no names starting with "_" except the
bare throwaway name `_`.
Answer with one ```python code block that defines only `policy`, and nothing else.

Current policy (speed {best_speed:.2f} tok/s):
```python
{best_code}```
Earlier attempts (speed minus the current policy's in the same cycle; "rejected" = the code did not pass the check
or failed):
{history}
Write a new version that differs from the earlier attempts."""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--train", required=True)
    ap.add_argument("--test", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--llm", default="http://127.0.0.1:8090")
    ap.add_argument("--setting", default="{}", help="JSON of the strata-poly options to measure under")
    ap.add_argument("--start-cmd", default="")
    ap.add_argument("--stop-cmd", default="")
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--per-cycle", type=int, default=4)
    ap.add_argument("--min-gain", type=float, default=1.0)
    ap.add_argument("--n-new", type=int, default=150)
    ap.add_argument("--extra-path", default="")
    ap.add_argument("--n-layer", type=int, default=41)
    ap.add_argument("--n-expert", type=int, default=256)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    eng = Engine(a.exe, a.extra_path, a.n_new)
    setting = args_of(json.loads(a.setting))
    train = [l.strip() for l in open(a.train) if l.strip()]
    test = [l.strip() for l in open(a.test) if l.strip()]
    log = open(os.path.join(a.out, "evolve.jsonl"), "a", encoding="utf-8")

    def shell(cmd):
        if cmd:
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd]
                           if os.name == "nt" else ["sh", "-c", cmd])

    # each training prompt alone, from an empty profile: the per-prompt counts
    pp_path = os.path.join(a.out, "per_prompt.json")
    if not os.path.exists(pp_path):
        shell(a.stop_cmd)
        per_prompt = []
        for i, ids in enumerate(train):
            p = os.path.join(a.out, f"train{i}.profile")
            if os.path.exists(p):
                os.remove(p)
            eng.run(a.model, ids, setting, p)
            per_prompt.append(read_profile(p, a.n_layer, a.n_expert))
            print(f"training prompt {i + 1}/{len(train)} counted", flush=True)
        json.dump(per_prompt, open(pp_path, "w"))
    per_prompt = json.load(open(pp_path))
    counts = [[sum(m[il][e] for m in per_prompt) for e in range(a.n_expert)] for il in range(a.n_layer)]
    total = sum(sum(r) for r in counts)

    def measure(code, tag):
        prof = os.path.join(a.out, f"{tag}.profile")
        write_profile(prof, run_policy(code, counts, per_prompt), total)
        work = os.path.join(a.out, "work.profile")
        shutil.copyfile(prof, work)
        eng.run(a.model, train[0], setting, work)          # one warm-up answer, the same for every candidate
        v = [eng.run(a.model, ids, setting, work)[0] for ids in test]
        return sum(v) / len(v), v, prof

    pol_path = os.path.join(a.out, "policy.py")
    best_code = open(pol_path).read() if os.path.exists(pol_path) else IDENTITY
    best_speed, history = 0.0, []
    for cyc in range(1, a.cycles + 1):
        # 1. the model writes candidates
        shell(a.start_cmd)
        if not wait_health(a.llm):
            print("the model server did not start", flush=True)
            break
        hist = "\n".join(f"- {h}" for h in history[-12:]) or "- none yet"
        cands = []
        for k in range(a.per_cycle):
            msg = TASK.format(n_layer=a.n_layer, n_expert=a.n_expert, n_train=len(train), best_speed=best_speed,
                              best_code=best_code, history=hist)
            try:
                code = ask(a.llm, [{"role": "user", "content": msg}])
            except Exception as e:  # noqa: BLE001
                print(f"cycle {cyc}: the model did not answer: {e}", flush=True)
                continue
            why = check(code)
            if why is None:
                try:
                    run_policy(code, counts, per_prompt)
                except Exception as e:  # noqa: BLE001
                    why = f"failed: {str(e)[:200]}"
            first = (code.split('"""')[1].strip().splitlines()[0][:80] if code.count('"""') >= 2 else code[:80])
            if why:
                history.append(f"rejected ({why[:80]}): {first}")
                log.write(json.dumps({"cycle": cyc, "code": code, "rejected": why}) + "\n"); log.flush()
                print(f"cycle {cyc}: candidate {k + 1} rejected: {why[:120]}", flush=True)
            else:
                cands.append((code, first))
        # 2. measure on the card, the current policy first
        shell(a.stop_cmd)
        time.sleep(5)
        base, bv, _ = measure(best_code, f"c{cyc}_current")
        best_speed = base
        print(f"cycle {cyc}: current policy {base:.2f} tok/s {[round(x, 1) for x in bv]}", flush=True)
        log.write(json.dumps({"cycle": cyc, "code": best_code, "speed": base, "speeds": bv, "role": "current"}) + "\n")
        winner = None
        for k, (code, first) in enumerate(cands):
            try:
                s, v, prof = measure(code, f"c{cyc}_k{k + 1}")
            except Exception as e:  # noqa: BLE001
                history.append(f"rejected (engine: {str(e)[:60]}): {first}")
                continue
            gain = s - base
            history.append(f"{gain:+.2f} tok/s: {first}")
            log.write(json.dumps({"cycle": cyc, "code": code, "speed": s, "speeds": v, "gain": gain}) + "\n"); log.flush()
            print(f"cycle {cyc}: candidate {k + 1} {s:.2f} tok/s ({gain:+.2f}) {first}", flush=True)
            if gain >= a.min_gain and (winner is None or s > winner[1]):
                winner = (code, s, prof)
        if winner:
            best_code, best_speed = winner[0], winner[1]
            open(pol_path, "w").write(best_code)
            shutil.copyfile(winner[2], os.path.join(a.out, "best.profile"))
            print(f"cycle {cyc}: new policy kept, {best_speed:.2f} tok/s", flush=True)
    shell(a.start_cmd)
    print("done", flush=True)


if __name__ == "__main__":
    main()
