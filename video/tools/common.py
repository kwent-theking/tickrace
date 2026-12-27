import os,re,shutil,subprocess,sys,threading,time,signal,socket,json,mmap,struct
from pathlib import Path
W=Path('/home/user/w'); ANSI=re.compile(r'\x1b\[[0-9;?]*[A-Za-z]'); TICK=os.sysconf('SC_CLK_TCK')
SEED=os.environ.get('SEED','8500081009970950196'); RES=W/'res/26.4.1'
def free_port():
    s=socket.socket(); s.bind(('127.0.0.1',0)); p=s.getsockname()[1]; s.close(); return p
def tree(root):
    kids={}
    for p in os.listdir('/proc'):
        if p.isdigit():
            try: s=open(f'/proc/{p}/stat').read().rsplit(')',1)[1].split()
            except OSError: continue
            kids.setdefault(int(s[1]),[]).append(int(p))
    out=[root]
    for x in out: out+=kids.get(x,[])
    return out
def cpu(root):
    t=0
    for p in tree(root):
        try: s=open(f'/proc/{p}/stat').read().rsplit(')',1)[1].split(); t+=(int(s[11])+int(s[12]))/TICK
        except OSError: pass
    return t
def env(home):
    e=dict(os.environ); home=Path(home); home.mkdir(parents=True,exist_ok=True)
    for k in('HORIZON_HOME','HORIZON_LAUNCHER_HOME','XDG_DATA_HOME','XDG_CONFIG_HOME','XDG_RUNTIME_DIR','XDG_CACHE_HOME'):
        d=home/k.lower(); d.mkdir(exist_ok=True); d.chmod(0o700); e[k]=str(d)
    e.update(HORIZON_NO_AUDIO='1',HORIZON_LAUNCHER_NO_SELF_UPDATE='1'); return e
class Clock:
    """a process's held clock (vclock.so)"""
    def __init__(s,path):
        Path(path).write_bytes(bytes(4096)); s.p=str(path); f=open(path,'r+b'); s.m=mmap.mmap(f.fileno(),4096); s.off=0
        s.env=dict(LD_PRELOAD=str(W/'vclock.so'),VCLOCK=s.p)
    def add(s,ns): s.off+=ns; s.m[:8]=struct.pack('<q',s.off)
class Held:
    def __init__(s,root,clock): s.root=root; s.c=clock; s.pids=tree(root); s.t=None
    def stop(s):
        for p in s.pids:
            try: os.kill(p,signal.SIGSTOP)
            except OSError: pass
        s.t=time.monotonic_ns()
    def go(s):
        s.c.add(time.monotonic_ns()-s.t)
        for p in s.pids:
            try: os.kill(p,signal.SIGCONT)
            except OSError: pass
def killtree(root):
    for q in reversed(tree(root)):
        try: os.kill(q,9)
        except OSError: pass
class Server:
    def __init__(s,binp,d,props='',extra_env={}):
        s.d=d=Path(d); shutil.rmtree(d,ignore_errors=True); d.mkdir(parents=True); s.port=free_port()
        (d/'eula.txt').write_text('eula=true\n')
        (d/'server.properties').write_text(f'server-port={s.port}\nlevel-seed={SEED}\nonline-mode=false\nwhite-list=false\n'+(props or 'view-distance=10\nsimulation-distance=10\n'))
        e=env(d.parent/(d.name+'-home')); b=binp/'horizon-server'
        subprocess.run([b,'--dir',d,'import',d/'server.properties'],check=True,capture_output=True,env=e)
        t=d/'server.toml'; x=re.sub(r'(?m)^bind = "127\.0\.0\.1:8130"','bind = ""',t.read_text())
        assert '[properties]' in x and 'resources = ""' in x
        x=x.replace('[properties]','[properties]\nhorizon-pregen = true',1).replace('resources = ""',f'resources = "{RES}"',1)
        t.write_text(x+'\n[anticheat]\nenabled = false\n')
        e.update(extra_env); s.lines=[]; s.t0=time.time()
        cp=os.environ.get('CPUS'); s.p=subprocess.Popen([*(['taskset','-c',cp] if cp else []),b,'--dir',d,'run'],cwd=d,env=e,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace')
        threading.Thread(target=s.rd,daemon=True).start()
    def rd(s):
        for l in s.p.stdout: s.lines.append((time.time(),ANSI.sub('',l).rstrip()))
    def cmd(s,c): s.p.stdin.write(c+'\n'); s.p.stdin.flush()
    def wait(s,rx,since=0,to=300):
        end=time.time()+to
        while time.time()<end and s.p.poll() is None:
            for t,l in s.lines[since:]:
                if re.search(rx,l): return t,l
            time.sleep(.02)
        raise SystemExit('no '+rx+'\n'+'\n'.join(l for _,l in s.lines[-20:]))
    def end(s): killtree(s.p.pid)
