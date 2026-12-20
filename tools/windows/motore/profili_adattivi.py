"""Genera profili derivati senza alterare i due JSON di riferimento."""
import ctypes
import json
from pathlib import Path
import subprocess
import sys

def risorse():
    stato=(ctypes.c_ulonglong*8)()
    stato[0]=ctypes.sizeof(stato)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stato)):
        raise ctypes.WinError()
    vram=subprocess.check_output(['nvidia-smi','-i','0','--query-gpu=memory.free',
                                  '--format=csv,noheader,nounits'],timeout=5,text=True)
    return stato[2]//(1024**2), int(vram.strip())

def profilo(cfg,ram,vram):
    args=list(cfg['args'])
    # 13-16 GiB di esperti, piu spazio per il sistema e la cache del contesto.
    if ram < 24576 and '--lock-experts' in args:
        args.remove('--lock-experts')
    if vram>=3072:
        margine=min(1024,max(512,vram//8))
        if '--vram-reserve-mib' in args:
            i=args.index('--vram-reserve-mib')+1
            args[i]=str(max(int(args[i]),margine))
        else:
            args.extend(['--vram-reserve-mib',str(margine)])
    return dict(cfg,args=args)

def genera(porta):
    base=Path(__file__).resolve().parent/'poly-serve'
    dest=base/('adattivo-'+str(int(porta)))
    dest.mkdir(exist_ok=True)
    ram,vram=risorse()
    for tipo in ['lungo','veloce']:
        nome='strata-spartacus-'+tipo+'.json'
        cfg=json.loads((base/nome).read_text(encoding='utf-8-sig'))
        nuovo=profilo(cfg,ram,vram)
        nuovo['port']=int(porta)
        tmp=dest/(nome+'.tmp')
        tmp.write_text(json.dumps(nuovo,indent=2),encoding='utf8')
        tmp.replace(dest/nome)
    print(dest/nome)

if __name__=='__main__':
    genera(sys.argv[1])
