"""Prova "Costas" (pre-gating): si possono sapere gli esperti di uno strato prima della sua attenzione?

Legge il file scritto con LLAMA_PREGATE_DUMP (per strato: hc_mixed dell'attenzione, hc_mixed della FFN, logit del
router) e i pesi del router dal GGUF. Per ogni token e strato confronta gli 8 esperti veri (top-8 dei logit) con:
  A  router dello strato L applicato all'ingresso dell'attenzione dello stesso strato (prima dell'attenzione)
  B  router dello strato L applicato all'ingresso della FFN dello strato L-1 (uno strato prima)
  T  gli esperti dello stesso strato al token precedente (quello che una cache LRU sa gia')
Conta quanti degli 8 veri sono nei primi 8 e nei primi 16 previsti, e quanta parte del peso del router coprono.
uso: analizza.py <dump.bin> <modello.gguf>"""
import sys
import numpy as np
import gguf

dump, model = sys.argv[1], sys.argv[2]
ONLY_GEN = len(sys.argv) > 3 and sys.argv[3] == "gen"   # solo le chiamate di un token (generazione)
r = gguf.GGUFReader(model)
W = {}
for t in r.tensors:
    if t.name.endswith(".ffn_gate_inp.weight"):
        W[int(t.name.split(".")[1])] = np.array(t.data, dtype=np.float32).reshape(256, 2048)

raw = np.fromfile(dump, dtype=np.uint8)
pos, recs = 0, []
while pos + 16 <= len(raw):
    kind, il, ne0, ne1 = np.frombuffer(raw[pos:pos + 16], dtype=np.int32)
    n = int(ne0) * int(ne1)
    x = np.frombuffer(raw[pos + 16:pos + 16 + 4 * n], dtype=np.float32).reshape(int(ne1), int(ne0))
    recs.append((int(kind), int(il), x))
    pos += 16 + 4 * n

# per strato: il primo hc_mixed e' l'attenzione, il secondo la FFN, poi i logit chiudono il gruppo. Il motore
# richiama una seconda volta lo stesso ingresso della FFN dopo i logit: quella copia identica si salta.
state, tuples, last_ffn, dup = {}, [], {}, 0
for kind, il, x in recs:
    s = state.setdefault(il, [])
    if kind == 0:
        if il in last_ffn and last_ffn[il].shape == x.shape and np.array_equal(last_ffn[il], x):
            del last_ffn[il]; dup += 1
            continue
        s.append(x)
    else:
        if len(s) >= 2:
            tuples.append((il, s[0], s[1], x))
            last_ffn[il] = s[1]
        state[il] = []
print(f"copie ripetute dell'ingresso FFN saltate: {dup}")
print(f"record {len(recs)}, gruppi strato-chiamata {len(tuples)}")

K = 8
def topk(v, k):
    return np.argpartition(-v, k, axis=-1)[..., :k]

stats = {k: [0, 0, 0.0] for k in ("A8", "A16", "B8", "B16", "T8")}  # trovati, totale, peso coperto
check = []
prev_ffn = {}       # ultima riga FFN per strato (per B, stesso token: ffn di L-1 della stessa chiamata)
last_true = {}      # esperti veri dell'ultimo token per strato (per T)
by_call = {}
calls = []
cur = {}
for il, attn, ffn, logits in tuples:
    if il in cur:                      # nuovo gruppo di strati: una nuova chiamata del grafo
        calls.append(cur); cur = {}
    cur[il] = (attn, ffn, logits)
if cur:
    calls.append(cur)

for c in calls:
    for il in sorted(c):
        attn, ffn, logits = c[il]
        if il not in W or logits.shape[1] != 256 or logits.shape[0] == 0 or (ONLY_GEN and logits.shape[0] != 1):
            continue
        w = W[il]
        if ffn.shape == (logits.shape[0], 2048):
            check.append(np.max(np.abs(ffn @ w.T - logits)) / (np.max(np.abs(logits)) + 1e-9))
        probs = np.exp(logits - logits.max(1, keepdims=True)); probs /= probs.sum(1, keepdims=True)
        true = topk(logits, K)
        wtrue = np.take_along_axis(probs, true, 1)
        def score(pred, key):
            for t in range(true.shape[0]):
                hit = np.isin(true[t], pred[t])
                stats[key][0] += int(hit.sum()); stats[key][1] += K
                stats[key][2] += float(wtrue[t][hit].sum() / wtrue[t].sum())
        if attn.shape == (logits.shape[0], 2048):
            pa = attn @ w.T
            score(topk(pa, 8), "A8"); score(topk(pa, 16), "A16")
        if il - 1 in c and c[il - 1][1].shape == (logits.shape[0], 2048):
            pb = c[il - 1][1] @ w.T
            score(topk(pb, 8), "B8"); score(topk(pb, 16), "B16")
        # T: token precedente nello stesso strato (dentro la chiamata le righe sono token consecutivi)
        prevs = []
        for t in range(true.shape[0]):
            p = true[t - 1] if t > 0 else last_true.get(il)
            prevs.append(p)
        for t, p in enumerate(prevs):
            if p is None:
                continue
            hit = np.isin(true[t], p)
            stats["T8"][0] += int(hit.sum()); stats["T8"][1] += K
            stats["T8"][2] += float(wtrue[t][hit].sum() / wtrue[t].sum())
        last_true[il] = true[-1]

if check:
    print(f"controllo: errore relativo massimo tra router(ingresso FFN) e logit veri = {max(check):.2e} su {len(check)} gruppi")
names = {"A8": "A, prima dell'attenzione, 8 previsti", "A16": "A, prima dell'attenzione, 16 previsti",
         "B8": "B, uno strato prima, 8 previsti", "B16": "B, uno strato prima, 16 previsti",
         "T8": "T, esperti del token precedente"}
for k, (hit, tot, wsum) in stats.items():
    if tot:
        print(f"{names[k]:42s} esperti veri trovati {100 * hit / tot:5.1f}%   peso del router coperto {100 * wsum / (tot / K):5.1f}%   ({tot // K} token-strato)")
