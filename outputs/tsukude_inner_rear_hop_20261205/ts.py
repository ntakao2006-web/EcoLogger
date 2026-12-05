import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))  # 置き場で動かす
import numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from laps import prep
from metric import addcols
import sys
sel=[('run1',21),('run3',4),('run1',7),('run1',36)]
fig,axs=plt.subplots(5,len(sel),figsize=(22,16),sharex='col')
cache={}
for j,(n,k) in enumerate(sel):
    if n not in cache:
        d,cr=prep(n); d=addcols(d); d['cum']=np.concatenate([[0],np.cumsum(np.hypot(np.diff(d.x),np.diff(d.y)))]); cache[n]=(d,cr)
    d,cr=cache[n]; a,b=cr[k-1],cr[k]; L=d.iloc[a:b+1]
    tl=L.cum.values[-1]-L.cum.values
    m=(tl<200)&(tl>20); W=L[m]; x=-tl[m]
    ax=axs[0,j]; 
    for c,col in [('WheelFrontA','tab:blue'),('WheelFrontB','tab:cyan'),('WheelRearA','tab:red'),('WheelRearB','tab:orange')]:
        ax.plot(x,W[c],color=col,label=c,lw=1)
    ax.plot(x,W.GPSSpeed,'k--',lw=1,label='GPS'); ax.legend(fontsize=7); ax.set_title(f'{n} lap{k} {L.gnss_utc.values[0]}'); ax.grid()
    ax=axs[1,j]; ax.plot(x,W.rr_ex,label='RR excess (vs RL-kin)',color='tab:orange'); ax.plot(x,W.rr_vs_fr,label='RR-FR',color='m'); ax.plot(x,W.rl_vs_fl,label='RL-FL',color='tab:red'); ax.legend(fontsize=7); ax.grid(); ax.axhline(0,color='k')
    ax=axs[2,j]; ax.plot(x,W.Throttle,label='Thr'); ax.plot(x,W.RPM/100,label='RPM/100'); ax.plot(x,-W.GyroZ,label='-GyroZ'); ax.legend(fontsize=7); ax.grid()
    ax=axs[3,j]; ax.plot(x,W.VertAccel,label='VertAccel g?'); ax.plot(x,W.LatAccel,label='LatAccel'); ax.plot(x,W.LongAccel,label='LongAccel'); ax.legend(fontsize=7); ax.grid()
    ax=axs[4,j]; ax.plot(x,W.GyroX,label='GyroX'); ax.plot(x,W.GyroY,label='GyroY'); ax.plot(x,W.Roll,label='Roll'); ax.legend(fontsize=7); ax.grid(); ax.set_xlabel('m before line')
plt.tight_layout(); plt.savefig('ts.png',dpi=65)
