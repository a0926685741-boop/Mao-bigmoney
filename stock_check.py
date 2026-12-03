# -*- coding: utf-8 -*-
"""查單一股票的 30分K 均線狀態＋即時價（研究用，手動執行）。用法：python stock_check.py 2301。不需要任何金鑰"""
import sys, json, datetime as dt
from cross import yahoo, sma, cross_price, day, stamp
import live

sid = sys.argv[1]
sym, bars = None, []
for suf in (".TW", ".TWO"):
    bars = yahoo(sid + suf, "30m", "60d")
    if len(bars) > 50:
        sym = sid + suf
        break
c = [b[4] for b in bars]
f, s = sma(c, 12), sma(c, 45)
today = day(bars[-1][0])
print("RESULT", sym, "最後一根", stamp(bars[-1][0]))
for i in range(len(bars)):
    if day(bars[i][0]) == today or i >= len(bars) - 3:
        print("BAR", stamp(bars[i][0]), "開", round(bars[i][1], 2), "高", round(bars[i][2], 2), "低", round(bars[i][3], 2),
              "收", round(c[i], 2), "量", bars[i][5], "MA12", round(f[i], 2), "MA45", round(s[i], 2))
print("CROSSPX", round(cross_price(c, 12, 45) or 0, 2), "MA45前一根", round(s[-2], 2))
key = ("otc_" if sym.endswith(".TWO") else "tse_") + sid + ".tw"
print("LIVE", live.MIS().quotes([key, "tse_t00.tw"]))

# ---- 日K 壓力／支撐參考 ----
daily = yahoo(sym, "1d", "1y")
dc = [x[4] for x in daily]
print("DAILY 最近10日", [(day(x[0]).strftime("%m/%d"), round(x[2], 1), round(x[3], 1), round(x[4], 1), round(x[5] / 1000)) for x in daily[-10:]])
for n in (5, 10, 20, 60, 120):
    if len(dc) >= n:
        print(f"DMA{n}", round(sum(dc[-n:]) / n, 2))
for n in (5, 20, 60, 120, 250):
    seg = daily[-n:]
    hi = max(seg, key=lambda x: x[2]); lo = min(seg, key=lambda x: x[3])
    print(f"RANGE{n}", "高", round(hi[2], 1), day(hi[0]).strftime("%m/%d"), "低", round(lo[3], 1), day(lo[0]).strftime("%m/%d"))
# 近 60 日成交量分布（價格區間 → 量）
seg = daily[-60:]
lo_, hi_ = min(x[3] for x in seg), max(x[2] for x in seg)
step = (hi_ - lo_) / 12 or 1
vp = {}
for x in seg:
    k = int((x[4] - lo_) // step)
    vp[k] = vp.get(k, 0) + x[5]
print("VOLPROFILE", [(round(lo_ + k * step, 1), round(lo_ + (k + 1) * step, 1), round(v / 1000)) for k, v in sorted(vp.items())])
