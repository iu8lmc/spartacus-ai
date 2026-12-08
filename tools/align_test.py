import sys, numpy as np, torch
sys.argv=[sys.argv[0]]
import ref_forward as R
W = R.load_drafter()
T = R.load_target_tensors(["token_embd.weight","output.weight"])
E, LM = T["token_embd.weight"], T["output.weight"]
feats = R.read_dump(R.DUMP)
import json
from transformers import AutoTokenizer
tok = AutoTokenizer.from_pretrained(R.TOK)
pid = tok.encode("Explain in three short sentences why the sky is blue.", add_special_tokens=False)
S = pid + list(json.load(open(R.GEN, encoding="utf-8"))["tokens"])
for o in (0, 1):
    t1=t16=pref=n=0
    for P in range(len(pid), len(S)-R.BLOCK):
        if any((p+o) not in feats for p in range(P)) or (P+o) < 0: continue
        ctx = torch.from_numpy(np.stack([feats[p+o] for p in range(P)]))
        idx, _ = R.draft_block(ctx, 0, S[P], W, E, LM)
        m=[int(idx[i,0].item()==S[P+1+i]) for i in range(7)]
        i16=[int(S[P+1+i] in idx[i].tolist()) for i in range(7)]
        a=0
        for x in m:
            if x: a+=1
            else: break
        t1+=sum(m); t16+=sum(i16); pref+=a; n+=1
    print(f"sfasamento feature o={o:+d}: posizioni={n} top1={t1/(7*n):.3f} top16={t16/(7*n):.3f} prefisso={pref/n:.2f}", flush=True)
