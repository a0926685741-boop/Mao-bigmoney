# -*- coding: utf-8 -*-
"""30分K 12MA／45MA 金叉死叉：掃描＋回測。只用標準函式庫，不需要任何金鑰。
標的池：warrants.json 裡有發行認購或認售的股票，且 20 日均量 > rules.json cross.min_avg_vol（張）。
週K 濾網：週收盤 > 週MA(n) 且週MA 上揚 → 只做多（金叉買認購）；相反 → 只做空（死叉買認售）；其他 → 盤整不做。
輸出：
  cross.json            今天的狀態（每檔的均線、交叉價、距離、預警/確認），給盤前簡報與盤中程式用
  track/cross_bt.json   回測統計
  cross_log.txt         執行紀錄
資料來源 Yahoo（30 分K 最多 60 天），屬估計值，僅供參考。"""
import json, os, sys, time, datetime as dt, urllib.request

UA = {"User-Agent": "Mozilla/5.0"}
TZ = dt.timezone(dt.timedelta(hours=8))
LOG = []

DEFAULT = {
    "fast": 12, "slow": 45,
    "min_avg_vol": 3000, "avg_vol_days": 20,
    "week_ma": 20,
    "warn_gap_pct": 1.0, "warn_shrink_bars": 3,
    "vol_mult": 1.5, "vol_avg_bars": 20,
    "horizons": [2, 5, 20], "eff_days": 2, "eff_min_pct": 2.0,
    "warn_hit_bars": 3,
    "sleep": 0.4,
    "filter_market": True, "filter_daily": True, "day_ma": 20,
    "filter_slope_call": False, "filter_slope_put": True, "filter_vol": False,
}


def daily_trend(daily, n=20):
    """日K 趨勢：收盤 > MA(n) 且 MA 上揚＝1，相反＝-1，其他 0。
    回傳 (每個日期 → 前一交易日的趨勢（回測用，避免偷看）, 最新一根的趨勢（即時用）)"""
    c = [x[4] for x in daily]
    m = sma(c, n)
    tr = []
    for i in range(len(c)):
        t = 0
        if i >= 1 and m[i] is not None and m[i - 1] is not None:
            if c[i] > m[i] and m[i] > m[i - 1]:
                t = 1
            elif c[i] < m[i] and m[i] < m[i - 1]:
                t = -1
        tr.append(t)
    prev = {day(daily[i][0]): tr[i - 1] for i in range(1, len(daily))}
    return prev, (tr[-1] if tr else 0)


def side_ok(side, wk, mkt, dly, slope_ok, C, need_slope=True):
    """多空方向是否所有濾網都同意"""
    if wk != side:
        return False
    if C.get("filter_market") and mkt != side:
        return False
    if C.get("filter_daily") and dly != side:
        return False
    if need_slope and C.get("filter_slope_call" if side == 1 else "filter_slope_put") and not slope_ok:
        return False
    return True


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOG.append(s)


def cfg():
    c = dict(DEFAULT)
    try:
        c.update({k: v for k, v in json.load(open("rules.json", encoding="utf-8")).get("cross", {}).items() if not k.startswith("_")})
    except Exception as e:
        log("rules.json cross 讀取失敗，用預設值", e)
    return c


def yahoo(sym, interval, rng):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval={interval}&range={rng}"
    for k in range(3):
        try:
            r = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read())
            res = r["chart"]["result"]
            if not res:
                return []
            res = res[0]
            q = res["indicators"]["quote"][0]
            out = []
            for i, t in enumerate(res.get("timestamp") or []):
                o, h, l, c, v = q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]
                if c is None or o is None:
                    continue
                out.append((t, o, h, l, c, v or 0))
            return out
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return []
            time.sleep(2 * (k + 1))
        except Exception:
            time.sleep(2 * (k + 1))
    return []


def day(t):
    return dt.datetime.fromtimestamp(t, TZ).date()


def stamp(t):
    return dt.datetime.fromtimestamp(t, TZ).strftime("%m-%d %H:%M")


# ---------- 計算 ----------
def sma(c, n):
    """回傳與 c 等長的均線，前面不足 n 根為 None"""
    out, s = [None] * len(c), 0.0
    for i, x in enumerate(c):
        s += x
        if i >= n:
            s -= c[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def cross_price(c, fast, slow):
    """下一根收在多少，fast MA 會剛好等於 slow MA"""
    if len(c) < slow - 1:
        return None
    sf, ss = sum(c[-(fast - 1):]), sum(c[-(slow - 1):])
    return (fast * ss - slow * sf) / (slow - fast)


def weekly(daily, n):
    """日K → 週K；回傳 [(週一日期, 週收盤, 週MA, 趨勢)]，趨勢 1 多 / -1 空 / 0 盤整"""
    wk = []
    for t, o, h, l, c, v in daily:
        d = day(t)
        mon = d - dt.timedelta(days=d.weekday())
        if wk and wk[-1][0] == mon:
            wk[-1][1] = c
        else:
            wk.append([mon, c])
    cl = [w[1] for w in wk]
    ma = sma(cl, n)
    out = []
    for i, (mon, c) in enumerate(wk):
        tr = 0
        if i >= 1 and ma[i] is not None and ma[i - 1] is not None:
            if c > ma[i] and ma[i] > ma[i - 1]:
                tr = 1
            elif c < ma[i] and ma[i] < ma[i - 1]:
                tr = -1
        out.append((mon, c, ma[i], tr))
    return out


def trend_before(wk, d):
    """訊號日 d 之前「已收完」的最後一週趨勢（避免偷看未來）"""
    mon = d - dt.timedelta(days=d.weekday())
    tr = 0
    for w in wk:
        if w[0] < mon:
            tr = w[3]
        else:
            break
    return tr


def events(bars, C):
    """找出所有交叉與預警事件"""
    c = [b[4] for b in bars]
    v = [b[5] for b in bars]
    f, s = sma(c, C["fast"]), sma(c, C["slow"])
    ev, warns = [], []
    nb = C["warn_shrink_bars"]
    for i in range(1, len(bars)):
        if s[i] is None or s[i - 1] is None or f[i - 1] is None:
            continue
        d0, d1 = f[i - 1] - s[i - 1], f[i] - s[i]
        side = 1 if (d0 <= 0 < d1) else -1 if (d0 >= 0 > d1) else 0
        if side:
            va = sum(v[max(0, i - C["vol_avg_bars"]):i]) / max(1, min(C["vol_avg_bars"], i))
            ev.append({"i": i, "side": side, "px": c[i],
                       "slope_ok": (s[i] > s[i - 1]) if side == 1 else (s[i] < s[i - 1]),
                       "vol_ok": va > 0 and v[i] >= C["vol_mult"] * va})
        # 預警：尚未交叉、距交叉價 ≤ gap、差距連續縮小
        if i >= nb and all(s[i - k] is not None and f[i - k] is not None for k in range(nb + 1)):
            gaps = [abs(f[i - k] - s[i - k]) for k in range(nb + 1)]
            if all(gaps[k] < gaps[k + 1] for k in range(nb)):
                p = cross_price(c[:i + 1], C["fast"], C["slow"])
                if p and p > 0 and abs(p / c[i] - 1) * 100 <= C["warn_gap_pct"]:
                    wside = 1 if d1 < 0 else -1
                    # 避免同一段連續重複預警
                    if not warns or warns[-1]["i"] < i - nb or warns[-1]["side"] != wside:
                        warns.append({"i": i, "side": wside})
    return ev, warns, f, s


def state_now(bars, wk, C, mkt=0, dly=0):
    c = [b[4] for b in bars]
    ev, warns, f, s = events(bars, C)
    i = len(bars) - 1
    p = cross_price(c, C["fast"], C["slow"])
    if p is not None and p <= 0:
        p = None
    tr = wk[-1][3] if wk else 0
    st = {"last": round(c[i], 2), "asof": stamp(bars[i][0]), "m12": round(f[i], 2), "m45": round(s[i], 2),
          "above": f[i] > s[i], "m45_up": s[i] > s[i - 1], "cross_px": round(p, 2) if p else None,
          "gap_pct": round((p / c[i] - 1) * 100, 2) if p else None, "wk": tr,
          "ded": round(c[-C["slow"]], 2), "mkt": mkt, "day": dly, "signal": None, "aligned": False}
    if ev and ev[-1]["i"] == i:
        e = ev[-1]
        st["signal"] = "金叉" if e["side"] == 1 else "死叉"
        st["aligned"] = side_ok(e["side"], tr, mkt, dly, e["slope_ok"], C) and not (C.get("filter_vol") and not e["vol_ok"])
    elif warns and warns[-1]["i"] == i:
        sd = warns[-1]["side"]
        st["signal"] = "快金叉" if sd == 1 else "快死叉"
        st["aligned"] = side_ok(sd, tr, mkt, dly, True, C, need_slope=False)
    return st


# ---------- 回測 ----------
def backtest_one(bars, daily, wk, C, mprev=None):
    """回傳每個交叉事件的結果"""
    ev, warns, f, s = events(bars, C)
    sprev, _ = daily_trend(daily, C["day_ma"])
    mprev = mprev or {}
    dclose = []
    for b in bars:  # 出場價用同一份分K 的每日最後一根（日K 有還原、分K 沒有，不能混用）
        d = day(b[0])
        if dclose and dclose[-1][0] == d:
            dclose[-1] = (d, b[4])
        else:
            dclose.append((d, b[4]))
    dates = [d for d, _ in dclose]
    bad = [k for k in range(1, len(dclose)) if abs(dclose[k][1] / dclose[k - 1][1] - 1) > 0.105]
    rows = []
    for k, e in enumerate(ev):
        t = bars[e["i"]][0]
        d = day(t)
        if d not in dates:
            continue
        j = dates.index(d)
        if any(j - 1 <= k <= j + 21 for k in bad):
            continue
        r = {"side": e["side"], "wk": trend_before(wk, d), "slope_ok": e["slope_ok"], "vol_ok": e["vol_ok"], "date": d.isoformat(),
             "mkt": mprev.get(d, 0), "day": sprev.get(d, 0)}
        for h in C["horizons"]:
            if j + h < len(dclose):
                r[f"r{h}"] = round((dclose[j + h][1] / e["px"] - 1) * 100 * e["side"], 2)
        # 二日效率：2 個交易日內任一天收盤順向 ≥ eff_min_pct
        ed = C["eff_days"]
        if j + ed < len(dclose):
            r["eff"] = any((dclose[j + m][1] / e["px"] - 1) * 100 * e["side"] >= C["eff_min_pct"] for m in range(1, ed + 1))
        # 反向交叉出場
        if k + 1 < len(ev):
            r["rx"] = round((bars[ev[k + 1]["i"]][4] / e["px"] - 1) * 100 * e["side"], 2)
            r["rx_bars"] = ev[k + 1]["i"] - e["i"]
        rows.append(r)
    # 預警命中：預警後 N 根內真的交叉
    hit = 0
    evi = [(e["i"], e["side"]) for e in ev]
    usable = [w for w in warns if w["i"] + C["warn_hit_bars"] < len(bars)]
    for w in usable:
        if any(w["i"] < i <= w["i"] + C["warn_hit_bars"] and sd == w["side"] for i, sd in evi):
            hit += 1
    return rows, len(usable), hit


def summarize(rows, C):
    def stat(rs):
        o = {"n": len(rs)}
        for key in [f"r{h}" for h in C["horizons"]] + ["rx"]:
            xs = [r[key] for r in rs if key in r]
            if xs:
                o[key] = {"n": len(xs), "win": round(sum(x > 0 for x in xs) / len(xs) * 100, 1),
                          "avg": round(sum(xs) / len(xs), 2), "med": round(sorted(xs)[len(xs) // 2], 2)}
        es = [r["eff"] for r in rs if "eff" in r]
        if es:
            o["eff_pass"] = round(sum(es) / len(es) * 100, 1)
        return o

    groups = {}
    for side, nm in ((1, "金叉→認購"), (-1, "死叉→認售")):
        base = [r for r in rows if r["side"] == side]
        al = [r for r in base if r["wk"] == side]
        groups[nm] = {
            "全部交叉（不看週K）": stat(base),
            "配合週K": stat(al),
            "配合週K＋45MA方向": stat([r for r in al if r["slope_ok"]]),
            "配合週K＋量≥1.5倍": stat([r for r in al if r["vol_ok"]]),
            "配合週K＋45MA方向＋量": stat([r for r in al if r["slope_ok"] and r["vol_ok"]]),
            "配合週K＋大盤＋日K": stat([r for r in al if r["mkt"] == side and r["day"] == side]),
            "配合週K＋大盤＋日K＋45MA方向": stat([r for r in al if r["mkt"] == side and r["day"] == side and r["slope_ok"]]),
            "逆週K（對照）": stat([r for r in base if r["wk"] == -side]),
        }
    return groups


def sym_of(sid):
    for suf in (".TW", ".TWO"):
        d = yahoo(sid + suf, "1d", "1y")
        if len(d) > 60:
            return sid + suf, d
    return None, []


def main():
    C = cfg()
    t0 = time.time()
    w = json.load(open("warrants.json", encoding="utf-8"))
    under = w.get("u", {})
    log("權證標的數", len(under))
    sym_cache = {}
    try:
        sym_cache = json.load(open("cross.json", encoding="utf-8")).get("sym", {})
    except Exception:
        pass
    mdaily = yahoo("%5ETWII", "1d", "1y")
    mprev, mnow = daily_trend(mdaily, C["day_ma"])
    log("大盤趨勢", {1: "多", -1: "空", 0: "盤整"}[mnow])
    pool, out_stocks, all_rows = [], {}, []
    warn_n = warn_hit = 0
    need = C["min_avg_vol"] * 1000
    for sid, info in sorted(under.items()):
        if not (sid.isdigit() and len(sid) == 4):
            continue
        if sid in sym_cache:
            sym = sym_cache[sid]
            daily = yahoo(sym, "1d", "1y")
        else:
            sym, daily = sym_of(sid)
        time.sleep(C["sleep"])
        if not sym or len(daily) < C["avg_vol_days"] + 5:
            continue
        sym_cache[sid] = sym
        # 今天盤中若有未完成日K，排除最後一根不完整的量影響有限；直接用最近 N 日
        av = sum(x[5] for x in daily[-C["avg_vol_days"]:]) / C["avg_vol_days"]
        if av < need:
            continue
        bars = yahoo(sym, "30m", "60d")
        time.sleep(C["sleep"])
        if len(bars) < C["slow"] + 10:
            continue
        wk = weekly(daily, C["week_ma"])
        _, dnow = daily_trend(daily, C["day_ma"])
        st = state_now(bars, wk, C, mnow, dnow)
        st.update({"name": info[0], "avg_vol": round(av / 1000), "calls": info[4], "puts": info[5]})
        out_stocks[sid] = st
        rows, wn, wh = backtest_one(bars, daily, wk, C, mprev)
        for r in rows:
            r["sid"] = sid
        all_rows += rows
        warn_n += wn
        warn_hit += wh
        pool.append(sid)
    log("標的池（有權證、均量達標）", len(pool), "檔；耗時", round(time.time() - t0), "秒")

    now = dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
    trc = {1: "多", -1: "空", 0: "盤整"}
    summary = {
        "大盤": trc[mnow],
        "多頭週K": sum(1 for s in out_stocks.values() if s["wk"] == 1),
        "空頭週K": sum(1 for s in out_stocks.values() if s["wk"] == -1),
        "盤整週K": sum(1 for s in out_stocks.values() if s["wk"] == 0),
    }
    # 最接近交叉、且方向符合週K的清單（盤前看這個）
    near = []
    for sid, s in out_stocks.items():
        if s["gap_pct"] is None:
            continue
        want_gold = not s["above"] and side_ok(1, s["wk"], mnow, s["day"], True, C, need_slope=False)
        want_dead = s["above"] and side_ok(-1, s["wk"], mnow, s["day"], True, C, need_slope=False)
        if want_gold or want_dead:
            near.append([sid, s["name"], "金叉" if want_gold else "死叉", s["last"], s["cross_px"], s["gap_pct"]])
    near.sort(key=lambda x: abs(x[5]))
    json.dump({"updated": now, "cfg": {k: C[k] for k in ("fast", "slow", "min_avg_vol", "week_ma", "warn_gap_pct")},
               "summary": summary, "near": near[:30], "stocks": out_stocks, "sym": sym_cache,
               "trend_label": trc},
              open("cross.json", "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    os.makedirs("track", exist_ok=True)
    bt = {"updated": now, "pool": len(pool), "events": len(all_rows),
          "warn": {"n": warn_n, "hit": warn_hit, "hit_pct": round(warn_hit / warn_n * 100, 1) if warn_n else None,
                   "說明": f"預警後 {C['warn_hit_bars']} 根 30 分K 內真的交叉的比例"},
          "groups": summarize(all_rows, C),
          "說明": "報酬為現股漲跌幅（認售已反向計算，正數＝賺）；r2/r5/r20＝訊號後第 N 個交易日收盤；rx＝持有到反向交叉；eff_pass＝二日效率準則通過率。資料約 60 天，r20 樣本較少。"}
    json.dump(bt, open("track/cross_bt.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps(bt, ensure_ascii=False, indent=1))
    open("cross_log.txt", "w", encoding="utf-8").write("\n".join(LOG))


if __name__ == "__main__":
    main()
