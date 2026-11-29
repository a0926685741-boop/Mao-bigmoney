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


# ===== 第二版：只查還沒確定的三件事 =====

def ah(a, b, cid="TXF"):
    st, raw = get("https://www.taifex.com.tw/cht/3/futContractsDateAhDown",
                  data=urllib.parse.urlencode({"queryStartDate": ymd(a), "queryEndDate": ymd(b), "commodityId": cid}).encode())
    return [r for r in csv.reader(io.StringIO(dec(raw))) if len(r) > 7 and re.match(r"\d{4}/", r[0])], dec(raw)


# A. 外資夜盤淨額：最近 12 天完整內容（跟「11/25 外資夜盤淨空 3,892 口」對照）
def tA():
    rows, raw = ah(TODAY - dt.timedelta(12), TODAY)
    log("欄位：日期,商品,身份別,多方口數,空方口數,多空淨額（口）")
    for r in rows:
        if "外資" in r[2]:
            log("  %s %s %s 多%s 空%s 淨%s" % (r[0], r[1], r[2], r[3], r[5], r[7]))
    if not rows:
        log("  沒有資料，原始內容：" + re.sub(r"\s+", " ", raw)[:400])


# B. 外資夜盤淨額：歷史能回溯多久、一次能抓多長
def tB():
    for a, b in [(TODAY - dt.timedelta(31), TODAY), (TODAY - dt.timedelta(90), TODAY),
                 (dt.date(2025, 11, 1), dt.date(2025, 11, 30)), (dt.date(2024, 5, 1), dt.date(2024, 5, 31)),
                 (dt.date(2023, 5, 1), dt.date(2023, 5, 31)), (dt.date(2022, 5, 1), dt.date(2022, 5, 31)),
                 (dt.date(2021, 5, 1), dt.date(2021, 5, 31)), (dt.date(2020, 5, 1), dt.date(2020, 5, 31))]:
        try:
            rows, raw = ah(a, b)
            fx = [r for r in rows if "外資" in r[2]]
            log("%s~%s：外資 %d 筆（%s ~ %s）%s" % (ymd(a), ymd(b), len(fx), fx[0][0] if fx else "-", fx[-1][0] if fx else "-",
                                                 "" if fx else "原始：" + re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw))[:160]))
        except Exception as e:
            log("%s~%s：失敗 %s" % (ymd(a), ymd(b), e))
        time.sleep(1)


# C. 外資日盤（盤前要的近 5 日未平倉）：原本的下載回傳錯誤頁，看錯誤內容並換幾種問法
def tC():
    s, e = ymd(TODAY - dt.timedelta(16)), ymd(TODAY)
    tries = [
        ("原本參數", "https://www.taifex.com.tw/cht/3/futContractsDateDown", {"queryStartDate": s, "queryEndDate": e, "commodityId": "TXF"}),
        ("加 queryType", "https://www.taifex.com.tw/cht/3/futContractsDateDown", {"queryType": "1", "queryStartDate": s, "queryEndDate": e, "commodityId": "TXF"}),
        ("短區間 7 天", "https://www.taifex.com.tw/cht/3/futContractsDateDown", {"queryStartDate": ymd(TODAY - dt.timedelta(7)), "queryEndDate": e, "commodityId": "TXF"}),
        ("全部商品", "https://www.taifex.com.tw/cht/3/futContractsDateDown", {"queryStartDate": s, "queryEndDate": e, "commodityId": ""}),
    ]
    for name, u, d in tries:
        try:
            st, raw = get(u, data=urllib.parse.urlencode(d).encode(), headers={"Referer": "https://www.taifex.com.tw/cht/3/futContractsDate"})
            t = dec(raw)
            rows = [r for r in csv.reader(io.StringIO(t)) if len(r) > 13 and "外資" in r[2]]
            log("%s → %s，%d bytes，外資列 %d" % (name, st, len(raw), len(rows)))
            if rows:
                log("  表頭：" + t.splitlines()[0][:300])
                for r in rows[-3:]: log("  " + ",".join(x.strip() for x in r[:15]))
                break
            log("  內容：" + re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))[:300])
        except Exception as ex:
            log("%s → 失敗 %s" % (name, ex))
        time.sleep(1)
    # 對照：OpenAPI 外資日盤（盤前程式目前用的備援）
    try:
        st, b = get("https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate")
        j = json.loads(dec(b))
        fx = [x for x in j if "外資" in json.dumps(x, ensure_ascii=False) and "臺股期貨" in json.dumps(x, ensure_ascii=False)]
        log("OpenAPI 外資日盤：共 %d 筆，臺股期貨外資：%s" % (len(j), json.dumps(fx[:1], ensure_ascii=False)[:500]))
    except Exception as e:
        log("OpenAPI 失敗：%s" % e)


# D. 夜盤量佔比要用的量：同一天各月份合計（一般 vs 盤後）
def tD():
    st, raw = get("https://www.taifex.com.tw/cht/3/dlFutDataDown",
                  data=urllib.parse.urlencode({"down_type": "1", "commodity_id": "TX", "queryStartDate": ymd(TODAY - dt.timedelta(8)), "queryEndDate": ymd(TODAY)}).encode())
    rows = [r for r in csv.reader(io.StringIO(dec(raw))) if len(r) > 17 and r[1].strip() == "TX" and re.match(r"\d{4}/", r[0])]
    agg = {}
    for r in rows:
        if "/" in r[2]: continue  # 跳過價差單
        k = (r[0], r[17].strip())
        try: agg[k] = agg.get(k, 0) + int(r[9] or 0)
        except ValueError: pass
    for k in sorted(agg): log("  %s %s 各月合計量 %s" % (k[0], k[1], agg[k]))


log("=" * 60)
log("夜盤探測 第二版 執行時間 台灣 %s" % TW.strftime("%Y-%m-%d %H:%M"))
safe("A 外資夜盤淨額 最近 12 天", tA)
safe("B 外資夜盤淨額 歷史能回溯多久", tB)
safe("C 外資日盤 為何抓不到、換問法", tC)
safe("D 夜盤量佔比用的成交量", tD)
with open("probe_night.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(OUT) + "\n")
