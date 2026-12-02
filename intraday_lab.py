# -*- coding: utf-8 -*-
"""盤中即時判斷大盤（研究用，不發訊號）。只用標準函式庫，不需要任何金鑰。
昨收判斷：用前一交易日收盤算 20 日線方向（目前規則）。
盤中判斷：把交叉那根 K 棒收盤時的加權指數（或個股價格）當成「今天收盤」來算 20 日線：
  價格 > MA20 且 MA20 上揚＝多；價格 < MA20 且 MA20 下彎＝空。
比較同一批 12/45 交叉訊號在兩種判斷下的表現，重點看「盤中判斷才多出來的訊號」。
輸出 track/intraday_lab.json、intraday_lab.txt"""
import json, time, datetime as dt
from cross import yahoo, sma, weekly, trend_before, day, cfg, log
from cross_lab import simulate, stats

EXITS = ["抱2天", "抱3天", "抱5天", "二日效率+移動停利5%"]


def day_series(bars):
    """分K → 每日最後一根收盤（日期、收盤）"""
    dates, closes = [], []
    for b in bars:
        d = day(b[0])
        if dates and dates[-1] == d:
            closes[-1] = b[4]
        else:
            dates.append(d)
            closes.append(b[4])
    return dates, closes


def trend_at(price, prev_closes, n=20):
    """price 當作今天收盤；prev_closes＝到昨天為止的日收盤"""
    if len(prev_closes) < n:
        return 0
    ma = (sum(prev_closes[-(n - 1):]) + price) / n
    ma_prev = sum(prev_closes[-n:]) / n
    if price > ma and ma > ma_prev:
        return 1
    if price < ma and ma < ma_prev:
        return -1
    return 0


def index_lookup(ibars):
    """指數分K：每個時間點 → 指數價格；同時回傳每日收盤序列"""
    pts = [(b[0], b[4]) for b in ibars]
    dates, closes = day_series(ibars)
    return pts, dates, closes


def price_at(pts, t):
    """t 時間點（含）之前最近的一筆，且必須同一天"""
    lo, hi = 0, len(pts) - 1
    best = None
    while lo <= hi:
        m = (lo + hi) // 2
        if pts[m][0] <= t:
            best = m
            lo = m + 1
        else:
            hi = m - 1
    if best is None or day(pts[best][0]) != day(t):
        return None
    return pts[best][1]


def scan(bars, wk, idx, C):
    c = [b[4] for b in bars]
    f, s = sma(c, C["fast"]), sma(c, C["slow"])
    dates, dclose = day_series(bars)
    didx = {d: k for k, d in enumerate(dates)}
    bad = [k for k in range(1, len(dclose)) if abs(dclose[k] / dclose[k - 1] - 1) > 0.105]
    ipts, idates, icl = idx
    iidx = {d: k for k, d in enumerate(idates)}
    crosses = []
    for i in range(1, len(bars)):
        if s[i] is None or s[i - 1] is None or f[i - 1] is None:
            continue
        d0, d1 = f[i - 1] - s[i - 1], f[i] - s[i]
        sd = 1 if (d0 <= 0 < d1) else -1 if (d0 >= 0 > d1) else 0
        if sd:
            crosses.append((i, sd))
    out = []
    for n, (i, sd) in enumerate(crosses):
        d = day(bars[i][0])
        j = didx.get(d)
        k = iidx.get(d)
        if j is None or k is None or j < 21 or k < 21 or any(j - 1 <= x <= j + 21 for x in bad):
            continue
        if trend_before(wk, d) != sd:
            continue
        ip = price_at(ipts, bars[i][0])
        if ip is None:
            continue
        nxt = crosses[n + 1][0] if n + 1 < len(crosses) else None
        r = simulate(bars, i, sd, dates, dclose, didx, nxt)
        if not r:
            continue
        out.append({
            "d": d.isoformat(), "side": sd, "hhmm": dt.datetime.fromtimestamp(bars[i][0], dt.timezone(dt.timedelta(hours=8))).strftime("%H:%M"),
            "m_prev": trend_at(icl[k - 1], icl[:k - 1]) == sd,     # 昨收判斷（用前一日收盤）
            "m_now": trend_at(ip, icl[:k]) == sd,                  # 盤中判斷
            "s_prev": trend_at(dclose[j - 1], dclose[:j - 1]) == sd,
            "s_now": trend_at(c[i], dclose[:j]) == sd,
            "slope": (s[i] > s[i - 1]) if sd == 1 else (s[i] < s[i - 1]),
            "r": r})
    return out


GROUPS = [
    ("A 目前規則：大盤昨收＋日K昨收", lambda t: t["m_prev"] and t["s_prev"]),
    ("B 大盤盤中＋日K昨收", lambda t: t["m_now"] and t["s_prev"]),
    ("C 大盤盤中＋日K盤中", lambda t: t["m_now"] and t["s_now"]),
    ("B 多出來的（昨收不符、盤中才符合）", lambda t: t["m_now"] and t["s_prev"] and not t["m_prev"]),
    ("C 多出來的（昨收不符、盤中才符合）", lambda t: t["m_now"] and t["s_now"] and not (t["m_prev"] and t["s_prev"])),
    ("A 但盤中已不符（會被剔除的）", lambda t: t["m_prev"] and t["s_prev"] and not (t["m_now"] and t["s_now"])),
    ("對照：只看週K", lambda t: True),
]


def table(trades, title, lines, res):
    lines.append(f"\n===== {title} =====")
    for side, nm in ((1, "金叉→認購"), (-1, "死叉→認售")):
        for gname, g in GROUPS:
            for slope in ((False, True) if side == -1 else (False,)):
                sub = [t for t in trades if t["side"] == side and g(t) and (t["slope"] or not slope)]
                cells, o = [], {"n": len(sub)}
                for e in EXITS:
                    st = stats([t["r"][e] for t in sub if e in t["r"]])
                    o[e] = st
                    cells.append(f"{st['win']:.0f}%/{st['avg']:+.1f}" if st else "-")
                key = f"{nm}｜{gname}{'＋45MA方向' if slope else ''}"
                res.setdefault(title, {})[key] = o
                lines.append(f"{key:44} n={len(sub):5} | " + " | ".join(f"{e}:{c}" for e, c in zip(EXITS, cells)))


def main():
    C = cfg()
    t0 = time.time()
    cj = json.load(open("cross.json", encoding="utf-8"))
    syms = {sid: cj["sym"][sid] for sid in cj["stocks"] if sid in cj["sym"]}
    idx = {"60m": index_lookup(yahoo("%5ETWII", "60m", "2y")), "30m": index_lookup(yahoo("%5ETWII", "30m", "60d"))}
    log("指數分K", {k: len(v[0]) for k, v in idx.items()})
    T = {"60m": [], "30m": []}
    for n, (sid, sym) in enumerate(sorted(syms.items())):
        daily = yahoo(sym, "1d", "2y")
        time.sleep(C["sleep"])
        if len(daily) < 120:
            continue
        wk = weekly(daily, C["week_ma"])
        for tf, rng in (("60m", "2y"), ("30m", "60d")):
            bars = yahoo(sym, tf, rng)
            time.sleep(C["sleep"])
            if len(bars) < 80:
                continue
            T[tf] += scan(bars, wk, idx[tf], C)
        if n % 25 == 0:
            log("進度", n, round(time.time() - t0), "秒")
    cut = (dt.date.today() - dt.timedelta(days=365)).isoformat()
    lines = ["格式：勝率 / 平均報酬（現股，認售已反向）。出場：" + "、".join(EXITS)]
    res = {}
    table(T["60m"], "60分K 2年", lines, res)
    table([t for t in T["60m"] if t["d"] < cut], "60分K 前一年", lines, res)
    table([t for t in T["60m"] if t["d"] >= cut], "60分K 近一年", lines, res)
    table(T["30m"], "30分K 60天", lines, res)
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    json.dump({"updated": now, "results": res}, open("track/intraday_lab.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open("intraday_lab.txt", "w", encoding="utf-8").write(f"更新 {now}\n" + "\n".join(lines))
    log("完成", round(time.time() - t0), "秒")


if __name__ == "__main__":
    main()
