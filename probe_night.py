# -*- coding: utf-8 -*-
# 探測（只讀不改）：外資夜盤多空淨額、夜盤行情歷史能抓多久、加權指數盤中資料、外資日盤為何抓不到
# 結果寫入 probe_night.txt。確認完就可以把這支和 probe_night.yml 一起刪掉。
import urllib.request, urllib.parse, json, csv, io, re, time, datetime as dt

UA = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
OUT = []
TW = dt.datetime.utcnow() + dt.timedelta(hours=8)
TODAY = TW.date()


def log(s=""):
    print(s); OUT.append(str(s))


def get(url, data=None, headers=None, timeout=40):
    h = dict(UA); h.update(headers or {})
    r = urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout)
    return r.status, r.read()


def dec(b):
    for e in ("utf-8-sig", "big5", "cp950"):
        try:
            return b.decode(e)
        except Exception:
            pass
    return b.decode("utf-8", "replace")


def safe(name, fn):
    log("\n#### " + name)
    t0 = time.time()
    try:
        fn()
    except Exception as e:
        log("FAIL %s: %s" % (type(e).__name__, str(e)[:300]))
    log("(%.1fs)" % (time.time() - t0))


def ymd(d): return d.strftime("%Y/%m/%d")


# 1. OpenAPI 有哪些「三大法人／盤後」相關的資料集
def t1():
    for u in ("https://openapi.taifex.com.tw/swagger.json", "https://openapi.taifex.com.tw/v1/swagger.json"):
        try:
            st, b = get(u)
            j = json.loads(dec(b))
            paths = list(j.get("paths", {}).keys())
            log("%s OK，共 %d 個資料集" % (u, len(paths)))
            for p in paths:
                if re.search(r"Institutional|AfterHours|Night|AH", p, re.I):
                    summ = ""
                    for m in j["paths"][p].values():
                        summ = (m.get("summary") or m.get("description") or "")[:80]
                    log("  %s  %s" % (p, summ))
            return
        except Exception as e:
            log("%s 失敗：%s" % (u, e))


# 2. 官網「三大法人－區分各期貨契約」夜盤版本：試幾個可能的網址
def t2():
    s, e = ymd(TODAY - dt.timedelta(10)), ymd(TODAY)
    cands = [
        ("POST", "https://www.taifex.com.tw/cht/3/futContractsDateAhDown", {"queryStartDate": s, "queryEndDate": e, "commodityId": "TXF"}),
        ("POST", "https://www.taifex.com.tw/cht/3/futContractsDateAh", {"queryType": "1", "queryDate": e, "commodityId": "TXF"}),
        ("GET", "https://www.taifex.com.tw/cht/3/futContractsDateAh", None),
        ("POST", "https://www.taifex.com.tw/cht/3/futContractsDateDown", {"queryStartDate": s, "queryEndDate": e, "commodityId": "TXF", "marketCode": "1"}),
    ]
    for m, u, d in cands:
        try:
            st, b = get(u, data=urllib.parse.urlencode(d).encode() if (m == "POST" and d) else None)
            t = dec(b)
            log("%s %s %s → %s，%d bytes，含「外資」=%s，含「盤後/夜盤」=%s" % (m, u.split("/")[-1], d or "", st, len(b), "外資" in t, ("盤後" in t or "夜盤" in t)))
            body = re.sub(r"<[^>]+>", " ", t) if "<html" in t[:500].lower() else t
            body = re.sub(r"\s+", " ", body)
            i = body.find("外資")
            log("  片段：" + (body[max(0, i - 200): i + 400] if i >= 0 else body[:400]))
        except Exception as ex:
            log("%s %s → 失敗 %s" % (m, u.split("/")[-1], ex))


# 3. 外資日盤 CSV：盤前程式抓到 0 筆，看原始內容長什麼樣
def t3():
    s, e = ymd(TODAY - dt.timedelta(16)), ymd(TODAY)
    st, b = get("https://www.taifex.com.tw/cht/3/futContractsDateDown",
                data=urllib.parse.urlencode({"queryStartDate": s, "queryEndDate": e, "commodityId": "TXF"}).encode())
    t = dec(b); lines = t.splitlines()
    log("狀態 %s，%d bytes，%d 行" % (st, len(b), len(lines)))
    for x in lines[:6]: log("  " + x[:200])
    rows = list(csv.reader(io.StringIO(t)))
    hit = [r for r in rows if len(r) > 2 and "外資" in r[2]]
    log("第3欄含「外資」的列：%d；第2欄內容種類：%s" % (len(hit), sorted({r[1] for r in rows if len(r) > 1})[:8]))


# 4. 夜盤行情歷史能抓多久（期貨每日行情下載，含盤後列）
def t4():
    def one(a, b):
        st, raw = get("https://www.taifex.com.tw/cht/3/dlFutDataDown",
                      data=urllib.parse.urlencode({"down_type": "1", "commodity_id": "TX", "queryStartDate": ymd(a), "queryEndDate": ymd(b)}).encode())
        rows = [r for r in csv.reader(io.StringIO(dec(raw))) if len(r) > 17 and r[1].strip() == "TX" and re.match(r"\d{4}/", r[0])]
        ses = {}
        for r in rows: ses[r[17].strip()] = ses.get(r[17].strip(), 0) + 1
        days = sorted({r[0] for r in rows})
        return len(rows), ses, days
    for a, b in [(TODAY - dt.timedelta(31), TODAY), (TODAY - dt.timedelta(95), TODAY - dt.timedelta(60)),
                 (dt.date(2024, 5, 1), dt.date(2024, 5, 31)), (dt.date(2022, 5, 1), dt.date(2022, 5, 31)),
                 (dt.date(2020, 5, 1), dt.date(2020, 5, 31)), (TODAY - dt.timedelta(400), TODAY - dt.timedelta(1))]:
        try:
            n, ses, days = one(a, b)
            log("%s~%s：%d 列，時段 %s，交易日 %d 天（%s ~ %s）" % (ymd(a), ymd(b), n, ses, len(days), days[0] if days else "-", days[-1] if days else "-"))
        except Exception as e:
            log("%s~%s：失敗 %s" % (ymd(a), ymd(b), e))
        time.sleep(1)


# 5. 夜盤日期歸屬：看近月「盤後」列的開盤價接的是哪一天日盤的收盤
def t5():
    st, raw = get("https://www.taifex.com.tw/cht/3/dlFutDataDown",
                  data=urllib.parse.urlencode({"down_type": "1", "commodity_id": "TX", "queryStartDate": ymd(TODAY - dt.timedelta(12)), "queryEndDate": ymd(TODAY)}).encode())
    rows = [r for r in csv.reader(io.StringIO(dec(raw))) if len(r) > 17 and r[1].strip() == "TX" and re.match(r"\d{4}/", r[0])]
    seen = set()
    log("欄位：日期,月份,開,高,低,收,漲跌,量,時段（只列每個日期＋時段的近月）")
    for r in rows:
        k = (r[0], r[17].strip())
        if k in seen: continue
        seen.add(k)
        log("  %s %s 月份%s 開%s 高%s 低%s 收%s 漲跌%s 量%s" % (r[0], r[17].strip(), r[2].strip(), r[3], r[4], r[5], r[6], r[7], r[9]))


# 6. 加權指數：日K 能回溯多久、5 分K 有幾天（用來算 9:00～10:00 走勢）
def t6():
    for itv, rng in (("1d", "10y"), ("5m", "60d"), ("30m", "60d")):
        try:
            st, b = get("https://query1.finance.yahoo.com/v8/finance/chart/%5ETWII?interval=" + itv + "&range=" + rng)
            r = json.loads(b)["chart"]["result"][0]; ts = r.get("timestamp") or []
            f = lambda x: (dt.datetime.utcfromtimestamp(x) + dt.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
            log("^TWII %s/%s：%d 根，%s ~ %s" % (itv, rng, len(ts), f(ts[0]) if ts else "-", f(ts[-1]) if ts else "-"))
            if itv == "5m" and ts:
                last_day = f(ts[-1])[:10]
                bars = [(f(t), r["indicators"]["quote"][0]["open"][i], r["indicators"]["quote"][0]["close"][i]) for i, t in enumerate(ts) if f(t)[:10] == last_day]
                log("  最後一天前 3 根：%s；10:00 附近：%s" % (bars[:3], [b for b in bars if b[0][11:16] in ("09:55", "10:00")]))
        except Exception as e:
            log("^TWII %s 失敗：%s" % (itv, e))


log("=" * 60)
log("夜盤探測 執行時間 台灣 %s" % TW.strftime("%Y-%m-%d %H:%M"))
safe("1 OpenAPI 三大法人／盤後資料集清單", t1)
safe("2 外資夜盤多空淨額（官網候選網址）", t2)
safe("3 外資日盤 CSV 原始內容（找出盤前抓 0 筆的原因）", t3)
safe("4 夜盤行情歷史能回溯多久", t4)
safe("5 夜盤日期歸屬（盤後列接哪一天）", t5)
safe("6 加權指數日K／5分K 範圍", t6)
with open("probe_night.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(OUT) + "\n")
