# -*- coding: utf-8 -*-
"""ヒートマップの場中の軽い取り方（hm_light.py・heatmap_fetch.Source）のテスト。数字は作り物・通信しない

  1. ベース＋今日の1行で作った行が、400日分を取ったときの行と**キーも値も同じ**（heatmap.json の形が変わらない）
  2. spark が落ちた（全部・1割超）ときは今までの取り方（yf.download）に落ちる
  3. 取れなかった銘柄（1割以下）は前の回の値を残す（0 や前日の値で黙って埋めない・寄与度は外す）
  4. 前日終値がベースとずれた銘柄（分割など）は使わない／今日まだ値が無い銘柄は「取れなかった」に数えない
  5. spark は20銘柄ずつ・失敗した塊は1回だけ取り直す
  6. ベースはその日のものだけ使う・場中（9:00〜15:59）だけ light
実行: python -X utf8 -m unittest tests/test_hm_light.py
"""
import json
import math
import random
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd   # noqa: E402

import hm_light as L          # noqa: E402
import heatmap_fetch as H     # noqa: E402

TODAY = "2026-12-04"
NOW = datetime(2026, 12, 4, 10, 16, tzinfo=L.JST)
TICKERS = ["7203.T", "6758.T", "8035.T", "9984.T", "^N225", "1306.T"]


def make_full(tickers, n=280, end=TODAY, seed=3, today_row=True):
    """yf.download(group_by="ticker") と同じ形の作り物"""
    rnd = random.Random(seed)
    idx = pd.bdate_range(end=end, periods=n)
    if not today_row:
        idx = idx[:-1]
    frames = {}
    for t in tickers:
        p, cs, vs = rnd.uniform(500, 30000), [], []
        for _ in idx:
            p *= 1 + rnd.gauss(0, 0.015)
            cs.append(round(p, 1))
            vs.append(float(rnd.randint(10_000, 5_000_000)))
        frames[t] = pd.DataFrame({"Open": cs, "High": cs, "Low": cs, "Close": cs, "Adj Close": cs, "Volume": vs}, index=idx)
    return pd.concat(frames, axis=1)


def quotes_from(df, tickers, day=TODAY):
    """作り物の df の今日の行 → spark の parse 後の形"""
    q = {}
    for t in tickers:
        s = df[t]
        q[t] = {"p": float(s["Close"].iloc[-1]), "pc": float(s["Close"].iloc[-2]), "v": float(s["Volume"].iloc[-1]),
                "d": day}
    return q


def spark_js(quotes):
    return {"spark": {"result": [{"symbol": t, "response": [{"meta": {
        "regularMarketPrice": q["p"], "chartPreviousClose": q["pc"], "regularMarketVolume": q["v"],
        "regularMarketTime": int(datetime.strptime(q["d"] + " 10:00", "%Y-%m-%d %H:%M").replace(tzinfo=L.JST).timestamp()),
    }}]} for t, q in quotes.items()]}}


class FakeYF:
    def __init__(self, df):
        self.df, self.calls = df, []

    def download(self, tickers, **kw):
        self.calls.append(list(tickers))
        return self.df[[t for t in tickers if t in self.df.columns.get_level_values(0)]]


META = {t: (t, "輸送用機器") for t in TICKERS}


def items_of(df, tickers=TICKERS[:4]):
    td = {}
    return H.make_items(df, tickers, META, {}, td), td


class SameShape(unittest.TestCase):
    def test_light_rows_equal_full_rows(self):
        full = make_full(TICKERS)
        base = L.base_from_df(full, TODAY)
        self.assertTrue(all(r[0] < TODAY for rows in base.values() for r in rows), "ベースに今日の足が入っている")
        light, missing, nobase = L.build_df(base, quotes_from(full, TICKERS), TICKERS)
        self.assertEqual((missing, nobase), (set(), []))
        a, tda = items_of(full)
        b, tdb = items_of(light)
        self.assertEqual(tda, tdb)
        self.assertEqual(len(a), 4)
        for x, y in zip(a, b):
            self.assertEqual(set(x), set(y), "キーが変わった")
            for k in x:
                if isinstance(x[k], float):
                    self.assertAlmostEqual(x[k], y[k], places=6, msg=k)
                else:
                    self.assertEqual(x[k], y[k], k)
        ta = max(tda, key=tda.get)
        self.assertEqual(H.index_moves(full, ta), H.index_moves(light, ta))

    def test_base_roundtrip_and_day(self):
        full = make_full(TICKERS)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "b.json.gz"
            L.save_base(p, L.base_from_df(full, TODAY), TODAY, NOW)
            self.assertIsNotNone(L.load_base(p, TODAY))
            self.assertIsNone(L.load_base(p, "2026-12-07"), "前の日のベースを使った")
            self.assertIsNone(L.load_base(Path(d) / "none.gz", TODAY))

    def test_window(self):
        f = lambda h, m: L.light_window(datetime(2026, 12, 4, h, m, tzinfo=L.JST))  # noqa: E731
        self.assertTrue(f(9, 0) and f(15, 59) and f(12, 45))
        self.assertFalse(f(8, 59) or f(16, 0) or f(19, 3))


class Guards(unittest.TestCase):
    def test_not_traded_yet_is_not_missing(self):
        full = make_full(TICKERS)
        base = L.base_from_df(full, TODAY)
        q = quotes_from(full, TICKERS)
        last = base["7203.T"][-1][0]
        q["7203.T"] = dict(q["7203.T"], d=last)            # 寄り前・売買停止: 値の日付がベースの最後と同じ
        df, missing, _ = L.build_df(base, q, TICKERS)
        self.assertNotIn("7203.T", missing)
        self.assertEqual(df["7203.T"].dropna(subset=["Close"]).index[-1].strftime("%Y-%m-%d"), last)

    def test_prev_close_mismatch_is_missing(self):
        full = make_full(TICKERS)
        base = L.base_from_df(full, TODAY)
        q = quotes_from(full, TICKERS)
        q["6758.T"] = dict(q["6758.T"], pc=q["6758.T"]["pc"] / 2)   # 1:2 の分割の朝
        _, missing, _ = L.build_df(base, q, TICKERS)
        self.assertEqual(missing, {"6758.T"})

    def test_carry_prev_keeps_previous_value(self):
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "heatmap.json"
            dst.write_text(json.dumps({"trade_date": TODAY, "items": [
                {"t": "6758", "n": "ソニー", "c": 1.23, "p": 3500.0, "v": 10.0, "ct": 5.0, "wt": 1.0}]}), encoding="utf-8")
            items = [{"t": "6758", "c": -0.5, "p": 3400.0}, {"t": "7203", "c": 0.1, "p": 3000.0}]
            n = L.carry_prev(items, dst, {"6758", "9999"}, log=lambda *_: None)
            self.assertEqual(n, 1)
            self.assertEqual(items[0]["c"], 1.23, "前の回の値が残っていない")
            self.assertNotIn("ct", items[0])
            self.assertNotIn("wt", items[0])
            self.assertEqual(items[1]["c"], 0.1, "取れた銘柄まで書き換えた")
            self.assertTrue(all(i["c"] != 0 for i in items))

    def test_parse_spark(self):
        full = make_full(TICKERS)
        q = quotes_from(full, TICKERS[:2])
        js = spark_js(q)
        js["spark"]["result"].append({"symbol": "1111.T", "response": [{"meta": {"regularMarketPrice": None}}]})
        got = L.parse_spark(js)
        self.assertEqual(set(got), set(TICKERS[:2]))
        self.assertEqual(got["7203.T"]["d"], TODAY)

    def test_fetch_spark_chunks_and_single_retry(self):
        tick = [f"{1000 + i}.T" for i in range(45)]
        seen, fail_once = [], {"n": 0}

        def get(url):
            syms = url.split("symbols=")[1].split("&")[0]
            n = len(syms.split("%2C"))
            seen.append(n)
            if len(seen) == 2 and fail_once["n"] == 0:
                fail_once["n"] = 1
                raise OSError("429")
            return {"spark": {"result": []}}

        _, calls = L.fetch_spark(tick, get=get, wait=0, log=lambda *_: None)
        self.assertEqual(seen[:3], [20, 20, 5])
        self.assertTrue(all(n <= 20 for n in seen))
        self.assertEqual(calls, 4, "失敗した塊を1回だけ取り直していない")


class SourceFallback(unittest.TestCase):
    def setUp(self):
        self.full = make_full(TICKERS)
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / "base.json.gz"
        L.save_base(self.base, L.base_from_df(self.full, TODAY), TODAY, NOW)

    def tearDown(self):
        self.tmp.cleanup()

    def src(self, get, now=NOW, mode="auto"):
        self.yf = FakeYF(self.full)
        return H.Source(self.yf, mode=mode, base_path=self.base, now=now, spark_get=get, wait=0)

    def test_light_uses_spark_only(self):
        js = spark_js(quotes_from(self.full, TICKERS))
        s = self.src(lambda url: js)
        self.assertTrue(s.light)
        df = s.download(TICKERS)
        self.assertEqual(self.yf.calls, [], "light なのに yf.download を呼んだ")
        self.assertEqual(s.calls["spark"], 1)
        self.assertEqual(items_of(df)[0], items_of(self.full)[0])

    def test_overlap_is_fetched_once(self):
        js = spark_js(quotes_from(self.full, TICKERS))
        s = self.src(lambda url: js)
        s.download(TICKERS[:4])
        s.download(TICKERS[2:])                            # 主要と日経225の重なり（8035・9984）は取り直さない
        self.assertEqual(s.calls["spark"], 2)
        self.assertEqual(s.asked, set(TICKERS))

    def test_known_none_is_not_refetched(self):
        L.save_base(self.base, L.base_from_df(self.full, TODAY), TODAY, NOW, asked=TICKERS + ["9719.T"])
        js = spark_js(quotes_from(self.full, TICKERS))
        s = self.src(lambda url: js)
        s.download(TICKERS + ["9719.T"])                   # 朝の回でも取れなかった銘柄
        self.assertEqual(self.yf.calls, [], "朝に取れなかった銘柄を毎回 yf.download で取りに行った")
        L.save_base(self.base, L.base_from_df(self.full, TODAY), TODAY, NOW, asked=TICKERS)
        s2 = self.src(lambda url: js)
        s2.download(TICKERS + ["4974.T"])                  # 朝には無かった銘柄（構成の入替）は取りに行く
        self.assertEqual(self.yf.calls, [["4974.T"]])

    def test_spark_down_falls_back_to_full(self):
        def down(url):
            raise OSError("HTTP Error 429")
        s = self.src(down)
        df = s.download(TICKERS)
        self.assertTrue(s.fellback)
        self.assertEqual(self.yf.calls, [TICKERS], "今までの取り方に落ちていない")
        self.assertEqual(items_of(df)[0], items_of(self.full)[0])

    def test_over_ten_percent_missing_falls_back(self):
        q = quotes_from(self.full, TICKERS)
        del q["7203.T"]                                     # 6銘柄中1銘柄 = 17% > 10%
        s = self.src(lambda url: spark_js(q))
        s.download(TICKERS)
        self.assertTrue(s.fellback)

    def test_few_missing_are_recorded_not_zeroed(self):
        many = [f"{2000 + i}.T" for i in range(30)] + TICKERS
        self.full = make_full(many)
        L.save_base(self.base, L.base_from_df(self.full, TODAY), TODAY, NOW)
        q = quotes_from(self.full, many)
        del q["7203.T"]                                     # 36銘柄中1銘柄 = 3%
        s = self.src(lambda url: spark_js({k: v for k, v in q.items() if k in url or k.replace("^", "%5E") in url}))
        df = s.download(many)
        self.assertFalse(s.fellback)
        self.assertEqual(s.missing, {"7203"})
        sub = df["7203.T"].dropna(subset=["Close"])
        self.assertLess(sub.index[-1].strftime("%Y-%m-%d"), TODAY, "取れなかった銘柄に今日の値を作った")

    def test_outside_window_or_no_base_is_full(self):
        s = self.src(lambda url: {}, now=datetime(2026, 12, 4, 16, 1, tzinfo=L.JST))
        self.assertFalse(s.light)
        s = self.src(lambda url: {}, now=datetime(2026, 12, 7, 10, 0, tzinfo=L.JST))
        self.assertFalse(s.light, "前の営業日のベースで light にした")
        s = self.src(lambda url: {}, mode="full")
        self.assertFalse(s.light)

    def test_full_run_writes_base_once(self):
        self.base.unlink()
        s = self.src(lambda url: {}, now=datetime(2026, 12, 4, 9, 1, tzinfo=L.JST))
        self.assertFalse(s.light)
        s.download(TICKERS)
        s.finish()
        b = L.load_base(self.base, TODAY)
        self.assertEqual(set(b), set(TICKERS))
        self.assertTrue(all(r[0] < TODAY for rows in b.values() for r in rows))

    def test_nan_volume_stays_nan(self):
        full = make_full(TICKERS)
        full.loc[full.index[-5], ("8035.T", "Volume")] = math.nan
        base = L.base_from_df(full, TODAY)
        df, _, _ = L.build_df(base, quotes_from(full, TICKERS), TICKERS)
        self.assertTrue(math.isnan(df[("8035.T", "Volume")].iloc[-5]))


if __name__ == "__main__":
    unittest.main()
