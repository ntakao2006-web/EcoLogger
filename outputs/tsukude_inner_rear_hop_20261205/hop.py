import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))  # 置き場で動かす
import numpy as np,pandas as pd
from scipy.signal import butter,filtfilt,welch
from laps import prep
from metric import addcols
b,a=butter(3,3/50,'high')
res=[];psd={'RR':[],'RL':[],'RRstr':[]}
for n in ['run1','run3']:
    d,cr=prep(n); d=addcols(d); d['cum']=np.concatenate([[0],np.cumsum(np.hypot(np.diff(d.x),np.diff(d.y)))])
    for k in range(1,len(cr)):
        A,B=cr[k-1],cr[k]
        if d.t[B]-d.t[A]>45: continue
        L=d.iloc[A:B]; tl=d.cum[B]-L.cum
        for zone,(lo,hi) in {'exit':(95,150),'straight':(20,60)}.items():
            W=L[(tl>lo)&(tl<hi)]
            W=W.set_index('t')[['WheelRearA','WheelRearB','WheelFrontA','WheelFrontB','RPM']].dropna()
            if len(W)<60: continue
            # resample to exact 100Hz
            tt=np.arange(W.index[0],W.index[-1],0.01)
            R={c:np.interp(tt,W.index,W[c]) for c in W}
            hr=filtfilt(b,a,R['WheelRearB']); hl=filtfilt(b,a,R['WheelRearA'])
            if zone=='exit':
                f,p=welch(hr,100,nperseg=64); psd['RR'].append(p)
                f,p=welch(hl,100,nperseg=64); psd['RL'].append(p)
                mean=(R['WheelRearA']+R['WheelRearB'])/2
                res.append(dict(lap=f'{n}{k}',corr_hp=np.corrcoef(hr,hl)[0,1],rr_hp_std=hr.std(),rl_hp_std=hl.std(),
                                mean_hp_std=filtfilt(b,a,mean).std(),fr_hp_std=filtfilt(b,a,R['WheelFrontB']).std()))
            else:
                f,p=welch(hr,100,nperseg=64); psd['RRstr'].append(p)
r=pd.DataFrame(res)
print(r.describe().round(2).to_string())
print('corr of rr_hp_std with RR-RL anticorr: share of laps corr<0:',(r.corr_hp<0).mean().round(2))
P={k:np.median(np.array(v),axis=0) for k,v in psd.items()}
print('freq  RR_exit  RL_exit  RR_straight')
for i in range(1,len(f)): print(f'{f[i]:5.1f} {P["RR"][i]:8.3f} {P["RL"][i]:8.3f} {P["RRstr"][i]:8.4f}')
