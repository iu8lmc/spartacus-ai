import struct, sys
TYPES={0:('F32',4),1:('F16',2),2:('Q4_0',18),3:('Q4_1',20),6:('Q5_0',22),7:('Q5_1',24),8:('Q8_0',34),10:('Q2_K',84),11:('Q3_K',110),12:('Q4_K',144),13:('Q5_K',176),14:('Q6_K',210),15:('Q8_K',292),16:('IQ2_XXS',66),17:('IQ2_XS',74),18:('IQ3_XXS',98),19:('IQ1_S',50),20:('IQ4_NL',18),21:('IQ3_S',110),22:('IQ2_S',82),23:('IQ4_XS',136),29:('IQ1_M',56),30:('BF16',2),34:('TQ1_0',54),35:('TQ2_0',66),39:('MXFP4',17),40:('NVFP4',36)}
f=open(sys.argv[1],'rb')
assert f.read(4)==b'GGUF'
ver,=struct.unpack('<I',f.read(4)); nt,nk=struct.unpack('<QQ',f.read(16))
def rs(): n,=struct.unpack('<Q',f.read(8)); return f.read(n).decode('utf8','replace')
SZ={0:1,1:1,2:2,3:2,4:4,5:4,6:4,7:1,8:1,9:1,10:8,11:8,12:8}
def rv(t):
    if t==8: return rs()
    if t==9:
        it,n=struct.unpack('<IQ',f.read(12))
        if it==8:
            for _ in range(n): rs()
        else: f.seek(SZ[it]*n,1)
        return None
    f.seek(SZ[t],1)
kv={}
for _ in range(nk):
    k=rs(); t,=struct.unpack('<I',f.read(4)); v=rv(t)
    if v is not None: kv[k]=v
ts=[]
for _ in range(nt):
    name=rs(); nd,=struct.unpack('<I',f.read(4)); dims=struct.unpack('<%dQ'%nd,f.read(8*nd))
    t,off=struct.unpack('<IQ',f.read(12)); ts.append((name,dims,t))
tot=0
for name,dims,t in ts:
    n=1
    for d in dims: n*=d
    bs,ty=TYPES.get(t,('?',0))[::-1][::-1] and (TYPES.get(t,('?',0))[1],0)
    nm,bpw=TYPES.get(t,('?',0))
    tot+=0
    if any(s in name for s in ['output','token_embd','mtp','nextn','per_layer']):
        print(f'{name:60s} dims={dims} tipo={nm} elementi={n}')
print('arch', kv.get('general.architecture'), 'nextn', [v for k,v in kv.items() if 'nextn' in k], 'tensori', nt)
