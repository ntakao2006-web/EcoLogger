import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))  # 置き場で動かす
import numpy as np,pandas as pd, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from scipy.signal import butter,filtfilt
from laps import prep
from metric import addcols
b,a=butter(3,[5/50,17/50],'band')
bins=np.arange(0,621,10); P=[]
for n in ['run1','run3']:
    d,cr=prep(n); d=addcols(d); d['cum']=np.concatenate([[0],np.cumsum(np.hypot(np.diff(d.x),np.diff(d.y)))])
    for k in range(1,len(cr)):
        A,B=cr[k-1],cr[k]
        if d.t[B]-d.t[A]>45: continue
        L=d.iloc[A:B].dropna(subset=['WheelRearB']).copy()
        if len(L)<2000: continue
        for c in ['WheelRearA','WheelRearB','WheelFrontA','WheelFrontB']: L['h'+c]=filtfilt(b,a,L[c].values)
        right=L.GyroZ<-10; left=L.GyroZ>10
        L['h_in']=np.where(right,L.hWheelRearB,np.where(left,L.hWheelRearA,np.nan))
        L['h_out']=np.where(right,L.hWheelRearA,np.where(left,L.hWheelRearB,np.nan))
        L['h_rr']=L.hWheelRearB; L['h_rl']=L.hWheelRearA
        s=(L.cum-L.cum.iloc[0])/(d.cum[B]-d.cum[A])*620
        g=L.groupby(np.digitize(s,bins))
        P.append(pd.DataFrame({'rr':g.h_rr.std(),'rl':g.h_rl.std(),'fr':g.hWheelFrontB.std(),'fl':g.hWheelFrontA.std(),'v':g.GPSSpeed.mean(),'gz':g.GyroZ.mean()}).assign(lap=f'{n}{k}'))
P=pd.concat(P).reset_index().rename(columns={'index':'bin'})
q=P.groupby('bin')[['rr','rl','fr','fl','v','gz']].median(); q['x']=bins[np.clip(q.index-1,0,len(bins)-1)]+5
q90=P.groupby('bin')[['rr','rl']].quantile(.9)
fig,ax=plt.subplots(2,1,figsize=(14,8),sharex=True)
ax[0].plot(q.x,q.rr,color='tab:orange',lw=2,label='右後ろ（RR）の5〜17Hzの揺れ（中央値）')
ax[0].plot(q.x,q90.rr,color='tab:orange',ls='--',label='右後ろ 上位1割')
ax[0].plot(q.x,q.rl,color='tab:red',lw=2,label='左後ろ（RL）中央値')
ax[0].plot(q.x,q.fr,color='tab:cyan',label='右前'); ax[0].plot(q.x,q.fl,color='tab:blue',label='左前')
ax[0].set_ylabel('km/h (RMS)'); ax[0].legend(prop={'family':'Yu Gothic'}); ax[0].grid()
ax[1].plot(q.x,q.v,label='GPS speed km/h'); ax[1].plot(q.x,-q.gz,label='右旋回のヨーレート deg/s (+が右)'); ax[1].legend(prop={'family':'Yu Gothic'}); ax[1].grid(); ax[1].set_xlabel('計測線からの距離 m', fontfamily='Yu Gothic')
for x0,x1,t in [(470,520,'最終コーナー'),(320,360,'奥の右ヘアピン'),(100,170,'1コーナー')]:
    for A_ in ax: A_.axvspan(x0,x1,color='y',alpha=.15)
    ax[0].text(x0,ax[0].get_ylim()[1]*0.92,t,fontfamily='Yu Gothic')
plt.tight_layout(); plt.savefig('hopprof.png',dpi=75)
print(q.round(2).sort_values('rr',ascending=False).head(10).to_string())
print('laps',P.lap.nunique())
# per-lap final corner band RMS for RR vs RL
f=P[(P.bin>=48)&(P.bin<=52)].groupby('lap')[['rr','rl']].max()
print(f.describe().round(2)); print('laps where RR>3x RL:',(f.rr>3*f.rl).sum(),'/',len(f))
