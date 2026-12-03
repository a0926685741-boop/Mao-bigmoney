# -*- coding: utf-8 -*-
"""Mao 盤中監控（在自己的 Windows 電腦上跑）：30分K 12MA／45MA 金叉死叉，推播到手機 ntfy App。
只用 Python 標準函式庫，不需要安裝任何套件。不需要券商帳號密碼。

用法：
  python live.py          開盤時段監控（08:55～13:36），收盤自動結束
  python live.py test     送一則測試推播到手機
推播主題（等於推播密碼）放在環境變數 NTFY_TOPIC，不要寫在這個檔案裡，也不要 commit 進 repo（repo 是公開的）。

資料：
  盤前清單 cross.json（GitHub 公開 repo，每天盤後由雲端產生：均線、交叉價、週K/大盤/日K 方向、推薦權證、權證成交排行）
  即時價：證交所基本市況報導網站 MIS（約 5 秒更新，屬非官方介面，可能延遲或暫時無法連線）
推播：
  ‼ 確認（30分K 收盤真的交叉）＝最高優先；⚠ 預警（盤中價已逼近／越過交叉價）＝高優先；系統訊息＝低優先
  手機 ntfy App 可以對不同優先等級設定不同鈴聲。"""
import os, sys, json, time, ssl, datetime as dt, urllib.request, urllib.parse, http.cookiejar

RAW = "https://raw.githubusercontent.com/a0926685741-boop/Mao-bigmoney/main/"
NTFY = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
POLL = int(os.environ.get("MAO_POLL_SEC", "20"))       # 幾秒抓一次即時價
TZ = dt.timezone(dt.timedelta(hours=8))
BOUNDS = [(9, 30), (10, 0), (10, 30), (11, 0), (11, 30), (12, 0), (12, 30), (13, 0), (13, 30)]
UA = {"User-Agent": "Mozilla/5.0"}
LOGF = None


def now():
    return dt.datetime.now(TZ)


def log(*a):
    s = now().strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(s, flush=True)
    if LOGF:
        LOGF.write(s + "\n")
        LOGF.flush()


# ---------- 推播 ----------
def push(title, msg, prio=3, tags=None):
    if not TOPIC:
        log("（沒有設定 NTFY_TOPIC，只顯示在畫面）", title, msg)
        return False
    body = json.dumps({"topic": TOPIC, "title": title, "message": msg, "priority": prio, "tags": tags or []}).encode()
    for k in range(3):
        try:
            urllib.request.urlopen(urllib.request.Request(NTFY, data=body, headers={"Content-Type": "application/json"}), timeout=15).read()
            log("推播", title)
            return True
        except Exception as e:
            log("推播失敗，重試", e)
            time.sleep(3)
    return False


def pushed_today(tag):
    """到 ntfy 查今天是否已經有人（電腦或雲端）送過帶這個標籤的通知，避免重複"""
    if not TOPIC:
        return False
    start = int(dt.datetime.combine(now().date(), dt.time(8, 0), TZ).timestamp())
    try:
        u = f"{NTFY}/{urllib.parse.quote(TOPIC)}/json?poll=1&since={start}"
        for line in urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=15).read().decode().splitlines():
            if line.strip() and tag in (json.loads(line).get("tags") or []):
                return True
    except Exception as e:
        log("查 ntfy 紀錄失敗（照常推播）", e)
    return False


# ---------- 均線 ----------
def ma(c, n, back=0):
    if len(c) < n + back:
        return None
    seg = c[len(c) - n - back:len(c) - back]
    return sum(seg) / n


def cross_price(c, f=12, s=45):
    if len(c) < s - 1:
        return None
    p = (f * sum(c[-(s - 1):]) - s * sum(c[-(f - 1):])) / (s - f)
    return p if p > 0 else None


# ---------- 即時價（MIS） ----------
class MIS:
    last_err = ""

    def __init__(self):
        # 使用者 12/03 同意：Python 3.13 起預設的「憑證格式嚴格檢查」會擋掉證交所（憑證缺 Subject Key Identifier 欄位）。
        # 只關掉這一項格式檢查；憑證鏈、有效期限、網域名稱照常驗證。
        ctx = ssl.create_default_context()
        if hasattr(ssl, "VERIFY_X509_STRICT"):
            ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
        self.op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx),
                                              urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.op.addheaders = list(UA.items())
        try:  # 先取得 cookie；首頁網址偶爾變動，失敗不影響報價
            self.op.open("https://mis.twse.com.tw/stock/index.jsp", timeout=15).read()
        except Exception:
            pass

    def quotes(self, keys):
        """keys: ['tse_2330.tw', 'otc_6510.tw']；回傳 {代號: (價格, 時間字串)}"""
        out = {}
        for i in range(0, len(keys), 40):
            q = "|".join(keys[i:i + 40])
            url = ("https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=" + urllib.parse.quote(q, safe="_.|")
                   + "&json=1&delay=0&_=" + str(int(time.time() * 1000)))
            try:
                j = json.loads(self.op.open(url, timeout=15).read().decode("utf-8"))
                self.last_err = ""
            except Exception as e:
                self.last_err = f"{type(e).__name__}: {e}"[:200]
                log("MIS 讀取失敗", self.last_err)
                continue
            for r in j.get("msgArray", []):
                p = None
                for key in ("z", "pz"):
                    try:
                        v = float(r.get(key, "-"))
                        if v > 0:
                            p = v
                            break
                    except ValueError:
                        pass
                if p is None:  # 還沒成交：用最佳買賣價中間
                    try:
                        b = float(r.get("b", "").split("_")[0]); a = float(r.get("a", "").split("_")[0])
                        if b > 0 and a > 0:
                            p = (a + b) / 2
                    except ValueError:
                        pass
                if p:
                    out[r.get("c")] = (p, r.get("t", ""))
            time.sleep(1.5)
        miss = [k for k in keys if k.split("_", 1)[1].split(".")[0] not in out]
        if miss:
            out.update(self.yahoo(miss))
        return out

    # ---------- 備援：證交所抓不到時改用 Yahoo（可能晚幾分鐘） ----------
    ycache = {}
    ylag_log = 0

    def yahoo(self, keys):
        out, lags = {}, []
        for k in keys:
            ex, rest = k.split("_", 1)
            code = rest.split(".")[0]
            sym = "%5ETWII" if code == "t00" else code + (".TW" if ex == "tse" else ".TWO")
            hit = self.ycache.get(sym)
            if hit and time.time() - hit[0] < 60:      # 同一檔 60 秒內不重抓，避免被 Yahoo 擋
                out[code] = hit[1]
                continue
            try:
                u = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1m&range=1d"
                m = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=15).read())["chart"]["result"][0]["meta"]
                p, ts = m.get("regularMarketPrice"), m.get("regularMarketTime")
                if p and ts:
                    t = dt.datetime.fromtimestamp(ts, TZ)
                    if t.date() == now().date():
                        v = (float(p), t.strftime("%H:%M:%S"))
                        self.ycache[sym] = (time.time(), v)
                        out[code] = v
                        lags.append((now() - t).total_seconds() / 60)
            except Exception as e:
                log("Yahoo 備援也失敗", sym, type(e).__name__)
            time.sleep(0.3)
        if out and time.time() - self.ylag_log > 600:
            self.ylag_log = time.time()
            lag = f"，報價約晚 {sorted(lags)[len(lags) // 2]:.0f} 分鐘" if lags else ""
            log(f"⚠ 證交所即時價抓不到，{len(out)} 檔改用 Yahoo 備援{lag}")
            if not getattr(MIS, "ypushed", False):
                MIS.ypushed = True
                push("Mao 盤中：改用 Yahoo 備援報價", f"證交所即時價抓不到，已自動改用 Yahoo{lag}。\n監控照常進行；交叉判斷可能晚幾分鐘。", 2, ["arrows_counterclockwise"])
        return out


# ---------- 主程式 ----------
def load_plan():
    for k in range(3):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(RAW + "cross.json?t=" + str(int(time.time())), headers=UA), timeout=30).read())
        except Exception as e:
            log("下載 cross.json 失敗，重試", e)
            time.sleep(5)
    raise SystemExit("無法下載 cross.json")


def side_ok(side, st, cfg, mkt, need_slope_ok=None):
    if st.get("wk") != side:
        return False
    if cfg.get("filter_market", True) and mkt != side:
        return False
    if cfg.get("filter_daily", True) and st.get("day") != side:
        return False
    if need_slope_ok is not None and cfg.get("filter_slope_call" if side == 1 else "filter_slope_put") and not need_slope_ok:
        return False
    return True


def wtext(st, side):
    ws = st.get("wc" if side == 1 else "wp") or []
    if not ws:
        return "（沒有符合條件的權證，請自行挑選）"
    return "\n".join(f"{w[0]} {w[1]}｜{w[2]}天 價外{abs(w[3]):.0f}% 槓桿{w[4]} IV{w[5]}" for w in ws[:2])


def rtext(st, side):
    r = (st.get("rank") or {}).get("c" if side == 1 else "p")
    return f"\n昨日{'認購' if side == 1 else '認售'}成交第{r[0]}名（{r[1]}百萬" + (f"、{r[2]}倍" if r[2] else "") + "）" if r else ""


def hold_due(cj, today):
    """今天需要做二日效率檢查的持股：第 2 天，或寬限後的第 3 天"""
    E = cj.get("eff", {})
    n2, grace = E.get("days", 2), E.get("grace_days", 1)
    due = {}
    for code, h in (cj.get("hold") or {}).items():
        held = h["held"] + (1 if h["last_day"] < today.isoformat() else 0)
        if held == n2 or (held == n2 + grace and h.get("status") == "寬限"):
            h["held_today"] = held
            h["key"] = ("otc_" if h["sym"].endswith(".TWO") else "tse_") + code + ".tw"
            due[code] = h
    return due


def hold_check(code, h, p, E):
    """13:15 用即時價判斷二日效率準則；回傳 (標題, 內容, 優先等級)"""
    side, entry, held = h["side"], h["entry"], h["held_today"]
    g, n2, grace = E.get("min_gain_pct", 2.0), E.get("days", 2), E.get("grace_days", 1)
    gain = (p / entry - 1) * 100 * side
    head = f"{code}｜{h['buy'][5:]} 買進 {entry}｜第 {held} 天｜現價 {round(p, 2)}（{'+' if gain >= 0 else ''}{gain:.1f}%{'，空方' if side == -1 else ''}）"
    if gain >= g:
        return f"✅ {code} 二日效率通過", head + f"\n已達 {g}%，續抱", 2
    if held == n2 and gain >= 0:
        c = h["closes"]
        k = E.get("ma45_ded_bars", 9)
        drop = sum(c[-45:-45 + k]) / k if len(c) >= 45 else None
        if drop is not None and (drop <= p if side == 1 else drop >= p):
            return f"⏳ {code} 二日效率：可寬限", head + f"\n未達 {g}%，但 30分 MA45 接下來扣的價格（平均 {drop:.2f}）對你有利，可寬限 {grace} 天\n（權證剩餘天數不到 {E.get('grace_min_days', 60)} 天就不寬限）", 4
    why = "虧損" if gain < 0 else (f"寬限期滿仍未達 {g}%" if held > n2 else f"未達 {g}%，MA45 扣抵不利")
    return f"‼ {code} 二日效率：收盤前賣", head + f"\n{why}，準則：收盤前賣出", 5


def load_pins():
    """watch.txt 裡沒寫買進日的股票＝釘選觀察"""
    try:
        txt = urllib.request.urlopen(urllib.request.Request(RAW + "watch.txt?t=" + str(int(time.time())), headers=UA), timeout=30).read().decode("utf-8")
    except Exception as e:
        log("讀 watch.txt 失敗", e)
        return []
    pins = []
    for l in txt.splitlines():
        t = l.split("#")[0].split()
        if t and not (len(t) > 1 and len(t[1]) == 10 and t[1][4] == "-"):
            pins.append(t[0])
    return pins


def today_bars(sym, t):
    """程式晚開時，從 Yahoo 補今天已收完的 30分K 收盤（K 棒時間是起始時間）"""
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=30m&range=1d"
        r = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20).read())["chart"]["result"][0]
        out = []
        for ts, c in zip(r.get("timestamp") or [], r["indicators"]["quote"][0]["close"]):
            st = dt.datetime.fromtimestamp(ts, TZ)
            if c is not None and st.date() == t.date() and st + dt.timedelta(minutes=30) <= t:
                out.append(round(c, 2))
        return out
    except Exception as e:
        log(sym, "補 K 棒失敗", e)
        return None


def flt_text(st, mkt):
    l = {1: "多", -1: "空", 0: "盤整"}
    return f"週K {l.get(st.get('wk'))}／日K {l.get(st.get('day'))}／大盤 {l.get(mkt)}"


class MarketWatch:
    """大盤轉折（防守用）：盤中第一時間提醒。持股方向跟轉折相反＝最高優先。每種事件一天只通知一次。"""
    L = {1: "多", -1: "空", 0: "盤整"}

    def __init__(self, cj, today):
        ix = cj.get("idx") or {}
        self.ok = bool(ix.get("closes")) and len(ix["closes"]) >= 21 and ix["dates"][-1] < today.isoformat()
        self.closes = ix.get("closes") or []
        self.m30 = ix.get("m30") or []
        self.base = ix.get("state", cj.get("mkt", 0))
        self.today = []
        self.sent = set()
        try:
            R = json.loads(urllib.request.urlopen(urllib.request.Request(RAW + "rules.json?t=" + str(int(time.time())), headers=UA), timeout=20).read()).get("market_turn", {})
        except Exception:
            R = {}
        self.pcts = R.get("intraday_pct", [1.5, 2.5])
        self.hold = []
        for code, h in (cj.get("hold") or {}).items():
            self.hold.append((code, h.get("side", 1)))

    def state(self, p):
        c = self.closes
        ma = (sum(c[-19:]) + p) / 20
        ma_prev = sum(c[-20:]) / 20
        st = 1 if (p > ma and ma > ma_prev) else -1 if (p < ma and ma < ma_prev) else 0
        return st, ma, ma_prev

    def alert(self, key, d, what, p):
        if key in self.sent:
            return
        self.sent.add(key)
        prev = self.closes[-1]
        st, ma, _ = self.state(p)
        against = [f"{c}（{'認購' if sd == 1 else '認售'}）" for c, sd in self.hold if sd != d]
        msg = f"加權 {p:,.2f}（{(p / prev - 1) * 100:+.2f}%）｜月線 {ma:,.0f}｜盤中狀態 {self.L[self.base]}→{self.L[st]}（未確認，收盤才算）\n{what}"
        if against:
            msg += f"\n⚠ 跟你持股方向相反：{'、'.join(against)}\n防守：建議全部出場；想留反彈／續走空間，至少先減一半。"
            push(f"‼ 大盤{'轉弱' if d < 0 else '轉強'}：持股方向相反，先防守", msg, 5, ["rotating_light"])
        else:
            if not self.hold:
                msg += "\n目前沒有持股；先別進場跟大盤反方向的部位。"
            push(f"⚠ 大盤{'轉弱' if d < 0 else '轉強'}（盤中）", msg, 4, ["chart_with_downwards_trend" if d < 0 else "chart_with_upwards_trend"])

    def check(self, p):
        if not self.ok or not p:
            return
        prev = self.closes[-1]
        st, ma, ma_prev = self.state(p)
        if prev >= ma_prev and p < ma:
            self.alert("ma_dn", -1, f"跌破月線（20日線 {ma:,.0f}）", p)
        if prev <= ma_prev and p > ma:
            self.alert("ma_up", 1, f"站上月線（20日線 {ma:,.0f}）", p)
        if st != self.base:
            self.alert(f"st{st}", 1 if st > self.base else -1, f"盤中大盤狀態 {self.L[self.base]} → {self.L[st]}", p)
        chg = (p / prev - 1) * 100
        for x in self.pcts:
            if chg <= -x:
                self.alert(f"dn{x}", -1, f"盤中急殺 {chg:+.2f}%（超過 -{x}%）", p)
            if chg >= x:
                self.alert(f"up{x}", 1, f"盤中急拉 {chg:+.2f}%（超過 +{x}%）", p)

    def on_bar(self, p, hhmm):
        """30分K 收盤：加權 12/45 交叉"""
        if not self.ok or not p or len(self.m30) < 46:
            return
        c0 = self.m30 + self.today
        self.today.append(p)
        c1 = c0 + [p]
        f0, s0, f1, s1 = ma(c0, 12), ma(c0, 45), ma(c1, 12), ma(c1, 45)
        if f0 >= s0 and f1 < s1:
            self.alert("x_dn", -1, f"{hhmm} 加權指數 30分K 12MA 跌破 45MA（死叉）", p)
        if f0 <= s0 and f1 > s1:
            self.alert("x_up", 1, f"{hhmm} 加權指數 30分K 12MA 站上 45MA（金叉）", p)


def run():
    global LOGF
    os.makedirs("live_log", exist_ok=True)
    LOGF = open(os.path.join("live_log", now().strftime("%Y-%m-%d") + ".txt"), "a", encoding="utf-8")
    if not TOPIC:
        log("⚠ 沒有設定 NTFY_TOPIC：訊號只會顯示在畫面，不會推播到手機")
    cj = load_plan()
    cfg, mkt = cj.get("cfg", {}), cj.get("mkt", 0)
    warn_pct = cfg.get("warn_gap_pct", 1.0)
    today = now().date()
    stocks = {}
    for sid, st in cj["stocks"].items():
        side = st.get("wk")
        if side in (1, -1) and side_ok(side, st, cfg, mkt) and len(st.get("closes", [])) >= 46:
            st["side"] = side
            st["key"] = ("otc_" if st.get("sym", "").endswith(".TWO") else "tse_") + sid + ".tw"
            stocks[sid] = st
    pins, skipped = [], set()

    def add_pins(codes, fill_bi=0):
        new = []
        for sid in codes:
            if sid in stocks or sid in skipped:
                continue
            st = cj["stocks"].get(sid)
            if not st or len(st.get("closes", [])) < 46:
                log(sid, "不在標的池，無法釘選觀察（需要有權證、均量 > 3000 張）")
                skipped.add(sid)
                continue
            st["side"], st["pin"] = 0, True
            st["key"] = ("otc_" if st.get("sym", "").endswith(".TWO") else "tse_") + sid + ".tw"
            if fill_bi > 0:
                tb = today_bars(st.get("sym", sid + ".TW"), now())
                st["today"] = tb[:fill_bi] if tb is not None and len(tb) >= fill_bi else []
            stocks[sid] = st
            pins.append(sid)
            new.append(sid)
        return new

    add_pins(load_pins())
    due = hold_due(cj, today)
    E = cj.get("eff", {})
    mw = MarketWatch(cj, today)
    if not mw.ok:
        log("加權指數資料不足或過期，大盤轉折盤中監控停用（收盤後雲端仍會判斷）")
    hold_done = False
    lbl = {1: "多", -1: "空", 0: "盤整"}
    nl, ns = sum(1 for s in stocks.values() if s["side"] == 1), sum(1 for s in stocks.values() if s["side"] == -1)
    head = f"清單 {cj.get('updated')}｜大盤{lbl.get(mkt)}｜監控 {nl + ns} 檔（等金叉 {nl}、等死叉 {ns}）"
    if pins:
        head += f"\n釘選觀察：{'、'.join(pins)}（金叉死叉、站回／跌破 12MA、45MA 都會通知）"
    log(head)
    near = cj.get("near") or []
    if near:
        head += "\n今天注意（收在交叉價以上／以下就交叉）："
        for sid, nm, kind, lastp, px, gap in near[:8]:
            head += f"\n• {sid} {nm} 快{kind}：{lastp} → {px}（{gap:+.1f}%）"
    hl = cj.get("health")
    if hl:
        head += "\n" + hl
    if due:
        head += f"\n今天 13:15 檢查二日效率：{'、'.join(due)}"
    if not stocks and not due:
        push("Mao 盤中：今天不監控", head + "\n方向一致的股票為 0（例如大盤盤整），照規則今天不做；也沒有持股要檢查二日效率。\n程式會待命到收盤：大盤轉折照常監控；盤中把股票加進 watch.txt 釘選，5 分鐘內會自動開始盯。", 2, ["zzz"])
    else:
        push("Mao 盤中監控啟動", head, 2, ["robot"])
    # 晚開：補今天已收完的 K 棒
    t = now()
    bi0 = sum(1 for h, m in BOUNDS if (t.hour, t.minute) >= (h, m) and not (h == 13 and m == 30 and t.minute < 33)) if t.hour >= 9 else 0
    pre_done = set()
    if bi0 > 0:
        ok = 0
        for sid, st in stocks.items():
            tb = today_bars(st.get("sym", sid + ".TW"), t)
            if tb is not None and len(tb) == bi0:
                st["today"] = tb
                ok += 1
            time.sleep(0.3)
        pre_done = set(range(1, bi0 + 1))
        log(f"晚開：已補今天 {bi0} 根 K 棒（成功 {ok}/{len(stocks)} 檔）")
    mis = MIS()
    last = {}           # 最新價
    warned = set()      # (代號, 第幾根) 已預警
    done = set(pre_done)  # 已收完的 K 棒序號
    seen_ok, warned_nodata = False, False
    first = {}
    last_pin_check = time.time()
    while True:
        t = now()
        if time.time() - last_pin_check >= 300:
            last_pin_check = time.time()
            cur = load_pins()
            if cur:
                for sid in [x for x in pins if x not in cur]:
                    stocks.pop(sid, None)
                    pins.remove(sid)
                    log(sid, "已從 watch.txt 移除，停止觀察")
                bi_now = len(done)
                new = add_pins(cur, bi_now)
                if new:
                    push("👀 新增釘選觀察", "、".join(f"{x} {stocks[x]['name']}" for x in new) + "\n每根 30分K 收盤判斷：金叉死叉、站回／跌破 12MA、45MA", 2, ["eyes"])
        if t.hour > 13 or (t.hour == 13 and t.minute >= 36):
            break
        if (t.hour, t.minute) < (9, 0):
            time.sleep(20)
            continue
        q = mis.quotes([s["key"] for s in stocks.values()] + [h["key"] for h in due.values()] + ["tse_t00.tw"])
        if "t00" in q:
            mw.check(q["t00"][0])
        # 0) 持股二日效率：13:15 檢查一次
        if due and not hold_done and (t.hour, t.minute) >= (13, 15):
            hold_done = True
            for code, h in due.items():
                if code in q:
                    title, msg, pr = hold_check(code, h, q[code][0], E)
                    push(title, msg, pr, ["hourglass"])
                else:
                    push(f"{code} 二日效率", "抓不到即時價，請自行確認", 4, ["warning"])
        for sid, (p, ts) in q.items():
            if sid in stocks:
                last[sid] = p
                first.setdefault(sid, p)
                if p != first[sid]:
                    moved = True
        if q and not seen_ok:
            if warned_nodata:
                push("Mao 盤中：即時價已恢復", f"{t.strftime('%H:%M')} 恢復抓到報價，繼續監控", 3, ["white_check_mark"])
            seen_ok = True
        if not q and not warned_nodata and (t.hour, t.minute) >= (9, 15):
            warned_nodata = True
            seen_ok = False
            push("⚠ Mao 盤中：抓不到即時價", f"{t.strftime('%H:%M')} 還抓不到報價（休市，或連不上證交所 MIS），程式會持續重試，恢復時再通知。\n錯誤：{mis.last_err or '無回傳資料'}", 4, ["warning"])
        # 哪一根 K 棒正在進行：bi＝已收完的根數
        bi = sum(1 for h, m in BOUNDS if (t.hour, t.minute) >= (h, m) and not (h == 13 and m == 30 and t.minute < 33))
        # 1) K 棒收盤 → 確認交叉
        if bi > 0 and bi not in done:
            done.add(bi)
            hh, mm = BOUNDS[bi - 1]
            if "t00" in q:
                mw.on_bar(q["t00"][0], f"{hh}:{mm:02d}")
            for sid, st in stocks.items():
                if sid not in last:
                    continue
                td = st.setdefault("today", [])
                if len(td) < bi - 1:  # 程式晚開、漏掉前面的 K 棒：用目前價格補（近似）
                    log(sid, f"漏了 {bi - 1 - len(td)} 根 K 棒，用目前價格補，今天的判斷會比較不準")
                    td += [last[sid]] * (bi - 1 - len(td))
                c = st["closes"] + td
                f0, s0 = ma(c, 12), ma(c, 45)
                st["today"].append(last[sid])
                c = c + [last[sid]]
                f1, s1, sp = ma(c, 12), ma(c, 45), ma(c, 45, 1)
                side = st["side"]
                if side == 0:  # 釘選觀察：兩個方向都看，只提醒、不當進場訊號
                    cp, cn = c[-2], c[-1]
                    ev = []
                    if f0 <= s0 and f1 > s1:
                        ev.append(("金叉", 1, 4))
                    if f0 >= s0 and f1 < s1:
                        ev.append(("死叉", -1, 4))
                    if cp <= f0 and cn > f1:
                        ev.append(("站回 12MA", 1, 3))
                    if cp >= f0 and cn < f1:
                        ev.append(("跌破 12MA", -1, 3))
                    if cp <= s0 and cn > s1:
                        ev.append(("站回 45MA", 1, 3))
                    if cp >= s0 and cn < s1:
                        ev.append(("跌破 45MA", -1, 3))
                    for what, sd, pr in ev:
                        okf = side_ok(sd, st, cfg, mkt)
                        push(f"👀 {sid} {st['name']} 30分K {what}（觀察）",
                             f"{hh}:{mm:02d} 收 {round(cn, 2)}｜12MA {f1:.2f}｜45MA {s1:.2f}（{'上揚' if s1 > sp else '下彎'}）\n"
                             f"{flt_text(st, mkt)}：{'方向一致' if okf else '方向濾網未一致，照規則不進場'}\n"
                             f"偏{'多' if sd == 1 else '空'}可參考：\n{wtext(st, sd)}", pr, ["eyes"])
                    continue
                crossed = (f0 <= s0 and f1 > s1) if side == 1 else (f0 >= s0 and f1 < s1)
                slope_ok = (s1 > sp) if side == 1 else (s1 < sp)
                if crossed and side_ok(side, st, cfg, mkt, slope_ok):
                    kind = "金叉→買認購" if side == 1 else "死叉→買認售"
                    hold = cfg.get("hold_days_call" if side == 1 else "hold_days_put", 3)
                    push(f"‼ {sid} {st['name']} {kind}",
                         f"{hh}:{mm:02d} 30分K 收 {round(last[sid], 2)}｜12MA {f1:.2f} {'>' if side == 1 else '<'} 45MA {s1:.2f}\n"
                         f"建議權證：\n{wtext(st, side)}{rtext(st, side)}\n出場：約抱 {hold} 天，二日效率準則照用", 5, ["rotating_light"])
                elif crossed:
                    log(sid, st["name"], "交叉但 45MA 方向不符，不推播")
        # 2) 盤中預警：現價逼近或越過交叉價
        for sid, st in stocks.items():
            if sid not in last or (sid, bi) in warned:
                continue
            c = st["closes"] + st.get("today", [])
            f, s = ma(c, 12), ma(c, 45)
            side = st["side"]
            if side == 0 or (side == 1 and f > s) or (side == -1 and f < s):
                continue  # 釘選觀察不做預警；或已經在交叉的另一邊
            px = cross_price(c)
            if not px:
                continue
            p = last[sid]
            gap = (p / px - 1) * 100
            over = gap >= 0 if side == 1 else gap <= 0
            if over or abs(gap) <= warn_pct:
                warned.add((sid, bi))
                end = BOUNDS[bi] if bi < len(BOUNDS) else (13, 30)
                if over:
                    msg = f"現價 {round(p, 2)} 已{'站上' if side == 1 else '跌破'}交叉價 {px:.2f}，{end[0]}:{end[1]:02d} 這根收盤守住就{'金叉' if side == 1 else '死叉'}"
                else:
                    msg = f"現價 {round(p, 2)}，離交叉價 {px:.2f} 還差 {gap:+.2f}%（{end[0]}:{end[1]:02d} 收盤判斷）"
                push(f"⚠ {sid} {st['name']} 快{'金叉' if side == 1 else '死叉'}", msg + rtext(st, side), 4, ["warning"])
        time.sleep(POLL)
    log("收盤，結束")
    if stocks or due:
        push("Mao 盤中監控結束", f"今天監控 {len(stocks)} 檔，詳細紀錄在 live_log 資料夾。", 1, ["checkered_flag"])
    close_turn()


def close_turn():
    """收盤後馬上在電腦上跑「大盤收盤轉折」通知（雲端排程常延遲 1～2 小時，只當備援）。
    需要的程式從 GitHub 公開網址下載到同一個資料夾，不含任何金鑰。"""
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        for f in ("cross.py", "market_turn.py", "rules.json", "watch.txt"):
            data = urllib.request.urlopen(urllib.request.Request(RAW + f, headers=UA), timeout=30).read()
            open(os.path.join(here, f), "wb").write(data)
        log("執行大盤收盤轉折檢查")
        r = subprocess.run([sys.executable, os.path.join(here, "market_turn.py")], cwd=here,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        for l in (r.stdout + r.stderr).strip().splitlines()[-12:]:
            log("  ", l)
    except Exception as e:
        log("大盤收盤轉折檢查失敗（雲端排程會補送）", e)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        m = MIS()
        q = m.quotes(["tse_2330.tw", "tse_t00.tw"])
        print("報價結果：", q or "（沒有）")
        print("錯誤訊息：", m.last_err or "（無）")
        print("NTFY_TOPIC 已設定" if TOPIC else "NTFY_TOPIC 沒有設定")
    elif len(sys.argv) > 1 and sys.argv[1] == "close":
        close_turn()
    elif len(sys.argv) > 1 and sys.argv[1] == "test":
        if not TOPIC:
            print("還沒設定 NTFY_TOPIC。請先依說明用 setx 設定，然後重新開一個命令視窗再試。")
            sys.exit(1)
        push("‼ Mao 測試：確認訊號", "這是「確認交叉」的鈴聲（最高優先）", 5, ["rotating_light"])
        push("⚠ Mao 測試：預警", "這是「快交叉」的鈴聲（高優先）", 4, ["warning"])
        push("Mao 測試：系統訊息", "這是啟動／結束等系統訊息（低優先）", 2, ["robot"])
        print("已送出 3 則測試推播，請看手機。")
    else:
        run()
