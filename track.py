#!/usr/bin/env python3
# 成效紀錄：每天把選股結果存下來，之後自動算 N 個交易日後的報酬，看條件到底有沒有用。
# 每天記錄「整個股票池」每一檔的每個條件（不只選中的），之後任何條件組合都能事後驗證。
# 只用標準函式庫；讀 data.json 與 rules.json，寫 track/picks.csv 與 track/perf.json。
# 不需要任何金鑰。
import csv, json, os, statistics as st, datetime as dt

ROOT = os.path.dirname(os.path.abspath(__file__))
P_DATA = os.path.join(ROOT, "data.json")
P_RULES = os.path.join(ROOT, "rules.json")
P_PICKS = os.path.join(ROOT, "track", "picks.csv")
P_PERF = os.path.join(ROOT, "track", "perf.json")
FIELDS = ["date", "code", "name", "pass", "score", "nkeys", "close", "hits", "nodata", "modes"]
NAMES = {"c1": "量縮", "c2": "位階", "c5": "營收", "c11": "頻寬", "c12": "借券", "c13": "月線", "c3": "未失敗",
         "d7": "回檔紅K", "d14": "新高", "d15": "投本比", "grp": "族群", "hmm": "風險", "dtx": "當沖"}


def load(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def val(s, k, R):
    """跟 screener.html 的 val() 同一套判斷：True 命中、False 不符、None 沒資料"""
    q = s.get("sc")
    if not q:
        return None
    if k == "grp":
        return (q["grp"]["avg"] > 0) if q.get("grp") else None
    if k == "dtx":
        d = s.get("dt") or []
        if not d:
            return None
        last = d[-5:]
        return sum(x[1] for x in last) / len(last) <= R["screener"].get("dtx_max_pct", 40)
    if k == "c11" and q.get("bwr") is not None:   # 頻寬門檻可在 rules.json 調整
        return q["bwr"] <= R["screener"].get("bw_mult", 1.05) + 1e-9
    if k == "hmm":
        h = s.get("hmm")
        return (not (h["now_i"] == 2 and h["mu"][2] < 0)) if h else None
    return q.get(k)


def screen(D, R):
    """回傳股票池每一檔：是否通過全部必要條件、加分命中數、所有條件中哪些命中、哪些沒資料"""
    modes = R["screener"]["modes"]
    keys = [k for k, m in modes.items() if m != "off"]
    allk = list(modes)  # 記錄時連「忽略」的條件也記，之後才能驗證要不要打開
    rows = []
    for code, s in D["stocks"].items():
        if not s.get("sc") or not s.get("d"):
            continue
        v = {k: val(s, k, R) for k in allk}
        ok = all(v[k] is True for k in keys if modes[k] == "must")
        sc = sum(1 for k in keys if v[k] is True)
        rows.append({"code": code, "name": s.get("name", ""), "pass": int(ok), "score": sc, "nkeys": len(keys),
                     "close": s["d"][-1][4], "date": s["d"][-1][0],
                     "hits": "|".join(k for k in allk if v[k] is True),
                     "nodata": "|".join(k for k in allk if v[k] is None)})
    rows.sort(key=lambda r: (-r["pass"], -r["score"], r["code"]))
    return rows, keys


def log_today(D, R):
    rows, keys = screen(D, R)
    # 以全市場最新交易日為今天；資料停在更早日期的股票（停牌、資料未更新）不記錄
    asof = max(s["d"][-1][0] for s in D["stocks"].values() if s.get("d"))
    rows = [r for r in rows if r["date"] == asof]
    modes = ",".join(f"{k}:{R['screener']['modes'][k][0]}" for k in keys)  # 例 c2:m,c1:b
    old = []
    if os.path.exists(P_PICKS):
        with open(P_PICKS, encoding="utf-8") as f:
            old = [r for r in csv.DictReader(f) if r["date"] != asof]  # 同一天重跑就覆蓋
    os.makedirs(os.path.dirname(P_PICKS), exist_ok=True)
    with open(P_PICKS, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in old:
            w.writerow({k: r.get(k, "") for k in FIELDS})
        for r in rows:
            w.writerow({**{k: r[k] for k in FIELDS if k in r}, "modes": modes})
    return asof, len(rows)


def series(D):
    """每檔股票：日期→(位置, 收盤)"""
    out = {}
    for c, s in D["stocks"].items():
        d = s.get("d") or []
        out[c] = ({r[0]: i for i, r in enumerate(d)}, [r[4] for r in d], [r[0] for r in d])
    return out


def fwd(S, code, date, n):
    """date 收盤買進、n 個交易日後收盤的報酬 %；資料不夠回傳 None"""
    if code not in S or date not in S[code][0]:
        return None
    i = S[code][0][date]; cl = S[code][1]
    if i + n >= len(cl) or not cl[i]:
        return None
    return (cl[i + n] / cl[i] - 1) * 100


def bench(S, date, n, cache={}):
    """同一天整個股票池的平均 n 日報酬（基準）"""
    k = (date, n)
    if k not in cache:
        v = [x for x in (fwd(S, c, date, n) for c in S) if x is not None]
        cache[k] = st.mean(v) if len(v) >= 10 else None
    return cache[k]


def summ(xs, bs=None):
    xs = [x for x in xs if x is not None]
    if not xs:
        return {"n": 0}
    o = {"n": len(xs), "win": round(sum(x > 0 for x in xs) / len(xs) * 100, 1),
         "avg": round(st.mean(xs), 2), "med": round(st.median(xs), 2)}
    if bs:
        ex = [a - b for a, b in bs if a is not None and b is not None]
        if ex:
            o["excess"] = round(st.mean(ex), 2)
            o["beat"] = round(sum(e > 0 for e in ex) / len(ex) * 100, 1)
    return o


def evaluate(D, R):
    if not os.path.exists(P_PICKS):
        return {}
    with open(P_PICKS, encoding="utf-8") as f:
        pool = list(csv.DictReader(f))
    picks = [p for p in pool if p.get("pass") == "1"]  # 通過全部必要條件＝當天選股結果
    S = series(D)
    H = R["track"]["horizons"]; E = R["efficiency"]; minN = R["track"].get("min_samples", 20)
    res = {"generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "days_logged": len({p["date"] for p in pool}),
           "picks_logged": len(picks), "pool_rows": len(pool), "first_date": min((p["date"] for p in pool), default=None),
           "min_samples": minN, "horizons": {}, "efficiency": {}, "by_score": {}, "by_condition": {},
           "note": "選股結果＝通過全部必要條件的股票；條件分析用整個股票池。報酬以收盤價計、未扣手續費與稅、未還原權息；基準＝同一天股票池全部股票的平均報酬；樣本少於 min_samples 的結果只供參考。"}
    for n in H:
        rs = [(fwd(S, p["code"], p["date"], n), bench(S, p["date"], n)) for p in picks]
        res["horizons"][str(n)] = summ([a for a, _ in rs], rs)
        # 依命中數分組
        g = {}
        for p, r in zip(picks, rs):
            g.setdefault(p["score"], []).append(r)
        res["by_score"][str(n)] = {k: summ([a for a, _ in v], v) for k, v in sorted(g.items(), key=lambda x: -int(x[0]))}
        # 依各條件（用整個股票池）：命中 vs 沒命中，看每個條件單獨有沒有區分力
        rp = [(fwd(S, p["code"], p["date"], n), bench(S, p["date"], n)) for p in pool]
        bc = {}
        for k in R["screener"]["modes"]:
            yes = [r for p, r in zip(pool, rp) if k in p["hits"].split("|")]
            no = [r for p, r in zip(pool, rp) if k not in p["hits"].split("|") and k not in p["nodata"].split("|")]
            bc[k] = {"name": NAMES.get(k, k), "mode": R["screener"]["modes"][k],
                     "hit": summ([a for a, _ in yes], yes), "miss": summ([a for a, _ in no], no)}
        res["by_condition"][str(n)] = bc
    # 二日效率準則（以現股估算，嚴格版）：第 days 日漲幅 < min_gain_pct 就出場，否則抱到 n 日
    d2 = E["days"]; g = E["min_gain_pct"]
    for n in H:
        hold, rule, cut = [], [], 0
        for p in picks:
            a, b = fwd(S, p["code"], p["date"], d2), fwd(S, p["code"], p["date"], n)
            if a is None or b is None:
                continue
            hold.append(b)
            if a < g:
                rule.append(a); cut += 1
            else:
                rule.append(b)
        res["efficiency"][str(n)] = {"hold": summ(hold), "rule": summ(rule), "cut_pct": round(cut / len(hold) * 100, 1) if hold else None,
                                      "note": f"照準則：第{d2}日現股漲幅未達{g}%就出場；不照：抱滿{n}日。以現股報酬估算，權證實際損益還要乘上槓桿並扣時間價值。寬限版需要 30分K 歷史，之後再補。"}
    return res


def main():
    D = load(P_DATA); R = load(P_RULES)
    if not D or not R:
        raise SystemExit("找不到 data.json 或 rules.json")
    asof, n = log_today(D, R)
    perf = evaluate(D, R)
    perf["last_log"] = {"date": asof, "count": n}
    with open(P_PERF, "w", encoding="utf-8") as f:
        json.dump(perf, f, ensure_ascii=False, indent=1)
    print(f"記錄 {asof} 股票池 {n} 檔；累計 {perf.get('days_logged')} 天、{perf.get('picks_logged')} 筆")
    for k, v in perf.get("horizons", {}).items():
        print(f"  {k} 日：{v}")


if __name__ == "__main__":
    main()
