"""Prova "Costas" con una taratura: il router dello strato L, applicato all'ingresso dell'attenzione (A) o all'ingresso
FFN dello strato prima (B), con un fattore per ognuna delle 2048 componenti imparato per strato (2048 numeri a strato).
Si impara sulle prime due domande e si misura sulle altre due (argomenti diversi, una in italiano).
uso: calibra.py <dump.bin> <modello.gguf>"""
import sys
import numpy as np
import gguf

dump, model = sys.argv[1], sys.argv[2]
r = gguf.GGUFReader(model)
W = {int(t.name.split(".")[1]): np.array(t.data, dtype=np.float32).reshape(256, 2048)
     for t in r.tensors if t.name.endswith(".ffn_gate_inp.weight")}

raw = np.fromfile(dump, dtype=np.uint8)
pos, recs = 0, []
while pos + 16 <= len(raw):
    kind, il, ne0, ne1 = (int(v) for v in np.frombuffer(raw[pos:pos + 16], dtype=np.int32))
    recs.append((kind, il, np.frombuffer(raw[pos + 16:pos + 16 + 4 * ne0 * ne1], dtype=np.float32).reshape(ne1, ne0)))
    pos += 16 + 4 * ne0 * ne1

state, last_ffn, groups = {}, {}, []
for kind, il, x in recs:
    s = state.setdefault(il, [])
    if kind == 0:
        if il in last_ffn and last_ffn[il].shape == x.shape and np.array_equal(last_ffn[il], x):
            del last_ffn[il]
            continue
        s.append(x)
    else:
        if len(s) >= 2:
            groups.append((il, s[0], s[1], x))
            last_ffn[il] = s[1]
        state[il] = []

# chiamate del grafo; una chiamata con piu' token e' la lettura di una domanda: da li' parte una domanda nuova
calls, cur = [], {}
for il, a, f, lg in groups:
    if il in cur:
        calls.append(cur); cur = {}
    cur[il] = (a, f, lg)
calls.append(cur)
# i token generati vengono a blocchi di 99 chiamate da un token per domanda (100 token, il primo esce dalla lettura)
rows, gen = {}, 0              # rows[il] = lista di (domanda, attn, ffn dello strato prima, logit)
for c in calls:
    n = c[0][2].shape[0] if 0 in c else 0
    if n != 1:
        continue
    prompt = gen // 99
    gen += 1
    for il in c:
        if il - 1 in c:
            rows.setdefault(il, []).append((prompt, c[il][0][0], c[il - 1][1][0], c[il][2][0]))
print("token generati:", gen, " domande:", (gen + 98) // 99, " per strato:", len(rows.get(1, [])))


def fit(X, Y, w, lam=1e-3):
    G = w.T @ w
    M = G * (X.T @ X)
    b = (X * (Y @ w)).sum(0)
    M[np.diag_indices_from(M)] += lam * np.trace(M) / M.shape[0]
    return np.linalg.solve(M, b)


def recall(pred, true_logits, k):
    t8 = np.argsort(-true_logits, 1)[:, :8]
    pk = np.argsort(-pred, 1)[:, :k]
    p = np.exp(true_logits - true_logits.max(1, keepdims=True)); p /= p.sum(1, keepdims=True)
    hits = np.array([np.isin(t8[i], pk[i]) for i in range(len(t8))])
    w8 = np.take_along_axis(p, t8, 1)
    return hits.mean(), ((w8 * hits).sum(1) / w8.sum(1)).mean()


res = {}
for il in sorted(rows):
    if il not in W:
        continue
    R = rows[il]
    tr = [x for x in R if x[0] < 2]; te = [x for x in R if x[0] >= 2]
    if not tr or not te:
        continue
    w = W[il]
    Yt = np.stack([x[3] for x in tr]); Ye = np.stack([x[3] for x in te])
    for name, idx in (("A", 1), ("B", 2)):
        Xt = np.stack([x[idx] for x in tr]); Xe = np.stack([x[idx] for x in te])
        s = fit(Xt, Yt, w)
        for k in (8, 16):
            raw_r = recall(Xe @ w.T, Ye, k)
            cal_r = recall((Xe * s) @ w.T, Ye, k)
            res.setdefault((name, k), []).append((raw_r, cal_r, len(te)))

for (name, k), v in sorted(res.items()):
    n = sum(x[2] for x in v)
    raw_h = sum(x[0][0] * x[2] for x in v) / n; raw_w = sum(x[0][1] * x[2] for x in v) / n
    cal_h = sum(x[1][0] * x[2] for x in v) / n; cal_w = sum(x[1][1] * x[2] for x in v) / n
    print(f"{name}, {k:2d} previsti: senza taratura {100 * raw_h:5.1f}% (peso {100 * raw_w:5.1f}%)   "
          f"con taratura {100 * cal_h:5.1f}% (peso {100 * cal_w:5.1f}%)   [{n} token-strato di prova]")
