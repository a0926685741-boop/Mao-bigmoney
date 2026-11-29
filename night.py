#!/usr/bin/env python3
# 夜盤劇本：抓「夜盤漲跌、夜盤量佔比、外資夜盤多空淨額」，判斷今天屬於哪一種劇本，
# 再用過去約 3 年的資料統計每種劇本到底準不準，並測試不同門檻。
# 只用標準函式庫，不需要任何金鑰。產出 night.json，歷史資料存在 track/night_hist.csv。
#
# 日期規則（已用 11/25 的數字兩種方法核對）：期交所標「D」的盤後列＝D 日盤「之前」那一晚的夜盤。
# 夜盤量佔比＝D 夜盤量 ÷（前一個交易日日盤量＋D 夜盤量），各月份合計、不含價差單。
# 結果用台指期「日盤」同一個契約月份的開盤、收盤來算（Yahoo 的加權指數開盤價常接近昨收，不可靠）。
import csv, io, json, os, re, statistics as st, time, urllib.parse, urllib.request, datetime as dt

ROOT = os.path.dirname(os.path.abspath(__file__))
P_RULES = os.path.join(ROOT, "rules.json")
P_DATA = os.path.join(ROOT, "data.json")
P_HIST = os.path.join(ROOT, "track", "night_hist.csv")
P_OUT = os.path.join(ROOT, "night.json")
UA = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
TW = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=8)
TODAY = TW.date()
HIST_START = dt.date(2023, 6, 1)  # 外資夜盤淨額約從這之後才有（再早期交所回「日期錯誤」）
COLS = ["date", "prev", "n_chg", "n_close", "n_pct", "n_vol", "d_vol", "share", "fx", "f_prev", "f_open", "f_close", "tw_905", "tw_10"]
LOG = []

SCN = {
    # text＝依統計修正後的說法；claim＝講師原本的說法（統計時仍用 day 檢查講師說法有沒有成立）
    1: {"tag": "①🟢", "name": "開高", "text": "夜盤漲＋外資淨多：開高。開盤後方向沒有統計優勢，不追開盤價", "claim": "開高續漲", "gap": 1, "day": 1},
    2: {"tag": "②🟡", "name": "開高（外資偏空）", "text": "夜盤漲＋外資淨空：開高。開盤後方向沒有統計優勢，不追開盤價", "claim": "開高走低", "gap": 1, "day": -1},
    3: {"tag": "③🔴", "name": "逆風", "text": "夜盤跌＋外資淨空：開低，續跌的比例在四種劇本中最高，不要急著抄底", "claim": "開低續跌", "gap": -1, "day": -1},
    4: {"tag": "④🔵", "name": "開低", "text": "夜盤跌＋外資淨多：開低。反彈沒有統計優勢，等止跌確認再說", "claim": "開低反彈", "gap": -1, "day": 1},
    0: {"tag": "⚪", "name": "訊號弱", "text": "門檻沒過，劇本不成立", "claim": "", "gap": 0, "day": 0},
}


def log(s):
    print(s); LOG.append(str(s))


def get(url, data=None, tries=3):
    for i in range(tries):
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, data=data, headers=UA), timeout=45)
            return r.read()
        except Exception as e:
            if i == tries - 1:
                raise
            time.sleep(3 + i * 3)


def dec(b):
    for e in ("utf-8-sig", "big5", "cp950"):
        try:
            return b.decode(e)
        except Exception:
            pass
    return b.decode("utf-8", "replace")


def fnum(x):
    try:
        return float(str(x).replace(",", "").strip())
    except ValueError:
        return None


def ymd(d): return d.strftime("%Y/%m/%d")
def iso(s): return s.replace("/", "-")


# ---------- 抓資料 ----------
def tx_range(a, b):
    """台指期每日行情（一般、盤後）。回傳 {(日期,時段): {近月收盤、近月漲跌、各月合計量}}"""
    out = {}
    cur = a
    while cur <= b:
        end = min(cur + dt.timedelta(days=30), b)
        raw = get("https://www.taifex.com.tw/cht/3/dlFutDataDown",
                  data=urllib.parse.urlencode({"down_type": "1", "commodity_id": "TX", "queryStartDate": ymd(cur), "queryEndDate": ymd(end)}).encode())
        for r in csv.reader(io.StringIO(dec(raw))):
            if len(r) > 17 and r[1].strip() == "TX" and re.match(r"\d{4}/", r[0]) and "/" not in r[2]:
                k = (iso(r[0]), r[17].strip())
                o = out.setdefault(k, {"close": None, "chg": None, "vol": 0, "month": None, "m": {}})
                if o["close"] is None:  # 第一列＝近月
                    o["close"], o["chg"], o["month"] = fnum(r[6]), fnum(r[7]), r[2].strip()
                o["m"][r[2].strip()] = (fnum(r[3]), fnum(r[6]))  # 各月份 (開盤, 收盤)
                o["vol"] += int(fnum(r[9]) or 0)
        cur = end + dt.timedelta(days=1)
        time.sleep(0.8)
    return out


def ah_range(a, b):
    """外資夜盤（盤後交易時段）臺股期貨多空交易口數淨額。回傳 {日期: 淨額}"""
    out = {}
    cur = a
    while cur <= b:
        end = min(cur + dt.timedelta(days=85), b)
        try:
            raw = get("https://www.taifex.com.tw/cht/3/futContractsDateAhDown",
                      data=urllib.parse.urlencode({"queryStartDate": ymd(cur), "queryEndDate": ymd(end), "commodityId": "TXF"}).encode())
            n0 = len(out)
            for r in csv.reader(io.StringIO(dec(raw))):
                if len(r) > 7 and re.match(r"\d{4}/", r[0]) and "外資" in r[2]:
                    out[iso(r[0])] = fnum(r[7])
            if len(out) == n0:
                log("外資夜盤 %s~%s 沒有資料（可能超過期交所保存期間）" % (ymd(cur), ymd(end)))
        except Exception as e:
            log("外資夜盤 %s~%s 失敗：%s" % (ymd(cur), ymd(end), e))
        cur = end + dt.timedelta(days=1)
        time.sleep(0.8)
    return out


def yahoo(itv, rng):
    j = json.loads(get("https://query1.finance.yahoo.com/v8/finance/chart/%5ETWII?interval=" + itv + "&range=" + rng))
    r = j["chart"]["result"][0]; q = r["indicators"]["quote"][0]; out = []
    for i, t in enumerate(r.get("timestamp") or []):
        if q["open"][i] is None or q["close"][i] is None:
            continue
        out.append((dt.datetime.fromtimestamp(t, dt.timezone.utc) + dt.timedelta(hours=8), q["open"][i], q["close"][i]))
    return out


# ---------- 歷史資料 ----------
def load_hist():
    if not os.path.exists(P_HIST):
        return {}
    with open(P_HIST, encoding="utf-8") as f:
        if set(COLS) - set(csv.DictReader(f).fieldnames or []):
            return {}  # 欄位改過，重新完整回補
        f.seek(0)
        return {r["date"]: {k: (r[k] if k in ("date", "prev") else fnum(r[k]) if r[k] != "" else None) for k in COLS} for r in csv.DictReader(f)}


def save_hist(H):
    os.makedirs(os.path.dirname(P_HIST), exist_ok=True)
    with open(P_HIST, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS); w.writeheader()
        for d in sorted(H):
            w.writerow({k: ("" if H[d].get(k) is None else H[d][k]) for k in COLS})


def update_hist():
    H = load_hist()
    start = HIST_START if not H else dt.date.fromisoformat(max(H)) - dt.timedelta(days=12)
    log("更新夜盤歷史：從 %s 起%s" % (start, "（第一次，完整回補，約需 2～3 分鐘）" if not H else ""))
    tx = tx_range(start - dt.timedelta(days=10), TODAY)
    ah = ah_range(start, TODAY)
    ten, t905 = {}, {}
    try:
        for d, o, c in yahoo("5m", "60d"):
            if d.strftime("%H:%M") == "09:55":
                ten[d.strftime("%Y-%m-%d")] = c  # 09:55 那根的收盤＝10:00 的價格
            if d.strftime("%H:%M") == "09:00":
                t905[d.strftime("%Y-%m-%d")] = c  # 09:00 那根的收盤＝09:05 的價格（多數股票已成交）
    except Exception as e:
        log("5 分K 失敗：%s" % e)
    day_dates = sorted(d for d, s in tx if s == "一般")
    for (d, s), v in sorted(tx.items()):
        if s != "盤後" or d < start.isoformat():
            continue
        prevs = [x for x in day_dates if x < d]
        if not prevs or v["chg"] is None:
            continue
        p = prevs[-1]; dv = tx[(p, "一般")]["vol"]
        today_day = tx.get((d, "一般"))
        m = today_day["month"] if today_day else None  # 用當天日盤的近月，前一日也取同一個月份
        f_open, f_close = (today_day["m"].get(m, (None, None)) if today_day else (None, None))
        f_prev = tx[(p, "一般")]["m"].get(m, (None, None))[1] if m else None
        ref = v["close"] - v["chg"] if v["close"] is not None else None
        row = {"date": d, "prev": p, "n_chg": v["chg"], "n_close": v["close"],
               "n_pct": round(v["chg"] / ref * 100, 3) if ref else None, "n_vol": v["vol"], "d_vol": dv,
               "share": round(v["vol"] / (v["vol"] + dv) * 100, 1) if (v["vol"] + dv) else None,
               "fx": ah.get(d, (H.get(d) or {}).get("fx")),
               "f_prev": f_prev, "f_open": f_open, "f_close": f_close,
               "tw_905": t905.get(d, (H.get(d) or {}).get("tw_905")), "tw_10": ten.get(d, (H.get(d) or {}).get("tw_10"))}
        H[d] = row
    save_hist(H)
    log("夜盤歷史共 %d 天（%s ~ %s），有外資夜盤淨額 %d 天" % (len(H), min(H) if H else "-", max(H) if H else "-", sum(1 for r in H.values() if r["fx"] is not None)))
    return H


# ---------- 劇本判斷 ----------
def classify(r, th):
    """回傳 (劇本代號 0~4, 強度, 不成立原因)"""
    if r.get("n_chg") is None or r.get("share") is None or r.get("fx") is None:
        return None, "", ["資料不完整"]
    if th.get("pct_min") not in (None, ""):
        mv, thr, unit = r["n_pct"], float(th["pct_min"]), "%"
    else:
        mv, thr, unit = r["n_chg"], float(th["pts_min"]), "點"
    why = []
    if abs(mv) < thr:
        why.append("夜盤 %+g%s 未達 %g%s" % (round(mv, 2), unit, thr, unit))
    if r["share"] < float(th["vol_share_weak"]):
        why.append("量佔比 %.0f%% 低於 %g%%" % (r["share"], th["vol_share_weak"]))
    if abs(r["fx"]) < float(th["foreign_net_min"]):
        why.append("外資淨額 %+d 口未達 %g 口" % (r["fx"], th["foreign_net_min"]))
    if why:
        return 0, "", why
    up = mv > 0
    code = (1 if r["fx"] > 0 else 2) if up else (3 if r["fx"] < 0 else 4)
    return code, ("強" if r["share"] >= float(th["vol_share_strong"]) else "中"), []


def outcome(r):
    """台指期日盤（同一月份）：開盤缺口＝開盤對前一日收盤；盤中＝收盤對開盤。h1＝加權指數 09:05→10:00"""
    o = {}
    if r.get("f_prev") and r.get("f_open"):
        o["gap"] = (r["f_open"] / r["f_prev"] - 1) * 100
    if r.get("f_open") and r.get("f_close"):
        o["day"] = (r["f_close"] / r["f_open"] - 1) * 100
    if r.get("tw_905") and r.get("tw_10"):
        o["h1"] = (r["tw_10"] / r["tw_905"] - 1) * 100
    return o


def sgn(x): return 1 if x > 0 else -1 if x < 0 else 0


def stats(rows, th):
    """每種劇本：次數、開盤方向照劇本的比例、盤中（開盤→收盤）照劇本的比例、9:00～10:00 照劇本的比例"""
    g = {k: [] for k in SCN}
    for r in rows:
        c, _, _ = classify(r, th)
        if c is None:
            continue
        o = outcome(r)
        if "gap" in o and "day" in o:
            g[c].append(o)
    out = {}
    for c, L in g.items():
        e = SCN[c]
        h1 = [o for o in L if "h1" in o]
        s = {"n": len(L)}
        if L:
            s["gap_avg"] = round(st.mean(o["gap"] for o in L), 2)
            s["day_avg"] = round(st.mean(o["day"] for o in L), 2)
            if c:
                s["gap_hit"] = round(sum(sgn(o["gap"]) == e["gap"] for o in L) / len(L) * 100, 1)
                s["day_hit"] = round(sum(sgn(o["day"]) == e["day"] for o in L) / len(L) * 100, 1)
        if h1:
            s["h1_n"] = len(h1); s["h1_avg"] = round(st.mean(o["h1"] for o in h1), 2)
            if c:
                s["h1_hit"] = round(sum(sgn(o["h1"]) == e["day"] for o in h1) / len(h1) * 100, 1)
        out[str(c)] = s
    lab = [o for c in (1, 2, 3, 4) for o in g[c]]
    hits = sum(sgn(o["day"]) == SCN[c]["day"] for c in (1, 2, 3, 4) for o in g[c])
    tot = sum(len(L) for L in g.values())
    summ = {"labeled": len(lab), "total": tot, "coverage": round(len(lab) / tot * 100, 1) if tot else None,
            "day_acc": round(hits / len(lab) * 100, 1) if lab else None}
    if g[1] and g[2]:
        summ["edge_up"] = round(st.mean(o["day"] for o in g[1]) - st.mean(o["day"] for o in g[2]), 2)
    if g[3] and g[4]:
        summ["edge_dn"] = round(st.mean(o["day"] for o in g[4]) - st.mean(o["day"] for o in g[3]), 2)
    return out, summ


def baseline(rows, th):
    """對照組：不看外資、只看夜盤方向，盤中是否延續夜盤方向"""
    L = []
    for r in rows:
        if r.get("n_chg") is None:
            continue
        mv, thr = (r["n_pct"], float(th["pct_min"])) if th.get("pct_min") not in (None, "") else (r["n_chg"], float(th["pts_min"]))
        o = outcome(r)
        if abs(mv) >= thr and "day" in o:
            L.append(sgn(o["day"]) == sgn(mv))
    return {"n": len(L), "continue_pct": round(sum(L) / len(L) * 100, 1) if L else None}


def grid(rows, base_th, min_n):
    """門檻測試：前 2/3 的日子找門檻、後 1/3 檢查，兩段都要準才算數"""
    rows = sorted(rows, key=lambda r: r["date"])
    cut = len(rows) * 2 // 3
    tr, te = rows[:cut], rows[cut:]
    res = []
    moves = [("pts_min", v) for v in (150, 200, 300, 400, 500, 700)] + [("pct_min", v) for v in (0.4, 0.6, 0.75, 1.0, 1.5)]
    for mk, mv in moves:
        for fx in (0, 500, 1000, 2000, 3000):
            for vw in (0, 30, 40):
                th = dict(base_th); th["pts_min"] = mv if mk == "pts_min" else base_th["pts_min"]
                th["pct_min"] = mv if mk == "pct_min" else None
                th["foreign_net_min"] = fx; th["vol_share_weak"] = vw
                _, a = stats(tr, th); _, b = stats(te, th)
                if not a["labeled"] or not b["labeled"]:
                    continue
                res.append({"move": ("%g 點" % mv) if mk == "pts_min" else ("%g%%" % mv), "fx": fx, "vol": vw,
                            "train_acc": a["day_acc"], "test_acc": b["day_acc"], "train_n": a["labeled"], "test_n": b["labeled"],
                            "coverage": round((a["labeled"] + b["labeled"]) / max(1, a["total"] + b["total"]) * 100, 1),
                            "edge_up": b.get("edge_up"), "edge_dn": b.get("edge_dn"),
                            "ok": a["labeled"] >= min_n and b["labeled"] >= min_n})
    good = [x for x in res if x["ok"]]
    good.sort(key=lambda x: (-min(x["train_acc"], x["test_acc"]), -x["coverage"]))
    return {"train": "%s ~ %s" % (tr[0]["date"], tr[-1]["date"]) if tr else "-", "test": "%s ~ %s" % (te[0]["date"], te[-1]["date"]) if te else "-",
            "top": good[:10], "tested": len(res)}


# ---------- 個股和大盤的連動 ----------
def correlations():
    try:
        D = json.load(open(P_DATA, encoding="utf-8"))
        tw = {d.strftime("%Y-%m-%d"): c for d, o, c in yahoo("1d", "1y")}
    except Exception as e:
        log("連動計算略過：%s" % e); return {}
    dates = sorted(tw)
    twr = {dates[i]: tw[dates[i]] / tw[dates[i - 1]] - 1 for i in range(1, len(dates))}
    out = {}
    for code, s in D.get("stocks", {}).items():
        d = s.get("d") or []
        rr = [(d[i][0], d[i][4] / d[i - 1][4] - 1) for i in range(1, len(d)) if d[i - 1][4]]
        pairs = [(x, twr[t]) for t, x in rr[-60:] if t in twr]
        if len(pairs) < 30:
            continue
        a, b = zip(*pairs)
        try:
            out[code] = round(st.correlation(a, b), 2)
        except Exception:
            pass
    return out


def main():
    R = json.load(open(P_RULES, encoding="utf-8"))
    th = R["night"]; minN = R.get("track", {}).get("min_samples", 20)
    H = update_hist()
    rows = [H[d] for d in sorted(H)]
    last = rows[-1] if rows else None
    today = {}
    if last:
        c, strength, why = classify(last, th)
        e = SCN.get(c, {"tag": "—", "name": "資料不完整", "text": "；".join(why)})
        today = {"date": last["date"], "label": e["tag"] + " " + e["name"], "code": c, "strength": strength, "text": e["text"],
                 "why": why, "n_chg": last["n_chg"], "n_close": last["n_close"], "n_pct": last["n_pct"], "share": last["share"],
                 "fx": last["fx"], "n_vol": last["n_vol"], "d_vol": last["d_vol"], "prev": last["prev"]}
    by, summ = stats(rows, th)
    if today.get("code") is not None:
        s = by.get(str(today["code"]), {})
        if today["code"] and s.get("n"):
            today["history"] = "過去 %d 次：開盤方向照劇本 %s%%；講師說的「%s」在盤中（開盤→收盤）成立 %s%%，50%% 等於丟銅板%s" % (
                s["n"], s.get("gap_hit"), SCN[today["code"]]["claim"], s.get("day_hit"), "（樣本少，先別當真）" if s["n"] < minN else "")
    recent = []
    for r in rows[-15:]:
        c, sgt, _ = classify(r, th); o = outcome(r)
        recent.append({"date": r["date"], "label": SCN[c]["tag"] if c is not None else "—", "n_chg": r["n_chg"], "share": r["share"], "fx": r["fx"],
                       "gap": round(o["gap"], 2) if "gap" in o else None, "day": round(o["day"], 2) if "day" in o else None, "h1": round(o["h1"], 2) if "h1" in o else None})
    out = {"updated": TW.strftime("%Y-%m-%d %H:%M"), "rules": th, "today": today, "recent": recent,
           "stats": {"period": "%s ~ %s" % (rows[0]["date"], rows[-1]["date"]) if rows else "-", "days": len(rows),
                     "by_scenario": by, "summary": summ, "baseline": baseline(rows, th), "grid": grid(rows, th, minN)},
           "scenarios": {str(k): v for k, v in SCN.items()},
           "corr": correlations(), "log": LOG[-20:],
           "note": "「照劇本」＝實際走勢跟劇本說的方向一樣。開盤方向與盤中走勢都用台指期日盤（同一契約月份）：開盤看 08:45 開盤對前一日收盤，盤中看開盤到收盤；9–10 點看加權指數 09:05→10:00，只有近 60 天有資料。對照組＝不看外資、只看夜盤方向時，盤中延續夜盤方向的比例；劇本要比對照組準，外資那一項才有用。門檻測試用前 2/3 的日子找、後 1/3 檢查，兩段都準才列出。"}
    with open(P_OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    log("今天：%s %s" % (today.get("label"), today.get("history", "")))


if __name__ == "__main__":
    main()
