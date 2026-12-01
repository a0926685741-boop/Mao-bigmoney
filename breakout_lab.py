# -*- coding: utf-8 -*-
"""認購新訊號實驗：整理區帶量突破（只做研究，不發訊號）。只用標準函式庫，不需要任何金鑰。
60分K 2 年。整理區＝過去 N 根 60分K 高低差 ≤ W%；突破＝收盤首次站上整理區最高點。
對照組：同一批股票的 12/45 金叉當根進場。報酬為現股漲跌幅。輸出 track/breakout_lab.json、breakout_lab.txt"""
import json, time, datetime as dt
from cross import yahoo, sma, weekly, trend_before, day, cfg, log
from cross_lab import daily_ctx, simulate, scan, stats

BOXES = [(20, 8), (20, 12), (40, 8), (40, 12)]
VOLS = [0, 1.5, 2.0]
FILTS = ["週K", "週K+大盤+日K", "週K+大盤+日K+均線多頭"]
EXITS = ["抱2天", "抱3天", "抱5天", "停利5%停損3%(5天內)", "二日效率+移動停利5%"]


def day_closes(bars):
    dates, dclose = [], []
    for b in bars:
        d = day(b[0])
        if dates and dates[-1] == d:
            dclose[-1] = b[4]
        else:
            dates.append(d)
            dclose.append(b[4])
    return dates, dclose


def breakouts(bars, daily, wk, mctx):
    c = [b[4] for b in bars]
    v = [b[5] for b in bars]
    f, s = sma(c, 12), sma(c, 45)
    _, _, sctx = daily_ctx(daily)
    dates, dclose = day_closes(bars)
    didx = {d: k for k, d in enumerate(dates)}
    bad = [k for k in range(1, len(dclose)) if abs(dclose[k] / dclose[k - 1] - 1) > 0.105]
    out = []
    for N, W in BOXES:
        last = -10 ** 9
        for i in range(max(N, 46), len(bars)):
            if i - last < N:  # 同一個箱子不重複算
                continue
            hi = max(b[2] for b in bars[i - N:i])
            lo = min(b[3] for b in bars[i - N:i])
            if lo <= 0 or (hi / lo - 1) * 100 > W:
                continue
            if not (c[i] > hi and c[i - 1] <= hi):
                continue
            d = day(bars[i][0])
            j = didx.get(d)
            if j is None or any(j - 1 <= k <= j + 21 for k in bad):
                continue
            last = i
            va = sum(v[i - 20:i]) / 20
            mk = mctx.get(d, (0, None))
            st = sctx.get(d, (0, None))
            r = simulate(bars, i, 1, dates, dclose, didx, None)
            if not r:
                continue
            out.append({"d": d.isoformat(), "box": f"{N}根≤{W}%", "vr": v[i] / va if va > 0 else 0,
                        "wk": trend_before(wk, d) == 1, "mkt": mk[0] == 1, "day": st[0] == 1,
                        "ma": f[i] is not None and s[i] is not None and f[i] > s[i], "r": r})
    return out


def ok(t, flt):
    if not t["wk"]:
        return False
    if "大盤" in flt and not (t["mkt"] and t["day"]):
        return False
    if "均線多頭" in flt and not t["ma"]:
        return False
    return True


def row(name, sub, lines, res):
    cells, o = [], {"n": len(sub)}
    for e in EXITS:
        st = stats([t["r"][e] for t in sub if e in t["r"]])
        o[e] = st
        cells.append(f"{st['win']:.0f}/{st['avg']:+.1f}/{st['med']:+.1f}" if st else "-")
    res[name] = o
    lines.append(f"{name:44} n={len(sub):5} | " + " | ".join(cells))


def main():
    C = cfg()
    t0 = time.time()
    cj = json.load(open("cross.json", encoding="utf-8"))
    syms = {sid: cj["sym"][sid] for sid in cj["stocks"] if sid in cj["sym"]}
    mkt = yahoo("%5ETWII", "1d", "2y")
    _, _, mctx = daily_ctx(mkt)
    bo, gc = [], []
    for n, (sid, sym) in enumerate(sorted(syms.items())):
        daily = yahoo(sym, "1d", "2y")
        time.sleep(C["sleep"])
        bars = yahoo(sym, "60m", "2y")
        time.sleep(C["sleep"])
        if len(daily) < 120 or len(bars) < 100:
            continue
        wk = weekly(daily, C["week_ma"])
        bo += breakouts(bars, daily, wk, mctx)
        gc += [t for t in scan(bars, daily, wk, mctx, C, 1) if t["entry"] == "交叉當根"]
        if n % 25 == 0:
            log("進度", n, round(time.time() - t0), "秒")

    cut = (dt.date.today() - dt.timedelta(days=365)).isoformat()
    lines = ["格式：勝率% / 平均% / 中位數%（現股）。出場：" + "、".join(EXITS)]
    res = {}
    for per, cond in (("2年", lambda t: True), ("前一年", lambda t: t["d"] < cut), ("近一年", lambda t: t["d"] >= cut)):
        lines.append(f"\n===== {per} =====")
        g = [t for t in gc if cond(t)]
        row(f"[對照] 金叉當根 週K", g, lines, res.setdefault(per, {}))
        row(f"[對照] 金叉當根 週K+大盤+日K", [t for t in g if t["cond"]["大盤"] and t["cond"]["日K"]], lines, res[per])
        for N, W in BOXES:
            for vm in VOLS:
                for flt in FILTS:
                    sub = [t for t in bo if cond(t) and t["box"] == f"{N}根≤{W}%" and t["vr"] >= vm and ok(t, flt)]
                    row(f"突破 {N}根≤{W}% 量≥{vm or '不限'} {flt}", sub, lines, res[per])
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    json.dump({"updated": now, "results": res}, open("track/breakout_lab.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open("breakout_lab.txt", "w", encoding="utf-8").write(f"更新 {now}\n" + "\n".join(lines))
    log("完成", round(time.time() - t0), "秒")


if __name__ == "__main__":
    main()
