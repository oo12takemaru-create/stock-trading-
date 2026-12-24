# -*- coding: utf-8 -*-
"""shares_now.py（今の株数・書類の後の分割）と、それを使う edinet_eps・movers_daily・sector_moves のテスト。通信しない"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import edinet_eps as E      # noqa: E402
import movers_daily as M    # noqa: E402
import sector_moves as SM   # noqa: E402
import shares_now as N      # noqa: E402

DAY = "2026-12-24"


def repo(d, rows, splits=None, yuho=None, flash=None, head="ticker,shares"):
    root = Path(d)
    (root / "docs" / "yuho").mkdir(parents=True)
    (root / "tenbagger_shares.csv").write_text(head + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    w = lambda p, o: (root / "docs" / p).write_text(json.dumps(o), encoding="utf-8")   # noqa: E731
    w("splits.json", {"by_code": splits or {}})
    w("yuho/latest.json", {"codes": yuho or {}})
    w("kessan_flash.json", {"days": flash or []})
    return root


def sp(ex, rec, r, status="実施済み"):
    return {"ex": ex, "record": rec, "ratio": r, "status": status}


class Shares(unittest.TestCase):
    def one(self, row, asof=DAY, **k):
        with tempfile.TemporaryDirectory() as d:
            sh, fixed = N.load(asof, repo(d, [row], **k))
        c = row.split(".")[0]
        return sh.get(c), c in fixed

    def test_split_after_csv(self):
        s = {"8766": [sp("2022-09-29", "2022-09-30", 3), sp("2026-09-29", "2026-09-30", 15)]}
        self.assertEqual(self.one("8766.T,1000", splits=s), (15000, True))
        self.assertEqual(self.one("8766.T,1000", splits=s, asof="2026-09-28"), (1000, False))   # 権利落ちの前の日
        self.assertEqual(self.one("8766.T,1000", splits=s, asof="2026-09-29"), (15000, True))   # 当日から

    def test_cancelled_split(self):
        self.assertEqual(self.one("1111.T,1000", splits={"1111": [sp("2026-09-29", "2026-09-30", 2, "中止")]}), (1000, False))

    def test_asof_column(self):
        # 取った日より前の分割は二重に掛けない
        s = {"1111": [sp("2026-09-29", "2026-09-30", 2)]}
        self.assertEqual(self.one("1111.T,1000,2026-10-08", splits=s, head="ticker,shares,asof"), (1000, False))
        self.assertEqual(self.one("1111.T,1000,", splits=s, head="ticker,shares,asof"), (2000, True))

    def refs(self, bps_sh, fc_sh, d="2026-12-11"):
        return {"yuho": {"1111": {"sub": "2026-06-20", "fy": [{"na": bps_sh * 100.0, "bps": 100.0}]}},
                "flash": [{"d": d, "items": [{"c": "1111", "fc_np": fc_sh * 10.0 / 1e6, "fc_eps": 10.0}]}]}

    def test_disclosed_integer_gap(self):
        self.assertEqual(self.one("1111.T,1000000", **self.refs(4e6, 4.01e6)), (4e6, True))      # 取った時点で分割前（456A）
        self.assertEqual(self.one("1111.T,4000000", **self.refs(1e6, 1.0e6)), (1e6, True))       # 併合の側（6837）
        self.assertEqual(self.one("1111.T,1000000", **self.refs(1.5e6, 1.5e6)), (1e6, False))    # 増資など。整数倍でない
        self.assertEqual(self.one("1111.T,1000000", **self.refs(4e6, 1e6)), (1e6, False))        # 開示どうしが割れている
        self.assertEqual(self.one("1111.T,1000000", **self.refs(1.01e6, 1e6)), (1e6, False))

    def test_flash_before_split_is_not_used(self):
        s = {"1111": [sp("2026-11-27", "2026-11-30", 5)]}
        # 短信（11/10）の予想は分割前の株数。5倍に直した値を戻さない
        k = self.refs(1e6, 1e6, d="2026-11-10")
        self.assertEqual(self.one("1111.T,1000000", splits=s, **k), (5e6, True))

    def test_nan_row(self):
        self.assertEqual(self.one("1111.T,"), (None, False))

    def test_prices_ma_uses_fixed(self):
        with tempfile.TemporaryDirectory() as d:
            root = repo(d, ["1111.T,1000000"], splits={"1111": [sp("2026-09-29", "2026-09-30", 5)]},
                        yuho={"1111": {"sub": "2026-06-20", "fy": [{"ni": 1e8, "eps": 100.0}]}})
            sh, why = M.load_shares_checked(["1111"], DAY, root=root)
        self.assertEqual((sh, dict(why)), ({"1111": 5_000_000}, {}))


class FilingInTheGap(unittest.TestCase):
    """提出日が権利落ち日〜基準日の間の有報は、分割前の株数で書いてある"""
    S = [("2026-04-28", 4.0, "2026-04-30")]

    def test_ratios(self):
        for sub, after, before in (("2026-04-27", 4, 1), ("2026-04-28", 4, 1), ("2026-04-30", 4, 1), ("2026-05-01", 1, 4)):
            self.assertEqual((N.after_ratio(self.S, sub, DAY), N.before_ratio(self.S, "2026-01-31", sub)), (after, before), sub)
        self.assertEqual(N.after_ratio(self.S, "2026-04-20", "2026-04-27"), 1)      # まだ権利落ちしていない
        self.assertEqual(N.after_ratio([("2026-04-28", 4.0)], "2026-04-29", DAY), 1)     # 基準日が無ければ権利落ち日で見る

    def test_eps_hist(self):
        per = [{"s": f"{y - 1}-02-01", "e": f"{y}-01-31", "eps": 100.0, "ni": 1e9} for y in (2024, 2025, 2026)]
        rec = {"doc": "D", "sub": "2026-04-28", "std": "JP", "cons": True, "per": per,
               "px": {p["e"]: [500.0, DAY] for p in per}}
        o, why = E.build_one("456A", rec, self.S, DAY)
        self.assertIsNone(why)
        self.assertEqual([(x["eps"], x["div"], x["per"]) for x in o["fy"]], [(25.0, 4.0, 20.0)] * 3)
        o, _ = E.build_one("456A", dict(rec, sub="2026-05-01"), self.S, DAY)        # 効力の後の有報は会社が直した値
        self.assertEqual([x["eps"] for x in o["fy"]], [100.0] * 3)


class SectorWeights(unittest.TestCase):
    def test_shares_on(self):
        dates = ["2026-11-18", "2026-11-19", "2026-11-20"]
        closes = {dates[0]: {"A": 1000.0, "B": 201.0}, dates[1]: {"A": 205.0, "B": 200.0}, dates[2]: {"A": 200.0, "B": 200.0}}
        spl = {"A": [(dates[1], 5.0, dates[2])], "B": [(dates[1], 5.0, dates[2])]}    # B は直し済みの日足
        raw = SM.raw_splits(dates, closes, spl)
        self.assertEqual(raw, {"A": [(dates[1], 5.0)]})
        sh = {"A": 50.0, "B": 50.0}
        self.assertEqual(SM.shares_on(sh, raw, dates[0]), {"A": 10.0, "B": 50.0})
        self.assertEqual(SM.shares_on(sh, raw, dates[1]), sh)


if __name__ == "__main__":
    unittest.main()
