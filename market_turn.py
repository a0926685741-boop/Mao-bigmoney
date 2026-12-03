# -*- coding: utf-8 -*-
"""大盤轉折通知（防守用）：收盤後由雲端執行，第一時間提醒持股方向跟大盤相反的風險。
規則（rules.json market_turn）：
  - 大盤日線狀態改變（收盤 > 20日線且 20日線上揚＝多；相反＝空；其他＝盤整）
  - 收盤跌破／站上 20日線（月線）
  - 單日漲跌超過門檻（預設 ±1.5%）
  - 加權指數 30分K 12MA／45MA 當天出現死叉／金叉
  - 週五：週K 狀態改變
  對照 watch.txt 的持股方向：轉向跟持股相反＝最高優先（建議全部出場，至少減一半）；其他＝高優先；沒事件＝靜音的每日狀態。
推播主題從環境變數 NTFY_TOPIC 讀取（電腦用 setx、雲端用 GitHub Secrets），不寫在程式裡。
主力在你的電腦：run_live.bat 收盤後（約 13:36）直接執行，最快送出；雲端排程只當備援（GitHub 排程常延遲 1～2 小時）。
同一天只推一次：送出前先到 ntfy 查今天有沒有帶 market_close 標籤的通知，電腦和雲端不會重複。"""
import json, os, sys, datetime as dt
from cross import yahoo, sma, daily_trend, weekly, day, cfg, log
import live

TZ = dt.timezone(dt.timedelta(hours=8))
LBL = {1: "多", -1: "空", 0: "盤整"}


def rules():
    R = {"day_pct": 1.5, "ma": 20}
    try:
        R.update({k: v for k, v in json.load(open("rules.json", encoding="utf-8")).get("market_turn", {}).items() if not k.startswith("_")})
    except Exception:
        pass
    return R


def holdings():
    """watch.txt 有買進日的＝持股；最後寫「售」＝空方"""
    out = []
    try:
        for l in open("watch.txt", encoding="utf-8"):
            body, _, note = l.partition("#")
            t = body.split()
            if len(t) >= 2 and len(t[1]) == 10 and t[1][4] == "-":
                side = -1 if any(x in ("售", "P", "p") for x in t[2:]) else 1
                out.append((t[0], side, note.strip()))
    except Exception:
        pass
    return out


def trend(closes, n):
    """用收盤序列算最後一天與前一天的日線狀態"""
    m = sma(closes, n)

    def st(i):
        if i < 1 or m[i] is None or m[i - 1] is None:
            return 0
        if closes[i] > m[i] and m[i] > m[i - 1]:
            return 1
        if closes[i] < m[i] and m[i] < m[i - 1]:
            return -1
        return 0
    return st(len(closes) - 1), st(len(closes) - 2), m[-1], m[-2]


def events(today_close, hist, bars30, R, is_friday):
    """hist：到昨天為止的日收盤（日期, 收盤）；回傳 [(方向 1/-1, 說明)] 與狀態"""
    closes = [c for _, c in hist] + [today_close]
    n = R["ma"]
    s_now, s_prev, ma, ma_prev = trend(closes, n)
    prev = closes[-2]
    ev = []
    if s_now != s_prev:
        d = 1 if s_now > s_prev else -1
        ev.append((d, f"大盤日線狀態 {LBL[s_prev]} → {LBL[s_now]}（收盤確認）"))
    if prev >= ma_prev and today_close < ma:
        ev.append((-1, f"收盤跌破月線（20日線 {ma:,.0f}）"))
    if prev <= ma_prev and today_close > ma:
        ev.append((1, f"收盤站上月線（20日線 {ma:,.0f}）"))
    chg = (today_close / prev - 1) * 100
    if abs(chg) >= R["day_pct"]:
        ev.append((1 if chg > 0 else -1, f"單日{'大漲' if chg > 0 else '大跌'} {chg:+.2f}%"))
    # 30分K 12/45：今天有沒有交叉
    if len(bars30) > 60:
        c = [b[4] for b in bars30]
        f, s = sma(c, 12), sma(c, 45)
        tday = day(bars30[-1][0])
        for i in range(len(c) - 1, 0, -1):
            if day(bars30[i][0]) != tday:
                break
            if None in (f[i], s[i], f[i - 1], s[i - 1]):
                continue
            if f[i - 1] >= s[i - 1] and f[i] < s[i]:
                ev.append((-1, "加權指數 30分K 12MA 跌破 45MA（死叉）"))
                break
            if f[i - 1] <= s[i - 1] and f[i] > s[i]:
                ev.append((1, "加權指數 30分K 12MA 站上 45MA（金叉）"))
                break
    wk_txt = None
    if is_friday:
        fake = [(int(dt.datetime.combine(dt.date.fromisoformat(k), dt.time(13), TZ).timestamp()), 0, 0, 0, c, 0) for k, c in hist]
        fake.append((int(dt.datetime.now(TZ).timestamp()), 0, 0, 0, today_close, 0))
        w = weekly(fake, 20)
        if len(w) >= 2 and w[-1][3] != w[-2][3]:
            d = 1 if w[-1][3] > w[-2][3] else -1
            ev.append((d, f"週K 狀態 {LBL[w[-2][3]]} → {LBL[w[-1][3]]}"))
        wk_txt = LBL[w[-1][3]] if w else None
    return ev, s_now, s_prev, ma, chg, wk_txt


def compose(ev, s_now, s_prev, ma, close, chg, hold, wk_txt):
    bear = [t for d, t in ev if d < 0]
    bull = [t for d, t in ev if d > 0]
    lines = [f"加權指數收 {close:,.2f}（{chg:+.2f}%）｜20日線 {ma:,.0f}｜日線狀態 {LBL[s_prev]}→{LBL[s_now]}" + (f"｜週K {wk_txt}" if wk_txt else "")]
    against = []
    for code, side, note in hold:
        if (side == 1 and bear) or (side == -1 and bull):
            against.append(f"{code}（{'認購／多方' if side == 1 else '認售／空方'}）{note[:30]}")
    if bear:
        lines.append("轉弱訊號：" + "；".join(bear))
    if bull:
        lines.append("轉強訊號：" + "；".join(bull))
    if against:
        lines.append("⚠ 跟你持股方向相反：" + "、".join(against))
        lines.append("防守：建議全部出場；想留反彈／續走空間，至少先減一半。")
        prio, title = 5, f"‼ 大盤{'轉弱' if bear else '轉強'}：持股方向相反，先防守"
    elif ev:
        prio, title = 4, f"⚠ 大盤{'轉弱' if len(bear) >= len(bull) else '轉強'}（收盤確認）"
        if not hold:
            lines.append("目前沒有持股；先別進場跟大盤反方向的部位。")
    else:
        prio, title = 2, f"大盤收盤：{LBL[s_now]}，沒有轉折"
    return title, "\n".join(lines), prio


def main():
    R = rules()
    now = dt.datetime.now(TZ)
    today = now.date().isoformat()
    state_p = os.path.join("track", "market_turn.json")
    try:
        st = json.load(open(state_p, encoding="utf-8"))
    except Exception:
        st = {}
    if st.get("pushed") == today and "--force" not in sys.argv:
        log("今天已推播過")
        return
    if now.hour < 13 or (now.hour == 13 and now.minute < 31):
        log("還沒收盤")
        return
    daily = yahoo("%5ETWII", "1d", "6mo")
    q = live.MIS().quotes(["tse_t00.tw"])
    if "t00" in q:
        close = q["t00"][0]
    else:
        tb = [x for x in daily if day(x[0]).isoformat() == today]
        if not tb:
            log("證交所和 Yahoo 都沒有今天的加權指數，可能休市")
            return
        close = tb[-1][4]
        log("證交所即時資料抓不到，改用 Yahoo 收盤", close)
    hist = [(day(x[0]).isoformat(), x[4]) for x in daily if day(x[0]).isoformat() < today]
    if not hist or hist[-1][0] >= today:
        log("日K 資料異常")
        return
    bars30 = yahoo("%5ETWII", "30m", "1mo")
    ev, s_now, s_prev, ma, chg, wk_txt = events(close, hist[-80:], bars30, R, now.weekday() == 4)
    hold = holdings()
    title, msg, prio = compose(ev, s_now, s_prev, ma, close, chg, hold, wk_txt)
    log(title)
    log(msg)
    if live.pushed_today("market_close"):
        log("今天電腦或雲端已經送過收盤大盤通知，不重複")
        ok = True
    else:
        ok = live.push(title, msg, prio, ["chart_with_downwards_trend" if "弱" in title else "chart_with_upwards_trend" if "強" in title else "bar_chart", "market_close"])
    if not ok:
        log("⚠ 推播沒有送出（多半是沒設定 NTFY_TOPIC）；不記錄為已推播，下次執行會再試")
        return
    st.update({"pushed": today, "state": s_now, "close": close, "events": [t for _, t in ev], "title": title})
    os.makedirs("track", exist_ok=True)
    json.dump(st, open(state_p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
