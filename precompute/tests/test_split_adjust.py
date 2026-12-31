# -*- coding: utf-8 -*-
"""分割の調整の道具（tools/adjust_split_rows.py）の試験。本番には触れない。

    python precompute/tests/test_split_adjust.py

確かめること:
  1. ★DB の列のうち、分割で値が変わるのは open/high/low/close だけ★
     metrics.compute_stock_metrics に、値段を 1/5・出来高を 5倍 にした日足を通して、
     ほかの列（比率・turnover_25・真偽値）が同じになることを見る。
     ＝比率の列は作り直さなくてよい。新しい列が足されて値段に比例するなら、ここで落ちる
  2. 固定した検証期間（〜END）の行を対象にしたら止める（境目の assert）
  3. 行の見分け（分割前のまま / もう直してある / どちらでもない）
  4. 判断が一致しなければ止める（END の境目をまたぐ建玉で値の比が変わる形）
  5. 偽の正本で --apply → --rollback が、値段の4列だけを変えて元に戻す。二重に割らない
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import tempfile
import urllib.parse
from types import SimpleNamespace

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import metrics  # noqa: E402
import supabase_io  # noqa: E402
import adjust_split_rows as asr  # noqa: E402

PASS = FAIL = 0


def check(ok, name, extra=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("OK   " + name + ("  " + extra if extra else ""))
    else:
        FAIL += 1
        print("NG   " + name + ("  " + extra if extra else ""))


def stops(fn):
    try:
        fn()
        return None
    except (SystemExit, AssertionError) as e:
        return str(e) or type(e).__name__


# ──────────────────────────────────────────────────────────────
def test_scale_free():
    print("― 1. 分割で値が変わる列は、値段の4列だけ ―")
    rng = np.random.default_rng(7)
    n = 400
    idx = pd.bdate_range("2024-01-01", periods=n)
    close = 70000 * np.exp(np.cumsum(rng.normal(0, 0.015, n)))
    openp = close * (1 + rng.normal(0, 0.005, n))
    high = np.maximum(openp, close) * (1 + np.abs(rng.normal(0, 0.006, n)))
    low = np.minimum(openp, close) * (1 - np.abs(rng.normal(0, 0.006, n)))
    vol = rng.integers(200_000, 900_000, n).astype(float)
    df = pd.DataFrame({"Open": openp, "High": high, "Low": low, "Close": close, "Volume": vol}, index=idx)
    k = 5.0
    adj = df.copy()
    for c in ("Open", "High", "Low", "Close"):
        adj[c] = adj[c] / k
    adj["Volume"] = adj["Volume"] * k

    a = metrics.compute_stock_metrics(df, "X")
    b = metrics.compute_stock_metrics(adj, "X")
    changed, same = [], []
    for c in metrics.DB_COLUMNS:
        if c in ("date", "ticker"):
            continue
        x, y = a[c], b[c]
        if x.dtype == bool or y.dtype == bool:
            eq = bool((x.astype(bool) == y.astype(bool)).all())
        else:
            xf, yf = x.astype(float).to_numpy(), y.astype(float).to_numpy()
            eq = bool(np.all(np.isclose(xf, yf, rtol=1e-9, atol=1e-9, equal_nan=True)))
        (same if eq else changed).append(c)
    check(len(same) + len(changed) == len(metrics.DB_COLUMNS) - 2, "DB の列を全部見た",
          "%d 列" % (len(same) + len(changed)))     # 0件を成功と見なさない
    check(sorted(changed) == sorted(asr.PRICE_COLUMNS),
          "値が変わるのは %s だけ" % "/".join(asr.PRICE_COLUMNS), "変わった列: %s" % sorted(changed))
    check(np.allclose(a["close"] / k, b["close"]), "値段の4列は ÷分割比 になる")
    check("turnover_25" in same and "vol_ratio_20" in same and "knife_guard" in same
          and "minervini_entry" in same, "売買代金・出来高倍率・真偽値の列は変わらない")


# ──────────────────────────────────────────────────────────────
END = pd.Timestamp("2026-09-04")
EX = pd.Timestamp("2026-11-19")


def test_boundary_and_classify():
    print("\n― 2. 固定した検証期間（〜END）には触らない ―")
    ok_rows = [{"date": "2026-09-07"}, {"date": "2026-11-18"}]
    check(stops(lambda: asr.check_boundary(ok_rows, EX, END)) is None, "（対照）END より後・権利落ち日より前は通す")
    check(stops(lambda: asr.check_boundary([{"date": "2026-09-04"}], EX, END)) is not None,
          "★END の日の行を対象にしたら止める★")
    check(stops(lambda: asr.check_boundary([{"date": "2026-11-19"}], EX, END)) is not None,
          "権利落ち日の行を対象にしたら止める")
    msg = stops(lambda: asr.check_boundary([], pd.Timestamp("2026-08-01"), END)) or ""
    check("固定した検証期間" in msg, "権利落ち日が検証期間の中なら止める（この道具では扱わない）")

    print("\n― 3. 分割の記録と、行の見分け ―")
    sp = {pd.Timestamp("2019-11-19"): 2.0, pd.Timestamp("2026-11-19"): 5.0}
    check(asr.find_split(sp, EX, 5) == EX, "権利落ち日の 1:5 の記録を見つける")
    check(asr.find_split(sp, EX + pd.Timedelta(days=1), 5) == EX, "1日ずれ（日本の権利落ちと記録の日）は許す")
    check(asr.find_split(sp, EX, 2) is None, "比が違えば見つけない")
    rows = [{"date": "2026-11-17", "close": 72510.0}, {"date": "2026-11-18", "close": 14722.0},
            {"date": "2026-11-16", "close": 50000.0}]
    fresh = {pd.Timestamp("2026-11-17"): 14502.0, pd.Timestamp("2026-11-18"): 14722.0,
             pd.Timestamp("2026-11-16"): 14690.0}
    todo, done, bad = asr.classify(rows, fresh, 5.0)
    check([r["date"] for r, _ in todo] == ["2026-11-17"], "分割前の値のままの行を直す行にする")
    check([r["date"] for r, _ in done] == ["2026-11-18"], "★もう直してある行は飛ばす（二重に割らない）★")
    check([r["date"] for r, _ in bad] == ["2026-11-16"], "どちらにも合わない行は、おかしい行にする")


# ──────────────────────────────────────────────────────────────
def T(entry, exit_, pe, px, shares=10, pnl=1.0):
    return SimpleNamespace(entry_date=pd.Timestamp(entry), exit_date=pd.Timestamp(exit_),
                           strategy="momentum-breakout", reason="保有期限",
                           entry_price=pe, exit_price=px, shares=shares, pnl=pnl)


def test_decision_gate():
    print("\n― 4. 判断の一致で止める ―")
    rows = [{"date": "2026-09-03", "close": 77000.0, "open": 1.0, "high": 1.0, "low": 1.0},
            {"date": "2026-09-04", "close": 77438.0, "open": 1.0, "high": 1.0, "low": 1.0},
            {"date": "2026-09-07", "close": 78604.0, "open": 1.0, "high": 1.0, "low": 1.0},
            {"date": "2026-11-18", "close": 73610.0, "open": 1.0, "high": 1.0, "low": 1.0}]
    real = asr.simulate

    def inside(ticker, rs, market):     # END の後で閉じる建玉（境目をまたがない）
        c = {r["date"]: r["close"] for r in rs}
        return [], [T("2026-09-07", "2026-11-18", c["2026-09-07"], c["2026-11-18"])]

    def across(ticker, rs, market):     # END をまたぐ建玉（前は直さず、後だけ直す → 比が変わる）
        c = {r["date"]: r["close"] for r in rs}
        return [], [T("2026-09-03", "2026-09-07", c["2026-09-03"], c["2026-09-07"])]

    todo = {pd.Timestamp("2026-09-07"), pd.Timestamp("2026-11-18")}
    try:
        asr.simulate = inside
        check(stops(lambda: asr.check_decisions("X", rows, todo, 5.0, None)) is None,
              "（対照）END の後で閉じる建玉は、値の比が同じなので通す")
        asr.simulate = across
        msg = stops(lambda: asr.check_decisions("X", rows, todo, 5.0, None)) or ""
        check("一致しません" in msg, "★END の境目をまたぐ建玉で判断が変わるなら止める★")
    finally:
        asr.simulate = real


# ──────────────────────────────────────────────────────────────
class FakeStore:
    """daily_metrics の偽物（GET の ticker/date の絞り込み・PATCH だけ）"""

    def __init__(self, rows):
        self.rows = {(r["ticker"], r["date"]): dict(r) for r in rows}
        self.patches = 0

    def _match(self, query):
        q = urllib.parse.parse_qs(urllib.parse.urlparse("x?" + query).query)
        out = []
        for (t, d), r in sorted(self.rows.items(), key=lambda kv: kv[0][1]):
            ok = True
            for cond in q.get("ticker", []):
                ok &= t == urllib.parse.unquote(cond.split(".", 1)[1])
            for cond in q.get("date", []):
                op, v = cond.split(".", 1)
                ok &= {"eq": d == v, "gt": d > v, "lt": d < v, "gte": d >= v, "lte": d <= v}[op]
            if ok:
                out.append(dict(r))
        off = int(q.get("offset", ["0"])[0])
        lim = int(q.get("limit", ["1000"])[0])
        return out[off:off + lim]

    def request(self, method, url, key, body=None, extra_headers=None):
        path, _, query = url.partition("?")
        if path.endswith("/market_condition"):
            return 200, b"[]"
        hit = self._match(query)
        if method == "GET":
            return 200, json.dumps(hit).encode("utf-8")
        if method == "PATCH":
            self.patches += 1
            for r in hit:
                self.rows[(r["ticker"], r["date"])].update(body)
            return 200, json.dumps([self.rows[(r["ticker"], r["date"])] for r in hit]).encode("utf-8")
        raise AssertionError("想定外の %s" % method)


def test_apply_rollback():
    print("\n― 5. 偽の正本で --apply → --rollback ―")
    base = {"dev_25": 1.25, "vol_ratio_20": 0.8, "turnover_25": 5.0e10, "knife_guard": True,
            "minervini_entry": False, "universe_version": "v1"}
    rows = [dict(base, ticker="6861.T", date="2026-09-04", open=78000.0, high=78700.0, low=76500.0, close=77438.0),
            dict(base, ticker="6861.T", date="2026-09-07", open=77380.0, high=78600.0, low=77380.0, close=78604.0),
            dict(base, ticker="6861.T", date="2026-11-18", open=73200.0, high=73680.0, low=72050.0, close=73610.0),
            dict(base, ticker="7203.T", date="2026-11-18", open=3000.0, high=3010.0, low=2990.0, close=3005.0)]
    store = FakeStore(rows)
    saved = (supabase_io._request, supabase_io.credentials, asr.yf_splits, asr.yf_closes,
             asr.fixed_end, asr.check_decisions)
    supabase_io._request = store.request
    supabase_io.credentials = lambda: ("http://x", "k")
    asr.yf_splits = lambda t: {EX: 5.0}
    asr.yf_closes = lambda t, a, b, dividends=True: {pd.Timestamp("2026-09-07"): 15710.0, pd.Timestamp("2026-11-18"): 14722.0}
    asr.fixed_end = lambda: END
    asr.check_decisions = lambda *a, **k: (0, 0)
    bdir = tempfile.mkdtemp()
    try:
        todo, done, _ = asr.plan("6861.T", 5.0, EX)
        check([r["date"] for r in todo] == ["2026-09-07", "2026-11-18"], "END より後の2行だけが対象",
              str([r["date"] for r in todo]))
        msg = stops(lambda: asr.apply("6861.T", 5.0, EX, todo, 3, bdir)) or ""
        check("合わない" in msg and store.patches == 0, "--expect が合わなければ1行も書かない")

        asr.apply("6861.T", 5.0, EX, todo, 2, bdir)
        r9 = store.rows[("6861.T", "2026-09-07")]
        r4 = store.rows[("6861.T", "2026-09-04")]
        check(abs(r9["close"] - 78604.0 / 5) < 1e-9 and abs(r9["low"] - 77380.0 / 5) < 1e-9,
              "値段の4列が ÷5 になった")
        check(r9["dev_25"] == 1.25 and r9["turnover_25"] == 5.0e10 and r9["knife_guard"] is True,
              "ほかの列は元のまま")
        check(r4["close"] == 77438.0, "★END の日の行は元のまま★")
        check(store.rows[("7203.T", "2026-11-18")]["close"] == 3005.0, "ほかの銘柄は元のまま")
        backups = [f for f in os.listdir(bdir) if f.endswith(".json.gz")]
        check(len(backups) == 1, "控えが1つできた")

        todo2, done2, _ = asr.plan("6861.T", 5.0, EX)
        check(not todo2 and len(done2) == 2, "★もう一度流しても、二重に割らない（直す行 0）★")

        path = os.path.join(bdir, backups[0])
        with gzip.open(path, "rt", encoding="utf-8") as f:
            doc = json.load(f)
        check(doc["end"] == "2026-09-04" and len(doc["rows"]) == 2, "控えに END と行が入っている")
        msg = stops(lambda: asr.rollback(path, 1, False)) or ""
        check("合わない" in msg, "--rollback も件数が合わなければ止める")
        asr.rollback(path, 2, False)
        check(store.rows[("6861.T", "2026-09-07")]["close"] == 78604.0
              and store.rows[("6861.T", "2026-11-18")]["open"] == 73200.0, "--rollback で元の値に戻った")
        store.rows[("6861.T", "2026-11-18")]["close"] = 1.0
        msg = stops(lambda: asr.rollback(path, 0, False)) or ""
        check("どちらでもない" in msg or "元の値でも直した値でもない" in msg,
              "元の値でも直した値でもない行は上書きしないで止める")
    finally:
        (supabase_io._request, supabase_io.credentials, asr.yf_splits, asr.yf_closes,
         asr.fixed_end, asr.check_decisions) = saved


def main():
    asr.log = lambda m: None
    test_scale_free()
    test_boundary_and_classify()
    test_decision_gate()
    test_apply_rollback()
    print("\n===== 成功 %d / 失敗 %d =====" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
