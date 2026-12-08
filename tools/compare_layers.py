import struct, json, numpy as np, torch, sys
sys.argv = [sys.argv[0]]
import ref_forward as R

# record del motore per la prima chiamata di bozza (call 0)
def read_engine(path, call_wanted=0):
    b = open(path, 'rb').read(); off = 0; out = {}
    while off < len(b):
        call, nl = struct.unpack_from('<ii', b, off); off += 8
        name = b[off:off+nl].decode(); off += nl
        il, = struct.unpack_from('<i', b, off); off += 4
        ne = struct.unpack_from('<4q', b, off); off += 32
        ty, = struct.unpack_from('<i', b, off); off += 4
        nbytes, = struct.unpack_from('<q', b, off); off += 8
        data = b[off:off+nbytes]; off += nbytes
        if call == call_wanted:
            out[name] = (ty, ne, np.frombuffer(data, dtype='<f4') if ty == 0 else None)
        if call > call_wanted:
            break
    return out

eng = read_engine("L_layers.bin", 1)
print('nomi registrati:', sorted(eng.keys())[:12], '...')
ids = [int(x) for x in open('L_ids.txt').read().split('\n')[0].split(' ids ')[1].split()]
pos0 = int(open('L_ids.txt').read().split('\n')[0].split()[3])
print('ids', ids, 'pos0', pos0)

R.BLOCK = len(ids)
feats = R.read_dump('feat_L.bin')
C = pos0
ctx = torch.from_numpy(np.stack([feats[p] for p in range(C)]))
W = R.load_drafter()
T = R.load_target_tensors(['token_embd.weight'])
E = T['token_embd.weight']
inp = eng.get('inp_noise_embd')
if inp is not None:
    ty, ne, arr = inp
    print('inp_noise_embd ne', ne, 'tipo', ty)
    mine = E[torch.tensor(ids)].numpy().reshape(-1)
    print('inp_noise_embd: forma', arr.shape, 'mine', mine.shape)

h_delta = R.rms(ctx @ W['fc.weight'].T, W['hidden_norm.weight'])
ctx_pos = torch.arange(0, C); block_pos = torch.arange(C, C + R.BLOCK)
x = E[torch.tensor(ids)]
for l in range(5):
    x = R.layer_forward(l, x, h_delta, ctx_pos, block_pos, W)
    key = f'l_out-{l}'
    if key in eng and eng[key][2] is not None:
        arr = eng[key][2].reshape(R.BLOCK, 2048)
        d = x.numpy()
        rel = float(np.linalg.norm(d - arr) / (np.linalg.norm(arr) + 1e-9))
        print(f'{key}: errore relativo {rel:.4f}  max|diff| {float(np.max(np.abs(d-arr))):.4f}  norma motore {float(np.linalg.norm(arr)):.2f}')
    else:
        print(key, 'non registrato')
