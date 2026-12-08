"""Spartacus evolve, live: the same loop as spartacus_evolve.py, measured through the running chat server.

The model writes new versions of the expert placement policy; each is checked and run like in spartacus_evolve.py.
The difference is where the speed is measured: through PolyStrata's OpenAI server (terminal/serve/server.py with
"switch_on_request"), so the chat stays on. Two extra configs (strata-evo-a.json, strata-evo-b.json, copies of the
chat's config with their own --expert-profile) are written beside the chat's config; a request that names one makes
the server load it, which reads the profile just written. A chat request in between loads the chat's engine back and
waits a few seconds; it is answered normally.

1. per-prompt counts: each training question is answered once by an engine started without a profile; the profile it
   writes when the server switches away is that question's counts;
2. each cycle: the model writes --per-cycle candidates; the current policy and the candidates are measured in
   --rounds rounds, the order reversed every round; a candidate's gain is the mean, over rounds, of its speed minus
   the current policy's in the same round; it is kept if the gain is at least --min-gain;
3. at the end the kept policy is measured against the starting one in --confirm-rounds more rounds, and every
   round's difference is printed: the result says whether the gain held.
Speed: completion tokens per second from the first streamed piece, on questions not used for the counts.

usage:
  python spartacus_evolve_live.py --conf-dir DIR --base-config strata-chat.json --train train.txt --test test.txt \
      --out OUT [--server http://127.0.0.1:8190] [--chat-model NAME] [--cycles 2] [--per-cycle 4] [--rounds 2]
      [--confirm-rounds 4] [--min-gain 1.0]
train.txt and test.txt: one question per line, as a user would type it.
"""
import argparse, json, os, shutil, statistics, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from spartacus_evolve import IDENTITY, TASK, ask, check, read_profile, run_policy, write_profile  # noqa: E402


def stream(server, model, question, n=200):
    """Tokens per second of one answer, from the first streamed piece to the end."""
    body = {"model": model, "max_tokens": n, "temperature": 0, "stream": True, "stream_options": {"include_usage": True},
            "chat_template_kwargs": {"enable_thinking": False}, "messages": [{"role": "user", "content": question}]}
    req = urllib.request.Request(server.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    first = usage = None
    with urllib.request.urlopen(req, timeout=900) as r:
        for line in r:
            line = line.decode("utf-8", "replace").strip()
            if line.startswith("data:") and line != "data: [DONE]":
                d = json.loads(line[5:])
                usage = d.get("usage") or usage
                if any(c.get("delta", {}).get("content") for c in d.get("choices", [])):
                    first = first or time.time()
    return usage["completion_tokens"] / max(1e-6, time.time() - (first or time.time()))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--conf-dir", required=True, help="the folder of the chat's strata-*.json configs")
    ap.add_argument("--base-config", required=True, help="the chat's fast config, copied for the measurements")
    ap.add_argument("--train", required=True)
    ap.add_argument("--test", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--server", default="http://127.0.0.1:8190")
    ap.add_argument("--llm", default="http://127.0.0.1:8090", help="where the model that writes the code answers")
    ap.add_argument("--chat-model", default="spartacus-veloce", help="the model the server goes back to at the end")
    ap.add_argument("--cycles", type=int, default=2)
    ap.add_argument("--per-cycle", type=int, default=4)
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--confirm-rounds", type=int, default=4)
    ap.add_argument("--min-gain", type=float, default=1.0)
    ap.add_argument("--n-layer", type=int, default=41)
    ap.add_argument("--n-expert", type=int, default=256)
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    train = [l.strip() for l in open(a.train, encoding="utf-8") if l.strip()]
    test = [l.strip() for l in open(a.test, encoding="utf-8") if l.strip()]
    log = open(os.path.join(out, "evolve_live.jsonl"), "a", encoding="utf-8")
    base = json.load(open(os.path.join(a.conf_dir, a.base_config), encoding="utf-8"))
    names = {}

    def config(name):
        """strata-<name>.json beside the chat's config, with its own profile file; returns (model, profile path)."""
        d = dict(base)
        args = list(base["args"])
        prof = os.path.join(out, name + ".profile").replace("\\", "/")
        args[args.index("--expert-profile") + 1] = prof
        d["args"], d["model_name"], d["display_name"] = args, name, name
        d["log"] = os.path.join(out, "strata.log").replace("\\", "/")
        path = os.path.join(a.conf_dir, f"strata-{name}.json")
        json.dump(d, open(path, "w", encoding="utf-8"), indent=1)
        names[name] = path
        return name, prof

    def leave():
        stream(a.server, a.chat_model, "ok", 1)          # the server loads the chat's engine: the other one exits

    try:
        # 1. per-prompt counts
        pp_path = os.path.join(out, "per_prompt.json")
        if not os.path.exists(pp_path):
            model, prof = config("evo-count")
            per_prompt = []
            for i, q in enumerate(train):
                leave()
                if os.path.exists(prof):
                    os.remove(prof)
                stream(a.server, model, q)
                leave()                                    # the counting engine exits and writes its profile
                for _ in range(30):
                    if os.path.exists(prof):
                        break
                    time.sleep(1)
                per_prompt.append(read_profile(prof, a.n_layer, a.n_expert))
                print(f"training question {i + 1}/{len(train)} counted", flush=True)
            json.dump(per_prompt, open(pp_path, "w"))
        per_prompt = json.load(open(pp_path))
        counts = [[sum(m[il][e] for m in per_prompt) for e in range(a.n_expert)] for il in range(a.n_layer)]
        total = sum(sum(r) for r in counts)
        slots = [config("evo-a"), config("evo-b")]
        turn = [0]

        def measure(code, tag):
            """One block: the policy's profile into the next of two configs (so the server reloads), a warm-up
            answer, then the test questions."""
            model, prof = slots[turn[0] % 2]
            turn[0] += 1
            keep = os.path.join(out, tag + ".profile")
            if not os.path.exists(keep):
                write_profile(keep, run_policy(code, counts, per_prompt), total)
            shutil.copyfile(keep, prof)
            stream(a.server, model, train[0])
            v = [stream(a.server, model, q) for q in test]
            return sum(v) / len(v), v

        def rounds(policies, n):
            """{tag: [speed per round]}, the order reversed every round."""
            res = {t: [] for t, _ in policies}
            for r in range(n):
                order = policies if r % 2 == 0 else policies[::-1]
                for tag, code in order:
                    s, v = measure(code, tag)
                    res[tag].append(s)
                    print(f"  round {r + 1} {tag:14s} {s:6.2f} tok/s {[round(x, 1) for x in v]}", flush=True)
            return res

        start_code = IDENTITY
        pol_path = os.path.join(out, "policy.py")
        best_code = open(pol_path).read() if os.path.exists(pol_path) else IDENTITY
        best_tag, best_speed, history = "start", 0.0, []
        for cyc in range(1, a.cycles + 1):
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
                    cands.append((f"c{cyc}_k{k + 1}", code, first))
            pols = [(best_tag, best_code)] + [(t, c) for t, c, _ in cands]
            res = rounds(pols, a.rounds)
            best_speed = statistics.mean(res[best_tag])
            print(f"cycle {cyc}: current policy {best_speed:.2f} tok/s", flush=True)
            winner = None
            for tag, code, first in cands:
                gains = [x - y for x, y in zip(res[tag], res[best_tag])]
                gain = statistics.mean(gains)
                history.append(f"{gain:+.2f} tok/s: {first}")
                log.write(json.dumps({"cycle": cyc, "tag": tag, "code": code, "speeds": res[tag], "gains": gains,
                                      "current": res[best_tag]}) + "\n"); log.flush()
                print(f"cycle {cyc}: {tag} {statistics.mean(res[tag]):.2f} tok/s, gain per round "
                      f"{[round(g, 2) for g in gains]}, mean {gain:+.2f}  {first}", flush=True)
                if gain >= a.min_gain and (winner is None or gain > winner[2]):
                    winner = (tag, code, gain)
            if winner:
                best_tag, best_code = winner[0], winner[1]
                open(pol_path, "w").write(best_code)
                print(f"cycle {cyc}: kept {best_tag} ({winner[2]:+.2f} tok/s)", flush=True)
        # 3. the kept policy against the starting one
        if best_tag != "start":
            res = rounds([("start", start_code), (best_tag, best_code)], a.confirm_rounds)
            diffs = [x - y for x, y in zip(res[best_tag], res["start"])]
            print(f"confirmation: start {statistics.mean(res['start']):.2f}, {best_tag} "
                  f"{statistics.mean(res[best_tag]):.2f} tok/s; difference per round {[round(d, 2) for d in diffs]}, "
                  f"mean {statistics.mean(diffs):+.2f}, {sum(d > 0 for d in diffs)} of {len(diffs)} rounds better",
                  flush=True)
            log.write(json.dumps({"confirmation": res, "diffs": diffs}) + "\n"); log.flush()
            shutil.copyfile(os.path.join(out, best_tag + ".profile"), os.path.join(out, "best.profile"))
        else:
            print("no policy kept", flush=True)
    finally:
        try:
            leave()
        except Exception:  # noqa: BLE001
            pass
        for p in names.values():
            if os.path.exists(p):
                os.remove(p)
    print("done", flush=True)


if __name__ == "__main__":
    main()
