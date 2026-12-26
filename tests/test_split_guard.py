# -*- coding: utf-8 -*-
"""権利落ち日に配当が重なる分割の守り（split_guard.py）と、桁が違う期間をまたぐ騰落（holders_build.py）のテスト

python -X utf8 tests/test_split_guard.py （ネットに出ない・何も書かない）
"""
import copy
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import holders_build as HB           # noqa: E402
import split_guard as G              # noqa: E402
import split_score as S              # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want!r}\n     実際={got!r}")


def bars(cut, last=None, ex="2026-09-29"):
    """終値 2000円・ex に cut 円の配当が引かれた並び。last＝前の年の同じ日の配当"""
    ix = pd.bdate_range("2025-07-01", "2026-11-30")
    c = pd.Series(2000.0, ix)
    d = pd.Series(0.0, ix)
    d[pd.Timestamp(ex)] = cut
    f = pd.Series(1.0, ix)
    f[ix < pd.Timestamp(ex)] = 1 - cut / 2000
    if last:
        d[pd.Timestamp("2025-09-29")] = last
    s = pd.Series(0.0, ix)
    s[pd.Timestamp(ex)] = 5.0
    return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Adj Close": c * f, "Volume": 1, "Dividends": d, "Stock Splits": s})


E = {"code": "9999", "record": "2026-09-30", "ex_jpx": "2026-09-29", "ratio": 5, "ann": "2026-09-10"}
ROWS = [{"c": "9999", "d": "2026-11-10", "fye": "2027-03-31", "per": {"current_result": {"q2": 100.0}, "current_forecast": {"ye": 20.0}}}]
eq(G.stated(ROWS, "2026-09-30"), 100.0, "中間配当は分割前の額")
eq(G.stated(ROWS, "2027-03-31"), 20.0, "期末の予想")
eq(G.stated(ROWS, "2026-09-15"), None, "月の途中の基準日には当てない")
eq(G.stated(ROWS, "2026-12-31"), None, "書かれていない時期")
eq(G.check(E, bars(20.0), ROWS), "ok", "短信÷比率と合う")
eq(G.check(E, bars(100.0), ROWS), "wait", "分割前の額のまま引かれている")
eq(G.check(E, bars(0.0), ROWS), "wait", "短信に配当があるのに引かれていない")
eq(G.check(E, bars(0.0), None), "none", "配当なし")
eq(G.check(E, bars(20.0, last=18.0), None), "ok", "短信が無ければ前の年と比べる")
eq(G.check(E, bars(100.0, last=18.0), None), "wait", "前の年と比べて比率ぶん大きい")
eq(G.check(E, bars(20.0), None), "wait", "比べるものが無ければ確かめられていない")

bench = bars(0.0)
for cut, div in ((20.0, "ok"), (100.0, "wait")):
    x = bars(cut)
    raw = S.calc(E, x, bench)
    r = G.apply(E, x, copy.deepcopy(raw), ROWS)
    eq(r["div"], div, f"配当{cut}円")
    eq("post20x" in r, div == "ok", f"配当{cut}円の権利落ち後20日")
    eq(("a1x" in r, "a5x" in r, "a20x" in r), (True, True, div == "ok"), f"配当{cut}円の発表のあと（権利落ちをまたぐものだけ外す）")
    eq(r.get("pre20x"), raw.get("pre20x"), "権利落ち前は変わらない")
    if div == "wait":
        eq(G.pending(E, r, date(2026, 12, 1)), True, "取り直す")
        eq((G.pending(E, r, date(2027, 6, 1)), G.given_up(E, r, date(2027, 6, 1))), (False, True), "日がたったら取り直さない")
eq(G.pending(E, {"post20": 1}, date(2026, 12, 1)), True, "div の無い9月以降の控えは一度確かめる")
eq(G.pending({**E, "ex_jpx": "2026-03-30"}, {"post20": 1}, date(2026, 12, 1)), False, "それより前の控えには触らない")
eq(G.pending(E, {"unadjusted": True}, date(2026, 12, 1)), False, "測れないものはそのまま")

# ---- 桁が違う期間
C = {"a": 100.0, "b": 101.0, "c": 5.0}
eq(HB.scale_broken(100.0, C, ["a", "b", "c"]), True, "20分の1の段差")
eq(HB.scale_broken(100.0, C, ["a", "b"]), False, "ふつうの並び")
eq(HB.scale_broken(100.0, {"a": 130.0, "b": 300.0}, ["a", "b"]), False, "大きく上がっただけでは外さない")
doc = json.loads((ROOT / "data/corrections/20261226d_holders_scale.json").read_text(encoding="utf-8"))["items"]
ev = json.loads((ROOT / "docs/holders_events.json").read_text(encoding="utf-8"))
for i, k, old in doc:
    ev[i][k] = old
    ev[i].pop("fixed_at", None)
b = copy.deepcopy(ev)
eq(HB.drop_broken(ev), 5, "5個外す")
eq([k for k in ev if ev[k] != b[k]], [k for k in ev if k in {i for i, *_ in doc}], "ほかの報告は変わらない")
b = copy.deepcopy(ev)
eq((HB.drop_broken(ev), ev == b), (0, True), "二度目は何も変わらない")

print("OK" if not NG else f"NG {NG}件")
sys.exit(1 if NG else 0)
