# -*- coding: utf-8 -*-
"""シグナル台帳（docs/ledger）の公開の守りと、採点の株価の壊れの守りのテスト（2026-12-07）。ネットにつながない

  python -X utf8 -m unittest tests.test_ledger_public -v

  1. 公開の台帳に free_scanner（売買システムのシグナル）の行が無い・買値/損切り/利確の欄が無い
  2. ledger.py は free_scanner を拾わない・拾っても書かない（NOT_PUBLIC）
  3. ledger_score: 分割の調整が崩れた並び（1546 の 1:400 と同じ形）の窓は埋めない・--recheck で空に戻す
"""
import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import ledger as L          # noqa: E402
import ledger_score as S    # noqa: E402

PRICE_KEYS = {"entry", "stop", "target", "entry_price", "stop_loss", "take_profit", "target_price"}


def bdays(n, start=date(2026, 10, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


class PublicLedger(unittest.TestCase):
    def test_no_free_scanner_rows(self):
        for f in sorted((ROOT / "docs" / "ledger").glob("*.jsonl")):
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                self.assertNotIn(r.get("source"), L.NOT_PUBLIC, f"{f.name} {r.get('id')}")
                self.assertFalse(PRICE_KEYS & set((r.get("cond") or {}).keys()), f"{f.name} {r.get('id')}")

    def test_ledger_does_not_pick_free_scanner(self):
        self.assertIn("free_scanner", L.NOT_PUBLIC)
        self.assertFalse(hasattr(L, "from_free_scanner"))


class Ledger2NoFreeScanner(unittest.TestCase):
    """出来事の台帳 v2（data/ledger2・公開リポジトリ）に売買システムのシグナルの銘柄を残さない（2026-12-08）"""

    def test_detector_does_not_import_free_scanner(self):
        import ledger2_detect as D
        self.assertNotIn("free_scanner", D.SIGNAL_SOURCES)

        class Data:
            def ledger_rows(self, d):
                return [{"source": "free_scanner", "code": "9999", "id": "x1", "time": "08:00"}]
        self.assertEqual(D.detect_signal_ledger("2026-12-08", Data()), [])

    def test_no_free_scanner_events_or_scores(self):
        import gzip
        base = ROOT / "data" / "ledger2"
        files = [f for sub in ("events", "scores", "imported/events", "imported/scores")
                 for f in sorted((base / sub).glob("*.jsonl*"))]
        self.assertTrue(files)
        for f in files:
            text = gzip.decompress(f.read_bytes()).decode("utf-8") if f.suffix == ".gz" else f.read_text(encoding="utf-8")
            self.assertNotIn("signal_free_scanner", text, f.name)
            self.assertNotIn("free_scanner", text, f.name)


class BrokenWindow(unittest.TestCase):
    def setUp(self):
        self.days = bdays(40)
        # 起点の前後3日だけ 1/400 のまま（Yahoo の分割の調整崩れ）
        closes = {d: 200.0 for d in self.days}
        for d in self.days[10:13]:
            closes[d] = 0.5
        self.p = ({d: v for d, v in closes.items()}, closes)
        self.r = {"id": "x", "date": self.days[9], "code": "1546", "r5": None, "r20": None, "r60": None,
                  "final": False}

    def test_broken_window_not_scored(self):
        S.score_row(self.r, {"1546.T": self.p}, date.fromisoformat(self.days[-1]))
        self.assertIsNone(self.r["r5"])
        self.assertIsNone(self.r["r20"])
        self.assertEqual(self.r["note"], S.BAD_NOTE)

    def test_clean_window_scored(self):
        closes = {d: 100.0 + i for i, d in enumerate(self.days)}
        opens = dict(closes)
        r = dict(self.r)
        S.score_row(r, {"1546.T": (opens, closes)}, date.fromisoformat(self.days[-1]))
        self.assertIsNotNone(r["r5"])
        self.assertIsNotNone(r["r20"])
        self.assertNotIn("note", r)

    def test_recheck_clears_broken(self):
        r = dict(self.r, r5=39530.35, r20=38596.5)
        self.assertTrue(S.recheck_row(r, {"1546.T": self.p}))
        self.assertIsNone(r["r5"])
        self.assertIsNone(r["r20"])
        self.assertFalse(r["final"])

    def test_recheck_keeps_clean(self):
        closes = {d: 100.0 + i for i, d in enumerate(self.days)}
        r = dict(self.r, r5=4.0)
        self.assertFalse(S.recheck_row(r, {"1546.T": (dict(closes), closes)}))
        self.assertEqual(r["r5"], 4.0)


if __name__ == "__main__":
    unittest.main()
