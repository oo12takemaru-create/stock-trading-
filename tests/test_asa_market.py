# -*- coding: utf-8 -*-
"""AI朝刊の値動き: 古い米国の値・途中の値を「前日比」として渡さない／今日の記録の日付（ネットにはつながない）

python -X utf8 tests/test_asa_market.py
"""
import contextlib
import io
import re
import sys
import types
from datetime import date, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai_analysis as A        # noqa: E402
import asa_market as M         # noqa: E402
import day_record as R         # noqa: E402
import deep_material as D      # noqa: E402
import make_x_post as X        # noqa: E402
import world_fetch as W        # noqa: E402
import yf_latest as Y          # noqa: E402


def ok(c, msg):
    assert c, msg
    print("ok:", msg)


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=M.JST)


def D8(s):
    return date.fromisoformat(s)


def quiet(f, *a, **k):
    with contextlib.redirect_stderr(io.StringIO()) as e:
        r = f(*a, **k)
    return r, e.getvalue()


# ── 米国の最新の取引日
for now, want in (("2027-01-01 06:06", "2026-12-31"), ("2027-01-01 05:36", "2026-12-30"),      # 冬は6時に引ける
                  ("2027-01-04 06:06", "2026-12-31"),      # 月曜（1/1 は米国も休場）
                  ("2027-01-11 06:06", "2027-01-08"),      # 日本だけ休場の月曜
                  ("2027-01-19 06:06", "2027-01-15"),      # 米国だけ休場の翌朝
                  ("2027-07-08 05:36", "2027-07-07"), ("2027-07-08 04:59", "2027-07-06")):     # 夏は5時に引ける
    ok(M.latest_us_session(at(now)) == D8(want), f"{now} → {want}")
ok(M.us_day_note(at("2027-01-04 06:06")).endswith("12/31（1/1は米国の休場）")
   and M.us_day_note(at("2027-01-19 06:06")).endswith("1/15（1/18は米国の休場）")
   and M.us_day_note(at("2027-01-11 06:06")).endswith("1/8"), "米国の休場をはさんだ朝は、そう書く")

# ── 途中の値か・古い値か
N = at("2027-01-01 06:06")
live = {t for t in ("^GSPC", "^DJI", "^TYX", "^VIX", "SI=F", "BZ=F", "JPY=X", "BTC-USD", "^FTSE", "^N225")
        if M.is_live(t, D8("2026-12-31"), N)}
ok(live == {"^VIX", "SI=F", "BZ=F", "JPY=X", "BTC-USD"}, "1/1 6:06: 株と金利は引けている・先物と為替と VIX は途中")
ok(M.is_old("^DJI", D8("2026-12-30"), N) and not M.is_old("^DJI", D8("2026-12-31"), N), "12/30 のダウは 1/1 の朝には古い")
ok(not M.is_old("^DJI", D8("2026-12-31"), at("2027-01-04 06:06")), "月曜の朝は 12/31 のダウが最新")
ok(not M.is_old("^N225", D8("2026-12-30"), N, lambda t: D8("2026-12-30")), "東証の休場なら 12/30 の日経は古くない")
ok(M.is_old("^HSI", D8("2026-12-30"), N, lambda t: D8("2026-12-31")) and M.is_old("^HSI", D8("2026-12-30"), N, lambda t: None),
   "取引所に新しい立会いがある・確かめられないときは古いとみなす")


# ── fresh_world: 取り直したものだけ・古いものは行ごと外す
def frame(end, late=()):
    """end までの平日の足。late の銘柄は1日前まで。最後の日だけ +1%"""
    cols = {}
    idx = pd.bdate_range(end=end, periods=60)
    for t in sorted({x[0] for x in W.ITEMS if x[0] != "^TOPX"} | {"1306.T"} | set(W.FX_JPY.values())):
        v = pd.Series(100.0, index=idx)
        v.iloc[-1] = 101.0
        if t in late:
            v.iloc[-1] = float("nan")
        cols[(t, "Close")] = v
    return pd.DataFrame(cols)


def world(now, end, late=()):
    return quiet(M.fresh_world, at(now), download=lambda: frame(end, late), last_session=lambda t: D8(end))


w, log = world("2027-01-01 06:06", "2026-12-31", late=("^DJI", "^HSI", "BZ=F"))
by = {i["t"]: i for i in w["items"]}
ok("^DJI" not in by and "^HSI" not in by and "BZ=F" not in by and "^GSPC" in by, "12/31 の値が取れない行は外す")
ok("::warning::" in log and "NYダウ（12/30）" in log, "外したものはログに出す")
ok(by["SI=F"].get("live") and not by["^TYX"].get("live") and by["^TYX"]["d"] == "2026-12-31", "途中の値に印")
L = "\n".join(D.world_more_lines(w) + D.world_flow_lines(w=w))
ok("NYダウ" not in L and "（12/30" not in L and "  銀: 101.00（12/31※）" in L and "金※:" in L and "S&P500:" in L, "材料の文")
ok(w["counts"]["d5"]["n"] == 15 and all(i["r"]["ytd"] is None for i in w["items"]) and "ytd" not in w["counts"],
   "上昇した数は外した物を数えない・年明けに去年の値の「年初来」を出さない")
w, _ = world("2027-01-11 06:06", "2027-01-08")
ok(len(w["items"]) == len(W.ITEMS) and w["items"][0]["r"]["ytd"] is not None and not [i for i in w["items"] if i.get("live")
   and i["k"] != "crypto"], "日本だけ休場の月曜: 金曜の値が全部そろう")


def boom():
    raise OSError("つながらない")


w, log = quiet(M.fresh_world, N, download=boom)
ok(w is None and "::warning::" in log, "取り直しに失敗したら None（world.json では埋めない）")
keep = D._load, D.world_stats_lines
D._load, D.world_stats_lines = (lambda name: {"items": []} if name != "world.json" else 1 / 0), lambda: []
txt = "\n".join(D.morning_material(None))
ok("取り直せなかった" in txt, "朝刊は失敗しても world.json を読まない")
D._load, D.world_stats_lines = keep


# ── 市場の値動き
def market(now, end, late=()):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at(now).astimezone(tz)
    f = frame(end, late)
    f[("^IXIC", "Close")] = f[("^GSPC", "Close")]
    old = sys.modules.get("yfinance"), Y.fill_latest, A.datetime
    sys.modules["yfinance"] = types.SimpleNamespace(download=lambda t, **k: f[t])
    Y.fill_latest, A.datetime = (lambda t, c, **k: c.dropna()), Clock
    try:
        return quiet(A.fetch_market)[0]
    finally:
        Y.fill_latest, A.datetime = old[1:]
        sys.modules.pop("yfinance") if old[0] is None else sys.modules.update(yfinance=old[0])


L = market("2027-01-01 06:06", "2026-12-31", late=("^N225", "^TNX"))
ok("S&P500: 101.00 (前日+1.0% / 5日+1.0%) 12/31の終値" in L, "引けた値")
ok("WTI原油: 101.00 (6:06時点で前日の終値から+1.0% / 5日+1.0%)" in L and any("「時点」" in x for x in L), "途中の値")
ok(not any(x.startswith("米10年") for x in L) and any(x.startswith("日経平均") and "12/30の終値" in x for x in L),
   "古い米金利は外す・日経平均は日付つきで残す")
p = Path(__import__("tempfile").mkdtemp()) / "i.txt"
p.write_text("\n".join(L), encoding="utf-8")
ok(X.parse_inputs(p).get("vix") == {"value": "101.00", "d1": "+1.0", "d5": "+1.0"}, "X の画像は途中の VIX も読める")
import ai_morning_extra as E   # noqa: E402
ok(E.PREV_CLOSE_RE.search("\n".join(L)).group(1) == "100.00", "今日の予想の線（日経平均の行）は今までどおり読める")
L = market("2027-01-04 06:06", "2026-12-31")
ok(not any("時点で" in x and not x.startswith("※") for x in L) and any("1/1は米国の休場" in x for x in L), "月曜の朝は途中の値なし")
ok(any("5:36時点で" in x for x in market("2027-01-01 05:36", "2026-12-31") if x.startswith("S&P500")), "引ける前の回は S&P500 も途中")


# ── 今日の記録
def series(vals, end):
    return pd.Series([float(v) for v in vals], index=pd.bdate_range(end=end, periods=len(vals)))


def rec(now, t, c):
    return R.today_record(fetch=lambda x: c if x == t else None, now=at(now), verbose=False)


down = [100 + (i % 2) for i in range(40)] + [99.5, 99, 98.5, 98, 97.5]      # 12/30 まで5日続けて下落
ok(rec("2027-01-01 06:17", "CL=F", series(down + [103], "2026-12-31")) is None, "1/1 の再現: 途中の値が逆（+5.7%）なら出さない")
r = rec("2027-01-01 06:17", "CL=F", series(down + [97], "2026-12-31"))
ok(r and r["date"] == "2026-12-30" and re.search(r"・12/30の終値）$|（12/30の終値）$", r["text"]), "同じ向きなら日付つきで出す")
ok(rec("2027-01-01 06:17", "^GSPC", series(down, "2026-12-30")) is None, "古い米国の足の記録は出さない")
ok(rec("2027-01-04 06:17", "^GSPC", series(down, "2026-12-31"))["text"].endswith("12/31の終値）"), "月曜の朝は 12/31 の記録")
ok(rec("2027-01-01 06:17", "^N225", series(down, "2026-12-30")) is not None, "東証の休場日は 12/30 の日経の記録でよい")
print("all ok")
