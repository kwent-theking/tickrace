"""wind.py OUT.wav SECONDS: quiet wind with a soft, slow chord far behind it. Made from noise and sine waves only: own work, free to use."""
import sys,wave
import numpy as np
SR=48000; L=float(sys.argv[2]); N=int(L*SR); rng=np.random.default_rng(11); t=np.arange(N)/SR
def slow(sec,lo,hi):  # a smooth random line between lo and hi
    n=int(L/sec)+4; p=rng.random(n); x=t/sec; i=x.astype(int); f=x-i; f=f*f*(3-2*f); return lo+(hi-lo)*(p[i]*(1-f)+p[i+1]*f)
def band(centre_lo,centre_hi,q):  # noise through a band that wanders: crossfade between fixed bands
    F=np.fft.rfftfreq(N,1/SR); X=np.fft.rfft(rng.standard_normal(N)); c=np.geomspace(centre_lo,centre_hi,7); w=slow(4.5,0,6); out=np.zeros(N)
    for k,f0 in enumerate(c):
        H=np.exp(-.5*(np.log(np.maximum(F,1)/f0)/q)**2); y=np.fft.irfft(X*H,N); out+=y/y.std()*np.sqrt(np.clip(1-abs(w-k),0,1))
    return out
gust=slow(5.5,.35,1)*slow(1.7,.8,1)
mix=np.zeros((N,2))
for ch in(0,1):
    mix[:,ch]+=band(170,420,.5)*gust*.055+band(420,1100,.33)*gust**2*.02+band(1800,3600,.4)*gust**3*.0035
# five slow chords, each swelling in and out over the next
chords=[[45,52,57,64],[41,48,57,60],[48,55,60,64],[43,50,59,62],[45,52,60,64]]; step=L/len(chords)
for k,ch in enumerate(chords):
    for j,m in enumerate(ch):
        f=440*2**((m-69)/12); e=np.clip(1-abs((t-(k+.5)*step)/(step*.95)),0,1); e=e*e*(3-2*e)
        for side in(0,1):
            d=1+(side*2-1)*.0009*(j+1); mix[:,side]+=(np.sin(2*np.pi*f*d*t+j)+.25*np.sin(4*np.pi*f*d*t+side))*e*.012*(1+.25*np.sin(2*np.pi*t*(.07+.02*j)+side))
# a few far, soft notes
for s,m in[(3,76),(11,72),(19.5,79),(28,74),(36,76),(44.5,72),(53,69)]:
    if s>L-6: continue
    i=int(s*SR); q=np.arange(min(N-i,6*SR))/SR; x=np.sin(2*np.pi*440*2**((m-69)/12)*q)*np.minimum(1,q/.6)*np.exp(-q*.9)*np.clip(6-q,0,1)
    for d,a in((0,1),(.45,.45),(.9,.2)):
        k=i+int(d*SR); r=x[:N-k]; mix[k:k+len(r),0]+=r*.012*a*(1.2-d); mix[k:k+len(r),1]+=r*.012*a*(.6+d*.6)
mix*=(np.minimum(1,t/2.5)*np.clip((L-t)/3.5,0,1))[:,None]
print('peak',abs(mix).max())
w=wave.open(sys.argv[1],'wb'); w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((np.clip(mix,-1,1)*32767).astype('<i2').tobytes())
