
import json,math
X,Z=-451,-440
def k(ms,p,l,f=70):
    dx,dy,dz=(l[i]-p[i] for i in range(3)); return [ms,*p,round(math.degrees(math.atan2(-dx,dz))%360,3),round(math.degrees(math.atan2(-dy,math.hypot(dx,dz))),3),f]
def un(L):  # keep the yaw turning the short way round
    for a,b in zip(L,L[1:]):
        while b[4]-a[4]>180: b[4]-=360
        while b[4]-a[4]<-180: b[4]+=360
    return L
C={
'title':[k(0,(X-60,86,Z-110),(X+10,76,Z)),k(2600,(X-30,92,Z-95),(X+20,76,Z+10)),k(5200,(X+10,100,Z-90),(X+30,76,Z+20))],
'join':[k(0,(X+.0,73.6,Z),(X-20,74,Z-30),70),k(4000,(X,73.6,Z),(X+10,74,Z-30),70),k(9000,(X,73.6,Z),(X+30,74,Z),70)],
'crowd':[k(0,(X+2,80,Z-34),(X,71,Z)),k(4500,(X+14,79,Z-24),(X,71,Z)),k(9200,(X+26,78,Z-10),(X,71,Z))],
'mobs':[k(0,(X-34,94,Z-34),(X,83,Z)),k(4500,(X-10,86.5,Z-30),(X,84,Z)),k(9200,(X+16,86,Z-22),(X,84,Z+4))],
'world':[k(0,(X-20,170,Z+130),(X+10,64,Z)),k(7600,(X+60,150,Z+110),(X+10,64,Z))],
'end':[k(0,(X+20,120,Z+120),(X,90,Z-60)),k(7200,(X-10,160,Z+190),(X,90,Z-60))],
'top':[[0,-446,1000,-432,180,89.5,72],[13700,-446,1000,-432,180,89.5,72]]}
for n,d in(('crowd',17),('mobs',12)):
    for q in C[n]: q[4]-=d
if __name__=='__main__':
    for n,L in C.items(): json.dump(un(L),open(f'cam-{n}.json','w'))
