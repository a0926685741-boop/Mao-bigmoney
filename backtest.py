#!/usr/bin/env python3
# 回測：用 data.json 裡每檔約兩年半的日K，把選股條件「倒回去每一天」重算，
# 看命中後 5、20 個交易日的報酬，不必等成效紀錄慢慢累積。
# 進場＝訊號隔天開盤價，出場＝第 N 個交易日收盤；基準＝同一天整個股票池的平均。
# 只用標準函式庫，不需要任何金鑰。寫 track/backtest.json。
#
# 限制（網頁上也會寫）：
# - 股票池是「現在」的名單，可能偏向近期表現好的股票（倖存者偏差）。
# - 營收（c5）、借券（c12）、族群（grp）、風險（hmm）沒有歷史資料，回測不算；投本比（d15）只有約半年資料。
# - 價格未還原除權息，除息日附近會有小誤差。
import json, os, statistics as st, datetime as dt
from build_data import screen

ROOT = os.path.dirname(os.path.abspath(__file__))
H = (5, 20)
KEYS = ["c1", "c2", "c11", "c13", "c3", "d7", "d14", "d15"]
NAMES = {"c1": "量縮", "c2": "位階", "c11": "頻寬", "c13": "月線", "c3": "未失敗", "d7": "回檔紅K", "d14": "新高", "d15": "投本比"}
BW_LEVELS = [1.05, 1.10, 1.20, 1.35, 1.50]   # 頻寬條件放寬測試：目前頻寬 ≤ 近 120 日最低 × 倍數
BWM = 1.05
STEP = 1                                      # 每隔幾個交易日算一次（1＝每天）


def load(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as f:
        return json.load(f)


def summ(xs):
    if not xs: return {"n": 0}
    return {"n": len(xs), "avg": round(st.mean(xs), 2), "med": round(st.median(xs), 2),
            "win": round(sum(x > 0 for x in xs) / len(xs) * 100, 1)}


def main():
    global BWM
    D, R = load("data.json"), load("rules.json")
    BWM = R["screener"].get("bw_mult", 1.05)
    modes = R["screener"]["modes"]
    must = [k for k in KEYS if modes.get(k) == "must"]
    rows = []   # (date, code, {cond: bool/None}, bw_ratio, {h: ret})
    for code, s in D["stocks"].items():
        d = s.get("d") or []
        if len(d) < 160: continue
        inst = s.get("inst") or []
        sh = s.get("sh")
        for i in range(129, len(d) - 1, STEP):
            fwd = {}
            for h in H:
                if i + h < len(d) and d[i + 1][1]:
                    fwd[h] = (d[i + h][4] / d[i + 1][1] - 1) * 100
            if not fwd: continue
            da = d[:i + 1]
            ins = [x for x in inst if x[0] <= da[-1][0]]
            try:
                r = screen(da, ins, {}, sh)
            except Exception:
                continue
            if not r: continue
            c = [x[4] for x in da[-140:]]
            bws = [4 * st.pstdev(c[j - 19:j + 1]) / (sum(c[j - 19:j + 1]) / 20) for j in range(len(c) - 120, len(c))]
            cv = {k: r.get(k) for k in KEYS}
            cv["c11"] = bws[-1] / min(bws) <= BWM + 1e-9      # 頻寬照 rules.json 的 bw_mult
            rows.append((da[-1][0], code, cv, bws[-1] / min(bws), fwd))
    if not rows:
        print("沒有可回測的資料"); return
    # 每天的基準（股票池平均）
    base = {h: {} for h in H}
    for dte, _, _, _, f in rows:
        for h, v in f.items(): base[h].setdefault(dte, []).append(v)
    base = {h: {k: st.mean(v) for k, v in b.items()} for h, b in base.items()}
    ex = lambda dte, h, v: v - base[h][dte]

    def group(sel):
        out = {}
        for h in H:
            xs = [(r[0], r[4][h]) for r in rows if h in r[4] and sel(r)]
            out[h] = {**summ([v for _, v in xs]), "excess": round(st.mean([ex(a, h, v) for a, v in xs]), 2) if xs else None,
                      "days": len({a for a, _ in xs})}
        return out

    allp = group(lambda r: True)
    cond = {}
    for k in KEYS:
        cond[k] = {"name": NAMES[k], "mode": modes.get(k, "off"), "hit": group(lambda r, k=k: r[2][k] is True),
                   "miss": group(lambda r, k=k: r[2][k] is False)}
    ok_must = lambda r, ks: all(r[2][k] is True for k in ks)
    combos = {"目前必要條件（" + "＋".join(NAMES[k] for k in must) + "）": group(lambda r: ok_must(r, must))}
    for k in must:   # 拿掉某一個必要條件會怎樣
        rest = [x for x in must if x != k]
        combos[f"拿掉「{NAMES[k]}」"] = group(lambda r, rest=rest: ok_must(r, rest))
    bw = []
    others = [x for x in must if x != "c11"]
    for m in BW_LEVELS:
        bw.append({"level": m, **group(lambda r, m=m: ok_must(r, others) and r[3] <= m + 1e-9)})
    dates = sorted({r[0] for r in rows})
    cut = dates[len(dates) * 2 // 3]
    halves = {"前段（" + dates[0] + "～" + cut + "）": group(lambda r: ok_must(r, must) and r[0] < cut),
              "後段（" + cut + "～" + dates[-1] + "）": group(lambda r: ok_must(r, must) and r[0] >= cut)}
    out = {"generated": (dt.datetime.utcnow() + dt.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M"),
           "period": f"{dates[0]} ~ {dates[-1]}", "days": len(dates), "stocks": len({r[1] for r in rows}),
           "samples": len(rows), "horizons": list(H), "all": allp, "cond": cond, "combos": combos, "bw": bw, "halves": halves,
           "must": must, "bw_mult": BWM, "min_samples": R.get("track", {}).get("min_samples", 20),
           "note": "回測用「現在的股票池」倒回去算，可能偏向近期強勢股（倖存者偏差）；營收、借券、族群、風險沒有歷史資料不列入；投本比只有約半年資料；月線條件要 21 個月資料，所以含月線的組合大多只涵蓋最近約 8 個月。進場＝訊號隔天開盤，出場＝第 N 天收盤，未扣手續費與稅。贏基準＝比同一天整個股票池平均多賺幾 %。"}
    os.makedirs(os.path.join(ROOT, "track"), exist_ok=True)
    with open(os.path.join(ROOT, "track", "backtest.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print("回測", out["period"], out["stocks"], "檔", out["samples"], "筆")
    for k, v in combos.items(): print(k, v)
    for v in bw: print("頻寬≤最低×", v["level"], v)


if __name__ == "__main__":
    main()
