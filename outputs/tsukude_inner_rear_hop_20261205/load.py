import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))  # 置き場で動かす
import pandas as pd, sys, numpy as np
cols=['host_utc','mcu_ms','Speed','GPSSpeed','RPM','Throttle','Lat','Lon','Yaw','AccelX','AccelY','AccelZ','GyroX','GyroY','GyroZ','Roll','Pitch','LongAccel','LatAccel','VertAccel','gnss_utc','WheelFrontA','WheelFrontB','WheelRearA','WheelRearB','Pedal','Brake','ClutchDisengaged','LapCount','CurrentLap']
for f,out in [('../../drive_logs/20261205/run02_1440/v2_emmc/LOG_20261205T031926Z_0c747d72.csv','run1'),('../../drive_logs/20261205/run03_1609/v2_emmc/LOG_20261205T061555Z_47ec0aaf.csv','run3')]:
    os.makedirs('cache',exist_ok=True)
    d=pd.read_csv(f,usecols=cols,low_memory=False)
    d.to_pickle(f'cache/{out}.pkl')
    print(out,len(d))
    print(d.notna().mean().round(3).to_string())
    dt=np.diff(d.mcu_ms.values); print('dt median',np.median(dt))
    for c in ['WheelRearA','GPSSpeed','Lat','AccelZ']:
        s=d[c].dropna(); print(c,'rows',len(s), 'changes', (s.diff()!=0).sum())
