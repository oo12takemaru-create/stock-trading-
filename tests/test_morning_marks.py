# -*- coding: utf-8 -*-
"""朝の地図の印（morning_marks.py）のテスト。条件が hm_morning.js と同じであること

  python -X utf8 tests/test_morning_marks.py
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import morning_marks as M  # noqa: E402

HM = {"trade_date": "2026-12-11", "md": "2026-12-09", "sd": "2026-12-10",
      "items": [{"t": "7203"}, {"t": "6758"}, {"t": "9984"}, {"t": "8035"},
                {"t": "1111", "cnt": 3}]}   # cnt のあるもの（まとめのタイル）は印を付けない


def day(d, rows):
    return {"d": d, "count": len(rows),
            "items": [{"code": c, "time": t, "title": ti} for c, t, ti in rows]}


class TestKai(unittest.TestCase):
    def test_window(self):
        tdnet = {"days": [
            day("2026-12-10", [("72030", "18:00", "前々日は入らない")]),
            day("2026-12-11", [("72030", "15:00", "引け前は入らない"),
                               ("67580", "15:30", "15:30 ちょうどは入る"),
                               ("99840", "21:45", "夜の開示（朝の回で取り込めたもの）")]),
            day("2026-12-12", [("80350", "10:00", "休みの日も入る")]),
            day("2026-12-15", [("72030", "07:30", "今朝の開示")]),
            day("2026-12-16", [("11110", "08:00", "明日以降は入らない")]),
        ]}
        r = M.build(HM, tdnet, None, None, "2026-12-15")
        self.assertEqual(r["base_date"], "2026-12-11")
        self.assertEqual(r["kai"], {"6758": "15:30 ちょうどは入る",
                                    "9984": "夜の開示（朝の回で取り込めたもの）",
                                    "8035": "休みの日も入る",
                                    "7203": "今朝の開示"})

    def test_first_title_and_cut(self):
        long = "あ" * 50
        tdnet = {"days": [day("2026-12-11", [("72030", "16:00", long), ("72030", "17:00", "2本目")])]}
        r = M.build(HM, tdnet, None, None, "2026-12-14")
        self.assertEqual(r["kai"], {"7203": "あ" * 40})

    def test_not_on_map(self):
        tdnet = {"days": [day("2026-12-11", [("13010", "16:00", "地図に無い"), ("11110", "16:00", "まとめのタイル")])]}
        self.assertEqual(M.build(HM, tdnet, None, None, "2026-12-14")["kai"], {})

    def test_no_map(self):
        self.assertIsNone(M.build(None, {"days": []}, None, None, "2026-12-14"))
        self.assertIsNone(M.build({"items": []}, {"days": []}, None, None, "2026-12-14"))


class TestJu(unittest.TestCase):
    S = {"asof": "2026-12-10", "items": [
        {"c": "7203", "b": 1200, "bd1": 200},    # 前日 1000 → +20%（入る）
        {"c": "6758", "b": 800, "bd1": -200},    # 前日 1000 → −20%（入る）
        {"c": "9984", "b": 1100, "bd1": 100},    # +10%（入らない）
        {"c": "8035", "b": 100, "bd1": None},    # 前日比が無い
        {"c": "1301", "b": 2000, "bd1": 1000},   # 地図に無い
    ]}
    K = {"report_date": "2026-12-11", "moves": [{"c": "9984", "kind": "new"}, {"c": "7203", "kind": "up"},
                                                 {"c": "1617", "kind": "out"}]}

    def test_both(self):
        r = M.build(HM, None, self.S, self.K, "2026-12-14")
        self.assertEqual(r["ju"], ["7203", "6758", "9984"])
        self.assertEqual(r["ju_from"], {"shinyo_asof": "2026-12-10", "karauri_report_date": "2026-12-11"})
        self.assertEqual(r["kai"], {})

    def test_not_newer_than_map(self):
        hm = dict(HM, md="2026-12-10", sd="2026-12-11")   # 地図がもう同じ公表を使っている
        r = M.build(hm, None, self.S, self.K, "2026-12-14")
        self.assertEqual(r["ju"], [])
        self.assertEqual(r["ju_from"], {"shinyo_asof": None, "karauri_report_date": None})

    def test_no_values_leak(self):
        r = M.build(HM, None, self.S, self.K, "2026-12-14")
        self.assertTrue(all(isinstance(c, str) for c in r["ju"]))
        self.assertEqual(set(r), {"updated", "base_date", "today", "note", "ju_from", "kai", "ju"})


if __name__ == "__main__":
    unittest.main(verbosity=1)
