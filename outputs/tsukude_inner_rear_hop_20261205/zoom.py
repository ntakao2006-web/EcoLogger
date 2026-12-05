import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))  # 置き場で動かす
import numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from laps import prep
from metric import addcols
sel=[('run1',21),('run3',4),('run1',46),('run1',7)]
fig,axs=plt.subplots(3,len(sel),figsize=(22,11))
cache={}
for j,(n,k) in enumerate(sel):
    if n not in cache:
        d,cr=prep(n); d=addcols(d); d['cum']=np.concatenate([[0],np.cumsum(np.hypot(np.diff(d.x),np.diff(d.y)))]); cache[n]=(d,cr)
    d,cr=cache[n]; a,b=cr[k-1],cr[k]; L=d.iloc[a:b+1]
    tl=L.cum.values[-1]-L.cum.values
    W=L[(tl<150)&(tl>95)].dropna(subset=['WheelRearB'])
    i=W.rr_vs_fr.idxmax(); t0=d.t[i]
    W=d[(d.t>t0-2)&(d.t<t0+2)].dropna(subset=['WheelRearB']); x=W.t-t0
    ax=axs[0,j]
    for c,col in [('WheelFrontA','tab:blue'),('WheelFrontB','tab:cyan'),('WheelRearA','tab:red'),('WheelRearB','tab:orange')]:
        ax.plot(x,W[c],'.-',color=col,label=c,lw=.8,ms=2)
    ax.set_title(f'{n} lap{k}  peak at {d.gnss_utc[i]}'); ax.legend(fontsize=7); ax.grid()
    ax=axs[1,j]; ax.plot(x,W.GyroX,label='GyroX(roll rate?)'); ax.plot(x,W.GyroY,label='GyroY'); ax.legend(fontsize=7); ax.grid()
    ax=axs[2,j]; ax.plot(x,W.AccelZ-9.8,label='AccelZ-9.8 raw'); ax.plot(x,W.VertAccel*9.8,label='VertAccel*9.8'); ax.plot(x,W.Throttle/20,label='thr/20'); ax.legend(fontsize=7); ax.grid(); ax.set_xlabel('s')
    print(n,k,d.gnss_utc[i], 'to_line', round(d.cum[b]-d.cum[i],1),'v',d.GPSSpeed[i],'RR',d.WheelRearB[i],'RL',d.WheelRearA[i],'FR',d.WheelFrontB[i],'FL',d.WheelFrontA[i],'thr',d.Throttle[i],'rpm',d.RPM[i],'lat',round(d.LatAccel[i],2))
plt.tight_layout(); plt.savefig('zoom.png',dpi=65)
