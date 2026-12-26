# -*- coding: utf-8 -*-
"""権利落ち日に配当の権利落ちも重なる分割は、配当の調整が済んだのを確かめてから値を確定する（2026-12-26 作成）

■ なぜ
  分割の基準日と同じ日の配当は、分割前の株数に払われる（例: 1:15 の分割で1株122.5円なら、分割後の株価では8.17円）。
  Yahoo は権利落ちのあとしばらく（直らないままのこともある）配当を分割前の額のまま引き、Adj Close が権利落ちの前だけ
  下がりすぎる。窓がそろった控えは取り直さないので、間違った値がそのまま残っていた。

■ 確かめ方（権利落ちの前後で Adj Close ÷ Close が動いた幅から、実際に引かれた配当の額を出して比べる）
  1. 会社の決算短信の1株配当（docs/dividend_hist。基準日が分割と同じ配当は分割前の額で書かれる）÷ 比率 と比べる
  2. 短信にまだ無いときは、前の年の同じ時期の配当（Yahoo・調整済み）と比べる
  どちらも「正しい額」と「比率ぶん大きい額」のどちらに近いかで決める（境目は √比率）。どちらでも比べられないものは確かめられていない扱い。

■ 結果（控えの div）
  none 権利落ち日に配当が無い ／ ok 確かめた ／ wait 確かめられていない
  wait の間は、権利落ちをまたぐ値（権利落ち後20日と、発表のあとの値のうち権利落ちをまたぐもの）を持たせない＝集計に入らない。
  毎回取り直し、正しくなった時点で入る。権利落ちから GIVE_UP_DAYS 日たっても直らなければ取り直すのをやめる（集計に入らないまま）。

  短信の記録は2026年9月からなので、見るのは SINCE 以降の権利落ちだけ。それより前の控えには触らない。
"""
import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
JST = timezone(timedelta(hours=9))
DIV = HERE / "docs" / "dividend_hist"
SINCE = "2026-09-01"
GIVE_UP_DAYS = 180
LOOKBACK_DAYS = 430        # 前の年の同じ時期の配当まで見るのに要る日数
SLOT = {0: "ye", 3: "q3", 6: "q2", 9: "q1"}
_rows = None


def ex_of(e):
    return e.get("ex_jpx") or e.get("ex")


def target(e):
    ex = ex_of(e)
    return bool(ex and ex >= SINCE and (e.get("ratio") or 0) > 1)


def load_rows(folder=DIV):
    out = {}
    for f in sorted(Path(folder).glob("*.jsonl")):
        for ln in f.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                out.setdefault(r.get("c"), []).append(r)
    return out


def _month_end(d):
    return (d + timedelta(days=1)).day == 1


def stated(rows, record):
    """基準日が record の1株配当（会社の短信・分割前の額）。書かれていなければ None。あとの短信・実績を優先"""
    try:
        rec = date.fromisoformat(record)
    except (TypeError, ValueError):
        return None
    best = None
    for r in sorted(rows or [], key=lambda r: r.get("d") or ""):
        try:
            fye = date.fromisoformat(r.get("fye") or "")
        except ValueError:
            continue
        if not (fye.day == rec.day or (_month_end(fye) and _month_end(rec))):
            continue
        for pre, add in (("current", 0), ("next", 1)):
            s = SLOT.get((fye.year + add) * 12 + fye.month - rec.year * 12 - rec.month)
            for kind in ("forecast", "result"):
                v = ((r.get("per") or {}).get(f"{pre}_{kind}") or {}).get(s) if s else None
                if v is not None:
                    best = float(v)
    return best


def implied(x, i):
    """権利落ち日（i 行目）に Adj Close から引かれている配当の額（分割後の株価の物差し）"""
    c = x["Close"].astype(float)
    f = x["Adj Close"].astype(float) / c
    return max(0.0, (1 - f.iloc[i - 1] / f.iloc[i]) * c.iloc[i - 1])


def last_year(x, i):
    """1年前の前後25日にあった配当（Yahoo・分割調整済み）の大きいほう。無ければ None"""
    t = x.index[i] - timedelta(days=365)
    d = x["Dividends"]
    v = [float(q) for k, q in d.items() if q > 0 and abs((k - t).days) <= 25]
    return max(v) if v else None


def check(e, x, rows):
    """none / ok / wait"""
    ex, n = ex_of(e), float(e["ratio"])
    idx = [d.strftime("%Y-%m-%d") for d in x.index]
    if ex not in idx or idx.index(ex) < 1:
        return "none"
    i = idx.index(ex)
    got, lim = implied(x, i), math.sqrt(n)
    if got < 0.0005 * float(x["Close"].iloc[i - 1]):
        got = 0.0
    want = stated(rows, e.get("record"))
    if want is not None:
        if want == 0:
            return "none" if got == 0 else "wait"
        return "ok" if 1 / lim < got * n / want < lim else "wait"
    if got == 0:
        return "none"
    past = last_year(x, i)
    return "ok" if past and got / past < lim else "wait"


def pending(e, r, today=None):
    """もう一度取りに行くか（True＝取りに行く・False＝今までの done() の判断に任せる）"""
    if not target(e) or r.get("unadjusted") or r.get("ex_missing") or r.get("no_price"):
        return False
    today = today or datetime.now(JST).date()
    if ex_of(e) > today.isoformat():
        return False
    if "div" not in r:
        return True
    return r["div"] == "wait" and (today - date.fromisoformat(ex_of(e))).days <= GIVE_UP_DAYS


def given_up(e, r, today=None):
    """直らないまま日がたったもの。取り直すのをやめる"""
    return r.get("div") == "wait" and not pending(e, r, today)


def apply(e, x, r, rows=None):
    """計算した1件に div を付け、確かめられていなければ権利落ちをまたぐ値を外す"""
    global _rows
    if not target(e) or r.get("unadjusted") or r.get("ex_missing") or "ex_price" not in r:
        return r
    if rows is None:
        if _rows is None:
            _rows = load_rows()
        rows = _rows.get(e["code"])
    r["div"] = check(e, x, rows)
    if r["div"] != "wait":
        return r
    drop = ["post20", "post20x"]
    idx = [d.strftime("%Y-%m-%d") for d in x.index]
    if r.get("a_d0") in idx and r["a_d0"] < ex_of(e):
        k = idx.index(ex_of(e)) - idx.index(r["a_d0"])          # 発表のあと k+1 営業日目が権利落ち日
        drop += [f"a{n}{s}" for n in (1, 5, 20, 60) if n > k for s in ("", "x")]
    for k in drop:
        r.pop(k, None)
    return r
