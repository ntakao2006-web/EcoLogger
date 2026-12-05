import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))  # 置き場で動かす
import pandas as pd,numpy as np
LAT0,LON0,BRG=35.0325221,137.4690887,184.2
def prep(name):
    d=pd.read_pickle(f'cache/{name}.pkl')
    d=d[d.Lat.notna()&(d.Lat!=0)].copy()
    d['t']=d.mcu_ms/1000.0
    d['x']=(d.Lon-LON0)*np.cos(np.radians(LAT0))*111320
    d['y']=(d.Lat-LAT0)*110540
    # along-track coordinate relative to line: forward direction of travel
    b=np.radians(BRG); fx,fy=np.sin(b),np.cos(b)
    d['s_line']=d.x*fx+d.y*fy   # positive = past the line (south)
    d['lat_off']=-(d.x*fy-d.y*fx)
    # crossings: s_line goes from <0 to >=0 with |lat_off|<20 and speed>30
    s=d.s_line.values; lo=d.lat_off.values; v=d.GPSSpeed.values
    idx=np.where((s[:-1]<0)&(s[1:]>=0)&(np.abs(lo[1:])<20)&(v[1:]>30))[0]+1
    # debounce 15 s
    cr=[];last=-1e9
    for i in idx:
        if d.t.values[i]-last>15: cr.append(i); last=d.t.values[i]
    return d.reset_index(drop=True), cr
if __name__=='__main__':
    for n in ['run1','run3']:
        d,cr=prep(n)
        t=d.t.values[cr]; lt=np.diff(t)
        print(n,len(cr),'laps; times', np.round(lt,2)[:80])
        print(d.gnss_utc.values[cr[0]], d.gnss_utc.values[cr[-1]])
