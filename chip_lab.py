# -*- coding: utf-8 -*-
"""籌碼濾網實驗（研究用，不發訊號）。只用標準函式庫，不需要任何金鑰。
資料：track/inst/（個股外資、投信買賣超，約一年）＋ Yahoo 60分K／日K ＋ 期交所外資台指期未平倉。
一、交叉訊號（60分K 12/45）× 籌碼條件：被標記的比例（＝擋掉會少掉的機會）、標記與未標記的勝率差
二、出場用法：持有中出現「反向籌碼」就提早出場 vs 照常持有
三、外資台指期淨空單變化 vs 加權指數之後的漲跌
籌碼一律用「訊號日前一個交易日（含）以前」已公布的資料，避免偷看。報酬為現股漲跌（空方已反向）。
輸出 track/chip_lab.json、chip_lab.txt"""
import json, os, glob, time, datetime as dt
from cross import yahoo, weekly, day, cfg, log
from cross_lab import scan, daily_ctx, stats
from intraday_lab import day_series

EXITS = ["抱2天", "抱3天", "抱5天", "二日效率+移動停利5%"]


def load_inst():
    D = {}
    for p in sorted(glob.glob(os.path.join("track", "inst", "*.json"))):
        D.update(json.load(open(p, encoding="utf-8")))
    return D


def feats(sid, d, side, inst_days, inst, dly):
    """訊號日 d 之前的籌碼特徵（side＝1 多、-1 空；「逆向」＝法人方向跟交易方向相反）"""
    prev = [x for x in inst_days if x < d][-5:]
    if len(prev) < 5:
        return None
    rows = [inst[x]["s"].get(sid) for x in prev]
    if any(r is None for r in rows):
        return None
    f = [r[0] for r in rows]
    t = [r[1] for r in rows]
    ft = [a + b for a, b in zip(f, t)]
    # 價格：前 2 個交易日的漲跌（用日K收盤，日期 < d）
    dd = [(k, c, v) for k, c, v in dly if k < d]
    if len(dd) < 21:
        return None
    ret2 = (dd[-1][1] / dd[-3][1] - 1) * 100 * side
    vol5 = sum(v for _, _, v in dd[-5:]) / 1000 or 1
    s5 = sum(ft) * side
    return {
        "價順法人逆2日（出貨／吃貨）": ret2 > 0 and ft[-1] * side < 0 and ft[-2] * side < 0,
        "外資逆向連2日": f[-1] * side < 0 and f[-2] * side < 0,
        "外資逆向連3日": all(x * side < 0 for x in f[-3:]),
        "外資＋投信5日逆向": s5 < 0,
        "外資＋投信5日逆向且≥5日量5%": s5 < 0 and abs(s5) >= 0.05 * vol5,
        "外資＋投信5日順向（確認）": s5 > 0,
        "外資順向連3日（確認）": all(x * side > 0 for x in f[-3:]),
        "投信順向連2日（確認）": t[-1] * side > 0 and t[-2] * side > 0,
        "_ft": ft, "_ret2": ret2,
    }


FLAGS = ["價順法人逆2日（出貨／吃貨）", "外資逆向連2日", "外資逆向連3日", "外資＋投信5日逆向", "外資＋投信5日逆向且≥5日量5%",
         "外資＋投信5日順向（確認）", "外資順向連3日（確認）", "投信順向連2日（確認）"]


def exit_test(t, sid, side, dates, dclose, inst, dly_map):
    """持有中（第 0～2 天收盤後）出現「價順法人逆」或「法人當天逆向且 ≥ 當日量 10%」→ 隔天收盤出場；否則抱 5 天"""
    d = t["d"]
    if d not in dates:
        return None
    j = dates.index(d)
    if j + 5 >= len(dates):
        return None
    px = t["px"]
    hold = (dclose[j + 5] / px - 1) * 100 * side
    for k in range(0, 3):
        day_k = dates[j + k].isoformat() if hasattr(dates[j + k], "isoformat") else dates[j + k]
        row = inst.get(day_k, {}).get("s", {}).get(sid)
        if not row:
            continue
        net = (row[0] + row[1]) * side
        vol = dly_map.get(day_k, 0) / 1000
        move = (dclose[j + k] / (dclose[j + k - 1] if j + k - 1 >= 0 else px) - 1) * 100 * side
        if net < 0 and (move > 0 or (vol and abs(net) >= 0.10 * vol)):
            ex = (dclose[j + k + 1] / px - 1) * 100 * side
            return hold, ex, True
    return hold, hold, False


def market_events(mkt):
    """加權日K：每天收盤後是否出現「轉弱」「轉強」事件（月線、狀態改變、單日 ±1.5%）"""
    c = [x[4] for x in mkt]
    ds = [day(x[0]).isoformat() for x in mkt]
    ev = {}
    def st(i):
        if i < 21:
            return 0
        ma, mp = sum(c[i - 19:i + 1]) / 20, sum(c[i - 20:i]) / 20
        return 1 if (c[i] > ma and ma > mp) else -1 if (c[i] < ma and ma < mp) else 0
    for i in range(22, len(c)):
        ma, mp = sum(c[i - 19:i + 1]) / 20, sum(c[i - 20:i]) / 20
        chg = (c[i] / c[i - 1] - 1) * 100
        dn = (c[i - 1] >= mp and c[i] < ma) or st(i) < st(i - 1) or chg <= -1.5
        up = (c[i - 1] <= mp and c[i] > ma) or st(i) > st(i - 1) or chg >= 1.5
        ev[ds[i]] = (-1 if dn and not up else 1 if up and not dn else 0)
    return ev


def defense(t, side, dates, dclose, mev, hold_days=5, cut=1.0):
    """持有期間大盤出現跟部位相反的轉折 → 當天收盤減碼 cut（1＝全出、0.5＝減一半）；否則抱 hold_days 天"""
    d = t["d"]
    if d not in dates:
        return None
    j = dates.index(d)
    if j + hold_days >= len(dates):
        return None
    px = t["px"]
    hold = (dclose[j + hold_days] / px - 1) * 100 * side
    for k in range(0, hold_days):
        e = mev.get(dates[j + k], 0)
        if e == -side:
            early = (dclose[j + k] / px - 1) * 100 * side
            return hold, cut * early + (1 - cut) * hold, True
    return hold, hold, False


def table(trades, title, lines, res):
    lines.append(f"\n===== {title} =====")
    out = {}
    for side, nm in ((1, "金叉→認購"), (-1, "死叉→認售")):
        T = [t for t in trades if t["side"] == side and t["f"]]
        if not T:
            continue
        def row(name, sub):
            cells, o = [], {"n": len(sub)}
            for e in EXITS:
                st = stats([t["r"][e] for t in sub if e in t["r"]])
                o[e] = st
                cells.append(f"{st['win']:.0f}%/{st['avg']:+.1f}" if st else "-")
            out[f"{nm}｜{name}"] = o
            lines.append(f"{nm}｜{name:28} n={len(sub):5} | " + " | ".join(f"{e}:{c}" for e, c in zip(EXITS, cells)))
        row("全部", T)
        for fl in FLAGS:
            a = [t for t in T if t["f"][fl]]
            b = [t for t in T if not t["f"][fl]]
            lines.append(f"  └ {fl}：標記 {len(a)} 筆（佔 {len(a) / len(T) * 100:.0f}%）")
            row(f"有：{fl}", a)
            row(f"沒有：{fl}", b)
    res[title] = out


def main():
    C = cfg()
    t0 = time.time()
    inst = load_inst()
    inst_days = sorted(inst)
    log("法人資料天數", len(inst_days), inst_days[:1], inst_days[-1:])
    if len(inst_days) < 60:
        raise SystemExit("法人歷史不足，請先跑 inst.py backfill")
    first = inst_days[0]
    cj = json.load(open("cross.json", encoding="utf-8"))
    syms = {sid: cj["sym"][sid] for sid in cj["stocks"] if sid in cj["sym"]}
    mkt = yahoo("%5ETWII", "1d", "2y")
    _, _, mctx = daily_ctx(mkt)
    TR = {"A": [], "W": []}
    exits = {1: [], -1: []}
    mev = market_events(mkt)
    DEF = {(s_, c_): [] for s_ in (1, -1) for c_ in (1.0, 0.5)}
    for n, (sid, sym) in enumerate(sorted(syms.items())):
        daily = yahoo(sym, "1d", "2y")
        time.sleep(C["sleep"])
        bars = yahoo(sym, "60m", "2y")
        time.sleep(C["sleep"])
        if len(daily) < 120 or len(bars) < 200:
            continue
        wk = weekly(daily, C["week_ma"])
        dly = [(day(x[0]).isoformat(), x[4], x[5]) for x in daily]
        dly_map = {k: v for k, _, v in dly}
        dates, dclose = day_series(bars)
        dates_s = [x.isoformat() for x in dates]
        for side in (1, -1):
            for t in scan(bars, daily, wk, mctx, C, side):
                if t["entry"] != "交叉當根" or t["d"] < first:
                    continue
                f = feats(sid, t["d"], side, inst_days, inst, dly)
                if f is None:
                    continue
                tt = {"sid": sid, "d": t["d"], "side": side, "r": t["r"], "f": f, "px": t["px"]}
                TR["W"].append(tt)
                c = t["cond"]
                ok = c["大盤"] and c["日K"] and (side == 1 or c["45MA方向"])
                if ok:
                    TR["A"].append(tt)
                e = exit_test(tt, sid, side, dates_s, dclose, inst, dly_map)
                if e:
                    exits[side].append(e)
                for cut in (1.0, 0.5):
                    r_ = defense(tt, side, dates_s, dclose, mev, 5, cut)
                    if r_:
                        DEF[(side, cut)].append(r_)
        if n % 25 == 0:
            log("進度", n, round(time.time() - t0), "秒")

    lines = ["格式：勝率 / 平均報酬（現股，認售已反向）。籌碼用訊號日前一交易日以前的資料。期間：" + first + " 起"]
    res = {}
    mid = inst_days[len(inst_days) // 2]
    table(TR["A"], "目前規則（週K＋大盤＋日K，認售另加45MA方向）", lines, res)
    table(TR["W"], "只看週K（樣本較多）", lines, res)
    table([t for t in TR["W"] if t["d"] < mid], f"只看週K：前半段（{mid} 以前）", lines, res)
    table([t for t in TR["W"] if t["d"] >= mid], f"只看週K：後半段（{mid} 起）", lines, res)

    lines.append("\n===== 出場用法：持有中出現反向籌碼就隔天出場 vs 抱 5 天 =====")
    for side, nm in ((1, "認購"), (-1, "認售")):
        E = exits[side]
        if not E:
            continue
        trig = [e for e in E if e[2]]
        h = stats([e[0] for e in E])
        x = stats([e[1] for e in E])
        ht = stats([e[0] for e in trig])
        xt = stats([e[1] for e in trig])
        res.setdefault("出場", {})[nm] = {"全部抱5天": h, "全部用出場規則": x, "觸發者抱5天": ht, "觸發者提早出": xt, "觸發比例": round(len(trig) / len(E) * 100, 1)}
        lines.append(f"{nm}：{len(E)} 筆，觸發 {len(trig)} 筆（{len(trig) / len(E) * 100:.0f}%）")
        lines.append(f"  全部抱5天 {h['win']:.0f}%/{h['avg']:+.2f}　全部用出場規則 {x['win']:.0f}%/{x['avg']:+.2f}")
        if ht and xt:
            lines.append(f"  只看觸發的：抱5天 {ht['win']:.0f}%/{ht['avg']:+.2f}　提早出 {xt['win']:.0f}%/{xt['avg']:+.2f}")

    # 二之二、大盤轉折防守
    lines.append("\n===== 大盤轉折防守：持有中大盤出現反向轉折（跌破/站上月線、狀態改變、單日 ±1.5%）就當天收盤減碼 vs 抱 5 天 =====")
    for side, nm in ((1, "認購"), (-1, "認售")):
        for cut, cn in ((1.0, "全部出場"), (0.5, "減碼一半")):
            E = DEF[(side, cut)]
            if not E:
                continue
            trig = [e for e in E if e[2]]
            h, x = stats([e[0] for e in E]), stats([e[1] for e in E])
            ht, xt = stats([e[0] for e in trig]), stats([e[1] for e in trig])
            worst_h = sorted(e[0] for e in E)[:max(1, len(E) // 10)]
            worst_x = sorted(e[1] for e in E)[:max(1, len(E) // 10)]
            res.setdefault("大盤防守", {})[f"{nm}｜{cn}"] = {"n": len(E), "觸發%": round(len(trig) / len(E) * 100, 1), "抱5天": h, "防守": x,
                                                         "觸發者抱": ht, "觸發者防守": xt}
            lines.append(f"{nm}｜{cn}：{len(E)} 筆，持有中遇到反向轉折 {len(trig)} 筆（{len(trig) / len(E) * 100:.0f}%）")
            lines.append(f"  全部：抱5天 {h['win']:.0f}%/{h['avg']:+.2f}　用防守 {x['win']:.0f}%/{x['avg']:+.2f}")
            if ht and xt:
                lines.append(f"  只看遇到轉折的：抱5天 {ht['win']:.0f}%/{ht['avg']:+.2f}　防守 {xt['win']:.0f}%/{xt['avg']:+.2f}")
            lines.append(f"  最差 10% 交易平均：抱5天 {sum(worst_h) / len(worst_h):+.2f}%　防守 {sum(worst_x) / len(worst_x):+.2f}%")

    # 三、外資台指期
    lines.append("\n===== 外資台指期淨未平倉（口）變化 vs 加權指數之後漲跌 =====")
    try:
        from inst import taifex_foreign
        fx = taifex_foreign(dt.date.fromisoformat(first) - dt.timedelta(days=10), dt.date.today())
        idx = [(day(x[0]).isoformat(), x[4]) for x in mkt]
        ic = {k: v for k, v in idx}
        ik = [k for k, _ in idx]
        R = []
        for k in sorted(fx):
            if k not in ic:
                continue
            i = ik.index(k)
            prevs = [x for x in sorted(fx) if x < k]
            if len(prevs) < 5 or i + 5 >= len(ik) or i < 5:
                continue
            d1 = fx[k] - fx[prevs[-1]]
            d5 = fx[k] - fx[prevs[-5]]
            sp = [inst[x]["sum"][0] for x in inst_days if x <= k][-5:]
            R.append({"d": k, "d1": d1, "d5": d5, "lvl": fx[k], "past5": (ic[k] / idx[i - 5][1] - 1) * 100,
                      "n1": (idx[i + 1][1] / ic[k] - 1) * 100, "n5": (idx[i + 5][1] / ic[k] - 1) * 100,
                      "spot5": sum(sp) if len(sp) == 5 else None})
        def grp(name, sub):
            if not sub:
                lines.append(f"{name:40} n=0")
                return
            a1 = stats([r["n1"] for r in sub])
            a5 = stats([r["n5"] for r in sub])
            res.setdefault("外資期貨", {})[name] = {"n": len(sub), "隔天": a1, "5天後": a5}
            lines.append(f"{name:40} n={len(sub):4} | 隔天上漲 {a1['win']:.0f}% 平均 {a1['avg']:+.2f}% | 5天後上漲 {a5['win']:.0f}% 平均 {a5['avg']:+.2f}%")
        srt = sorted(r["d5"] for r in R)
        lo, hi = srt[len(srt) // 3], srt[2 * len(srt) // 3]
        grp("全部交易日（對照）", R)
        grp(f"5日淨空單大增（淨額變化 ≤ {lo:,.0f} 口）", [r for r in R if r["d5"] <= lo])
        grp(f"5日淨空單大減（淨額變化 ≥ {hi:,.0f} 口）", [r for r in R if r["d5"] >= hi])
        grp("空單大增＋前5日大盤上漲（你問的情況）", [r for r in R if r["d5"] <= lo and r["past5"] > 0])
        grp("空單大增＋前5日大盤下跌", [r for r in R if r["d5"] <= lo and r["past5"] <= 0])
        grp("空單大增＋外資現貨5日買超（像避險）", [r for r in R if r["d5"] <= lo and r["spot5"] is not None and r["spot5"] > 0])
        grp("空單大增＋外資現貨5日賣超（像真看空）", [r for r in R if r["d5"] <= lo and r["spot5"] is not None and r["spot5"] < 0])
        grp("隔日淨空單增加 > 3,000 口", [r for r in R if r["d1"] < -3000])
    except Exception as e:
        lines.append(f"外資期貨測試失敗：{e}")

    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    json.dump({"updated": now, "results": res}, open("track/chip_lab.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open("chip_lab.txt", "w", encoding="utf-8").write(f"更新 {now}\n" + "\n".join(lines))
    log("完成", round(time.time() - t0), "秒")


if __name__ == "__main__":
    main()
