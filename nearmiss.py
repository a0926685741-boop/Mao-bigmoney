#!/usr/bin/env python3
# 「差一步」清單：只差 1 個必要條件的股票，算出「明天收盤落在哪個價位，就會全部通過」。
# 做法：假設明天收盤＝X（量＝近 20 日均量），把這根 K 棒接到最後，重算必要條件，
# 從 −10% 到 +10% 每 0.5% 試一次，找離今天收盤最近、能全部通過的價格區間。
# 只用標準函式庫，不需要任何金鑰。寫 track/nearmiss.json。
import json, os, datetime as dt
from build_data import screen

ROOT = os.path.dirname(os.path.abspath(__file__))
PRICE_KEYS = ["c1", "c2", "c11", "c13", "c3", "d7", "d14"]   # 只靠股價就能重算的條件
NAMES = {"c1": "量縮", "c2": "位階", "c11": "頻寬", "c13": "月線", "c3": "未失敗", "d7": "回檔紅K", "d14": "新高",
         "c5": "營收", "c12": "借券", "d15": "投本比", "grp": "族群", "hmm": "風險", "dtx": "當沖"}
STEPS = [i / 2 for i in range(-20, 21)]   # −10% ~ +10%，每 0.5%


def tick(p):  # 台股升降單位
    for lim, t in ((10, 0.01), (50, 0.05), (100, 0.1), (500, 0.5), (1000, 1)):
        if p < lim: return t
    return 5


def rnd(p):
    t = tick(p); return round(round(p / t) * t, 2)


def next_day(d):
    x = dt.date.fromisoformat(d) + dt.timedelta(days=1)
    while x.weekday() >= 5: x += dt.timedelta(days=1)
    return x.isoformat()


def passes(r, musts, M):
    return all((r.get("bwr") is not None and r["bwr"] <= M + 1e-9) if k == "c11" else r.get(k) is True for k in musts)


def check(s, musts, M=1.05):
    """回傳明天收盤要落在的價格區間；不需要價格（已通過）或算不出來時回傳 None"""
    d = s["d"]; last = d[-1][4]
    vol = sum(r[5] for r in d[-20:]) / 20
    nd = next_day(d[-1][0]); ok = []
    for p in STEPS:
        x = last * (1 + p / 100)
        bar = [nd, last, max(last, x), min(last, x), x, vol]
        r = screen(d + [bar], s.get("inst") or [], s.get("fund") or {}, s.get("sh"))
        if r and passes(r, musts, M): ok.append(p)
    if not ok: return None
    best = min(ok, key=abs)          # 找最近的一段連續區間
    lo = hi = best
    while lo - 0.5 in ok: lo -= 0.5
    while hi + 0.5 in ok: hi += 0.5
    return {"lo_pct": lo, "hi_pct": hi, "lo": rnd(last * (1 + lo / 100)), "hi": rnd(last * (1 + hi / 100)), "near_pct": best}


def build(D, R, rows, max_n=8):
    modes = R["screener"]["modes"]
    musts = [k for k, m in modes.items() if m == "must"]
    M = R["screener"].get("bw_mult", 1.05)
    if any(k not in PRICE_KEYS for k in musts):
        return {"note": "必要條件含非價格條件，無法算觸發價", "items": []}
    asof = max(s["d"][-1][0] for s in D["stocks"].values() if s.get("d"))
    items, bwlist = [], []
    for r in rows:
        if r["pass"] or r["date"] != asof: continue
        hits = set(r["hits"].split("|"))
        miss = [k for k in musts if k not in hits]
        if len(miss) != 1: continue
        s = D["stocks"][r["code"]]
        last = s["d"][-1][4]
        if miss[0] == "c11":    # 頻寬要靠幾天盤整收斂，算不出單日觸發價，改顯示還差多少
            try: now = screen(s["d"], s.get("inst") or [], s.get("fund") or {}, s.get("sh"))
            except Exception: now = None
            if now and now.get("bwr") is not None: bwlist.append((now["bwr"], r["code"], r["name"]))
            if not now or now.get("bwr") is None or now["bwr"] > M * 1.25: continue
            gap = (now["bwr"] / M - 1) * 100
            items.append({"code": r["code"], "name": r["name"], "close": last, "miss": "頻寬", "score": r["score"],
                          "how": f"頻寬再收斂 {gap:.0f}% 就通過（現在是最低的 {now['bwr']:.2f} 倍，要 ≤ {M}）",
                          "near_pct": gap, "bwr": now["bwr"]})
            continue
        try:
            t = check(s, musts, M)
        except Exception:
            t = None
        if not t: continue
        if t["lo_pct"] > 0: how = f"收盤站上 {t['lo']}"
        elif t["hi_pct"] < 0: how = f"收盤回到 {t['hi']} 以下"
        else: how = f"收盤守在 {t['lo']}～{t['hi']}"
        items.append({"code": r["code"], "name": r["name"], "close": last, "miss": NAMES.get(miss[0], miss[0]),
                      "score": r["score"], "how": how, **t})
    items.sort(key=lambda x: (abs(x["near_pct"]), -x["score"]))
    bwlist.sort()
    return {"asof": asof, "items": items[:max_n], "bw_mult": M,
            "bw_closest": [{"code": c, "name": n, "bwr": b} for b, c, n in bwlist[:3]],
            "note": "假設明天成交量＝近 20 日均量、只看收盤價；盤中碰到不算，要收盤才算。參考數字，非買賣建議。"}


if __name__ == "__main__":
    import track
    D = json.load(open(os.path.join(ROOT, "data.json"), encoding="utf-8"))
    R = json.load(open(os.path.join(ROOT, "rules.json"), encoding="utf-8"))
    rows, _ = track.screen(D, R)
    out = build(D, R, rows)
    print(json.dumps(out, ensure_ascii=False, indent=1))
