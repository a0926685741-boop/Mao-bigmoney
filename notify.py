#!/usr/bin/env python3
# 盤後通知：今日選股前幾檔（附交易規劃）＋持股紀律警示（停損、二日效率準則、移動停利）
# 通知內容寫進 track/notify.txt，由 Claude App 的「盤後通知」排程讀取後推播到手機（不需要任何金鑰）。
# 另外也支援 Telegram（選用）：有設定 GitHub Secrets 的 TELEGRAM_BOT_TOKEN、TELEGRAM_CHAT_ID 才會送，沒設定就略過。
# 用法：
#   python notify.py fetch   抓持股的日K與30分K（不在 data.json 的股票，例如 00631L）
#   python notify.py send    組訊息並送出（同一個交易日只送一次）
#   python notify.py test    只送一則測試訊息
import csv, json, os, sys, time, urllib.parse, urllib.request, datetime as dt
import track  # 共用選股判斷，確保跟選股頁、成效紀錄一致

ROOT = os.path.dirname(os.path.abspath(__file__))
P_HOLD = os.path.join(ROOT, "track", "holdings_data.json")
P_PLANS = os.path.join(ROOT, "track", "plans.json")
P_SENT = os.path.join(ROOT, "track", "notified.txt")
P_TXT = os.path.join(ROOT, "track", "notify.txt")
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
SITE = "https://a0926685741-boop.github.io/Mao-bigmoney/"
UA = {"User-Agent": "Mozilla/5.0"}
WD = "一二三四五六日"


def load(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def read_watch():
    """watch.txt：每行「代號 [買進日 YYYY-MM-DD] [進場價]」，# 後面是備註"""
    out = []
    try:
        for ln in open(os.path.join(ROOT, "watch.txt"), encoding="utf-8"):
            ln = ln.split("#")[0].strip()
            if not ln:
                continue
            t = ln.replace(",", " ").split()
            w = {"code": t[0].upper(), "buy": None, "price": None}
            for x in t[1:]:
                try:
                    w["buy"] = dt.date.fromisoformat(x.replace("/", "-")).isoformat()
                except ValueError:
                    try:
                        w["price"] = float(x)
                    except ValueError:
                        pass
            out.append(w)
    except FileNotFoundError:
        pass
    return out


def yahoo(code, itv, rng):
    for suf in (".TW", ".TWO"):
        try:
            r = urllib.request.urlopen(urllib.request.Request(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{code}{suf}?interval={itv}&range={rng}", headers=UA), timeout=30)
            j = json.loads(r.read())["chart"]["result"][0]
            q = j["indicators"]["quote"][0]; ts = j.get("timestamp") or []
            rows = []
            for i, t in enumerate(ts):
                if None in (q["open"][i], q["high"][i], q["low"][i], q["close"][i]):
                    continue
                d = dt.datetime.fromtimestamp(t, dt.timezone.utc) + dt.timedelta(hours=8)
                rows.append([d.strftime("%Y-%m-%d %H:%M"), q["open"][i], q["high"][i], q["low"][i], q["close"][i], round((q["volume"][i] or 0) / 1000)])
            if rows:
                return rows
        except Exception as e:
            print(f"Yahoo {code}{suf} {itv} 失敗：{e}")
    return []


def fetch():
    """把持股（有買進日）和不在 data.json 的釘選股，補抓日K；持股另抓30分K算 MA45 扣抵"""
    D = load(os.path.join(ROOT, "data.json"), {"stocks": {}})
    out = {"updated": dt.datetime.now(dt.timezone.utc).isoformat(), "stocks": {}}
    for w in read_watch():
        c = w["code"]; s = {"name": (D["stocks"].get(c) or {}).get("name", c)}
        if c not in D["stocks"]:
            d = yahoo(c, "1d", "1y")
            s["d"] = [[r[0][:10]] + [round(x, 2) for x in r[1:5]] + [r[5]] for r in d]
        if w["buy"]:
            m = yahoo(c, "30m", "60d")
            s["m30"] = [round(r[4], 2) for r in m]
            s["m30_last"] = m[-1][0] if m else None
            s["entry"] = w["price"]; s["buy"] = w["buy"]
        if len(s) > 1:
            out["stocks"][c] = s
        time.sleep(0.5)
    os.makedirs(os.path.dirname(P_HOLD), exist_ok=True)
    with open(P_HOLD, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print("持股資料：", {k: (len(v.get("d", [])), len(v.get("m30", []))) for k, v in out["stocks"].items()})


def f2(x, n=2):
    return "—" if x is None else f"{x:,.{n}f}"


def pct(x):
    return "—" if x is None else f"{x:+.1f}%"


def holding_lines(w, s, plan, R):
    """一檔持股的狀態與警示"""
    E, X = R["efficiency"], R.get("exit", {})
    d = s.get("d") or []
    idx = next((i for i, r in enumerate(d) if r[0] >= w["buy"]), None)
    if idx is None:
        return [f"• {w['code']}：找不到買進日 {w['buy']} 之後的資料"]
    entry = w["price"] or d[idx][4]
    last = d[-1][4]; held = len(d) - 1 - idx  # 買進後過了幾個交易日
    gain = (last / entry - 1) * 100
    hh = max(r[4] for r in d[idx:])
    nm = s.get("name", "")
    nm = "" if nm in ("", w["code"]) else " " + nm  # 不在股票池的持股沒有中文名稱，就只顯示代號
    L = [f"• {w['code']}{nm}｜{w['buy'][5:].replace('-', '/')} 買進 {f2(entry)}｜第 {held} 天｜收盤 {f2(last)}（{pct(gain)}）"]
    warn = []
    stop = plan.get("stop_entry") if plan else None
    if stop:
        L.append(f"  停損 {f2(stop)}（{pct((stop / entry - 1) * 100)}）")
        if last <= stop:
            warn.append("🔴 跌破停損，依紀律出場")
    # 二日效率準則（看現股收盤）
    g, n2, grace = E["min_gain_pct"], E["days"], E["grace_days"]
    if held >= n2 and idx + n2 < len(d):
        g2 = (d[idx + n2][4] / entry - 1) * 100
        if held == n2:
            if g2 < 0:
                warn.append(f"⚠️ 二日效率：第 {n2} 天虧損 {pct(g2)}，準則：賣出")
            elif g2 < g:
                m = s.get("m30") or []; k = E.get("ma45_ded_bars", 9)
                if len(m) >= 45 + k:
                    drop = sum(m[-45:-45 + k]) / k
                    if drop > m[-1]:
                        warn.append(f"⚠️ 二日效率：2 天只漲 {pct(g2)}，30分 MA45 接下來要扣的價格（平均 {f2(drop)}）高於現價，均線將下彎，準則：賣出")
                    else:
                        warn.append(f"⏳ 二日效率：2 天只漲 {pct(g2)}，但 MA45 扣抵在低價區，寬限 {grace} 天（權證剩餘天數不到 {E.get('grace_min_days', 60)} 天就不寬限）")
                else:
                    warn.append(f"⚠️ 二日效率：2 天只漲 {pct(g2)}，30分K 資料不足無法判斷扣抵，保守看待：賣出")
            else:
                L.append(f"  ✅ 二日效率通過（第 {n2} 天 {pct(g2)}）")
        elif held == n2 + grace and 0 <= g2 < g:
            if gain < g:
                warn.append(f"⚠️ 二日效率寬限期滿，仍只漲 {pct(gain)}，準則：賣出")
            else:
                L.append(f"  ✅ 寬限期內漲到 {pct(gain)}，通過")
    # 移動停利
    tp = X.get("trail_stop_pct", 5)
    if hh > entry:
        dd = (last / hh - 1) * 100
        if dd <= -tp:
            warn.append(f"⚠️ 移動停利：從買進後最高收盤 {f2(hh)} 回落 {pct(dd)}，超過 {tp}%")
    L += ["  " + x for x in warn]
    return L


def build(R):
    D = load(os.path.join(ROOT, "data.json"))
    H = (load(P_HOLD, {}) or {}).get("stocks", {})
    P = (load(P_PLANS, {}) or {}).get("plans", {})
    perf = load(os.path.join(ROOT, "track", "perf.json"), {}) or {}
    asof = max(s["d"][-1][0] for s in D["stocks"].values() if s.get("d"))
    day = dt.date.fromisoformat(asof)
    M = [f"📊 Mao 盤後通知｜{asof[5:].replace('-', '/')}（週{WD[day.weekday()]}）", ""]
    # 持股
    hold = [w for w in read_watch() if w["buy"]]
    if hold:
        M.append("【持股紀律】")
        for w in hold:
            s = dict(H.get(w["code"], {})); s.update(D["stocks"].get(w["code"], {}))
            if "m30" in H.get(w["code"], {}):
                s["m30"] = H[w["code"]]["m30"]
            M += holding_lines(w, s, P.get(w["code"]), R)
        M.append("")
    # 選股
    n = R.get("push", {}).get("top_n", 3); rr = R.get("exit", {}).get("rr_min", 2)
    rows, keys = track.screen(D, R)
    rows = [r for r in rows if r["date"] == asof]
    allp = [r for r in rows if r["pass"]]
    rr_ok = lambda r: (P.get(r["code"]) or {}).get("rr1") is not None and P[r["code"]]["rr1"] >= rr
    good = [r for r in allp if rr_ok(r)]   # 先挑風報比夠的，再照命中數排
    passed = good[:n]
    musts = [k for k in keys if R["screener"]["modes"][k] == "must"]
    if passed:
        M.append(f"【今日選股 前 {len(passed)} 檔】（{len(allp)} 檔通過必要條件，其中 {len(good)} 檔風報比 ≥ {rr}）")
        show = passed
    elif allp:
        M.append(f"【今日選股】{len(allp)} 檔通過必要條件，但沒有一檔風報比 ≥ {rr}，照紀律今天不買。")
        M.append(f"命中最多的 {n} 檔（只供觀察）：")
        show = allp[:n]
    else:
        M.append("【今日選股】沒有股票通過全部必要條件。")
        M.append(f"命中最多的 {n} 檔（只供觀察）：")
        show = rows[:n]
    for i, r in enumerate(show, 1):
        hits = [track.NAMES.get(k, k) for k in r["hits"].split("|") if k in keys]
        miss = [track.NAMES.get(k, k) for k in musts if k not in r["hits"].split("|")]
        M.append(f"{i}. {r['code']} {r['name']} 收 {f2(r['close'])}｜命中 {r['score']}/{r['nkeys']}" + (f"（缺必要：{'、'.join(miss)}）" if miss else ""))
        if hits:
            M.append(f"   {'、'.join(hits)}")
        p = P.get(r["code"])
        if p:
            M.append(f"   停損 {f2(p['stop'])}（{pct(p['stop_pct'])}）｜T1 {f2(p['T1'])}｜風報比 {f2(p['rr1'])}" + (f" ⚠️低於 {rr}" if p["rr_warn"] else ""))
    M.append("")
    # 差一步：只差 1 個必要條件，算出明天收盤要到哪裡
    try:
        import nearmiss
        NM = nearmiss.build(D, R, rows)
        with open(os.path.join(ROOT, "track", "nearmiss.json"), "w", encoding="utf-8") as f:
            json.dump(NM, f, ensure_ascii=False)
        if NM.get("items"):
            M.append("【差一步】只差 1 個必要條件（看收盤價）：")
            for x in NM["items"][:5]:
                M.append(f"• {x['code']} {x['name']} 收 {f2(x['close'])}｜缺{x['miss']}｜{x['how']}")
            M.append("")
        elif NM.get("bw_closest"):
            b = NM["bw_closest"][0]
            M.append(f"【差一步】目前沒有。頻寬最接近的是 {b['code']} {b['name']}（半年低點的 {b['bwr']:.1f} 倍，要 ≤ {NM['bw_mult']}），大盤波動收斂後才會出現。")
            M.append("")
    except Exception as e:
        print("差一步清單失敗：", e)
    if perf.get("days_logged"):
        h5 = (perf.get("horizons") or {}).get("5", {})
        M.append(f"成效紀錄已累積 {perf['days_logged']} 天" + (f"；選股 5 日後平均 {pct(h5.get('avg'))}、贏基準 {pct(h5.get('excess'))}（{h5['n']} 筆）" if h5.get("n") else "，5 日報酬還在累積"))
    M.append("參考數字，非買賣建議｜" + SITE + "screener.html")
    return asof, "\n".join(M)[:4000]


def send(text):
    if not TOKEN or not CHAT:
        print("沒有設定 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID，略過 Telegram。")
        return False
    data = urllib.parse.urlencode({"chat_id": CHAT, "text": text, "disable_web_page_preview": "true"}).encode()
    r = urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=30)
    ok = json.loads(r.read()).get("ok")
    print("Telegram 送出：", "成功" if ok else "失敗")
    return bool(ok)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "send"
    if mode == "fetch":
        return fetch()
    if mode == "test":
        if not send("✅ Mao 推播測試成功！之後每個交易日盤後會收到選股與持股提醒。"):
            sys.exit(1)
        return
    R = load(os.path.join(ROOT, "rules.json"))
    asof, text = build(R)
    with open(P_TXT, "w", encoding="utf-8") as f:  # 給 Claude App 排程讀
        f.write(f"資料日期 {asof}\n" + text + "\n")
    print(text)
    if not TOKEN or not CHAT:
        print("沒有設定 Telegram，只寫 track/notify.txt。")
        return
    last = open(P_SENT, encoding="utf-8").read().strip() if os.path.exists(P_SENT) else ""
    force = mode == "force"
    if last == asof and not force:
        print(f"{asof} 已經送過，不重複送。內容：\n{text}")
        return
    if send(text):
        with open(P_SENT, "w", encoding="utf-8") as f:
            f.write(asof)


if __name__ == "__main__":
    main()
