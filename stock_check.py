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
