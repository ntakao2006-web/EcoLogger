import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))  # 置き場で動かす
import numpy as np,pandas as pd
from laps import prep
TR=1.505  # NC rear track m
TF=1.490
rows=[]
def addcols(d):
    r=np.radians(d.GyroZ.abs())
    d['kin_r']=r*TR*3.6; d['kin_f']=r*TF*3.6
    # inner (right) rear excess over what kinematics predicts from outer rear
    d['rr_ex']=d.WheelRearB-(d.WheelRearA-d.kin_r)
    d['fr_ex']=d.WheelFrontB-(d.WheelFrontA-d.kin_f)
    d['rr_vs_fr']=d.WheelRearB-d.WheelFrontB
    d['rl_vs_fl']=d.WheelRearA-d.WheelFrontA
    return d
def main():
  out=[]
  for n in ['run1','run3']:
      d,cr=prep(n); d=addcols(d)
      seg=np.concatenate([[0],np.cumsum(np.hypot(np.diff(d.x),np.diff(d.y)))]); d['cum']=seg
      for k in range(1,len(cr)):
          a,b=cr[k-1],cr[k]
          if d.t[b]-d.t[a]>45: continue
          L=d.iloc[a:b]; to_line=L.cum.values[-1]-L.cum.values
          lap_s=d.t[b]-d.t[a]
          def win(lo,hi):
              m=(to_line<=hi)&(to_line>=lo); return L[m]
          # final corner exit: 140..60 m before line ; other right corners for baseline
          for name,(lo,hi) in {'final_exit':(60,135),'final_entry':(135,180),'T1_exit':(None,None)}.items():
              if lo is None: 
                  dd=L.cum.values-L.cum.values[0]; W=L[(dd>110)&(dd<190)]
              else: W=win(lo,hi)
              W=W.dropna(subset=['WheelRearB'])
              if len(W)<20: continue
              out.append(dict(run=n,lap=k,utc=L.gnss_utc.values[0],lap_s=round(lap_s,2),zone=name,
                vmin=W.GPSSpeed.min(),rr_ex_max=W.rr_ex.max(),rr_ex_p95=W.rr_ex.quantile(.95),rr_ex_mean=W.rr_ex.mean(),
                rr_ex_std=W.rr_ex.std(),
                rr_vs_fr_max=W.rr_vs_fr.max(),rl_vs_fl_max=W.rl_vs_fl.max(),
                vz_std=W.VertAccel.std(),vz_ptp=W.VertAccel.max()-W.VertAccel.min(),
                thr_max=W.Throttle.max(),gz_max=W.GyroZ.abs().max(),lat_max=W.LatAccel.max()))
  o=pd.DataFrame(out)
  o.to_pickle('cache/metrics.pkl')
  pd.set_option('display.width',250)
  print(o.groupby('zone')[['rr_ex_max','rr_ex_p95','rr_ex_mean','rr_ex_std','rr_vs_fr_max','rl_vs_fl_max','vz_std','vz_ptp']].median().round(2))
  f=o[o.zone=='final_exit'].sort_values('rr_ex_max',ascending=False)
  print(f[['run','lap','utc','lap_s','vmin','rr_ex_max','rr_ex_p95','rr_ex_std','rr_vs_fr_max','rl_vs_fl_max','vz_std','vz_ptp']].round(2).to_string())
if __name__=='__main__':
    main()
