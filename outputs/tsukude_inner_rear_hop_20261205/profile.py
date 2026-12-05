import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))  # 置き場で動かす
import numpy as np,pandas as pd, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from laps import prep
from metric import addcols
bins=np.arange(0,621,5); P=[]
for n in ['run1','run3']:
    d,cr=prep(n); d=addcols(d); d['cum']=np.concatenate([[0],np.cumsum(np.hypot(np.diff(d.x),np.diff(d.y)))])
    right=d.GyroZ<0
    # inner rear slip vs same-side front; outer rear slip vs same-side front
    d['in_r']=np.where(right,d.WheelRearB-d.WheelFrontB,d.WheelRearA-d.WheelFrontA)
    d['out_r']=np.where(right,d.WheelRearA-d.WheelFrontA,d.WheelRearB-d.WheelFrontB)
    for k in range(1,len(cr)):
        a,b=cr[k-1],cr[k]
        if d.t[b]-d.t[a]>45: continue
        L=d.iloc[a:b].dropna(subset=['WheelRearB']); s=(L.cum-L.cum.iloc[0])/(d.cum[b]-d.cum[a])*620
        g=L.groupby(np.digitize(s,bins))
        P.append(pd.DataFrame({'in_max':g.in_r.max(),'out_max':g.out_r.max(),'gz':g.GyroZ.mean(),'v':g.GPSSpeed.mean(),'thr':g.Throttle.mean(),'gx_std':g.GyroX.std(),'vz_std':g.VertAccel.std()}).assign(lap=f'{n}{k}'))
P=pd.concat(P); P.index.name='bin'; P=P.reset_index()
q=P.groupby('bin').agg(in_med=('in_max','median'),in_p90=('in_max',lambda x:x.quantile(.9)),out_med=('out_max','median'),out_p90=('out_max',lambda x:x.quantile(.9)),gz=('gz','median'),v=('v','median'),thr=('thr','median'),gx=('gx_std','median'),vz=('vz_std','median'))
x=bins[np.clip(q.index-1,0,len(bins)-1)]
fig,ax=plt.subplots(3,1,figsize=(16,11),sharex=True)
ax[0].plot(x,q.in_med,label='inner rear - same-side front (median of 5m max)',color='tab:orange');ax[0].plot(x,q.in_p90,'--',color='tab:orange',label='inner p90')
ax[0].plot(x,q.out_med,label='outer rear - same-side front (median)',color='tab:red');ax[0].plot(x,q.out_p90,'--',color='tab:red',label='outer p90');ax[0].legend();ax[0].grid();ax[0].set_ylabel('km/h')
ax[1].plot(x,q.v,label='GPS speed');ax[1].plot(x,q.thr,label='throttle');ax[1].plot(x,-q.gz,label='-GyroZ (right turn +)');ax[1].legend();ax[1].grid()
ax[2].plot(x,q.gx,label='GyroX std');ax[2].plot(x,q.vz*100,label='VertAccel std x100');ax[2].legend();ax[2].grid();ax[2].set_xlabel('m from line (lap scaled to 620 m)')
for a in ax:
    a.axvspan(480,560,color='y',alpha=.15)
plt.tight_layout();plt.savefig('profile.png',dpi=65)
print(len(P.lap.unique()),'laps')
r=q.copy(); r['x']=x; print(r[(r.x>=440)&(r.x<=580)].round(1).to_string())
print(r.sort_values('in_med',ascending=False).head(12).round(1).to_string())
