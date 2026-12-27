"""film_all.py BUILD CAPDIR OUTDIR START_S - FPS WxH CAMERA1.json,CAMERA2.json,... [NAME=VALUE...]: draws a captured run on the game's own fixed export clock.
CAMERA.json: [[ms,x,y,z,yaw,pitch,fov],...], ms counted from the first frame. START_S counts from the first sample. The shots follow each other in one take. The first FPS pictures are a warm-up, to be cut off."""
import sys; sys.argv,A=sys.argv[:1],sys.argv[1:]
from common import *
B,C,O=(Path(x).resolve() for x in A[:3]); st,N,fps,size,cam=float(A[3]),0,A[5],A[6],[json.load(open(f)) for f in A[7].split(',')]; o=dict(a.split('=',1) for a in A[8:] if '=' in a); png='png' in A[8:]
R=json.load(open(C/'run.json')); O.mkdir(parents=True,exist_ok=True)
D=Path('/tmp/w/film-'+O.name); shutil.rmtree(D,ignore_errors=True); g=D/'game'; g.mkdir(parents=True); e=env(D/'home'); e.update(dict(x.split(':') for x in o.get('env','').split(',') if x))
(g/'options.txt').write_text(f'renderDistance:{o.get("rd",16)}\nsimulationDistance:12\nmaxFps:260\nenableVsync:false\ntutorialStep:none\nonboardAccessibility:false\nchunkSectionFadeInTime:0.0\nentityDistanceScaling:5.0\nmipmapLevels:4\n'+o.get('opts','').replace(';','\n'))
(g/'horizon-graphics.txt').write_text(o.get('gfx','').replace(';','\n')+'\n')
(g/'horizon-export.txt').write_text('encoder=/usr/local/bin/ffmpeg\nencoder_args=-c:v libx264 -preset superfast -crf 10 -pix_fmt yuv420p -g 30 -threads 2\n')
sock=str(D/'c.sock'); w,h=size.split('x')
c=subprocess.Popen([B/'horizon-client','--control-socket',sock,'--offscreen','--width',w,'--height',h,'--render-distance',str(o.get('rd',16)),'--resources',str(RES),'--game-dir',str(g)],cwd=g,env=e,stdout=open(O/'client.log','w'),stderr=subprocess.STDOUT)
def ctl(l,to=600):
    k=socket.socket(socket.AF_UNIX); k.settimeout(to); k.connect(sock); k.sendall((l+'\n').encode()); b=b''
    while not b.endswith(b'\n'):
        x=k.recv(65536)
        if not x: break
        b+=x
    k.close(); return json.loads(b)
def upto(f,to=300):
    end=time.time()+to
    while time.time()<end:
        try:
            if f(): return
        except (OSError,ValueError): pass
        if c.poll() is not None: raise SystemExit('client died\n'+(O/'client.log').read_text()[-3000:])
        time.sleep(.2)
    raise SystemExit('timeout '+str(ctl('status'))[:1500])
t=time.time()
try:
    upto(lambda:ctl('status').get('screen')=='title'); print('title',round(time.time()-t),flush=True)
    r=ctl(f'studio replay open {C}/run.mcpr'); print(str(r)[:300],flush=True)
    upto(lambda:ctl('studio replay status').get('active')); ctl('studio replay pause')
    print(ctl(f'studio replay seek {R["start_ms"]+int((st-1)*1000)}'),round(time.time()-t),flush=True)
    upto(lambda:ctl('status')['pending_chunks']==0)
    for l in o.get('ctl','').split(';'):
        if l: print(l,str(ctl(l))[:200])
    pose=lambda k:ctl('camera pose %g %g %g %g %g --fov %g'%tuple(k[1:])); F=int(fps)
    pose(cam[0][0]); time.sleep(float(o.get('wait',5))); print(str(ctl('status'))[:1500]); ctl('studio replay resume')
    print(ctl(f'export start shot --size {size} --fps {fps} --hold {'' if 'settle' in A[8:] else '--no-settle '}--format encoder'),flush=True); done=0
    def step(n):
        global done
        done+=n; ctl(f'export step {n}'); t=time.time(); last=t
        while True:
            q=ctl('export status')
            if q.get('state')!='running': raise SystemExit('export '+str(q))
            if q['frames_submitted']>=done and q['queued']==0: break
            if time.time()-last>40: last=time.time(); print(q['frames_submitted'],flush=True)
            time.sleep(.3)
        print('step',n,round((time.time()-t)/n,3),'s a frame',flush=True)
    step(F//2); time.sleep(15); step(F-F//2)
    for q in cam:
        ctl('camera path clear')
        for k in q: ctl('camera path add %d %g %g %g %g %g --fov %g'%tuple(k))
        threading.Thread(target=lambda:ctl('camera path play',36000),daemon=True).start(); time.sleep(.5)
        step(round(q[-1][0]/1000*F))
    print(ctl('export stop'))
    while ctl('export status').get('active'): time.sleep(.5)
    print([x for x in ctl('events').get('events',[])][-3:])
    import glob
    for f in glob.glob(str(g/'exports/shot/video.mp4')): shutil.copy(f,O/'video.mp4')
finally:
    killtree(c.pid)
