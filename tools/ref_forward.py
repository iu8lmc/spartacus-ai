"""Forward PyTorch (CPU) del drafter DFlash2 di Qwen4, seguendo il riferimento NVIDIA.

Ingressi: feature del target dal dump del motore (LLAMA_DFLASH_DUMP), id dei token, pesi del drafter (safetensors)
e della testa/embedding del target (GGUF, dequantizzati).
"""
import json
import struct
import sys

import numpy as np
import torch
from safetensors import safe_open
import gguf
from gguf import quants
from transformers import AutoTokenizer

import os
DRAFT = os.environ.get("SPARTACUS_DRAFT_SAFETENSORS", "model.safetensors")
TARGET = os.environ.get("SPARTACUS_TARGET_GGUF", "target.gguf")
TOK = os.environ.get("SPARTACUS_TOKENIZER_DIR", "tokenizer")
DUMP = os.environ.get("SPARTACUS_FEAT_DUMP", "feat.bin")
GEN = os.environ.get("SPARTACUS_GEN_JSON", "gen.json")

H, NQ, NKV, D = 2048, 16, 2, 128
K, G, BLOCK = 2, 128, 8          # kernel, numero di gruppi, lunghezza blocco
GS = H // G                       # dimensione di gruppo (16)
THETA = 1e7
MASK_ID = 248077
EPS = 1e-6
SCALE = D ** -0.5


def load_drafter():
    w = {}
    with safe_open(DRAFT, "pt") as f:
        for k in f.keys():
            w[k] = f.get_tensor(k).to(torch.float32)
    return w


def load_target_tensors(names):
    r = gguf.GGUFReader(TARGET)
    out = {}
    for t in r.tensors:
        if t.name in names:
            arr = quants.dequantize(t.data, t.tensor_type)
            out[t.name] = torch.from_numpy(np.ascontiguousarray(arr)).to(torch.float32)
    missing = set(names) - set(out)
    assert not missing, f"tensori non trovati: {missing}"
    return out


def read_dump(path):
    """Ritorna dict pos -> riga di feature (10240), con l'ultima scrittura che vince."""
    b = open(path, "rb").read()
    off, feats = 0, {}
    while off < len(b):
        n, e = struct.unpack_from("<ii", b, off)
        off += 8
        pos = struct.unpack_from("<%di" % n, b, off)
        off += 4 * n
        arr = np.frombuffer(b, dtype="<f4", count=n * e, offset=off).reshape(n, e)
        off += 4 * n * e
        for i, p in enumerate(pos):
            feats[p] = arr[i].copy()
    return feats


def rms(x, w):
    return x * torch.rsqrt(x.pow(2).mean(-1, keepdim=True) + EPS) * w


def rope(x, pos):
    """NeoX: x [T, heads, D], pos [T]."""
    half = D // 2
    inv = THETA ** (-torch.arange(0, half, dtype=torch.float32) * 2.0 / D)
    ang = pos.float()[:, None] * inv[None, :]          # [T, half]
    cos, sin = ang.cos()[:, None, :], ang.sin()[:, None, :]
    x1, x2 = x[..., :half], x[..., half:]
    return torch.cat([x1 * cos - x2 * sin, x2 * cos + x1 * sin], dim=-1)


def grouped_conv(h, coef, base):
    """h [T, C]; coef [T, K, G]; base [K, C]. Le prese non attraversano il confine del blocco."""
    T = h.shape[0]
    pos = torch.arange(T) % BLOCK
    out = torch.zeros_like(h)
    for k in range(K):
        shifted = torch.zeros_like(h)
        if k == 0:
            shifted = h
        else:
            shifted[k:] = h[:-k]
        w = base[k][None, :] + coef[:, k, :].repeat_interleave(GS, dim=-1)   # [T, C]
        mask = (pos >= k).to(h.dtype)[:, None]
        out = out + mask * w * shifted
    return out


def layer_forward(l, x, h_delta, ctx_pos, block_pos, W):
    p = f"layers.{l}."
    residual = x
    a = rms(x, W[p + "input_layernorm.weight"])
    pre = (a @ W[p + "attention_conv.kernel_projection.weight"].T)
    a_c = grouped_conv(a, pre[:, : K * G].reshape(-1, K, G), W[p + "attention_conv.base_kernel"][0])
    post_a = pre[:, K * G:].reshape(-1, K, G)

    q = (a_c @ W[p + "self_attn.q_proj.weight"].T).reshape(-1, NQ, D)
    q = rms(q, W[p + "self_attn.q_norm.weight"])
    ks = (a_c @ W[p + "self_attn.k_proj.weight"].T).reshape(-1, NKV, D)
    ks = rms(ks, W[p + "self_attn.k_norm.weight"])
    vs = (a_c @ W[p + "self_attn.v_proj.weight"].T).reshape(-1, NKV, D)

    kc = (h_delta @ W[p + "self_attn.k_proj.weight"].T).reshape(-1, NKV, D)
    kc = rms(kc, W[p + "self_attn.k_norm.weight"])
    vc = (h_delta @ W[p + "self_attn.v_proj.weight"].T).reshape(-1, NKV, D)

    q = rope(q, block_pos)
    ks = rope(ks, block_pos)
    kc = rope(kc, ctx_pos)

    Kall = torch.cat([kc, ks], dim=0)          # [C + T, NKV, D]
    Vall = torch.cat([vc, vs], dim=0)
    C, T = kc.shape[0], ks.shape[0]
    # maschera: contesto sempre visibile; blocco causale (riga i vede blocco 0..i)
    allow = torch.zeros(T, C + T, dtype=torch.bool)
    allow[:, :C] = True
    allow[:, C:] = torch.tril(torch.ones(T, T, dtype=torch.bool))
    rep = NQ // NKV
    out = torch.zeros(T, NQ, D)
    for hq in range(NQ):
        kv = hq // rep
        sc = (q[:, hq, :] @ Kall[:, kv, :].T) * SCALE          # [T, C+T]
        sc = sc.masked_fill(~allow, float("-inf"))
        out[:, hq, :] = torch.softmax(sc, dim=-1) @ Vall[:, kv, :]
    att = out.reshape(T, NQ * D) @ W[p + "self_attn.o_proj.weight"].T

    # post-conv attenzione + residuo
    x = grouped_conv(att, post_a, W[p + "attention_conv.base_kernel"][1]) + residual

    residual = x
    m = rms(x, W[p + "post_attention_layernorm.weight"])
    pre_m = m @ W[p + "mlp_conv.kernel_projection.weight"].T
    m_c = grouped_conv(m, pre_m[:, : K * G].reshape(-1, K, G), W[p + "mlp_conv.base_kernel"][0])
    post_m = pre_m[:, K * G:].reshape(-1, K, G)
    gate = m_c @ W[p + "mlp.gate_proj.weight"].T
    up = m_c @ W[p + "mlp.up_proj.weight"].T
    ffn = (torch.nn.functional.silu(gate) * up) @ W[p + "mlp.down_proj.weight"].T
    x = grouped_conv(ffn, post_m, W[p + "mlp_conv.base_kernel"][1]) + residual
    return x


def draft_block(ctx_feats, ctx_start_pos, anchor_id, W, E, LM):
    """ctx_feats [C, 10240] alle posizioni 0..C-1; anchor alla posizione C.
    Ritorna (top16 id [7,16], top16 logit [7,16]) per le righe 1..7 del blocco."""
    C = ctx_feats.shape[0]
    fc = ctx_feats @ W["fc.weight"].T
    h_delta = rms(fc, W["hidden_norm.weight"])
    ctx_pos = torch.arange(ctx_start_pos, ctx_start_pos + C)
    ids = [anchor_id] + [MASK_ID] * (BLOCK - 1)
    x = E[torch.tensor(ids)]
    block_pos = torch.arange(C, C + BLOCK)
    for l in range(5):
        x = layer_forward(l, x, h_delta, ctx_pos, block_pos, W)
    hid = rms(x, W["norm.weight"])[1:]                 # 7 righe
    logits = hid @ LM.T                                 # [7, V]
    vals, idx = torch.topk(logits, 16, dim=-1)
    return idx, vals


def main():
    W = load_drafter()
    T = load_target_tensors(["token_embd.weight", "output.weight"])
    E, LM = T["token_embd.weight"], T["output.weight"]
    print("shape E", tuple(E.shape), "LM", tuple(LM.shape), flush=True)
    feats = read_dump(DUMP)
    gen = json.load(open(GEN, encoding="utf-8"))
    tok = AutoTokenizer.from_pretrained(TOK)
    prompt_ids = tok.encode("Explain in three short sentences why the sky is blue.", add_special_tokens=False)
    S = prompt_ids + list(gen["tokens"])
    print("prompt", len(prompt_ids), "tot", len(S), "feature posizioni", min(feats), max(feats), len(feats), flush=True)

    rows = []
    for P in range(len(prompt_ids), len(S) - BLOCK):
        if any(p not in feats for p in range(P)):
            continue
        ctx = torch.from_numpy(np.stack([feats[p] for p in range(P)]))
        idx, vals = draft_block(ctx, 0, S[P], W, E, LM)
        top1 = idx[:, 0].tolist()
        truth = S[P + 1 : P + BLOCK]          # riga i (1..7) predice il token alla posizione P+i
        # la riga i corrisponde al token S[P+i]
        truth = S[P + 1 : P + BLOCK]
        match = [int(top1[i] == S[P + 1 + i]) for i in range(BLOCK - 1)]
        in16 = [int(S[P + 1 + i] in idx[i].tolist()) for i in range(BLOCK - 1)]
        acc_prefix = 0
        for m_ in match:
            if m_:
                acc_prefix += 1
            else:
                break
        rows.append((P, match, in16, acc_prefix))
        print(f"P={P:3d} top1 match={match} top16 in={in16} prefisso={acc_prefix}", flush=True)

    n = len(rows)
    if n:
        t1 = sum(sum(r[1]) for r in rows) / (7 * n)
        t16 = sum(sum(r[2]) for r in rows) / (7 * n)
        pref = sum(r[3] for r in rows) / n
        print(f"\nRIEPILOGO su {n} posizioni: top1 per riga = {t1:.3f}, top16 per riga = {t16:.3f}, prefisso medio = {pref:.2f}")


if __name__ == "__main__":
    main()
