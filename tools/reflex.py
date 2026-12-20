"""Reflex lab: paired teacher-forced traces, no chat data."""
import argparse,json,os,subprocess,tempfile,time,shutil
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[2]/'motore')
p.add_argument('--margin',type=float,default=.15)
p.add_argument('--out',type=Path,default=Path('xray.html'))
a=p.parse_args()
root=a.root.resolve()
cfg=json.loads((root/'poly-serve/strata-spartacus-veloce.json').read_text())
refs=json.loads((root/'autopoly/risultati_q3xl/reference.json').read_text())
ids=(root/'autopoly/test_ids.txt').read_text().splitlines()
template=Path(__file__).with_name('xray.html').read_text(encoding='utf-8-sig')
def run(i,full,td):
    args=cfg['args'].copy()
    profile=td/'test.profile'
    shutil.copyfile(root/'poly-serve/prova/it.pristine',profile)
    for k,v in [('--expert-profile',profile),('--tail-skip',0 if full else 3),('--defer-rank',-1 if full else 4)]:
        args[args.index(k)+1]=str(v)
    env=dict(os.environ,**cfg['env'],STRATA_POLY_START_PAD_MIB='1024')
    env['PATH']=os.pathsep.join(cfg['lib_dirs']+[env['PATH']])
    cmd=[root/'recency/stable/strata-poly.exe',*args,'--tokens',ids[i],'--max-new','150','--follow',refs[i]['gen'],'--top-probs','40']
    start=time.monotonic()
    r=subprocess.run(cmd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=180)
    log=r.stderr.decode(errors='replace')
    steps=[]
    for line in log.splitlines():
        if line.startswith('top '):
            probs=sorted(((float(v),int(k)) for k,v in (pair.split(':') for pair in line.split()[1:])),reverse=True)
            steps.append((probs[0][1],probs[0][0]-probs[1][0]))
    if r.returncode or len(steps)!=len(refs[i]['steps']):
        raise RuntimeError(log[-900:])
    return steps,round(time.monotonic()-start,2)
rows=[]
def publish(done):
    page=template.replace('/*DATA*/',json.dumps(rows)).replace('/*LIMIT*/',str(a.margin)).replace('<!--refresh-->','' if done else '<meta http-equiv="refresh" content="5">')
    tmp=a.out.with_suffix('.html.tmp')
    tmp.write_text(page,encoding='utf8')
    tmp.replace(a.out)
with tempfile.TemporaryDirectory() as td:
    for i in range(len(ids)):
        fast,t=run(i,False,Path(td))
        check=any(g<a.margin for _,g in fast)
        full,u=run(i,True,Path(td)) if check else (fast,0)
        data=[[round(g,8),x,y,int(max(d,key=d.get))] for (x,g),(y,_),d in zip(fast,full,refs[i]['steps'],strict=True)]
        rows.append(dict(data=data,t=t,u=u))
        publish(i==len(ids)-1)
        print(i,t,u,sum(g<a.margin for g,x,y,z in data),sum(x==z for g,x,y,z in data),sum((y if g<a.margin else x)==z for g,x,y,z in data),flush=True)
