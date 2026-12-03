# -*- coding: utf-8 -*-
"""会社の公表の札（warui_kouhyou.py）のテスト。誤って拾いやすい題名を中心に

  python -X utf8 tests/test_warui.py
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import warui_kouhyou as W  # noqa: E402


class TestClassify(unittest.TestCase):
    def hit(self, title, want):
        self.assertEqual(sorted(W.classify(title)), sorted(want), title)

    def test_a(self):
        self.hit("当社子会社における法令違反の疑義及び第三者委員会の設置に関するお知らせ", ["a"])
        self.hit("過年度の有価証券報告書等の訂正報告書の提出及び過年度の決算短信等の訂正に関するお知らせ", ["a"])
        self.hit("連結子会社における不適切な会計処理の疑い及び2021年12月期第３四半期決算発表の延期に関するお知らせ", ["a", "b"])
        self.hit("当社元社員による不正行為について", ["a"])

    def test_a_not(self):
        # 不正アクセスは (a) ではない（d は出さない）
        self.hit("当社ホームページへの不正アクセスによる個人情報漏えいに関するお知らせ", [])
        # 調査委員会の結果・受領・再発防止は (a) の新しい公表にしない
        self.hit("特別調査委員会の調査報告書受領及び公表のお知らせ", [])
        self.hit("特別調査委員会の調査報告受領及び公表のお知らせ", [])
        self.hit("再発防止策の策定に関するお知らせ", [])
        # ガバナンスの委員会・TOB の特別委員会
        self.hit("特別委員会の設置に関するお知らせ", [])
        self.hit("指名・報酬委員会の設置に関するお知らせ", [])
        self.hit("不正競争防止法違反に関する訴訟の判決について", [])

    def test_b(self):
        self.hit("2027年３月期第２四半期（中間期）決算発表の延期に関するお知らせ", ["b"])
        self.hit("2027年３月期半期報告書の提出期限延長に係る承認申請書提出のお知らせ", ["b"])
        self.hit("2027年3月期第2四半期決算短信開示延期及び第34期半期報告書の提出期限延長申請の検討に関するお知らせ", ["b"])

    def test_b_not(self):
        self.hit("2027年３月期 決算発表日の決定に関するお知らせ", [])
        self.hit("剰余金の配当（中間配当）に関するお知らせ", [])

    def test_c(self):
        self.hit("継続企業の前提に関する事項の注記に関するお知らせ", ["c"])
        self.hit("債務超過の猶予期間入りに関するお知らせ", ["c"])

    def test_c_not(self):
        self.hit("継続企業の前提に関する重要な不確実性の解消に関するお知らせ", [])
        self.hit("債務超過の解消に関するお知らせ", [])
        self.hit("継続企業の前提に関する注記の記載解消について", [])
        self.hit("「東電の小売り子会社　債務超過250億円強」との報道について", [])

    def test_f(self):
        self.hit("当社株式の監理銘柄（確認中）指定に関するお知らせ", ["f"])
        self.hit("特別注意銘柄の指定及び上場契約違約金の徴求に関するお知らせ", ["f"])
        self.hit("東京証券取引所による「改善報告書」の提出請求及び「公表措置」の実施について", ["f"])

    def test_f_not(self):
        # TOB・株式交換・自主的な上場廃止に伴う監理・整理は出さない
        self.hit("当社株式の監理銘柄（審査中）指定に関するお知らせ", [])
        self.hit("東京証券取引所への上場廃止申請書の提出およびそれに伴う当社株式の上場廃止の決定並びに整理銘柄の指定に関するお知らせ", [])
        self.hit("株式会社〇〇による当社株式に対する公開買付けの結果並びに監理銘柄（確認中）指定に関するお知らせ", [])
        self.hit("特別注意銘柄の指定解除に関するお知らせ", [])

    def test_never_d_e(self):
        # サイバー攻撃・行政処分は出さない
        self.hit("ランサムウェア被害の発生について", [])
        self.hit("公正取引委員会からの排除措置命令および課徴金納付命令について", [])
        self.hit("三谷伸銅株式会社の株式取得に係る公正取引委員会からの排除措置命令を行わない旨の通知受領について", [])
        self.hit("当社サーバーへの不正アクセスの事実はありませんでした", [])

    def test_sub_a(self):
        self.assertEqual(W.sub_a("監査等委員会の決議による第三者委員会の設置に関するお知らせ"), "a1")
        self.assertEqual(W.sub_a("当社子会社における法令違反の疑義及び第三者委員会の設置に関するお知らせ"), "a1")
        self.assertEqual(W.sub_a("当社元社員による不正行為について"), "a1")
        self.assertEqual(W.sub_a("過年度の有価証券報告書等の訂正報告書の提出及び過年度の決算短信等の訂正に関するお知らせ"), "a2")
        self.assertEqual(W.sub_a("過年度の修正再表示及び訂正報告書の提出予定に関するお知らせ"), "a2")
        self.hit("過年度の修正再表示及び訂正報告書の提出予定に関するお知らせ", ["a"])

    def test_follow(self):
        # 後始末の題名は続報
        self.assertTrue(W.is_follow("当社グループの元従業員による不正行為についての経営責任および今後の対応に関するお知らせ"))
        self.assertTrue(W.is_follow("再発防止策の策定に関するお知らせ"))
        self.assertTrue(W.is_follow("（開示事項の経過）第三者特別調査委員会の委員の選任について"))
        self.assertTrue(W.is_follow("第三者委員会の調査報告書の公表及び今後の対応に関するお知らせ"))
        self.assertFalse(W.is_follow("第三者委員会の設置に関するお知らせ"))


class TestBuild(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        h = self.tmp / "hist"
        h.mkdir()
        cols = ["c", "n", "t", "ti", "id", "x", "p"]

        def day(d, rows):
            (h / f"{d}.json").write_text(json.dumps({"d": d, "cols": cols, "rows": rows}, ensure_ascii=False), encoding="utf-8")
        day("2026-11-02", [["70400", "Ａ社", "15:30", "第三者委員会の設置に関するお知らせ", "140120261102000001", 0, "東"],
                           ["13060", "ETF", "15:00", "ETFの収益分配のお知らせ", "140120261102000002", 0, "東"]])
        day("2026-11-05", [["90510", "Ｃ社", "17:00", "過年度の有価証券報告書等の訂正報告書の提出及び過年度の決算短信等の訂正に関するお知らせ", "140120261105000010", 0, "東"],
                           ["87460", "Ｄ社", "16:00", "（開示事項の経過）第三者特別調査委員会の委員の選任について", "140120261105000011", 0, "東"],
                           ["47090", "Ｅ社", "16:00", "当社グループの元従業員による不正行為についての経営責任および今後の対応に関するお知らせ", "140120261105000012", 0, "東"]])
        day("2026-11-10", [["70400", "Ａ社", "17:00", "2027年３月期第２四半期決算発表の延期に関するお知らせ", "140120261110000003", 0, "東"],
                           ["70400", "Ａ社", "18:00", "調査委員会の設置に関するお知らせ（社内調査委員会の追加）", "140120261110000004", 0, "東"],
                           ["341A0", "Ｂ社", "16:00", "当社株式の監理銘柄（確認中）指定に関するお知らせ", "140120261110000005", 0, "東"]])
        self.hist = h

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_build_and_write(self):
        rows = W.load_hist(self.hist)
        items = W.build(rows)
        self.assertEqual(set(items), {"7040", "341A", "9051", "8746", "4709"})
        # 訂正だけ（a2）・最初
        self.assertEqual(items["9051"][0][2:3] + items["9051"][0][5:], ["a", 0, "a2", 1])
        # 記録の始まりより前に最初の公表がある会社の続報だけ → 最初=0
        self.assertEqual(items["8746"][0][5:], [1, "a1", 0])
        # 後始末の題名だけ → 続報
        self.assertEqual(items["4709"][0][5:], [1, "a1", 0])
        a = items["7040"]
        self.assertEqual([r[0] for r in a], ["2026-11-10", "2026-11-10", "2026-11-02"])   # 新しい順
        first = [r for r in a if r[2] == "a"]
        self.assertEqual([r[5] for r in first], [1, 0])   # 2本目の (a) は続報
        self.assertEqual([r[7] for r in first], [0, 1])
        self.assertEqual({r[6] for r in first}, {"a1"})
        self.assertEqual([r[6] for r in a if r[2] == "b"], [""])
        self.assertEqual([r[5] for r in a if r[2] == "b"], [0])
        out = self.tmp / "out"
        W.write(items, rows, out, stamp="2026-12-03T00:00:00+09:00")
        idx = json.loads((out / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(idx["from"], "2026-11-02")
        self.assertEqual(idx["v"], 2)
        self.assertEqual(len(idx["items"]["7040"][0]), 8)
        self.assertIn("341A", idx["items"])
        one = json.loads((out / "341A.json").read_text(encoding="utf-8"))
        self.assertEqual(one["items"][0][2], "f")
        # 2回目は書き直さない
        self.assertEqual(W.write(items, rows, out, stamp="x"), 0)


class TestA2Near(unittest.TestCase):
    def test_a2_joins_a1_within_90_days(self):
        rows = [("2026-11-01", "15:00", "1111", "特別調査委員会の設置に関するお知らせ", "1"),
                ("2026-12-20", "15:00", "1111", "過年度の有価証券報告書等の訂正報告書の提出に関するお知らせ", "2"),
                ("2026-11-01", "15:00", "2222", "過年度の有価証券報告書等の訂正報告書の提出に関するお知らせ", "3")]
        it = W.build(rows)
        self.assertEqual([r[6] for r in it["1111"]], ["a1", "a1"])
        self.assertEqual(it["2222"][0][6], "a2")


if __name__ == "__main__":
    unittest.main(verbosity=1)
