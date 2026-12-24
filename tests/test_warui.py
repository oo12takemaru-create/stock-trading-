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


class TestLogClassify(unittest.TestCase):
    """記録（log.csv）だけに入れる d・e。サイトの classify には入らない"""
    def hit(self, title, want):
        self.assertEqual(sorted(W.classify_log(title)), sorted(want), title)

    def test_d(self):
        self.hit("当社ホームページへの不正アクセスによる個人情報漏えいに関するお知らせ", ["d"])
        self.hit("ランサムウェア被害の発生について", ["d"])
        self.hit("当社米国子会社に対するサイバー攻撃に関するお知らせ", ["d"])
        self.hit("当社グループにおけるシステム障害について", ["d"])
        self.hit("マルウェア感染による個人情報等漏洩の可能性に関するお知らせとお詫び", ["d"])

    def test_d_not(self):
        self.hit("当社サーバーへの不正アクセスの事実はありませんでした", [])
        self.hit("RSウイルス感染症治療薬S-337395の第2相臨床試験における良好な結果について", [])
        self.hit("新型コロナウイルス感染拡大の影響に関するお知らせ", [])
        self.hit("当社サービス「Cacoo」における不正アクセスの「Backlog」その他の当社サービスへの影響について（影響なし・通常どおりご利用可能）", [])
        self.hit("「〇〇社にサイバー攻撃」との報道について", [])
        self.hit("クラウド型セキュリティサービスの提供開始に関するお知らせ", [])

    def test_e(self):
        self.hit("公正取引委員会からの排除措置命令および課徴金納付命令について", ["e"])
        self.hit("金融庁による行政処分（業務改善命令）について", ["e"])
        self.hit("当社製品搭載車両の市場回収処置（リコール）に関するお知らせ", ["e"])

    def test_e_not(self):
        self.hit("三谷伸銅株式会社の株式取得に係る公正取引委員会からの排除措置命令を行わない旨の通知受領について", [])
        self.hit("「〇〇社に業務停止命令へ」との報道について", [])
        self.hit("業務停止命令の解除に関するお知らせ", [])

    def test_site_unchanged(self):
        # a/b/c/f は classify と同じ、d・e はサイトの classify に出ない
        t = "連結子会社における不適切な会計処理の疑い及び2021年12月期第３四半期決算発表の延期に関するお知らせ"
        self.assertEqual(W.classify_log(t), W.classify(t))
        self.assertEqual(W.classify("ランサムウェア被害の発生について"), [])

    def test_follow_de(self):
        # d・e は「お詫び」では続報にしない（最初の公表が「お詫びとお知らせ」のことが多い）
        self.assertFalse(W.is_follow_log("不正アクセスによる個人情報漏えいに関するお詫びとお知らせ", "d"))
        self.assertTrue(W.is_follow_log("当社サービスへの不正アクセスに関するお知らせ（第二報）", "d"))
        self.assertTrue(W.is_follow_log("連結子会社における不正アクセスに関する調査完了のお知らせ（最終報）", "d"))
        self.assertTrue(W.is_follow_log("当社が提供するサービスにおける不正アクセスに関する補償の対応状況に関するお知らせ", "d"))
        self.assertFalse(W.is_follow_log("当社サービスへの不正アクセスに関するお知らせ（第一報）", "d"))
        # a〜f はサイトと同じ（お詫びは続報）
        self.assertTrue(W.is_follow_log("不適切な会計処理に関するお詫び", "a"))


class TestLog(unittest.TestCase):
    COLS = ["c", "n", "t", "ti", "id", "x", "p"]

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.hist = self.tmp / "hist"
        self.hist.mkdir()
        self.out = self.tmp / "out"
        self.day("2026-11-02", [["70400", "Ａ社", "15:30", "第三者委員会の設置及び決算発表の延期に関するお知らせ", "id1", 0, "東"],
                                ["13060", "ETF", "15:00", "ETFの収益分配のお知らせ", "id2", 0, "東"]])
        self.day("2026-11-04", [["90510", "Ｃ社", "17:00", "不正アクセスによる個人情報漏えいに関するお詫びとお知らせ", "id3", 0, "東"],
                                ["90510", "Ｃ社", "18:00", "不正アクセスによる個人情報漏えいに関するお知らせ（第２報）", "id4", 0, "東"],
                                ["41110", "Ｄ社", "16:00", "金融庁による行政処分について", "id5", 0, "東"]])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def day(self, d, rows):
        (self.hist / f"{d}.json").write_text(json.dumps({"d": d, "cols": self.COLS, "rows": rows}, ensure_ascii=False),
                                             encoding="utf-8")

    def run_once(self, today, stamp):
        rows, info = W.load_hist_info(self.hist)
        return W.run_log(rows, info, self.out, stamp=stamp, today=today)

    def log(self):
        with (self.out / "log.csv").open(encoding="utf-8", newline="") as fh:
            return list(W.csv.DictReader(fh))

    def test_append_only(self):
        r1 = self.run_once("2026-11-04", "2026-11-04T18:30:00+09:00")
        self.assertEqual((r1["status"], r1["added"]), ("ok", 5))
        recs = self.log()
        got = {(r["id"], r["type"]): r for r in recs}
        self.assertEqual(set(got), {("id1", "a"), ("id1", "b"), ("id3", "d"), ("id4", "d"), ("id5", "e")})
        self.assertEqual((got[("id1", "a")]["sub"], got[("id1", "a")]["group"]), ("a1", "kowareru"))
        self.assertEqual(got[("id1", "b")]["group"], "tetsuzuki")
        self.assertEqual((got[("id3", "d")]["group"], got[("id3", "d")]["follow"], got[("id3", "d")]["first"]), ("ikkasei", "0", "1"))
        self.assertEqual((got[("id4", "d")]["follow"], got[("id4", "d")]["first"]), ("1", "0"))
        self.assertEqual(got[("id5", "e")]["source"], "tdnet")
        self.assertEqual(got[("id5", "e")]["rule"], W.RULE_VERSION)
        before = (self.out / "log.csv").read_bytes()
        # 2回走らせても増えない・既にある行は変わらない
        r2 = self.run_once("2026-11-04", "2026-11-04T19:00:00+09:00")
        self.assertEqual((r2["status"], r2["added"]), ("ok", 0))
        self.assertEqual((self.out / "log.csv").read_bytes(), before)
        # 新しい日が入ったら、その分だけ末尾に足す（前の行はそのまま）
        self.day("2026-11-05", [["90510", "Ｃ社", "15:00", "当社サーバーへのサイバー攻撃に関するお知らせ（第３報）", "id6", 0, "東"]])
        r3 = self.run_once("2026-11-05", "2026-11-05T15:30:00+09:00")
        self.assertEqual(r3["added"], 1)
        after = (self.out / "log.csv").read_bytes()
        self.assertTrue(after.startswith(before))
        self.assertEqual(self.log()[-1]["id"], "id6")
        self.assertEqual(self.log()[-1]["seen_at"], "2026-11-05T15:30:00+09:00")
        # runs.csv は1回1行
        with (self.out / "runs.csv").open(encoding="utf-8", newline="") as fh:
            runs = list(W.csv.DictReader(fh))
        self.assertEqual([r["added"] for r in runs], ["5", "0", "1"])

    def test_rule_change_does_not_rewrite(self):
        # 既に記録した id は、分け方が変わっても行を足さない・書き換えない
        self.out.mkdir()
        old = ",".join(W.LOG_COLS) + "\n" + "2026-11-01T00:00:00+09:00,9051,2026-11-04,17:00,d,,ikkasei,0,1,前の題名,id3,tdnet,2026-01-01\n"
        (self.out / "log.csv").write_bytes(old.encode("utf-8"))
        self.run_once("2026-11-04", "2026-11-04T18:30:00+09:00")
        b = (self.out / "log.csv").read_bytes()
        self.assertTrue(b.startswith(old.encode("utf-8")))
        self.assertEqual(sum(1 for r in self.log() if r["id"] == "id3"), 1)

    def test_site_files_have_no_d_e(self):
        rows, info = W.load_hist_info(self.hist)
        W.write(W.build(rows), rows, self.out, stamp="x")
        W.run_log(rows, info, self.out, stamp="x", today="2026-11-04")
        idx = json.loads((self.out / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(set(idx["items"]), {"7040"})
        self.assertEqual(set(idx["types"]), {"a", "b", "c", "f"})
        self.assertFalse((self.out / "9051.json").exists())
        self.assertTrue((self.out / "log.csv").exists())

    def test_ng_when_today_missing(self):
        r = self.run_once("2026-11-05", "s")        # 11/5 の tdnet_hist が無い
        self.assertEqual(r["status"], "ng")
        self.assertIn("2026-11-05 の tdnet_hist が無い", r["reason"])
        self.assertEqual(r["target_rows"], "")
        self.assertEqual(r["added"], 5)             # 読めた分は記録する

    def test_ng_when_today_empty(self):
        self.day("2026-11-05", [])
        r = self.run_once("2026-11-05", "s")
        self.assertEqual((r["status"], r["target_rows"]), ("ng", 0))
        self.assertIn("0本", r["reason"])

    def test_ok_zero_hits(self):
        # 題名はあるが当たらない日 = ok・added=0（失敗と区別できる）
        self.run_once("2026-11-04", "s")
        self.day("2026-11-05", [["13060", "ETF", "15:00", "ETFの収益分配のお知らせ", "id9", 0, "東"]])
        r = self.run_once("2026-11-05", "s2")
        self.assertEqual((r["status"], r["added"], r["target_rows"]), ("ok", 0, 1))

    def test_ng_unreadable_and_holiday_target(self):
        (self.hist / "2026-11-05.json").write_text("{壊れた", encoding="utf-8")
        r = self.run_once("2026-11-08", "s")        # 日曜 → 見るべき日は 11/6(金)
        self.assertEqual(r["target"], "2026-11-06")
        self.assertEqual(r["status"], "ng")
        self.assertIn("読めないファイル 1 本", r["reason"])
        self.assertEqual(r["bad_files"], "2026-11-05.json")
        # 11/3 は文化の日（営業日でない）ので抜けに入らない。11/5・11/6 は抜け
        self.assertEqual(r["missing_bizdays"], "2026-11-05 2026-11-06")

    def test_ng_no_hist(self):
        r = W.run_log([], {"per_day": {}, "bad": []}, self.out, stamp="s", today="2026-11-04")
        self.assertEqual((r["status"], r["added"]), ("ng", ""))
        self.assertIn("tdnet_hist が無い", r["reason"])
        self.assertFalse((self.out / "log.csv").exists())


if __name__ == "__main__":
    unittest.main(verbosity=1)
