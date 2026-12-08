# -*- coding: utf-8 -*-
"""盤中大戶散戶 vs 盤後法人 對照實驗（研究用，不發訊號、不改選股／推播規則）。只用標準函式庫，不需要任何金鑰。

輸入 flow_input.txt：一行一檔一天（來源＝籌碼K 盤中大戶散戶圖的收盤數字）
  日期 代號 大戶累積 散戶累積 [主力]     例：2026-12-08 2301 -1165 +408
  主力（盤後主力買賣超張數）可省略或寫 ?

程式自動補：
  盤中（Yahoo 1 分K，只保留約 7 天，所以每天要跑）：昨收、中午 12:00 漲幅、收盤漲幅、收盤 vs 當日均價（VWAP）
  盤後：外資、投信買賣超（track/inst 快取，沒有就向證交所／櫃買抓）
  之後：隔 1 天、隔 2 天漲跌幅（Yahoo 日K）

型態（暫行規則，只做標記和統計）：
  疑似低接：大戶賣超，但收盤 ≥ 昨收 且 收盤 ≥ 均價
  倒貨警訊（2 個以上＝疑似倒貨）：
    W1 大戶買超且 散戶/大戶 ≥ 0.5
    W2 收盤 < 均價
    W3 中午漲幅比收盤多 0.3% 以上
    W4 大戶賣超且收黑
輸出 track/flow_log.csv（每檔每天一列，算過的盤中數字會存下來）、flow_lab.txt（統計）"""
import csv, json, os, time, datetime as dt, urllib.request

TZ = dt.timezone(dt.timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
INPUT = "flow_input.txt"
LOG = os.path.join("track", "flow_log.csv")
OUT = "flow_lab.txt"
COLS = ["日期", "代號", "大戶", "散戶", "主力", "昨收", "收盤", "收漲%", "午漲%", "均價", "外資", "投信",
        "隔1天%", "隔2天%", "型態", "警訊"]


def num(x):
    try:
        return float(str(x).replace(",", "").replace("+", "").strip())
    except Exception:
        return None


def yahoo(code, interval, rng):
    for suf in (".TW", ".TWO"):
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{code}{suf}?interval={interval}&range={rng}"
        for k in range(3):
            try:
                r = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read())
                res = (r["chart"]["result"] or [None])[0]
                if not res or not res.get("timestamp"):
                    break
                q = res["indicators"]["quote"][0]
                out = [(t, q["close"][i], q["volume"][i] or 0) for i, t in enumerate(res["timestamp"])
                       if q["close"][i] is not None]
                if out:
                    return out
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    break
                time.sleep(2 * (k + 1))
            except Exception:
                time.sleep(2 * (k + 1))
    return []


def daily(code, cache={}):
    """日期 → 收盤"""
    if code not in cache:
        cache[code] = {dt.datetime.fromtimestamp(t, TZ).date().isoformat(): c for t, c, v in yahoo(code, "1d", "3mo")}
    return cache[code]


def intraday(code, d, cache={}):
    """當天 1 分K → (中午 12:00 價, 收盤價, 均價)；超過 7 天就沒有資料"""
    if code not in cache:
        cache[code] = yahoo(code, "1m", "7d")
    bars = [(dt.datetime.fromtimestamp(t, TZ), c, v) for t, c, v in cache[code]]
    bars = [b for b in bars if b[0].date().isoformat() == d]
    if not bars:
        return None
    noon = [b[1] for b in bars if b[0].hour < 12]
    vol = sum(b[2] for b in bars)
    vwap = sum(b[1] * b[2] for b in bars) / vol if vol else None
    return (noon[-1] if noon else None), bars[-1][1], vwap


def inst_of(code, d):
    """外資、投信（張）"""
    try:
        cache = json.load(open(os.path.join("track", "inst", d[:7] + ".json"), encoding="utf-8"))
        v = cache.get(d, {}).get("s", {}).get(code)
        if v:
            return v[0], v[1]
    except Exception:
        pass
    try:
        import inst
        day = dt.date.fromisoformat(d)
        a, _ = inst.twse(day)
        if a and code in a:
            return a[code][0], a[code][1]
        b, _ = inst.tpex(day)
        if b and code in b:
            return b[code][0], b[code][1]
    except Exception as e:
        print(code, d, "法人抓取失敗", e)
    return None, None


def pct(a, b):
    return round((a / b - 1) * 100, 2) if a is not None and b else None


def classify(r):
    big, small = num(r.get("大戶")), num(r.get("散戶"))
    close, prev, vwap = num(r.get("收盤")), num(r.get("昨收")), num(r.get("均價"))
    up, noon = num(r.get("收漲%")), num(r.get("午漲%"))
    w = []
    if big is not None and big > 0 and small is not None and small / big >= 0.5:
        w.append("W1")
    if close is not None and vwap is not None and close < vwap:
        w.append("W2")
    if noon is not None and up is not None and noon - up >= 0.3:
        w.append("W3")
    if big is not None and big < 0 and up is not None and up < 0:
        w.append("W4")
    if len(w) >= 2:
        tag = "疑似倒貨"
    elif big is not None and big < 0 and close is not None and prev and close >= prev and vwap and close >= vwap:
        tag = "疑似低接"
    else:
        tag = "中性"
    return tag, "+".join(w)


def read_input():
    rows = []
    for line in open(INPUT, encoding="utf-8"):
        t = line.split("#")[0].split()
        if len(t) < 4:
            continue
        try:
            dt.date.fromisoformat(t[0])
        except Exception:
            print("略過（日期格式錯）：", line.strip())
            continue
        rows.append({"日期": t[0], "代號": t[1], "大戶": t[2], "散戶": t[3],
                     "主力": t[4] if len(t) > 4 and t[4] != "?" else ""})
    return rows


def load_log():
    try:
        return {(r["日期"], r["代號"]): r for r in csv.DictReader(open(LOG, encoding="utf-8-sig"))}
    except Exception:
        return {}


def fill(r, old):
    for k in COLS:
        if k not in r and old.get(k) not in (None, ""):
            r[k] = old[k]
    code, d = r["代號"], r["日期"]
    days = daily(code)
    ds = sorted(days)
    if d in days:
        i = ds.index(d)
        r.setdefault("收盤", round(days[d], 2))
        if i > 0:
            r.setdefault("昨收", round(days[ds[i - 1]], 2))
        if i + 1 < len(ds):
            r["隔1天%"] = pct(days[ds[i + 1]], days[d])
        if i + 2 < len(ds):
            r["隔2天%"] = pct(days[ds[i + 2]], days[d])
    if r.get("均價") in (None, ""):
        x = intraday(code, d)
        if x:
            noon, close, vwap = x
            r["均價"] = round(vwap, 2) if vwap else ""
            prev = num(r.get("昨收"))
            r["午漲%"] = pct(noon, prev) if noon else ""
    r["收漲%"] = pct(num(r.get("收盤")), num(r.get("昨收")))
    if r.get("外資") in (None, ""):
        f, t = inst_of(code, d)
        if f is not None:
            r["外資"], r["投信"] = int(f), int(t)
    r["型態"], r["警訊"] = classify(r)
    return r


def stats(rows):
    def line(name, rs):
        n = len(rs)
        if not n:
            return f"{name:<10} n=  0"
        fb = [num(r["外資"]) for r in rs if num(r.get("外資")) is not None]
        lb = [num(r["外資"]) + num(r["投信"]) for r in rs if num(r.get("外資")) is not None and num(r.get("投信")) is not None]
        mb = [num(r["主力"]) for r in rs if num(r.get("主力")) is not None]
        n1 = [num(r["隔1天%"]) for r in rs if num(r.get("隔1天%")) is not None]
        n2 = [num(r["隔2天%"]) for r in rs if num(r.get("隔2天%")) is not None]
        rate = lambda xs: f"{sum(x > 0 for x in xs) / len(xs) * 100:3.0f}%({len(xs)})" if xs else "  -"
        avg = lambda xs: f"{sum(xs) / len(xs):+.2f}%" if xs else "-"
        return (f"{name:<8} n={n:3d} | 當天外資買超 {rate(fb)} | 外資+投信買超 {rate(lb)} | 主力買超 {rate(mb)}"
                f" | 隔1天上漲 {rate(n1)} 平均 {avg(n1)} | 隔2天上漲 {rate(n2)} 平均 {avg(n2)}")

    out = ["===== 依型態 =====", line("全部(對照)", rows)]
    for tag in ("疑似低接", "疑似倒貨", "中性"):
        out.append(line(tag, [r for r in rows if r["型態"] == tag]))
    out.append("")
    out.append("===== 單一條件 =====")
    big = lambda r: num(r["大戶"]) or 0
    out.append(line("大戶買超", [r for r in rows if big(r) > 0]))
    out.append(line("大戶賣超", [r for r in rows if big(r) < 0]))
    out.append(line("大戶賣但收紅", [r for r in rows if big(r) < 0 and (num(r.get("收漲%")) or 0) > 0]))
    for w, name in (("W1", "W1散戶跟買"), ("W2", "W2收<均價"), ("W3", "W3午後縮"), ("W4", "W4大戶賣收黑")):
        out.append(line(name, [r for r in rows if w in (r.get("警訊") or "")]))
    return out


def main():
    old = load_log()
    rows = []
    for r in read_input():
        rows.append(fill(r, old.get((r["日期"], r["代號"]), {})))
        time.sleep(0.5)
    rows.sort(key=lambda r: (r["日期"], r["代號"]))
    os.makedirs("track", exist_ok=True)
    with open(LOG, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    now = dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M")
    days = sorted({r["日期"] for r in rows})
    out = [f"更新 {now}｜共 {len(rows)} 筆、{len(days)} 天（暫行規則，資料未滿 3～4 週前只當參考）", ""]
    out += stats(rows)
    out += ["", "===== 最近一天明細 ====="]
    if days:
        for r in [r for r in rows if r["日期"] == days[-1]]:
            out.append(f"{r['代號']} 大戶{r['大戶']} 散戶{r['散戶']} 收{r.get('收漲%')}% 午{r.get('午漲%')}% "
                       f"收{r.get('收盤')}/均{r.get('均價')} 外資{r.get('外資')} 投信{r.get('投信')} 主力{r.get('主力') or '?'}"
                       f" → {r['型態']} {r['警訊']}")
    open(OUT, "w", encoding="utf-8").write("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
