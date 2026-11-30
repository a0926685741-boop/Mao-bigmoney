# -*- coding: utf-8 -*-
# 盤前摘要：每個交易日早上由 GitHub Actions 執行，寫出 premarket.json 與 premarket.html。
# 原則：只寫事實與數字，不給買賣建議；每個數字盡量用兩個來源核對，核對不了就標「僅單一來源」，對不上標「不一致」。
import urllib.request, urllib.parse, json, csv, io, os, re, time, datetime as dt
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

UA = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
TOKEN = os.environ.get("FINMIND_TOKEN", "").strip()
LOG = []
NOW = dt.datetime.utcnow()
TW = NOW + dt.timedelta(hours=8)
TODAY = TW.date()


def log(s):
    print(s); LOG.append(str(s))


def get(url, data=None, headers=None, timeout=40, tries=2):
    h = dict(UA); h.update(headers or {})
    err = None
    for k in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout).read()
        except Exception as e:
            err = e; time.sleep(2)
    raise err


def jget(url, **kw):
    return json.loads(get(url, **kw).decode("utf-8"))


def dec(b):
    for enc in ("utf-8-sig", "big5"):
        try: return b.decode(enc)
        except Exception: pass
    return b.decode("utf-8", "replace")


def fnum(x):
    try: return float(str(x).replace(",", "").replace("%", "").strip())
    except Exception: return None


def fm(dataset, sid, start):
    u = "https://api.finmindtrade.com/api/v4/data?dataset=%s&data_id=%s&start_date=%s" % (dataset, sid, start)
    if TOKEN: u += "&token=" + TOKEN
    j = jget(u)
    return j.get("data", [])


def sec(name, fn):
    log("## " + name)
    try:
        r = fn()
        r["ok"] = True
        return r
    except Exception as e:
        log("   失敗 %s: %s" % (type(e).__name__, e))
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}


# ---------- 驗證標籤 ----------
OK, ONE, BAD, NONE = "兩源一致", "僅單一來源", "不一致", "無資料"


# ---------- 1. 美股 ----------
def yahoo(sym, rng="10d"):
    j = jget("https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=1d&range=%s" % (urllib.parse.quote(sym), rng))
    r = j["chart"]["result"][0]
    ts = r["timestamp"]; cl = r["indicators"]["quote"][0]["close"]
    return r["meta"], [(t, c) for t, c in zip(ts, cl) if c is not None]


def final_bars(meta, bars):
    """盤中的最後一根 K 還沒收盤，不能當收盤價用"""
    if not bars: return []
    last_ts = bars[-1][0]
    rmt = meta.get("regularMarketTime", 0)
    nowts = int(NOW.replace(tzinfo=dt.timezone.utc).timestamp())
    final = rmt >= last_ts + 23100 or nowts >= last_ts + 7 * 3600 + 1800
    return bars if final else bars[:-1]


def us_date(ts):
    return dt.datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d")


def cboe_vix():
    t = dec(get("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"))
    out = {}
    for r in csv.reader(io.StringIO(t)):
        if len(r) >= 5 and re.match(r"\d+/\d+/\d{4}", r[0]):
            m, d, y = r[0].split("/")
            out["%s-%02d-%02d" % (y, int(m), int(d))] = fnum(r[4])
    return out


def us():
    items = []
    spec = [("費城半導體 SOX", "^SOX", "SOXX"), ("那斯達克", "^IXIC", "QQQ"), ("標普 500", "^GSPC", "SPY"),
            ("道瓊", "^DJI", "DIA"), ("恐慌指數 VIX", "^VIX", "CBOE"), ("輝達 NVDA", "NVDA", "NVDA"), ("台積電 ADR (TSM)", "TSM", "TSM")]
    cboe = None
    for name, sym, chk in spec:
        it = {"n": name}
        try:
            meta, bars = yahoo(sym)
            fb = final_bars(meta, bars)
            if len(fb) < 2: raise RuntimeError("已收盤的 K 不足 2 根")
            d1, c1 = us_date(fb[-1][0]), fb[-1][1]; c0 = fb[-2][1]
            it.update(date=d1, close=round(c1, 2), pct=round((c1 / c0 - 1) * 100, 2), prev=round(c0, 2), dropped=len(fb) < len(bars))
        except Exception as e:
            it.update(ver=NONE, err=str(e)); items.append(it); log("   %s 失敗 %s" % (name, e)); continue
        # 第二來源
        try:
            if chk == "CBOE":
                if cboe is None: cboe = cboe_vix()
                v = cboe.get(it["date"])
                if v is None: raise RuntimeError("Cboe 沒有 %s" % it["date"])
                it["ver"] = OK if abs(v - it["close"]) <= 0.1 else BAD
                it["chk"] = "Cboe 官方 %.2f" % v
            else:
                rows = {r["date"]: r["Close"] for r in fm("USStockPrice", chk, (TODAY - dt.timedelta(12)).isoformat())}
                d = it["date"]
                if d not in rows: raise RuntimeError("FinMind 沒有 %s" % d)
                if chk == sym:      # 同一檔個股：收盤價直接比
                    it["ver"] = OK if abs(rows[d] - it["close"]) <= 0.02 else BAD
                    it["chk"] = "FinMind %.2f" % rows[d]
                else:                # 指數用 ETF 對照方向與量級
                    ks = sorted(k for k in rows if k <= d)
                    if len(ks) < 2: raise RuntimeError("ETF 資料不足")
                    ep = (rows[ks[-1]] / rows[ks[-2]] - 1) * 100
                    it["ver"] = OK if (abs(ep - it["pct"]) <= 1.5 and (ep >= 0) == (it["pct"] >= 0)) else BAD
                    it["chk"] = "%s %+.2f%%" % (chk, ep)
        except Exception as e:
            it["ver"] = ONE; it["chk"] = "第二來源失敗：" + str(e)[:60]
        items.append(it)
    return {"items": items}


# ---------- 2. 台指期夜盤 ----------
def mis(mt):
    body = json.dumps({"MarketType": mt, "SymbolType": "F", "KindID": "1", "CID": "TXF", "ExpireMonth": "",
                       "RowSize": "全部", "PageNo": "", "SortColumn": "", "AscDesc": "A"}).encode()
    hd = {"Content-Type": "application/json;charset=UTF-8", "Origin": "https://mis.taifex.com.tw", "Referer": "https://mis.taifex.com.tw/futures/"}
    j = json.loads(get("https://mis.taifex.com.tw/futures/api/getQuoteList", data=body, headers=hd).decode("utf-8", "replace"))
    for q in j["RtData"]["QuoteList"]:
        if re.match(r"^TXF[A-Z]\d-[MF]$", q.get("SymbolID", "")):
            return q
    raise RuntimeError("MIS 沒有近月 TXF")


def tx_csv(days=9):
    s = (TODAY - dt.timedelta(days)).strftime("%Y/%m/%d"); e = TODAY.strftime("%Y/%m/%d")
    b = get("https://www.taifex.com.tw/cht/3/dlFutDataDown",
            data=urllib.parse.urlencode({"down_type": "1", "commodity_id": "TX", "queryStartDate": s, "queryEndDate": e}).encode())
    seen = {}
    for r in csv.reader(io.StringIO(dec(b))):
        if len(r) > 17 and r[1].strip() == "TX" and re.match(r"\d{4}/", r[0]):
            k = (r[0], r[17].strip())
            if k not in seen:
                seen[k] = {"month": r[2].strip(), "close": fnum(r[6]), "chg": fnum(r[7]), "vol": fnum(r[9])}
    return seen


def night():
    q = mis("1")
    close = fnum(q.get("CLastPrice")); ref = fnum(q.get("CRefPrice"))
    if close is None: raise RuntimeError("MIS 夜盤沒有成交價")
    hhmm = TW.hour * 100 + TW.minute
    in_session = hhmm >= 1500 or hhmm < 500
    ct = str(q.get("CTime") or "")
    out = {"contract": q.get("DispCName"), "close": close, "diff": fnum(q.get("CDiff")), "pct": fnum(q.get("CDiffRate")),
           "vol": fnum(q.get("CTotalVolume")), "ctime": ct, "ref": ref, "status": "進行中（還沒收盤）" if in_session else "已收盤", "checks": []}
    ver = ONE
    try:
        seen = tx_csv()
        days = sorted(set(k[0] for k in seen))
        today_s = TODAY.strftime("%Y/%m/%d")
        # 核對 1：官網 CSV 當天「盤後」列（盤後的標的日期＝接在當日日盤之前的那一晚）
        nr = seen.get((today_s, "盤後"))
        if nr and nr["close"] is not None and not in_session:
            same = abs(nr["close"] - close) <= 1
            out["checks"].append("官網 CSV 當日盤後列：%s（%s）" % (nr["close"], "一致" if same else "不一致"))
            ver = OK if same else BAD
        else:
            out["checks"].append("官網 CSV 還沒有當日盤後列（夜盤數字只有 MIS 一個來源）")
        # 核對 2：MIS 的參考價應等於官網 CSV 上一個日盤收盤
        prev_days = [d for d in days if d < today_s and (d, "一般") in seen] if not in_session else [d for d in days if (d, "一般") in seen]
        if prev_days and ref is not None:
            pc = seen[(prev_days[-1], "一般")]["close"]
            same = abs(pc - ref) <= 0.5
            out["checks"].append("MIS 參考價 %s ＝ 官網 CSV %s 日盤收盤 %s（%s）" % (ref, prev_days[-1], pc, "一致" if same else "不一致"))
            if not same: ver = BAD
            out["day_close"] = pc; out["day_date"] = prev_days[-1]
            out["vs_day_pts"] = round(close - pc, 1); out["vs_day_pct"] = round((close / pc - 1) * 100, 2)
    except Exception as e:
        out["checks"].append("官網 CSV 失敗：" + str(e)[:80])
    out["ver"] = ver
    out["note"] = "夜盤成交量佔比暫不顯示：11/24 近月日盤量 官網 CSV 與 MIS 對不上，還沒確認。"
    return out


# ---------- 3. 外資期貨 ----------
def foreign():
    # 查詢的結束日如果是還沒有資料的日子（例如今天早上），期交所會回「日期時間錯誤」，所以從今天往前試
    rows = []
    for back in range(0, 6):
        e_d = TODAY - dt.timedelta(back)
        s = (e_d - dt.timedelta(16)).strftime("%Y/%m/%d"); e = e_d.strftime("%Y/%m/%d")
        b = get("https://www.taifex.com.tw/cht/3/futContractsDateDown",
                data=urllib.parse.urlencode({"queryStartDate": s, "queryEndDate": e, "commodityId": "TXF"}).encode())
        for r in csv.reader(io.StringIO(dec(b))):
            if len(r) > 13 and r[1] == "臺股期貨" and r[2].startswith("外資"):
                rows.append({"date": r[0], "long": fnum(r[9]), "short": fnum(r[11]), "net": fnum(r[13])})
        if rows:
            break
        time.sleep(1)
    rows.sort(key=lambda x: x["date"])
    if len(rows) < 5: raise RuntimeError("外資資料不足 5 天（%d）" % len(rows))
    last = rows[-1]; five = rows[-5:]
    out = {"date": last["date"], "long": last["long"], "short": last["short"], "net": last["net"],
           "d1_short": last["short"] - rows[-2]["short"], "d1_net": last["net"] - rows[-2]["net"],
           "d5_from": five[0]["date"], "d5_short": last["short"] - five[0]["short"], "d5_net": last["net"] - five[0]["net"],
           "hist": [{"date": x["date"], "short": x["short"], "net": x["net"]} for x in five], "checks": []}
    ver = ONE
    if abs(last["long"] - last["short"] - last["net"]) > 0.5:
        out["checks"].append("多−空≠淨，數字有問題"); ver = BAD
    else:
        out["checks"].append("多−空＝淨（自我核對通過）")
    try:
        j = jget("https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate")
        for r in j:
            if r["ContractCode"] == "臺股期貨" and r["Item"].startswith("外資"):
                od = r["Date"]; od2 = "%s/%s/%s" % (od[:4], od[4:6], od[6:])
                match = [x for x in rows if x["date"] == od2]
                if match:
                    same = (fnum(r["OpenInterest(Long)"]), fnum(r["OpenInterest(Short)"]), fnum(r["OpenInterest(Net)"])) == (match[0]["long"], match[0]["short"], match[0]["net"])
                    out["checks"].append("OpenAPI %s 與官網 CSV %s" % (od2, "完全一致" if same else "不一致"))
                    if same and ver != BAD: ver = OK
                    if not same: ver = BAD
                else:
                    out["checks"].append("OpenAPI 日期 %s，官網 CSV 沒有這天" % od2)
    except Exception as e:
        out["checks"].append("OpenAPI 失敗：" + str(e)[:60])
    out["ver"] = ver
    return out


# ---------- 4. 匯率 ----------
def fx():
    rows = fm("TaiwanExchangeRate", "USD", (TODAY - dt.timedelta(12)).isoformat())
    rows = [r for r in rows if r.get("spot_buy") and r.get("spot_sell")]
    if len(rows) < 2: raise RuntimeError("FinMind 匯率不足")
    mid = lambda r: (r["spot_buy"] + r["spot_sell"]) / 2
    a, b = rows[-1], rows[-2]
    out = {"date": a["date"], "mid": round(mid(a), 3), "chg": round(mid(a) - mid(b), 3), "buy": a["spot_buy"], "sell": a["spot_sell"], "ver": ONE, "chk": ""}
    try:
        meta, bars = yahoo("TWD=X", "5d")
        y = bars[-1][1]
        out["chk"] = "Yahoo TWD=X %.3f" % y
        out["ver"] = OK if abs(y - out["mid"]) <= 0.1 else BAD
    except Exception as e:
        out["chk"] = "Yahoo 失敗：" + str(e)[:50]
    return out


# ---------- 5. 大盤融資（讀 repo 內 chip.json） ----------
def market_margin():
    j = json.load(open("chip.json", encoding="utf-8"))
    m = j.get("margin") or []
    if len(m) < 2: raise RuntimeError("chip.json 融資資料不足")
    a, b = m[-1], m[-2]
    out = {"date": a[0], "bal_wan": round(a[1] / 1e4, 1), "chg_wan": round((a[1] - b[1]) / 1e4, 1), "ver": ONE}
    if len(m) >= 6:
        out["d5_wan"] = round((a[1] - m[-6][1]) / 1e4, 1)
    out["note"] = "資料來自 repo 內每日盤後存檔的證交所融資餘額（單位：張換算為萬張），只有一個來源。"
    return out


# ---------- 6. 釘選股 ----------
def read_watch():
    if not os.path.exists("watch.txt"):
        open("watch.txt", "w", encoding="utf-8").write("# 釘選股與持股：一行一檔。持股寫「代號 買進日 進場價」，進場價可省略。# 後面是備註。\n00631L\n")
    return [l.split("#")[0].split()[0] for l in open("watch.txt", encoding="utf-8") if l.split("#")[0].strip()]  # 只取代號；後面的買進日、進場價給推播用


STOCK_NAMES = {}


def stock_names():
    if STOCK_NAMES: return STOCK_NAMES
    try:
        for r in jget("https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockInfo" + ("&token=" + TOKEN if TOKEN else "")).get("data", []):
            STOCK_NAMES[r["stock_id"]] = r["stock_name"]
    except Exception as e:
        log("   名稱表失敗 " + str(e)[:60])
    return STOCK_NAMES


def load_bars(code, data):
    st = (data.get("stocks") or {}).get(code)
    if st and st.get("d"):
        return st["d"], st.get("mg"), "data.json"
    px = fm("TaiwanStockPrice", code, (TODAY - dt.timedelta(430)).isoformat())
    bars = [[r["date"], r["open"], r["max"], r["min"], r["close"], round(r["Trading_Volume"] / 1000)] for r in px if r["close"] > 0 and r["open"] > 0]
    mg = None
    try:
        mg = [[r["date"], r["MarginPurchaseTodayBalance"], r["MarginPurchaseTodayBalance"] - r["MarginPurchaseYesterdayBalance"], r.get("ShortSaleTodayBalance"), r.get("MarginPurchaseLimit")]
              for r in fm("TaiwanStockMarginPurchaseShortSale", code, (TODAY - dt.timedelta(60)).isoformat())]
    except Exception as e:
        log("   %s 融資券失敗 %s" % (code, str(e)[:60]))
    return bars, mg, "FinMind"


def levels(bars):
    """簡易壓力支撐：均線與近 20／60／250 日高低中，離現價最近的各兩個。和個股頁的壓撐區算法不同。"""
    c = bars[-1][4]; cand = []
    cl = [b[4] for b in bars]
    for n in (5, 20, 60):
        if len(cl) >= n: cand.append(("MA%d" % n, sum(cl[-n:]) / n))
    for n in (20, 60, 250):
        if len(bars) >= n:
            cand.append(("近%d日高" % n, max(b[2] for b in bars[-n:])))
            cand.append(("近%d日低" % n, min(b[3] for b in bars[-n:])))
    up = sorted([(v, k) for k, v in cand if v > c * 1.0005])
    dn = sorted([(v, k) for k, v in cand if v < c * 0.9995], reverse=True)
    def pack(L):
        res = []
        for v, k in L:
            if res and abs(res[-1]["_v"] - v) < 1e-4 * max(1, v):
                res[-1]["label"] += "／" + k
            elif len(res) < 2:
                res.append({"label": k, "price": round(v, 2), "gap_pct": round((v / c - 1) * 100, 2), "_v": v})
        for r in res: r.pop("_v", None)
        return res
    return pack(up), pack(dn)


def watch(codes):
    try:
        data = json.load(open("data.json", encoding="utf-8"))
    except Exception:
        data = {}
    names = stock_names()
    out = []
    for code in codes:
        it = {"code": code, "name": names.get(code, ""), "warn": []}
        try:
            bars, mg, src = load_bars(code, data)
            it["src"] = src
            if len(bars) < 10: raise RuntimeError("價格資料不足（%d 根）" % len(bars))
            # 分割／減資偵測：單日跳動超過 35%，只用跳動之後的 K
            jump = None
            for i in range(1, len(bars)):
                if bars[i - 1][4] and abs(bars[i][4] / bars[i - 1][4] - 1) > 0.35: jump = i
            use = bars
            if jump is not None:
                use = bars[jump:]
                it["warn"].append("%s 有單日 %.0f%% 的跳動，可能是分割或減資未還原；壓力支撐只用跳動之後的 %d 根 K。" % (bars[jump][0], (bars[jump][4] / bars[jump - 1][4] - 1) * 100, len(use)))
            last = bars[-1]; prev = bars[-2]
            it.update(date=last[0], close=last[4], pct=round((last[4] / prev[4] - 1) * 100, 2), vol=last[5])
            v20 = [b[5] for b in bars[-21:-1]]
            if v20 and sum(v20): it["vol_ratio"] = round(last[5] / (sum(v20) / len(v20)), 2)
            if len(use) >= 20:
                it["up"], it["dn"] = levels(use)
            else:
                it["warn"].append("可用 K 棒不足 20 根，不算壓力支撐。")
            if mg and len(mg) >= 2:
                b = [r[1] for r in mg]; lastm = mg[-1]
                it["margin"] = {"date": lastm[0], "bal": b[-1], "d5_pct": round((b[-1] / b[-6] - 1) * 100, 1) if len(b) > 5 and b[-6] else None,
                                "ratio": round(lastm[3] / lastm[1] * 100, 1) if lastm[3] is not None and lastm[1] else None,
                                "use": round(lastm[1] / lastm[4] * 100, 1) if lastm[4] else None}
            # 第二來源核對收盤價
            ver = ONE
            for suf in (".TW", ".TWO"):
                try:
                    meta, yb = yahoo(code + suf, "10d")
                    yd = {us_date(t + 8 * 3600 - 0): c for t, c in yb}   # 台股 K 時間為當地開盤，換算成台灣日期
                    yc = yd.get(last[0])
                    if yc is not None:
                        ver = OK if abs(yc - last[4]) / last[4] <= 0.005 else BAD
                        it["chk"] = "Yahoo %s 收盤 %.2f" % (last[0], yc)
                        break
                except Exception:
                    continue
            if ver == ONE: it["chk"] = "Yahoo 沒有同日資料"
            it["ver"] = ver
        except Exception as e:
            it["ver"] = NONE; it["err"] = str(e)[:100]; log("   %s 失敗 %s" % (code, e))
        out.append(it)
    return {"items": out}


# ---------- 7. 新聞（只放標題、來源、時間、連結） ----------
BLOCK = ("cmoney", "股市爆料", "ptt", "dcard", "mobile01", "巴哈", "痞客邦", "pixnet", "facebook", "youtube", "tiktok", "抖音", "threads", "instagram", "line today")


def rss(q, limit, hours=40):
    url = "https://news.google.com/rss/search?q=%s&hl=zh-TW&gl=TW&ceid=TW:zh-Hant" % urllib.parse.quote(q)
    root = ET.fromstring(get(url))
    res, seen = [], set()
    for it in root.findall(".//item"):
        title = (it.findtext("title") or "").strip(); src = it.find("source"); sname = (src.text if src is not None else "") or ""
        if sname and title.endswith(" - " + sname): title = title[: -len(sname) - 3]
        if any(b in sname.lower() or b in title.lower() for b in BLOCK): continue
        try: t = parsedate_to_datetime(it.findtext("pubDate")).astimezone(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=8)
        except Exception: continue
        if (NOW + dt.timedelta(hours=8) - t).total_seconds() > hours * 3600: continue
        k = re.sub(r"\W", "", title)[:24]
        if k in seen: continue
        seen.add(k)
        res.append({"t": title, "s": sname, "time": t.strftime("%m/%d %H:%M"), "u": it.findtext("link") or "", "ts": t.isoformat()})
    res.sort(key=lambda x: x["ts"], reverse=True)
    return res[:limit]


def cnbc(limit=5):
    root = ET.fromstring(get("https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839069"))
    res = []
    for it in root.findall(".//item")[:limit]:
        try: t = parsedate_to_datetime(it.findtext("pubDate")).astimezone(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=8)
        except Exception: continue
        res.append({"t": (it.findtext("title") or "").strip(), "s": "CNBC", "time": t.strftime("%m/%d %H:%M"), "u": it.findtext("link") or ""})
    return res


def translate(text):
    """英文標題轉繁體中文（Google 翻譯的免金鑰介面，非官方；失敗就回傳 None，頁面只顯示英文）"""
    u = "https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=zh-TW&dt=t&q=" + urllib.parse.quote(text)
    j = json.loads(get(u, tries=2).decode("utf-8"))
    z = "".join(p[0] for p in j[0] if p and p[0])
    return z.strip() or None


def news(codes):
    out = {"tw": [], "us": [], "cnbc": [], "stock": {}}
    for k, q, n in (("tw", "台股 when:1d", 10), ("us", "美股 收盤 when:1d", 8)):
        try: out[k] = rss(q, n)
        except Exception as e: log("   新聞 %s 失敗 %s" % (k, e))
    try: out["cnbc"] = cnbc()
    except Exception as e: log("   CNBC 失敗 %s" % e)
    fails = 0
    for x in out["cnbc"]:
        try: x["zh"] = translate(x["t"])
        except Exception as e:
            fails += 1; log("   翻譯失敗 %s" % str(e)[:60])
            if fails >= 2: break
    names = stock_names()
    for c in codes:
        try: out["stock"][c] = rss("%s %s when:2d" % (names.get(c, ""), c), 2, hours=60)
        except Exception as e: log("   個股新聞 %s 失敗 %s" % (c, e))
    return out


# ---------- 重點句（只描述數字，不給建議） ----------
def vt(o):
    v = o.get("ver")
    return "" if v == OK else "【核對：%s】" % v


def headlines(R):
    L = []
    u = R.get("us", {})
    if u.get("ok"):
        d = {i["n"]: i for i in u["items"] if "pct" in i}
        parts = ["%s %+.2f%%" % (k.split(" ")[0], d[k]["pct"]) for k in ("費城半導體 SOX", "那斯達克", "標普 500", "道瓊") if k in d]
        bad = [k.split(" ")[0] for k in d if d[k].get("ver") not in (OK,)]
        if parts: L.append("美股前一個交易日：" + "、".join(parts) + "。" + ("【核對未通過：" + "、".join(bad) + "】" if bad else ""))
        big = [i for i in d.values() if abs(i["pct"]) >= 5 and i["n"] != "恐慌指數 VIX"]
        for i in big: L.append("%s 單日 %+.2f%%，波動很大。" % (i["n"], i["pct"]))
        if "恐慌指數 VIX" in d: L.append("VIX %.2f（前一日 %.2f，%+.2f%%）。" % (d["恐慌指數 VIX"]["close"], d["恐慌指數 VIX"]["prev"], d["恐慌指數 VIX"]["pct"]))
    n = R.get("night", {})
    if n.get("ok"):
        s = "台指期夜盤（近月）%s：%s 點，較日盤收盤 %+.0f 點（%+.2f%%）；成交 %s 口。" % (n["status"], format(n["close"], ",.0f"), n.get("vs_day_pts", n["diff"] or 0), n.get("vs_day_pct", n["pct"] or 0), format(n["vol"] or 0, ",.0f"))
        L.append(s + vt(n))
    f = R.get("foreign", {})
    if f.get("ok"):
        L.append("外資臺股期貨（%s）：空單 %s 口、淨空單 %s 口；較前一日空單 %+d、淨 %+d；近 5 日空單 %+d、淨 %+d。" % (f["date"], format(f["short"], ",.0f"), format(-f["net"], ",.0f") if f["net"] < 0 else "淨多 " + format(f["net"], ",.0f"), f["d1_short"], f["d1_net"], f["d5_short"], f["d5_net"]) + vt(f))
    x = R.get("fx", {})
    if x.get("ok"): L.append("美元兌台幣（即期中間價 %s）：%.3f，較前一日 %+.3f。" % (x["date"], x["mid"], x["chg"]) + vt(x))
    m = R.get("margin", {})
    if m.get("ok"): L.append("大盤融資餘額（%s）：%s 萬張，較前一日 %+.1f 萬張。" % (m["date"], format(m["bal_wan"], ",.1f"), m["chg_wan"]) + vt(m))
    return L


def main():
    R = {}
    R["us"] = sec("美股", us)
    R["night"] = sec("台指期夜盤", night)
    try:
        nj = json.load(open("night.json", encoding="utf-8")); t = nj.get("today") or {}
        if R["night"].get("ok") and t.get("date") == TODAY.strftime("%Y-%m-%d"):
            R["night"]["scn"] = {k: t.get(k) for k in ("label", "strength", "text", "share", "fx", "history", "why")}
            R["night"]["note"] = "夜盤量佔比與外資夜盤淨額來自 night.json（期交所每日行情、盤後三大法人下載）。"
    except Exception as e:
        log("night.json 讀取失敗：%s" % e)
    R["foreign"] = sec("外資期貨", foreign)
    R["fx"] = sec("匯率", fx)
    R["margin"] = sec("大盤融資", market_margin)
    codes = read_watch()
    R["watch"] = sec("釘選股 " + ",".join(codes), lambda: watch(codes))
    R["news"] = sec("新聞", lambda: news(codes))
    R["headlines"] = headlines(R)
    R["twvix"] = {"ok": False, "error": "臺灣 VIX 還沒有確認的公開來源，未接入。"}
    R["generated"] = (NOW + dt.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
    R["disclaimer"] = "以下只整理公開資料與數字，不是買賣建議，也不預測今天的走勢。"
    json.dump(R, open("premarket.json", "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    open("premarket.html", "w", encoding="utf-8").write(HTML.replace("__DATA__", json.dumps(R, ensure_ascii=False).replace("</", "<\\/")))
    open("premarket_log.txt", "w", encoding="utf-8").write("\n".join(LOG))
    log("完成 %s" % R["generated"])


HTML = '<!doctype html>\n<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">\n<title>盤前摘要</title>\n<style>\n:root{--bg:#f6f7f9;--card:#fff;--fg:#111827;--mut:#6b7280;--line:#e5e7eb;--up:#dc2626;--dn:#16a34a;--ok:#15803d;--okb:#dcfce7;--one:#b45309;--oneb:#fef3c7;--bad:#b91c1c;--badb:#fee2e2;--non:#4b5563;--nonb:#e5e7eb;--lk:#2563eb}\n@media(prefers-color-scheme:dark){:root{--bg:#0b0f14;--card:#141a22;--fg:#e5e7eb;--mut:#9ca3af;--line:#243041;--up:#f87171;--dn:#4ade80;--ok:#86efac;--okb:#14532d;--one:#fcd34d;--oneb:#422006;--bad:#fca5a5;--badb:#450a0a;--non:#d1d5db;--nonb:#374151;--lk:#93c5fd}}\n*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.6 system-ui,"Noto Sans TC","PingFang TC","Microsoft JhengHei",sans-serif}\n.w{max-width:860px;margin:0 auto;padding:14px 16px 40px}\nh1{font-size:20px;margin:6px 0 2px}h2{font-size:16px;margin:0 0 8px}.m{color:var(--mut);font-size:13px}\n.c{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:12px 0}\n.dis{border-left:4px solid var(--one);padding:8px 12px;background:var(--card);margin:10px 0;font-size:14px}\ntable{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{padding:5px 6px;border-top:1px solid var(--line);text-align:right;font-size:14px;vertical-align:top}th:first-child,td:first-child{text-align:left}th{color:var(--mut);font-weight:500;border-top:0}\n.tw{overflow-x:auto}\n.t{display:inline-block;font-size:12px;padding:1px 7px;border-radius:9px;white-space:nowrap}\n.t.ok{background:var(--okb);color:var(--ok)}.t.one{background:var(--oneb);color:var(--one)}.t.bad{background:var(--badb);color:var(--bad)}.t.non{background:var(--nonb);color:var(--non)}\n.u{color:var(--up)}.d{color:var(--dn)}\nul{margin:4px 0;padding-left:20px}li{margin:3px 0}a{color:var(--lk);text-decoration:none}\n.nw li{list-style:none;margin-left:-20px}.nw .s{color:var(--mut);font-size:12px}\n.w2{background:var(--oneb);color:var(--one);padding:6px 10px;border-radius:8px;font-size:13px;margin:6px 0}\n</style></head><body><div class="w">\n<h1>盤前摘要</h1><div class="m" id="gen"></div>\n<div class="dis" id="dis"></div>\n<div id="app"></div>\n<div class="dis">資料來源：期交所（官網下載、OpenAPI、MIS）、Yahoo Finance、FinMind、Cboe、Google 新聞、CNBC。每個數字旁的標籤代表核對結果：「兩源一致」＝兩個獨立來源對得上；「僅單一來源」＝只有一個來源，或第二來源失敗；「不一致」＝兩邊對不上，先別採信；「無資料」＝沒有抓到。<br><a href="index.html">回監盤首頁</a></div>\n</div>\n<script id="d" type="application/json">__DATA__</script>\n<script>\nconst R=JSON.parse(document.getElementById(\'d\').textContent);\nconst esc=s=>String(s==null?\'\':s).replace(/[&<>"]/g,c=>({\'&\':\'&amp;\',\'<\':\'&lt;\',\'>\':\'&gt;\',\'"\':\'&quot;\'}[c]));\nconst fmt=(x,n=0)=>x==null||isNaN(x)?\'—\':Number(x).toLocaleString(\'en-US\',{minimumFractionDigits:n,maximumFractionDigits:n});\nconst sg=(x,n=2)=>x==null||isNaN(x)?\'—\':(x>0?\'+\':\'\')+Number(x).toFixed(n);\nconst cl=x=>x>0?\'u\':x<0?\'d\':\'\';\nconst tag=v=>{const m={\'兩源一致\':\'ok\',\'僅單一來源\':\'one\',\'不一致\':\'bad\',\'無資料\':\'non\'};return `<span class="t ${m[v]||\'non\'}">${esc(v||\'無資料\')}</span>`};\nconst link=u=>/^https?:\\/\\//.test(u)?u:\'#\';\nconst card=(t,body)=>`<div class="c"><h2>${t}</h2>${body}</div>`;\nconst err=s=>s.ok?\'\':`<div class="w2">這一段沒有抓到：${esc(s.error)}</div>`;\nlet h=\'\';\ndocument.getElementById(\'gen\').textContent=\'產生時間 \'+R.generated+\'（台灣時間）\';\ndocument.getElementById(\'dis\').textContent=R.disclaimer+\'僅供參考。\';\n// 重點\nh+=card(\'重點（只列數字）\',R.headlines.length?\'<ul>\'+R.headlines.map(x=>\'<li>\'+esc(x)+\'</li>\').join(\'\')+\'</ul>\':\'<div class="m">沒有可用的資料。</div>\');\n// 美股\n(function(){const s=R.us;let b=err(s);if(s.ok){b+=\'<div class="tw"><table><tr><th>項目</th><th>收盤</th><th>漲跌</th><th>日期</th><th>核對</th></tr>\'+s.items.map(i=>i.close==null?`<tr><td>${esc(i.n)}</td><td colspan="3">${esc(i.err||\'\')}</td><td>${tag(i.ver)}</td></tr>`:`<tr><td>${esc(i.n)}</td><td>${fmt(i.close,2)}</td><td class="${cl(i.pct)}">${sg(i.pct)}%</td><td>${esc(i.date)}</td><td>${tag(i.ver)}<div class="m">${esc(i.chk||\'\')}</div></td></tr>`).join(\'\')+\'</table></div><div class="m">只採用已收盤的日 K；盤中的那根不算。指數用對應 ETF（SOXX、QQQ、SPY、DIA）核對方向與幅度，VIX 用 Cboe 官方資料核對。</div>\'}h+=card(\'美股與恐慌指數\',b)})();\n// 夜盤\n(function(){const n=R.night;let b=err(n);if(n.ok){b+=`<table><tr><td>契約</td><td>${esc(n.contract)}</td></tr><tr><td>狀態</td><td>${esc(n.status)}（最後成交時間 ${esc(n.ctime)}）</td></tr><tr><td>夜盤價</td><td>${fmt(n.close)}</td></tr><tr><td>對日盤收盤${n.day_close?\'（\'+esc(n.day_date)+\' \'+fmt(n.day_close)+\'）\':\'\'}</td><td class="${cl(n.vs_day_pts)}">${n.vs_day_pts==null?\'—\':sg(n.vs_day_pts,0)+\' 點（\'+sg(n.vs_day_pct)+\'%）\'}</td></tr><tr><td>期交所標示漲跌（相對前一日結算價）</td><td class="${cl(n.diff)}">${sg(n.diff,0)} 點（${sg(n.pct)}%）</td></tr><tr><td>夜盤成交量</td><td>${fmt(n.vol)} 口</td></tr><tr><td>核對</td><td>${tag(n.ver)}</td></tr></table><ul class="m">${(n.checks||[]).map(x=>\'<li>\'+esc(x)+\'</li>\').join(\'\')}<li>${esc(n.note)}</li>${n.scn?`<li><b>夜盤劇本：${esc(n.scn.label)}${n.scn.strength?\'（\'+esc(n.scn.strength)+\'）\':\'\'}</b>　${esc(n.scn.text)}${n.scn.why&&n.scn.why.length?\'（\'+esc(n.scn.why.join(\'；\'))+\'）\':\'\'}</li><li>夜盤量佔比 ${n.scn.share==null?\'—\':n.scn.share+\'%\'}｜外資夜盤淨額 ${sg(n.scn.fx,0)} 口</li>${n.scn.history?\'<li>\'+esc(n.scn.history)+\'</li>\':\'\'}`:\'<li>夜盤劇本：今天的 night.json 還沒產生</li>\'}</ul>`}h+=card(\'台指期夜盤\',b)})();\n// 外資期貨\n(function(){const f=R.foreign;let b=err(f);if(f.ok){b+=`<table><tr><td>資料日期</td><td>${esc(f.date)} ${tag(f.ver)}</td></tr><tr><td>多單未平倉</td><td>${fmt(f.long)} 口</td></tr><tr><td>空單未平倉</td><td>${fmt(f.short)} 口</td></tr><tr><td>淨未平倉</td><td class="${cl(f.net)}">${fmt(f.net)} 口</td></tr><tr><td>較前一日：空單／淨</td><td>${sg(f.d1_short,0)} ／ ${sg(f.d1_net,0)}</td></tr><tr><td>近 5 日（${esc(f.d5_from)} 起）：空單／淨</td><td>${sg(f.d5_short,0)} ／ ${sg(f.d5_net,0)}</td></tr></table><div class="tw"><table><tr><th>日期</th><th>空單</th><th>淨</th></tr>${f.hist.map(x=>`<tr><td>${esc(x.date)}</td><td>${fmt(x.short)}</td><td>${fmt(x.net)}</td></tr>`).join(\'\')}</table></div><ul class="m">${f.checks.map(x=>\'<li>\'+esc(x)+\'</li>\').join(\'\')}<li>只看「臺股期貨」外資及陸資，不含小型、微型臺指。「淨」為負＝淨空。</li></ul>`}h+=card(\'外資期貨（臺股期貨）\',b)})();\n// 匯率 + 大盤融資\n(function(){const x=R.fx,m=R.margin;let b=err(x);if(x.ok)b+=`<table><tr><td>美元兌台幣 即期中間價（${esc(x.date)}）</td><td>${fmt(x.mid,3)} <span class="${cl(x.chg)}">${sg(x.chg,3)}</span> ${tag(x.ver)}</td></tr><tr><td>即期買／賣</td><td>${x.buy} ／ ${x.sell}</td></tr><tr><td>核對</td><td class="m">${esc(x.chk)}</td></tr></table>`;\nb+=err(m);if(m.ok)b+=`<table><tr><td>大盤融資餘額（${esc(m.date)}）</td><td>${fmt(m.bal_wan,1)} 萬張 ${tag(m.ver)}</td></tr><tr><td>較前一日</td><td class="${cl(m.chg_wan)}">${sg(m.chg_wan,1)} 萬張</td></tr>${m.d5_wan==null?\'\':`<tr><td>近 5 日</td><td class="${cl(m.d5_wan)}">${sg(m.d5_wan,1)} 萬張</td></tr>`}</table><div class="m">${esc(m.note)}</div>`;\nh+=card(\'匯率與大盤融資\',b)})();\n// 釘選股\n(function(){const w=R.watch;let b=err(w);if(w.ok)b+=w.items.map(i=>{if(i.close==null)return `<div class="c"><h2>${esc(i.code)} ${esc(i.name)} ${tag(i.ver)}</h2><div class="w2">${esc(i.err||\'沒有資料\')}</div></div>`;\nconst lv=(L,t)=>L&&L.length?`<tr><td>${t}</td><td>${L.map(z=>`${esc(z.label)} ${fmt(z.price,2)}（${sg(z.gap_pct)}%）`).join(\'；\')}</td></tr>`:\'\';\nconst mg=i.margin?`<tr><td>融資餘額（${esc(i.margin.date)}）</td><td>${fmt(i.margin.bal)} 張${i.margin.d5_pct==null?\'\':\'，近 5 日 \'+sg(i.margin.d5_pct,1)+\'%\'}</td></tr><tr><td>券資比／融資使用率</td><td>${i.margin.ratio==null?\'—\':i.margin.ratio+\'%\'} ／ ${i.margin.use==null?\'—\':i.margin.use+\'%\'}</td></tr>`:\'<tr><td>融資券</td><td class="m">沒有資料（ETF 或資料來源沒有）</td></tr>\';\nreturn `<div class="c" style="margin:8px 0"><h2>${esc(i.code)} ${esc(i.name)} ${tag(i.ver)}</h2>${(i.warn||[]).map(x=>`<div class="w2">⚠ ${esc(x)}</div>`).join(\'\')}<table><tr><td>收盤（${esc(i.date)}）</td><td>${fmt(i.close,2)} <span class="${cl(i.pct)}">${sg(i.pct)}%</span></td></tr><tr><td>成交量／量比</td><td>${fmt(i.vol)} 張／${i.vol_ratio==null?\'—\':i.vol_ratio}</td></tr>${lv(i.up,\'上方壓力（簡易）\')}${lv(i.dn,\'下方支撐（簡易）\')}${mg}</table><div class="m">${esc(i.chk||\'\')}｜資料：${esc(i.src)}</div></div>`}).join(\'\')+\'<div class="m">壓力支撐為簡易版：均線與近 20／60／250 日高低中離現價最近的位置，和個股頁 K 線圖的壓撐區算法不同，只是參考。</div>\';h+=card(\'釘選股\',b)})();\n// 新聞\n(function(){const n=R.news;let b=err(n);if(n.ok){const L=a=>a&&a.length?\'<ul class="nw">\'+a.map(x=>`<li><a href="${esc(link(x.u))}" target="_blank" rel="noopener">${esc(x.zh||x.t)}</a>${x.zh?`<div class="s">${esc(x.t)}</div>`:\'\'}<div class="s">${esc(x.s)}｜${esc(x.time)}${x.zh?\'｜機器翻譯\':\'\'}</div></li>`).join(\'\')+\'</ul>\':\'<div class="m">沒有抓到。</div>\';\nb+=\'<h2>台股</h2>\'+L(n.tw)+\'<h2>美股</h2>\'+L(n.us)+\'<h2>CNBC（英文，附機器翻譯）</h2>\'+L(n.cnbc);\nconst w=R.watch.ok?R.watch.items:[];Object.keys(n.stock||{}).forEach(c=>{const nm=(w.find(i=>i.code===c)||{}).name||\'\';b+=`<h2>${esc(c)} ${esc(nm)}</h2>`+L(n.stock[c])});b+=\'<div class="m">只列標題、來源、時間與連結，不做摘要，不標利多利空；已過濾論壇與社群貼文。機器翻譯可能把專有名詞或金融用語翻錯，以英文原題為準。</div>\'}h+=card(\'新聞標題\',b)})();\ndocument.getElementById(\'app\').innerHTML=h;\n</script></body></html>\n'

if __name__ == "__main__":
    main()
