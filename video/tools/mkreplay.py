"""mkreplay.py land|scene TAPEDIR OUTDIR [speed] [seconds]: a tape as a replay Horizon opens. land: spawn is there at the start, then every new chunk at its own (sped up) time, seen by a watcher that keeps all of it."""
import sys,json,struct,zipfile,pickle,os
mode,D,O=sys.argv[1:4]; K=float(sys.argv[4]) if len(sys.argv)>4 else 1; L=float(sys.argv[5]) if len(sys.argv)>5 else 24
os.makedirs(O,exist_ok=True); R=json.load(open(D+'/run.json'))
def tape(D):
    f=open(D+'/tape.bin','rb')
    while len(h:=f.read(13))==13:
        k=h[0]; t,n=struct.unpack('<dI',h[1:]); b=f.read(n)
        if len(b)<n: break
        yield k,t,b
def vi(b,p=0):
    v=s=0
    while True:
        x=b[p]; p+=1; v|=(x&127)<<s; s+=7
        if x<128: return v,p
def put(n):
    o=b''
    while n>127: o+=bytes([n&127|128]); n>>=7
    return o+bytes([n])
ids=lambda R:{l.rsplit(' ',1)[0].split('/',2)[-1]:int(l.rsplit(' ',1)[1]) for l in open(R['ids']) if l.startswith('play/clientbound/')}
base=R; BD=D
if R['protocol']!=779: BD='/home/user/w/cap/wide'; base=json.load(open(BD+'/run.json'))
I=ids(base); C=I['level_chunk_with_light']; T0=R['t0']; conf=[]; play=[]; ch={}
for k,t,b in tape(BD):
    i,p=vi(b)
    if k==0:
        if i in(7,13): conf.append((0,b))
    elif i==C: ch.setdefault(b[p:p+8],b)
    if k==1: play.append((t,i,b))
if mode=='keep': pickle.dump(ch,open('/home/user/w/cap/land.pickle','wb')); print(len(ch)); raise SystemExit
if mode=='land':
    J=ids(R)['level_chunk_with_light']; when={}
    for k,t,b in tape(D):
        if k:
            i,p=vi(b)
            if i==J: when.setdefault(b[p:p+8],t-T0)
    go=R['go']; out=[]; miss=0
    skip={I[x] for x in('forget_level_chunk','set_chunk_cache_center','level_chunk_with_light','chunk_batch_start','chunk_batch_finished','add_entity','set_chunk_cache_radius','system_chat','player_info_update','bundle_delimiter')if x in I}|{I['light_update']}
    bt0=base['t0']; first={}
    for t,i,b in play:
        if t-bt0>base['ready']: break
        if i==I['set_chunk_cache_center'] and 'c' not in first: first['c']=1; out.append((0,b)); out.append((0,put(I['set_chunk_cache_radius'])+put(80)))
        if i in skip or b'entity' in b'' or i in(I['set_entity_data'],I['move_entity_pos'],I['move_entity_pos_rot'],I['move_entity_rot'],I['entity_position_sync'],I['rotate_head'],I['remove_entities'],I['set_entity_motion'],I['set_equipment'],I['update_attributes']): continue
        out.append((0,b))
    n=[0]*int(L*10+1); ev=[]
    for k,t in sorted(when.items(),key=lambda x:x[1]):
        if t-go>L: break
        ms=500 if t<go else 3000+(t-go)*1000/K
        if t>=go: ev.append(round(t-go,3))
        if k not in ch: miss+=1; continue
        out.append((round(ms),ch[k]))
    out.append((round(3000+L*1000/K+9000),out[-1][1])); json.dump(dict(start_ms=3000,duration_ms=out[-1][0],K=K,L=L,arrivals=ev,home=R['home'],server=R['server']),open(O+'/run.json','w')); print(R['server'],len(when),'missing',miss,'new',len(ev))
elif mode=='world': # the land alone, standing still; argv[6] = 'pickle' adds the wide land around
    ents={v for k,v in I.items() if 'entity' in k or 'entities' in k or k in('rotate_head','set_equipment','update_attributes','bundle_delimiter','player_info_update','forget_level_chunk','set_chunk_cache_center','set_chunk_cache_radius','light_update','system_chat','level_event','sound','level_particles')}
    out=[]; c=0; land=dict(ch)
    if 'pickle' in sys.argv: land={**pickle.load(open('/home/user/w/cap/land.pickle','rb')),**land}
    for t,i,b in play:
        if t-base['t0']>base['ready']: break
        if i==I['set_chunk_cache_center'] and not c: c=1; out+=[(0,b),(0,put(I['set_chunk_cache_radius'])+put(64))]+[(300,x) for x in land.values()]
        if i in ents or i==C: continue
        out.append((0 if not c else 100 if False else 300,b))
    out.append((40000,out[-1][1])); json.dump(dict(start_ms=2000,duration_ms=40000,home=R['home'],server=R['server']),open(O+'/run.json','w'))
else:
    t0=play[0][0]; drop={I['forget_level_chunk'],I['set_chunk_cache_center'],I['set_chunk_cache_radius']}; out=[]; c=0
    have={b[p:p+8] for t,i,b in play if i==C for p in[vi(b)[1]]}
    for t,i,b in play:
        if i==I['set_chunk_cache_center'] and not c: # more of the same world around the first player's view
            c=1; out+=[(round((t-t0)*1000),x) for x in(b,put(I['set_chunk_cache_radius'])+put(48))]
            f=pickle.load(open('/home/user/w/cap/land.pickle','rb')); cx,cz=(int(float(R['home'][q])//16) for q in(0,2))
            out+=[(round((t-t0)*1000),b2) for k,b2 in f.items() if k not in have and max(abs(int.from_bytes(k[:4],'big',signed=True)-cx),abs(int.from_bytes(k[4:],'big',signed=True)-cz))<=30]
        if i not in drop: out.append((round((t-t0)*1000),b))
    json.dump(dict(start_ms=round((T0+R['go']-t0)*1000),duration_ms=out[-1][0],home=R['home'],server=R['server']),open(O+'/run.json','w'))
fr=lambda L:b''.join(struct.pack('>II',t,len(b))+b for t,b in L)
with zipfile.ZipFile(O+'/run.mcpr','w',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
    z.writestr('metaData.json',json.dumps(dict(singleplayer=False,serverName='race',duration=out[-1][0],date=0,mcversion='26.4.1',fileFormat='MCPR',fileFormatVersion=14,protocol=779,generator='tape',selfId=1,players=[])))
    z.writestr('configuration.tmcpr',fr(conf)); z.writestr('recording.tmcpr',fr(out))
print('conf',len(conf),'packets',len(out),'ms',out[-1][0])
