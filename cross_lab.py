# -*- coding: utf-8 -*-
"""金叉／死叉改良實驗（只做研究，不發訊號）。只用標準函式庫，不需要任何金鑰。
同一批交叉訊號 × 不同濾網 × 不同出場 × 不同週期，比較勝率與平均報酬。
週期：30分K（Yahoo 只有 60 天）、60分K（2 年，並拆成前一年／近一年看穩不穩定）。
標的池沿用 cross.json（有權證、均量 > 3000 張）。報酬為現股漲跌幅，空方已反向計算。
輸出 track/cross_lab.json、cross_lab.txt"""
import json, time, datetime as dt
from cross import yahoo, sma, weekly, trend_before, day, cfg, log, LOG

FILTERS = ["基本（週K）", "+大盤", "+日K", "+大盤+日K", "+45MA方向", "+量1.5倍", "+KD未過熱", "+乖離≤3%",
           "+強於大盤", "+非開盤第一根", "+大盤+日K+45MA方向", "+大盤+日K+KD未過熱", "+大盤+日K+強於大盤", "+大盤+日K+45MA方向+強於大盤"]
EXITS = ["抱1天", "抱2天", "抱3天", "停損3%+抱3天", "停損5%+抱5天", "停利5%停損3%(5天內)", "二日效率+移動停利5%", "反向交叉", "抱5天"]


def kd(bars, n=9):
    k = d = 50.0
    ks, ds = [], []
    for i in range(len(bars)):
        lo = min(b[3] for b in bars[max(0, i - n + 1):i + 1])
        hi = max(b[2] for b in bars[max(0, i - n + 1):i + 1])
        rsv = 50 if hi == lo else (bars[i][4] - lo) / (hi - lo) * 100
        k = k * 2 / 3 + rsv / 3
        d = d * 2 / 3 + k / 3
        ks.append(k)
        ds.append(d)
    return ks, ds


def daily_ctx(daily):
    """每個日期 → 前一交易日的狀態（避免偷看）：收盤>MA20 且 MA20 上揚＝1，相反＝-1；20 日報酬"""
    c = [x[4] for x in daily]
    m = sma(c, 20)
    dates = [day(x[0]) for x in daily]
    ctx = {}
    for i in range(1, len(daily)):
        p = i - 1
        st = 0
        if m[p] is not None and p >= 1 and m[p - 1] is not None:
            if c[p] > m[p] and m[p] > m[p - 1]:
                st = 1
            elif c[p] < m[p] and m[p] < m[p - 1]:
                st = -1
        r20 = (c[p] / c[p - 20] - 1) * 100 if p >= 20 else None
        ctx[dates[i]] = (st, r20)
    return dates, c, ctx


def simulate(bars, i, side, dates, dclose, didx, ev_next):
    """回傳 {出場名稱: 報酬%}"""
    px = bars[i][4]
    d0 = day(bars[i][0])
    if d0 not in didx:
        return {}
    j = didx[d0]
    out = {}
    ret = lambda p: (p / px - 1) * 100 * side

    for N in (1, 2, 3, 5):
        if j + N < len(dates):
            out[f"抱{N}天"] = ret(dclose[j + N])

    def stop_hold(sl, N, tp=None):
        if j + N >= len(dates):
            return None
        end = dates[j + N]
        stop = px * (1 - sl / 100 * side)
        tgt = px * (1 + tp / 100 * side) if tp else None
        for k in range(i + 1, len(bars)):
            t, o, h, l, c, v = bars[k]
            if day(t) > end:
                break
            adverse = l if side == 1 else h
            fav = h if side == 1 else l
            if (side == 1 and adverse <= stop) or (side == -1 and adverse >= stop):
                fill = min(o, stop) if side == 1 else max(o, stop)
                return ret(fill)
            if tgt and ((side == 1 and fav >= tgt) or (side == -1 and fav <= tgt)):
                fill = max(o, tgt) if side == 1 else min(o, tgt)
                return ret(fill)
        return ret(dclose[j + N])

    for name, args in (("停損3%+抱3天", (3, 3)), ("停損5%+抱5天", (5, 5)), ("停利5%停損3%(5天內)", (3, 5, 5))):
        r = stop_hold(*args)
        if r is not None:
            out[name] = r

    # 二日效率準則 + 移動停利 5%（最多 20 天）
    if j + 2 < len(dates):
        r2 = ret(dclose[j + 2])
        if r2 < 2:
            out["二日效率+移動停利5%"] = r2
        else:
            peak = dclose[j + 2]
            res = None
            for m in range(j + 3, min(j + 21, len(dates))):
                c = dclose[m]
                peak = max(peak, c) if side == 1 else min(peak, c)
                if (side == 1 and c <= peak * 0.95) or (side == -1 and c >= peak * 1.05):
                    res = ret(c)
                    break
            if res is None and j + 20 < len(dates):
                res = ret(dclose[j + 20])
            if res is not None:
                out["二日效率+移動停利5%"] = res
    if ev_next is not None:
        out["反向交叉"] = ret(bars[ev_next][4])
    return out


def scan(bars, daily, wk, mkt_ctx, C, side_want):
    """找出交叉並計算各濾網條件、各出場報酬"""
    c = [b[4] for b in bars]
    v = [b[5] for b in bars]
    f, s = sma(c, C["fast"]), sma(c, C["slow"])
    K, D = kd(bars)
    _, _, sctx = daily_ctx(daily)
    # 出場價一律用同一份 K 棒的每日最後一根收盤（日K 有還原、分K 沒有，混用會出現假報酬）
    dates, dclose = [], []
    for b in bars:
        d = day(b[0])
        if dates and dates[-1] == d:
            dclose[-1] = b[4]
        else:
            dates.append(d)
            dclose.append(b[4])
    didx = {d: k for k, d in enumerate(dates)}
    # 單日漲跌 > 10.5%（超過漲跌停）＝除權、減資或資料錯誤，這段期間的訊號不採用
    bad = [k for k in range(1, len(dclose)) if abs(dclose[k] / dclose[k - 1] - 1) > 0.105]
    crosses = []
    for i in range(1, len(bars)):
        if s[i] is None or s[i - 1] is None or f[i - 1] is None:
            continue
        d0, d1 = f[i - 1] - s[i - 1], f[i] - s[i]
        sd = 1 if (d0 <= 0 < d1) else -1 if (d0 >= 0 > d1) else 0
        if sd:
            crosses.append((i, sd))
    trades = []
    for n, (i, sd) in enumerate(crosses):
        if sd != side_want:
            continue
        d = day(bars[i][0])
        if trend_before(wk, d) != sd:
            continue
        jj = didx.get(d)
        if jj is None or any(jj - 1 <= k <= jj + 21 for k in bad):
            continue
        nxt = crosses[n + 1][0] if n + 1 < len(crosses) else None
        # 進場方式：交叉當根 / 3 天內拉回碰 12MA 或 45MA（±0.5%）且收盤守住
        entries = {"交叉當根": i}
        last_day = dates[jj + 3] if jj + 3 < len(dates) else dates[-1]
        for nm, ma in (("回測12MA", f), ("回測45MA", s)):
            for k in range(i + 1, len(bars)):
                if day(bars[k][0]) > last_day or (nxt is not None and k >= nxt):
                    break
                o_, h_, l_, c_ = bars[k][1:5]
                if sd == 1 and l_ <= ma[k] * 1.005 and c_ > ma[k]:
                    entries[nm] = k
                    break
                if sd == -1 and h_ >= ma[k] * 0.995 and c_ < ma[k]:
                    entries[nm] = k
                    break
        mk = mkt_ctx.get(d, (0, None))
        st = sctx.get(d, (0, None))
        va = sum(v[max(0, i - 20):i]) / max(1, min(20, i))
        first = i == 0 or day(bars[i - 1][0]) != d
        cond = {
            "大盤": mk[0] == sd,
            "日K": st[0] == sd,
            "45MA方向": (s[i] > s[i - 1]) if sd == 1 else (s[i] < s[i - 1]),
            "量1.5倍": va > 0 and v[i] >= 1.5 * va,
            "KD未過熱": (K[i] < 80) if sd == 1 else (K[i] > 20),
            "乖離≤3%": abs(c[i] / s[i] - 1) * 100 <= 3,
            "強於大盤": st[1] is not None and mk[1] is not None and ((st[1] - mk[1]) * sd > 0),
            "非開盤第一根": not first,
        }
        for nm, k in entries.items():
            r = simulate(bars, k, sd, dates, dclose, didx, nxt)
            if r:
                trades.append({"d": d.isoformat(), "cond": cond, "r": r, "entry": nm, "px": bars[k][4]})
    return trades


def passes(t, fname):
    if fname == "基本（週K）":
        return True
    return all(t["cond"][k] for k in fname.lstrip("+").split("+"))


def stats(xs):
    if not xs:
        return None
    w = [x for x in xs if x > 0]
    l = [x for x in xs if x <= 0]
    return {"n": len(xs), "win": round(len(w) / len(xs) * 100, 1), "avg": round(sum(xs) / len(xs), 2),
            "med": round(sorted(xs)[len(xs) // 2], 2),
            "pf": round(sum(w) / abs(sum(l)), 2) if l and sum(l) != 0 else None}


ENTRIES = ["交叉當根", "回測12MA", "回測45MA"]
SHOW = ["基本（週K）", "+大盤+日K", "+大盤+日K+45MA方向", "+大盤+日K+強於大盤"]


def table(trades, title, lines, filters=None):
    res = {}
    lines.append(f"\n===== {title}（交易數 {len(trades)}）=====")
    lines.append("濾網 \\ 出場：每格＝勝率% / 平均% / 獲利因子（>1 才賺）")
    for fn in (filters or FILTERS):
        sub = [t for t in trades if passes(t, fn)]
        row = {}
        cells = []
        for ex in EXITS:
            st = stats([t["r"][ex] for t in sub if ex in t["r"]])
            row[ex] = st
            cells.append(f"{st['win']:.0f}/{st['avg']:+.2f}/{st['pf'] if st['pf'] is not None else '-'}" if st else "-")
        res[fn] = {"n": len(sub), "exits": row}
        lines.append(f"{fn}（n={len(sub)}）: " + " | ".join(f"{e}:{c}" for e, c in zip(EXITS, cells)))
    return res


KEYS = {"大盤", "日K", "45MA方向", "量1.5倍", "KD未過熱", "乖離≤3%", "強於大盤", "非開盤第一根"}
for _f in FILTERS[1:]:
    assert set(_f.lstrip("+").split("+")) <= KEYS, _f


def main():
    C = cfg()
    t0 = time.time()
    cj = json.load(open("cross.json", encoding="utf-8"))
    syms = {sid: cj["sym"][sid] for sid in cj["stocks"] if sid in cj["sym"]}
    log("標的", len(syms))
    mkt = yahoo("%5ETWII", "1d", "2y")
    _, _, mctx = daily_ctx(mkt)
    out = {"30分K(60天)": {1: [], -1: []}, "60分K(2年)": {1: [], -1: []}}
    for n, (sid, sym) in enumerate(sorted(syms.items())):
        daily = yahoo(sym, "1d", "2y")
        time.sleep(C["sleep"])
        if len(daily) < 120:
            continue
        wk = weekly(daily, C["week_ma"])
        for tf, itv, rng in (("30分K(60天)", "30m", "60d"), ("60分K(2年)", "60m", "2y")):
            bars = yahoo(sym, itv, rng)
            time.sleep(C["sleep"])
            if len(bars) < C["slow"] + 20:
                continue
            for sd in (1, -1):
                ts = scan(bars, daily, wk, mctx, C, sd)
                for t in ts:
                    t["sid"] = sid
                out[tf][sd] += ts
        if n % 25 == 0:
            log("進度", n, round(time.time() - t0), "秒")

    lines, res = [], {}
    cut = (dt.date.today() - dt.timedelta(days=365)).isoformat()
    for tf in out:
        for sd, nm in ((1, "金叉→認購"), (-1, "死叉→認售")):
            for en in ENTRIES:
                tr = [t for t in out[tf][sd] if t["entry"] == en]
                fl = None if en == "交叉當根" else SHOW
                res[f"{tf} {nm} {en}"] = table(tr, f"{tf} {nm}［{en}］", lines, fl)
                if tf.startswith("60"):
                    res[f"{tf} {nm} {en} 前一年"] = table([t for t in tr if t["d"] < cut], f"{tf} {nm}［{en}］前一年", lines, SHOW)
                    res[f"{tf} {nm} {en} 近一年"] = table([t for t in tr if t["d"] >= cut], f"{tf} {nm}［{en}］近一年", lines, SHOW)
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    json.dump({"updated": now, "results": res}, open("track/cross_lab.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open("cross_lab.txt", "w", encoding="utf-8").write(f"更新 {now}\n" + "\n".join(lines))
    log("完成", round(time.time() - t0), "秒")


if __name__ == "__main__":
    main()
