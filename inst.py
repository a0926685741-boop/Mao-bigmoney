# -*- coding: utf-8 -*-
"""個股法人買賣超（證交所 T86、櫃買中心）與外資台指期未平倉：抓取與歷史快取。只用標準函式庫，不需要任何金鑰。
快取：track/inst/YYYY-MM.json  {日期: {"s": {代號: [外資張, 投信張]}, "sum": [全市場外資張, 全市場投信張]}}
用法：
  python inst.py probe 2026-12-02     試抓一天，印出欄位（檢查格式用）
  python inst.py update 5             補抓最近 5 個交易日（每天盤後跑）
  python inst.py backfill 380         補抓最近 380 天（第一次建立歷史用）"""
import json, os, sys, time, datetime as dt, urllib.request, urllib.parse

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "zh-TW,zh;q=0.9"}
DIR = os.path.join("track", "inst")


def get(url, tries=3):
    err = None
    for k in range(tries):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40).read().decode("utf-8-sig"))
        except Exception as e:
            err = e
            time.sleep(4 * (k + 1))
    raise RuntimeError(f"{url[:90]} {err}")


def num(x):
    try:
        return float(str(x).replace(",", "").strip())
    except Exception:
        return None


def pick(fields, *must, avoid=()):
    for i, f in enumerate(fields):
        if all(m in f for m in must) and not any(a in f for a in avoid):
            return i
    return None


def twse(d):
    """證交所 T86：上市個股外資（不含外資自營商）、投信買賣超股數"""
    j = get(f"https://www.twse.com.tw/rwd/zh/fund/T86?date={d.strftime('%Y%m%d')}&selectType=ALL&response=json")
    if j.get("stat") != "OK" or not j.get("data"):
        return None, j.get("stat")
    f = j["fields"]
    ic, iF, iT = pick(f, "代號"), pick(f, "外", "買賣超", avoid=("自營商買賣超",)), pick(f, "投信", "買賣超")
    if None in (ic, iF, iT):
        return None, "欄位對不上：" + "|".join(f)
    out = {}
    for r in j["data"]:
        a, b = num(r[iF]), num(r[iT])
        if a is not None and b is not None:
            out[r[ic].strip()] = [round(a / 1000), round(b / 1000)]
    return out, f


def tpex(d):
    """櫃買中心：上櫃個股外資、投信買賣超股數（舊版 API 已驗證可用，先用；失敗再試新版）"""
    roc = f"{d.year - 1911}/{d.strftime('%m/%d')}"
    try:
        j = get(f"https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php?l=zh-tw&o=json&se=EW&t=D&d={roc}", tries=2)
        rows = j.get("aaData") or []
        if rows:
            out = {}
            for r in rows:   # 舊版欄位：代號,名稱,外資買,賣,買賣超,…,投信買,賣,買賣超（第 4、13 欄）
                a, b = num(r[4]), num(r[13])
                if a is not None and b is not None:
                    out[str(r[0]).strip()] = [round(a / 1000), round(b / 1000)]
            return out, "舊版（固定欄位 4、13）"
    except Exception:
        pass
    try:
        j = get(f"https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade?type=Daily&sect=EW&date={d.strftime('%Y/%m/%d')}&response=json", tries=1)
        t = (j.get("tables") or [{}])[0]
        f, rows = t.get("fields") or [], t.get("data") or []
        if rows and f:
            ic, iF, iT = pick(f, "代號"), pick(f, "外資", "買賣超"), pick(f, "投信", "買賣超")
            if None not in (ic, iF, iT):
                out = {}
                for r in rows:
                    a, b = num(r[iF]), num(r[iT])
                    if a is not None and b is not None:
                        out[str(r[ic]).strip()] = [round(a / 1000), round(b / 1000)]
                return out, f
        if not rows:
            return None, "新版無資料"
    except Exception as e:
        f = str(e)[:120]
    roc = f"{d.year - 1911}/{d.strftime('%m/%d')}"
    j = get(f"https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php?l=zh-tw&o=json&se=EW&t=D&d={roc}")
    rows = j.get("aaData") or j.get("tables", [{}])[0].get("data") or []
    if not rows:
        return None, "舊版無資料"
    out = {}
    for r in rows:   # 舊版欄位：代號,名稱,外資買,賣,買賣超,…,投信買,賣,買賣超（第 4、13 欄）
        a, b = num(r[4]), num(r[13])
        if a is not None and b is not None:
            out[str(r[0]).strip()] = [round(a / 1000), round(b / 1000)]
    return out, "舊版（固定欄位 4、13）"


def taifex_foreign(d0, d1):
    """外資台指期（TXF）多空未平倉淨口數：{日期: 淨口數}"""
    from chip import post, rows, col, chunks
    out = {}
    for a, b in chunks(d0.strftime("%Y/%m/%d"), d1.strftime("%Y/%m/%d")):
        try:
            t = rows(post("https://www.taifex.com.tw/cht/3/futContractsDateDown",
                          {"queryStartDate": a, "queryEndDate": b, "commodityId": "TXF"}))
        except Exception as e:
            print("期交所失敗", a, b, e)
            continue
        h = t[0]
        iD, iW, iN = col(h, "日期"), col(h, "身份"), col(h, "未平倉", "淨額", "口數")
        if iN is None:
            iN = col(h, "未平倉", "淨額")
        if None in (iD, iW, iN):
            print("期交所欄位對不上", "|".join(h)[:200])
            continue
        for r in t[1:]:
            if len(r) > max(iD, iW, iN) and "外資" in r[iW]:
                v = num(r[iN])
                if v is not None:
                    out[r[iD].strip().replace("/", "-")] = v
        time.sleep(3)
    return out


def load(month):
    try:
        return json.load(open(os.path.join(DIR, month + ".json"), encoding="utf-8"))
    except Exception:
        return {}


def save(month, data):
    os.makedirs(DIR, exist_ok=True)
    json.dump({k: data[k] for k in sorted(data)}, open(os.path.join(DIR, month + ".json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))


def keep_codes():
    """只存標的池＋watch.txt 的股票（全市場合計另外存），避免檔案太大"""
    keep = set()
    try:
        keep |= set(json.load(open("cross.json", encoding="utf-8"))["stocks"])
    except Exception:
        pass
    try:
        keep |= set(json.load(open("warrants.json", encoding="utf-8"))["u"])
    except Exception:
        pass
    try:
        for l in open("watch.txt", encoding="utf-8"):
            t = l.split("#")[0].split()
            if t:
                keep.add(t[0])
    except Exception:
        pass
    return keep


def fetch_day(d, keep):
    a, fa = twse(d)
    time.sleep(3)
    if a is None:
        return None
    b, fb = tpex(d)
    time.sleep(2)
    allx = dict(a)
    allx.update(b or {})
    tot = [sum(v[0] for v in a.values()), sum(v[1] for v in a.values())]   # 全市場（上市）合計
    return {"s": {k: v for k, v in allx.items() if k in keep}, "sum": tot, "otc": b is not None}


def run(days, force=False):
    keep = keep_codes()
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    got = 0
    for i in range(days, -1, -1):
        d = today - dt.timedelta(days=i)
        if d.weekday() >= 5:
            continue
        m = d.strftime("%Y-%m")
        cache = load(m)
        k = d.isoformat()
        if k in cache and cache[k].get("otc") and not force:
            continue
        try:
            r = fetch_day(d, keep)
        except Exception as e:
            print(k, "失敗", e)
            continue
        if r is None:
            continue
        cache[k] = r
        save(m, cache)
        got += 1
        print(k, "上市+上櫃", len(r["s"]), "檔", "上櫃OK" if r["otc"] else "上櫃缺")
    print("新增", got, "天")


FUT_LO = -3800   # 一年回測：5日淨空單變化最低三分之一的門檻（約 -3,794 口）
FUT_HI = 800     # 最高三分之一（約 +837 口）


def twii_closes():
    import urllib.request
    u = "https://query1.finance.yahoo.com/v8/finance/chart/%5ETWII?interval=1d&range=1mo"
    j = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read())
    r = j["chart"]["result"][0]
    out = {}
    for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]):
        if c:
            out[dt.datetime.fromtimestamp(t, dt.timezone(dt.timedelta(hours=8))).date().isoformat()] = c
    return out


def fut_update():
    """外資台指期淨未平倉 → track/inst/fut.json，附一行盤前提醒（只供參考）"""
    p = os.path.join("track", "inst", "fut.json")
    old = {}
    if os.path.exists(p):
        old = json.load(open(p, encoding="utf-8")).get("data", {})
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    old.update(taifex_foreign(today - dt.timedelta(days=20), today))
    ks = sorted(old)[-60:]
    data = {k: old[k] for k in ks}
    res = {"data": data}
    if len(ks) >= 6:
        k = ks[-1]
        d1, d5 = data[k] - data[ks[-2]], data[k] - data[ks[-6]]
        past5 = None
        try:
            ic = twii_closes()
            ik = sorted(x for x in ic if x <= k)
            if len(ik) >= 6:
                past5 = (ic[ik[-1]] / ic[ik[-6]] - 1) * 100
        except Exception as e:
            print("加權指數抓不到", e)
        line = f"外資台指期淨未平倉 {data[k]:+,.0f} 口（{k}｜1日 {d1:+,.0f}、5日 {d5:+,.0f}）"
        if d5 <= FUT_LO and past5 is not None and past5 > 0:
            line += f"｜⚠ 空單5日大增、但大盤5日{past5:+.1f}%：一年回測之後5天平均只 +0.19%（平常 +0.93%），漲勢容易變鈍，認購別追高、持股留意"
        elif d5 <= FUT_LO:
            line += "｜空單5日大增（大盤也在跌，回測之後5天反而常反彈，只供參考）"
        elif d5 >= FUT_HI:
            line += "｜空單5日大減：一年回測之後5天平均 +1.70%，偏多"
        else:
            line += "｜變化不大，沒有特別訊號"
        res.update({"last": k, "net": data[k], "d1": d1, "d5": d5, "past5": past5, "note": line + "（參考，不擋進場）"})
        print(res["note"])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(res, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "update"
    if cmd == "probe":
        d = dt.date.fromisoformat(sys.argv[2])
        a, fa = twse(d)
        print("TWSE 欄位", fa)
        print("TWSE 筆數", None if a is None else len(a), "2330", (a or {}).get("2330"), "6672", (a or {}).get("6672"))
        b, fb = tpex(d)
        print("TPEX 欄位", fb)
        print("TPEX 筆數", None if b is None else len(b), "3211", (b or {}).get("3211"), "6510", (b or {}).get("6510"))
        fx = taifex_foreign(d - dt.timedelta(days=10), d)
        print("外資台指期淨口數", fx)
    elif cmd == "update":
        run(int(sys.argv[2]) if len(sys.argv) > 2 else 5)
    elif cmd == "fut":
        fut_update()
    elif cmd == "backfill":
        run(int(sys.argv[2]) if len(sys.argv) > 2 else 380)
