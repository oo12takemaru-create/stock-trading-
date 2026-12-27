# -*- coding: utf-8 -*-
"""制度信用・貸借の区分（taishaku_fetch.py）のテスト

  python -m unittest tests.test_taishaku -v
"""
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import taishaku_fetch as T        # noqa: E402

NOW = datetime(2026, 12, 20, 19, 30, tzinfo=T.JST)


def page(updated, sections, link=True):
    """sections = [(見出し, 列, 行の並び)] → JPX と同じ形の HTML（h2/h3＋table）"""
    body = [f"<p>{updated} 更新</p>"]
    if link:
        body.append('<a href="/listing/others/margin/tvdivq0000000od2-att/20261101_list.xlsx">前月</a>'
                    '<a href="/listing/others/margin/tvdivq0000000od2-att/20261201_list.xlsx">一覧</a>')
    for head, cols, rows in sections:
        body.append(f'<h2 class="heading-title"><span>{head}（{len(rows or [])}銘柄）</span></h2>'
                    "<table><thead><tr>" + "".join(f"<th>{c}</th>" for c in cols) + "</tr></thead><tbody>")
        for r in rows or [["-"] * len(cols)]:
            body.append("<tr>" + "".join(f'<td class="a-left">{x}</td>' for x in r) + "</tr>")
        body.append("</tbody></table>")
    return "<html><body>" + "\n".join(body) + "</body></html>"


def index_html(seido=(), taishaku=()):
    return page("2026/12/18", [("制度信用選定銘柄", T.SEL_COLS, list(seido)),
                               ("貸借選定銘柄", T.SEL_COLS, list(taishaku))])


def cancel_html(seido=(), taishaku=()):
    return page("2026/12/15", [("制度信用選定取消銘柄", T.CAN_COLS, list(seido)),
                               ("貸借選定取消銘柄", T.CAN_COLS, list(taishaku))], link=False)


def xlsx(rows, head=None, title="2026年12月1日現在", pad=True):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([title, None, None, None])
    ws.append(head or T.XLSX_HEAD)
    for r in rows:
        ws.append(r)
    if pad:    # 行数の下限を超えるための埋め草（9000番台の5桁コード）
        for i in range(T.MIN_ROWS):
            ws.append([str(90000 + i), "埋め草", "プライム", "貸借銘柄"])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


BASE_ROWS = [["7203", "トヨタ自動車（株）", "プライム", "貸借銘柄"],
             ["130A", "（株）Ｖｅｒｉｔａｓ　Ｉｎ　Ｓｉｌｉｃｏ", "グロース", "制度信用銘柄"],
             ["1111", "（株）エー", "スタンダード", "制度信用銘柄"],
             ["2222", "（株）ビー", "スタンダード", "貸借銘柄"],
             ["3333", "（株）シー", "グロース", "非制度信用銘柄"],
             ["4444", "（株）ディー", "グロース", "貸借銘柄"],
             ["25935", "（株）伊藤園第１種優先株式", "プライム", "貸借銘柄"]]


class TestParse(unittest.TestCase):
    def test_xlsx(self):
        asof, items = T.parse_xlsx(xlsx(BASE_ROWS))
        self.assertEqual(asof, "2026-12-01")
        self.assertEqual(items["7203"], "貸借")
        self.assertEqual(items["130A"], "制度信用")
        self.assertEqual(items["3333"], "非制度信用")
        self.assertEqual(items["25935"], "貸借")

    def test_xlsx_head_changed(self):
        with self.assertRaises(ValueError):
            T.parse_xlsx(xlsx(BASE_ROWS, head=["コード", "銘柄名", "市場区分/商品区分", "信用区分"]))

    def test_xlsx_title_changed(self):
        with self.assertRaises(ValueError):
            T.parse_xlsx(xlsx(BASE_ROWS, title="一覧"))

    def test_xlsx_unknown_kubun(self):
        with self.assertRaises(ValueError):
            T.parse_xlsx(xlsx(BASE_ROWS + [["5555", "（株）イー", "グロース", "その他"]]))

    def test_xlsx_too_few(self):
        with self.assertRaises(ValueError):
            T.parse_xlsx(xlsx(BASE_ROWS, pad=False))

    def test_tables(self):
        h = index_html(seido=[["2026/12/16", "スマートニュース（株）", "676A", "グロース"]],
                       taishaku=[["2026/12/10", "※&nbsp;（株）エー", "1111", "スタンダード"]])
        got = T.parse_tables(h, T.INDEX_TABLES)
        self.assertEqual(got, [{"kind": "sel_seido", "date": "2026-12-16", "code": "676A"},
                               {"kind": "sel_taishaku", "date": "2026-12-10", "code": "1111"}])

    def test_tables_empty_and_changed(self):
        self.assertEqual(T.parse_tables(cancel_html(), T.CANCEL_TABLES), [])
        bad = index_html().replace("<th>選定日</th>", "<th>選定年月日</th>")
        with self.assertRaises(ValueError):
            T.parse_tables(bad, T.INDEX_TABLES)
        with self.assertRaises(ValueError):
            T.parse_tables(index_html().replace("貸借選定銘柄", "貸借の選定"), T.INDEX_TABLES)

    def test_xlsx_url_latest(self):
        self.assertTrue(T.xlsx_url(index_html()).endswith("/20261201_list.xlsx"))
        with self.assertRaises(ValueError):
            T.xlsx_url("<html></html>")


class TestApply(unittest.TestCase):
    def setUp(self):
        self.base = {"1111": "制度信用", "2222": "貸借", "4444": "貸借", "7203": "貸借"}

    def ch(self, kind, d, code):
        return {"kind": kind, "date": d, "code": code}

    def test_rules(self):
        cs = [self.ch("sel_seido", "2026-12-16", "676A"),        # 新しく制度信用
              self.ch("sel_taishaku", "2026-12-10", "1111"),     # 制度信用 → 貸借
              self.ch("can_taishaku", "2026-12-11", "2222"),     # 貸借 → 制度信用（空売りできなくなる）
              self.ch("can_seido", "2026-12-11", "4444"),        # 制度信用も取消 → 区分なし
              self.ch("can_taishaku", "2026-12-11", "4444"),
              self.ch("sel_seido", "2026-12-21", "710A"),        # 先の日付（予定）はまだ当てない
              self.ch("sel_seido", "2026-11-20", "9999"),        # 基準日より前は一覧に入っている前提で当てない
              self.ch("sel_seido", "2026-12-05", "7203")]        # 貸借の銘柄に制度信用の選定が来ても貸借のまま
        out, through = T.apply_changes(self.base, "2026-12-01", cs, "2026-12-20")
        self.assertEqual(out["676A"], "制度信用")
        self.assertEqual(out["1111"], "貸借")
        self.assertEqual(out["2222"], "制度信用")
        self.assertNotIn("4444", out)
        self.assertNotIn("710A", out)
        self.assertNotIn("9999", out)
        self.assertEqual(out["7203"], "貸借")
        self.assertEqual(through, "2026-12-16")
        self.assertEqual(self.base["2222"], "貸借")    # 元の dict は変えない

    def test_no_changes(self):
        out, through = T.apply_changes(self.base, "2026-12-01", [], "2026-12-20")
        self.assertEqual(out, self.base)
        self.assertEqual(through, "2026-12-01")


class TestBuildAndMain(unittest.TestCase):
    def _src(self, d):
        (d / "index.html").write_text(index_html(seido=[["2026/12/16", "スマートニュース（株）", "676A", "グロース"]]),
                                      encoding="utf-8")
        (d / "01.html").write_text(cancel_html(seido=[["2026/12/11", "※&nbsp;（株）ディー", "4444", "2027/01/04"]]),
                                   encoding="utf-8")
        (d / "list.xlsx").write_bytes(xlsx(BASE_ROWS))

    def test_build(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            self._src(d)
            rec = T.build((d / "index.html").read_text(encoding="utf-8"), (d / "01.html").read_text(encoding="utf-8"),
                          (d / "list.xlsx").read_bytes(), "u", NOW)
        self.assertEqual(rec["asof"], "2026-12-01")
        self.assertEqual(rec["through"], "2026-12-16")
        self.assertEqual(rec["pages_updated"], {"index": "2026-12-18", "cancel": "2026-12-15"})
        # 出すのは制度信用（貸借でない）のコードだけ。貸借（7203・2222 など）・非制度信用（3333）・取消（4444）は出さない
        self.assertEqual(rec["seido"], ["1111", "130A", "676A"])
        self.assertEqual(rec["count"], 3)
        self.assertNotIn("items", rec)
        self.assertNotIn("counts", rec)
        txt = json.dumps(rec, ensure_ascii=False)
        for c in ("7203", "2222", "3333", "4444", "25935"):
            self.assertNotIn(f'"{c}"', txt)
        # 銘柄名・市場区分は出さない
        self.assertNotIn("トヨタ", txt)
        self.assertNotIn("グロース", txt)

    def test_main_writes_once_and_keeps_on_error(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            self._src(d)
            out = d / "o" / "taishaku.json"
            argv = sys.argv
            try:
                sys.argv = ["x", "--src-dir", str(d), "--out", str(out), "--now", "2026-12-20T19:30:00"]
                self.assertEqual(T.main(), 0)
                first = out.read_text(encoding="utf-8")
                sys.argv = ["x", "--src-dir", str(d), "--out", str(out), "--now", "2026-12-20T20:30:00"]
                self.assertEqual(T.main(), 0)
                self.assertEqual(out.read_text(encoding="utf-8"), first)      # 中身が同じなら書き換えない
                (d / "01.html").write_text("<html>様式が変わった</html>", encoding="utf-8")
                self.assertEqual(T.main(), 1)
                self.assertEqual(out.read_text(encoding="utf-8"), first)      # 取れないときは前のファイルを残す
            finally:
                sys.argv = argv


if __name__ == "__main__":
    unittest.main()
