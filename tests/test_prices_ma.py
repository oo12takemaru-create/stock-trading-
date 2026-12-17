# -*- coding: utf-8 -*-
"""移動平均線まわり（movers_daily.metrics_ma / add_rank25 → docs/prices_ma.json）のテスト（2026-12-17）

  python -X utf8 -m unittest tests.test_prices_ma -v
"""
import sys
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import movers_daily as M   # noqa: E402


def bars(closes, highs=None, vols=None):
    idx = pd.bdate_range("2025-12-01", periods=len(closes))
    return pd.DataFrame({"Close": closes, "High": highs or closes,
                         "Volume": vols or [1000.0] * len(closes)}, index=idx)


class TestMetricsMa(unittest.TestCase):
    def test_ma_and_returns(self):
        closes = [100.0 + i for i in range(220)]          # 100..319
        m, why = M.metrics_ma(bars(closes))
        self.assertIsNone(why)
        p = closes[-1]
        self.assertEqual(m["g50"], round((p / (sum(closes[-50:]) / 50) - 1) * 100, 1))
        self.assertEqual(m["g200"], round((p / (sum(closes[-200:]) / 200) - 1) * 100, 1))
        self.assertEqual(m["r60"], round((p / closes[-61] - 1) * 100, 1))
        # 今日を含まない20日の高値（=前日の終値）を今日の終値が抜いた
        self.assertEqual(m["b20"], 1)
        self.assertEqual(m["hi20"], round((p / closes[-2] - 1) * 100, 1))
        self.assertEqual(m["av20"], 1000.0)

    def test_short_history_is_null(self):
        m, _ = M.metrics_ma(bars([100.0] * 40))
        self.assertIsNone(m["g50"])
        self.assertIsNone(m["g200"])
        self.assertIsNone(m["r60"])
        self.assertEqual(m["b20"], 0)

    def test_big_rise_is_kept(self):
        # ゆっくり大きく上がる急騰株（1日の飛びは無い）→ g200 が +100%超でも本物の値として残す
        closes = [100.0 * (1.01 ** i) for i in range(220)]
        m, why = M.metrics_ma(bars(closes))
        self.assertIsNone(why)
        self.assertGreater(m["g200"], 90)
        self.assertIsNotNone(m["g50"])

    def test_g200_below_minus90_is_null(self):
        # ゆっくり大きく下がる（1日の飛びは無い）→ g200 が −90% 未満は null
        closes = [10000.0 * (0.975 ** i) for i in range(220)]
        m, why = M.metrics_ma(bars(closes))
        self.assertIsNone(m["g200"])
        self.assertEqual(why, "g200")

    def test_over_2000_is_null(self):
        # +2000% 超は壊れ値として null（上限の定数を小さくして確かめる）
        closes = [100.0 * (1.01 ** i) for i in range(220)]
        orig = M.MA_GAP_HI
        M.MA_GAP_HI = 20.0
        try:
            m, why = M.metrics_ma(bars(closes))
        finally:
            M.MA_GAP_HI = orig
        self.assertIsNone(m["g200"])
        self.assertIsNone(m["g50"])

    def test_jump_in_series_drops_long_values(self):
        # 分割の取り込み漏れのような 1/3 の崖 → g50・g200・r60 を出さない
        closes = [3000.0] * 150 + [1000.0] * 70
        m, why = M.metrics_ma(bars(closes))
        self.assertEqual(why, "sanity")
        self.assertIsNone(m["g50"])
        self.assertIsNone(m["g200"])
        self.assertIsNone(m["r60"])

    def test_zero_close(self):
        m, why = M.metrics_ma(bars([100.0] * 30 + [0.0]))
        self.assertEqual(m, {})
        self.assertEqual(why, "nonpos")


class TestRank25(unittest.TestCase):
    def test_rank_in_sector(self):
        items = {f"{i:04d}": {"g25": float(i)} for i in range(1, 12)}       # 11銘柄
        items["0099"] = {"g25": 50.0, "stale": True}                         # stale は比べない
        items["0100"] = {"g25": 1.0}                                         # 9銘柄の業種
        meta = {c: {"s": "電気機器"} for c in items}
        meta["0100"] = {"s": "鉱業"}
        ma = {c: {} for c in items}
        M.add_rank25(ma, items, meta)
        self.assertEqual(ma["0001"]["rk25"], 0)
        self.assertEqual(ma["0011"]["rk25"], 100)
        self.assertEqual(ma["0006"]["rk25"], 50)
        self.assertIsNone(ma["0099"]["rk25"])
        self.assertIsNone(ma["0100"]["rk25"])


if __name__ == "__main__":
    unittest.main()
