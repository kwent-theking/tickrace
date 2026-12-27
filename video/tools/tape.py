"""tape.py SERVER EVENT OUTDIR [ground]: one real race event, with every packet the first player gets, every new chunk, and CPU/RAM four times a second."""
import sys,json,time,threading,os,re
from pathlib import Path
sys.path.insert(0,'/home/user/tickrace')
from tickrace import race as R
from tickrace.servers import ALL
from tickrace.fetch import Vanilla
name,event,out=sys.argv[1:4]; ground='ground' in sys.argv[4:]
W=Path('/home/user/work'); v=Vanilla(W); out=Path(out); out.mkdir(parents=True,exist_ok=True)
s=ALL[name](W,v,'4G'); use={'horizon':'/home/user/work/servers/horizon/nightly-2026-12-25-0342a42','pumpkin':'/home/user/b/pumpkin/target/release/pumpkin','steelmc':'/home/user/b/steel/target/release/steel'}
inst=s.local(use[name]) if name in use else s.install(s.latest())
ev=dict(R.EVENTS[event])
if event=='explore': ev.update(warmup=0,seconds=int(os.environ.get('SECS','26')))
if event=='crowd': ev.update(warmup=12 if ground else 20,seconds=16 if ground else 14)
if event=='mobs': ev.update(warmup=15,seconds=14)
if event=='start': ev.update(seconds=1)
run=R.Running(s,inst,W/'tape',out/'server.log'); T0=time.time(); S=[]; M={'t0':T0}; stop=[]
def sample():
    last=None
    while not stop:
        c,m=run.use(); t=time.time()
        if last: S.append(dict(t=round(t-T0,3),cpu=round((c-last[1])/(t-last[0]),3),ram=round(m)))
        last=(t,c); time.sleep(.25)
threading.Thread(target=sample,daemon=True).start(); b=None
try:
    a,ping=run.wait(); proto=a['version']['protocol']; mc=v.for_protocol(proto); ids,_=v.reports(mc)
    class B(R.Bots): pass
    old=R.subprocess.Popen
    def P(c,**k): return old([*c,'--tape',str(out/'tape.bin'),*(['--ground'] if ground else [])] if 'play' in c else c,**k)
    R.subprocess.Popen=P
    b=R.Bots('/home/user/w/rb/target/release/race-bots',run,proto,ids,ev); R.subprocess.Popen=old
    home=b.line('ready').split()[1:]; M['ready']=time.time()-T0
    if ev.get('mobs'): R.herd(run,b,home,ev['mobs'])
    if event=='explore': time.sleep(8)
    b.say('go'); b.line('measuring'); M['go']=time.time()-T0; b.line('measured'); M['end']=time.time()-T0
    M.update(server=name,event=event,mc=mc,protocol=proto,ids=str(ids),home=home,seen=json.loads(b.line('{')),samples=S)
finally:
    stop.append(1)
    if b: b.close()
    run.close(); json.dump(M,open(out/'run.json','w'))
print(name,event,mc,home,{k:M['seen'][k] for k in('new_chunks','chunks_seen','tps_beat','entities','lost')},'ready',round(M['ready'],1),'cpu',round(sum(x['cpu'] for x in S if x['t']>M['go'])/max(1,sum(x['t']>M['go'] for x in S)),2))
