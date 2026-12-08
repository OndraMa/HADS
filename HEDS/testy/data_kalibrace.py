# Kalibrační body HEDS rekonstruované z UI (2. 12. 2026): delty fyzický/raw/integrace,
# běh HEDS, Zigbee freshness, reporty a odmítnuté mezery pro intervaly #1→#23.
# Časy jsou syntetické (3 dny na interval); poměry odpovídají živým datům.
import datetime as dt
T="""22 23 39.200 37.960 37.244 99.8 98.4 56055 79
21 22 62.900 60.770 60.223 99.9 98.7 95414 104
20 21 20.800 20.340 20.156 99.8 98.3 24701 32
19 20 34.500 33.310 32.271 98.5 94.7 46900 176
18 19 16.200 15.520 15.183 99.8 95.4 29155 123
17 18 100.600 98.880 97.790 99.9 94.8 78111 381
16 17 27.900 27.430 26.898 98.9 96.9 24531 56
15 16 20.100 19.900 19.618 100.0 99.0 13105 10
14 15 49.100 48.730 48.229 99.9 94.5 21810 88
13 14 24.800 24.560 24.451 99.9 92.7 12349 59
12 13 19.500 19.200 R R R 0 0
11 12 16.800 16.250 12.301 83.8 78.8 15795 107
10 11 10.200 9.880 9.762 99.9 94.2 13713 87
9 10 3.900 3.620 3.516 99.8 97.5 7047 16
8 9 12.000 11.530 8.507 99.0 80.5 16641 118
7 8 15.000 14.210 13.802 99.9 96.8 27736 86
6 7 7.300 7.030 6.940 99.9 96.8 10956 36
5 6 7.600 7.350 7.234 99.2 97.2 9889 24
4 5 10.500 10.240 10.171 0 100.0 0 0
3 4 21.600 20.730 20.535 0 100.0 0 0
2 3 1.900 1.760 1.726 0 100.0 0 0
1 2 3.100 2.890 2.819 0 100.0 0 0"""
def rows():
    L=[l.split() for l in T.splitlines()][::-1]
    t=dt.datetime(2026,9,1,tzinfo=dt.timezone.utc); E=86400*3
    r={"id":1,"timestamp":t.isoformat(),"physical_kwh":7000.0,"raw_kwh":3800.0,"integrated_kwh":0.0,"covered_seconds":0.0,"runtime_seconds":0.0,"fresh_reports":0,"rejected_gap_count":0}
    out=[r]
    for a,b,pd,rd,idel,ha,zf,fr,rj in L:
        p=out[-1]; t+=dt.timedelta(seconds=E)
        n={"id":int(b),"timestamp":t.isoformat(),"physical_kwh":p["physical_kwh"]+float(pd),"raw_kwh":p["raw_kwh"]+float(rd)}
        if idel=="R":
            n.update(integrated_kwh=1.0,covered_seconds=10.0,runtime_seconds=10.0,fresh_reports=5,rejected_gap_count=0)
        else:
            n.update(integrated_kwh=p["integrated_kwh"]+float(idel),covered_seconds=p["covered_seconds"]+float(zf)/100*E,
                     runtime_seconds=p["runtime_seconds"]+float(ha)/100*E,fresh_reports=p["fresh_reports"]+int(fr),rejected_gap_count=p["rejected_gap_count"]+int(rj))
        out.append(n)
    return out
