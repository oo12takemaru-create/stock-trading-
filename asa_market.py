# -*- coding: utf-8 -*-
"""AI朝刊の材料の値動きを「いつの値か」でそろえる（2027-01-02）

2027-01-01 の朝刊が「S&P500 は前日-0.9%、NYダウは-0.98%」と書いた。S&P500 は朝に取った 12/31 の値、ダウは前の晩
23時の world.json にあった 12/30 の値だった（12/31 のダウは -0.88%）。銀・北海ブレント・米30年金利も23時の途中の値だった。

■ 決まり
  - 朝刊の材料は world.json を読まず、朝に取り直す（fresh_world）。取り直せないものは古い値で埋めず、行ごと外す
  - 米国の指数・金利・VIX、先物、為替、暗号資産は、米国の最新の取引日（latest_us_session）より古い値なら外す
  - 米国以外の株価指数は、前の平日より古ければ取引所の直近の立会いの日を確かめ、値のほうが古ければ外す（現地の休場なら残す）
  - 取引がまだ続いている値（朝6時の先物・為替・暗号資産・VIX）は is_live。「前日比」ではなく「◯時◯分時点」と書く
"""
import sys
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import us_bizday

JST = timezone(timedelta(hours=9))
US_IDX = {"^GSPC", "^NDX", "^IXIC", "^DJI", "^RUT", "^SOX", "^IRX", "^TNX", "^TYX"}
# 足の日付の現地の時刻で、その日の取引が終わる時刻。US_IDX は半日立会があるので us_bizday.session_closed で見る
_NY = "America/New_York"
_LOCAL = {"^VIX": (time(16, 15), _NY), "^BVSP": (time(18, 0), "America/Sao_Paulo"),
          "^FTSE": (time(17, 0), "Europe/London"), "^NSEI": (time(16, 0), "Asia/Kolkata"),
          "^AXJO": (time(17, 0), "Australia/Sydney")}


def latest_us_session(now):
    """now の時点で引けている、いちばん新しい米国の取引日（date）。朝6時すぎ（冬）なら昨夜の立会い"""
    d = us_bizday.now_et(now).date()
    if us_bizday.is_us_session(d) and us_bizday.session_closed(d.isoformat(), now):
        return d
    return us_bizday.prev_session(d)


def is_live(t, d, now):
    """日付 d の足の取引がまだ終わっていないか"""
    if t in US_IDX:
        return not us_bizday.session_closed(d.isoformat(), now)
    if t in _LOCAL:
        end, tz = _LOCAL[t]
    elif t.endswith("=F") or t == "DX-Y.NYB":
        end, tz = time(17, 0), _NY
    elif t.endswith("=X"):                       # 為替の足はロンドンの0時で替わる
        d, end, tz = d + timedelta(days=1), time(0, 0), "Europe/London"
    elif t.endswith("-USD"):                     # 暗号資産は世界時の0時で替わる
        d, end, tz = d + timedelta(days=1), time(0, 0), "UTC"
    elif t in ("^GDAXI", "^FCHI", "^STOXX50E"):
        end, tz = time(18, 0), "Europe/Berlin"
    else:                                        # 日本・香港・上海・韓国・台湾
        end, tz = time(16, 30), "Asia/Tokyo" if t in ("^N225", "1306.T") else "Asia/Shanghai"
    return now < datetime.combine(d, end, tzinfo=ZoneInfo(tz))


def follows_us(t):
    """米国の最新の取引日まで値があるはずのもの"""
    return t in US_IDX or t == "^VIX" or t == "DX-Y.NYB" or t.endswith(("=F", "=X", "-USD"))


def is_old(t, d, now, last_session=None):
    """古くて材料に出せない値か。last_session は米国以外の株価指数だけに使う（取引所の直近の立会いの日を返す関数）"""
    if follows_us(t):
        return d < latest_us_session(now)
    exp = now.astimezone(JST).date() - timedelta(days=1)
    while exp.weekday() >= 5:
        exp -= timedelta(days=1)
    if d >= exp:
        return False
    last = last_session(t) if last_session else None
    return last is None or last > d              # 確かめられないときは出さない（安全側）


def hm(now):
    n = now.astimezone(JST)
    return f"{n.hour}:{n.minute:02d}"


def md(d):
    return f"{d.month}/{d.day}"


def us_day_note(now):
    """米国の最新の取引日の1行。休場をはさんだ朝はそれも書く"""
    s = latest_us_session(now)
    d, off = s + timedelta(days=1), []
    while d < now.astimezone(JST).date():
        if d.weekday() < 5 and not us_bizday.is_us_session(d):
            off.append(md(d))
        d += timedelta(days=1)
    return f"※引けている最新の米国の取引日は{md(s)}" + (f"（{'・'.join(off)}は米国の休場）" if off else "")


def _warn(msg):
    print(f"::warning::{msg}", file=sys.stderr)


def _download():
    """世界の値動きの地図と同じ銘柄の日足。並列で落ちたものは1つずつ取り直す"""
    import pandas as pd
    import yfinance as yf
    import world_fetch as W
    tickers = sorted({x[0] for x in W.ITEMS} | {x[5]["alt"] for x in W.ITEMS if x[5].get("alt")} | set(W.FX_JPY.values()))
    kw = dict(period="420d", progress=False, auto_adjust=False, group_by="ticker")
    df = yf.download(tickers, threads=True, **kw)
    for t in [t for t in tickers if W.series(df, t) is None]:
        try:
            one = yf.download([t], threads=False, **kw)
            if W.series(one, t) is not None:
                df = pd.concat([df.drop(columns=t, level=0, errors="ignore"), one[[t]]], axis=1, sort=True)
        except Exception as e:
            print(f"  {t}: 取り直しも失敗 {e}", file=sys.stderr)
    W.fill_closes(df, tickers)
    return df


def fresh_world(now, download=_download, last_session=None):
    """朝に取り直した world（world.json と同じ形の items）。取れない・古いものは入れない。1つも取れなければ None"""
    import world_fetch as W
    W.CLOSES.clear()
    try:
        df = download()
        items = [W.one(df, *x, now.astimezone(JST).date()) for x in W.ITEMS]
    except Exception as e:
        _warn(f"世界の値動きを取り直せなかった（材料に入れない）: {e}")
        return None
    finally:
        W.CLOSES.clear()
    keep, drop = [], []
    for i in items:
        if not i.get("ok"):
            drop.append(i["n"])
            continue
        d = date.fromisoformat(i["d"])
        if is_old(i["t"], d, now, last_session or W.last_session_day):
            drop.append(f"{i['n']}（{md(d)}）")
            continue
        if is_live(i["t"], d, now):
            i["live"] = 1
        if d.year < now.astimezone(JST).year:    # 年明けの朝: 最後の値が去年なら「年初来」は去年1年分になるので出さない
            for m in (i.get("r"), i.get("y")):
                if m:
                    m["ytd"] = None
        keep.append(i)
    if drop:
        _warn(f"朝に取り直せなかった・古い値なので材料から外した: {'、'.join(drop)}")
    if not keep:
        return None
    done = [i for i in keep if not i.get("live")]
    counts = {k: W.summary_line(done, k)[1] for k, _ in W.PERIODS}
    return {"updated": now.astimezone(JST).isoformat(timespec="seconds"), "fresh": hm(now),
            "items": keep, "counts": {k: c for k, c in counts.items() if c["n"]}}
