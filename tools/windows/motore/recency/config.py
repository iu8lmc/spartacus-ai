"""Copia i profili per la prova senza scrivere sui dati della chat abituale."""
import json
import shutil
import sys
from pathlib import Path

VARIANTI = {'stabile': (3, 4), 'diretto': (3, -1), 'd2': (3, 2), 'd3': (4, 3)}

def prepara(base, modo, porta, stabile=False, overlap='off'):
    if overlap != 'off' and (not stabile or overlap not in VARIANTI):
        raise ValueError(overlap)
    if modo not in ('90', 'half32', 'adaptive') and not (stabile and modo == 'base'):
        raise ValueError(modo)
    root = Path(__file__).resolve().parent
    exe = (root / 'adaptive' if modo == 'adaptive' else root) / 'strata-poly.exe'
    if stabile:
        exe = root / 'stable/strata-poly.exe'
    if not exe.is_file():
        raise FileNotFoundError(exe)
    suffix = '' if overlap == 'off' else overlap + '-'
    dest = root / (('stable-' if stabile else '') + suffix + f'{modo}-{int(porta)}')
    dest.mkdir(exist_ok=True)
    for tipo in ['lungo', 'veloce']:
        nome = f'strata-spartacus-{tipo}.json'
        cfg = json.loads((base.parent / nome).read_text(encoding='utf-8-sig'))
        cfg.update(port=int(porta), log=str(dest / 'strata.log'))
        if tipo == 'veloce':
            cfg['exe'] = str(exe)
            cfg.setdefault('env', {})['STRATA_POLY_RECENCY'] = modo
            if stabile:
                # Keep the original runtime floor even with a custom startup reserve.
                args = cfg['args']
                reserve = int(args[args.index('--vram-reserve-mib')+1])
                cfg['env']['STRATA_POLY_START_PAD_MIB'] = str(max(0, 1536-reserve))
                if overlap != 'off':
                    tail, defer = VARIANTI[overlap]
                    args[args.index('--tail-skip')+1] = str(tail)
                    args[args.index('--defer-rank')+1] = str(defer)
                    cfg['env'].update(STRATA_ROUTE_TAIL_SKIP=str(tail), STRATA_DEFER_RANK=str(defer))
        i = cfg['args'].index('--expert-profile') + 1
        profilo = dest / (tipo + '.profile')
        shutil.copyfile(cfg['args'][i], profilo)
        cfg['args'][i] = str(profilo)
        (dest / nome).write_text(json.dumps(cfg, indent=2), encoding='utf8')
    return dest / nome

if __name__ == '__main__':
    print(prepara(Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4:5] == ['1'],
                  sys.argv[5] if len(sys.argv)>5 else 'off'))
