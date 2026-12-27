"""Everything the page shows, from the race's results and the recordings."""
import json,struct,os
S=['steelmc','horizon','pumpkin','vanilla','fabric','paper','purpur','folia']; C='/home/user/w/cap/'
r=json.load(open('/home/user/tickrace/results/latest.json')); L=22; K=2.2
out=dict(machine=r['machine'],rounds=r['rounds'],servers={},live={},land=dict(L=L,K=K,arrivals={},at={},home={}),films={})
def vi(b,p=0):
    v=s=0
    while True:
        x=b[p]; p+=1; v|=(x&127)<<s; s+=7
        if x<128: return v,p
for s in S:
    q=r['servers'][s]; out['servers'][s]={k:q[k] for k in('title','results','world')}
    out['live'][s]={}
    for e,d in(('crowd','crowdfly'),('mobs','mobs')):
        R=json.load(open(f'{C}{s}-{d}/run.json')); g=R['go']; out['live'][s][e]=[dict(t=round(x['t']-g,3),cpu=x['cpu'],ram=x['ram']) for x in R['samples'] if -1<=x['t']-g<=14]
    R=json.load(open(f'{C}{s}-explore/run.json')); J=next(int(l.rsplit(' ',1)[1]) for l in open(R['ids']) if l.startswith('play/clientbound/level_chunk_with_light ')); w={}
    with open(f'{C}{s}-explore/tape.bin','rb') as f:
        while len(h:=f.read(13))==13:
            t,n=struct.unpack('<dI',h[1:]); b=f.read(n)
            if h[0] and len(b)==n:
                i,p=vi(b)
                if i==J: w.setdefault(struct.unpack('>ii',b[p:p+8]),t-R['t0']-R['go'])
    o=sorted(w.items(),key=lambda x:x[1]); old=[k for k,t in o if t<0]; new=[(k,t) for k,t in o if 0<=t<=L]
    out['land']['home'][s]=[v for k in old for v in k]; out['land']['at'][s]=[v for k,t in new for v in k]; out['land']['arrivals'][s]=[round(t,3) for k,t in new]
    print(s,len(old),len(new),{e:(round(sum(x['cpu'] for x in v)/len(v),2),q['results'][e]['cpu_cores']['median']) for e,v in out['live'][s].items()})
for n in os.listdir('/home/user/w/f'): out['films'][n]=len(os.listdir('/home/user/w/f/'+n))
json.dump(out,open('data.json','w'))
