# -*- coding: utf-8 -*-
"""ジンクス(アノマリー)50本の検証結果を docs/anomaly_results.json にする（書籍30）。

■ 何に使うか
`docs/anomaly_results.json` は、次の読み手がそのまま読む公開データ。
  - MCP の `get_anomaly_summary`（mcp/src/tools.js。/health の疎通対象でもある）
  - ruletrade.jp の登録者ページ Report 05（bnf-data/labo-t7k2m9/anomaly.html。一覧と本数を JS で差し込む）
  - 株レーダーの「今月のジンクス」（kaburadar の koyomi.js）
**形（配列・キー・型）は変えない**。読み手はキーを直接読んでいる。

■ 出どころは1か所
  検証の正本 `株式投資開発/jinx_verification_rev2026-10/results/results.json`（書籍30の訂正版）。
  元の `jinx_verification/` は初版の再現用なので読まない。
  本の原稿と1本ずつ突き合わせ、1つでも食い違えば止める（本と違う数字を出さないため）。
    判定・名前 … 判定一覧表（`30_ジンクス大全/原稿/judgment_table.md`・50本）
    数値       … `anomaly_results.csv`（検証できた46本の全期間・直近10年。n・勝率・平均・p値など全部）

■ 変換は2つだけ（数字を手で触らない）
  1. JSON に無い NaN / Infinity を null にする（標本が少なく p・std が計算できない項目がある）
  2. 書き出しは JavaScript の JSON.stringify と同じ書式（1行・数値は 100.0→100、1.8e-08→1.8e-8）。
     初版を置いたときと同じ書式にそろえ、差分が中身の変化だけになるようにする。

■ MCP の説明文との突き合わせ
  `mcp/src/tools.js` の JINX_METHOD には、検証期間と営業日数が文で書いてある（JSON に無いため）。
  本の序章から同じ値を読み、tools.js の文に含まれていなければ止める。

    python mcp/tools/build_anomaly_results.py            # 書き出す
    python mcp/tools/build_anomaly_results.py --check    # 書き出さずに、今の docs と同じかだけ見る
"""
from __future__ import annotations

import csv
import decimal
import io
import json
import math
import os
import re
import sys

SRC = os.path.join(r"D:\マイドキュメント\Claude\Projects\株式投資開発",
                   "jinx_verification_rev2026-10", "results", "results.json")
BOOK_DIR = os.path.join(r"C:\Users\kawamura takeshi\書籍販売", "30_ジンクス大全", "原稿")
BOOK_CSV = os.path.join(BOOK_DIR, "anomaly_results.csv")
PROLOGUE = os.path.join(BOOK_DIR, "ジンクス本_序章.md")
BOOK_TABLE = os.path.join(BOOK_DIR, "judgment_table.md")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "docs", "anomaly_results.json")
TOOLS_JS = os.path.join(ROOT, "mcp", "src", "tools.js")

KEYS = ["id", "name", "category", "saying", "definition", "expect", "unit",
        "judgment", "note", "chart", "extra", "metrics"]
METRIC_KEYS = ["period", "n", "win_rate", "mean", "median", "std",
               "ctrl_n", "ctrl_mean", "diff", "p"]


def js_number(x):
    """JavaScript の Number#toString と同じ書式（ECMAScript の Number::toString）。"""
    if isinstance(x, bool):
        raise TypeError("bool は数値として書かない")
    if isinstance(x, int):
        return str(x)
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    t = decimal.Decimal(repr(abs(x))).as_tuple()   # repr は最短で元に戻る桁（JS と同じ桁）
    digits = "".join(map(str, t.digits)).rstrip("0") or "0"
    k = len(digits)
    n = t.exponent + len(t.digits)                  # 小数点の位置
    if k <= n <= 21:
        s = digits + "0" * (n - k)
    elif 0 < n <= 21:
        s = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        s = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        s = digits[0] + ("." + digits[1:] if k > 1 else "") + "e" + ("+" if e >= 0 else "-") + str(abs(e))
    return sign + s


def js_dump(v):
    """JSON.stringify(v) と同じ1行の文字列。"""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return js_number(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ",".join(js_dump(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + js_dump(x) for k, x in v.items()) + "}"
    raise TypeError("想定外の型: %r" % type(v))


def clean(v):
    """NaN / Infinity → None。それ以外は値を変えない。"""
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, list):
        return [clean(x) for x in v]
    return v


def check_shape(data):
    """読み手が使うキーと型。形が変わっていたら止める（読み手が壊れるため）。"""
    assert isinstance(data, list) and len(data) == 50, "50本の配列ではない"
    assert [x["id"] for x in data] == list(range(1, 51)), "id が 1〜50 の並びではない"
    for x in data:
        assert list(x.keys()) == KEYS, "No.%d: キーが違う %s" % (x["id"], list(x.keys()))
        for k in ("name", "category", "saying", "definition", "unit", "judgment", "note", "chart"):
            assert isinstance(x[k], str), "No.%d: %s が文字列でない" % (x["id"], k)
        assert x["judgment"] in "◎○▲△×?→", "No.%d: 未知の判定 %s" % (x["id"], x["judgment"])
        assert isinstance(x["expect"], int), "No.%d: expect が整数でない" % x["id"]
        assert isinstance(x["extra"], dict) and isinstance(x["metrics"], list)
        for m in x["metrics"]:
            assert list(m.keys()) == METRIC_KEYS, "No.%d: metrics のキーが違う" % x["id"]
            assert m["period"] in ("full", "recent10")
            for k in METRIC_KEYS[1:]:
                assert m[k] is None or isinstance(m[k], (int, float)), "No.%d: %s が数値でない" % (x["id"], k)


def load_judgment_table():
    """本の判定一覧表（judgment_table.md）の50行 → {No: (名前, 判定)}。"""
    out = {}
    for l in io.open(BOOK_TABLE, encoding="utf-8").read().splitlines():
        c = [x.strip() for x in l.strip().strip("|").split("|")]
        if len(c) == 8 and c[0].isdigit():
            out[int(c[0])] = (c[1], c[2].replace("*", "").replace("★", "").strip())
    assert sorted(out) == list(range(1, 51)), "判定一覧表が50行ではない"
    return out


def same(a, b):
    """CSV の文字と JSON の数値が同じ値か（空 ↔ null も同じとみなす）。"""
    a = (a or "").strip()
    if b is None:
        return a == ""
    return a != "" and math.isclose(float(a), b, rel_tol=1e-12, abs_tol=1e-12)


def check_against_book(data):
    """本の原稿と突き合わせる。判定は判定一覧表（50本）、数値は CSV（検証した46本）。"""
    table = load_judgment_table()
    rows = list(csv.DictReader(io.open(BOOK_CSV, encoding="utf-8-sig")))
    by = {}
    for r in rows:
        by.setdefault(int(r["id"]), {})[r["period"]] = r
    checked = 0
    for x in data:
        name, j = table[x["id"]]
        assert j == x["judgment"], "No.%d: 判定が本の一覧表と違う %s / 本 %s" % (x["id"], x["judgment"], j)
        assert name == x["name"], "No.%d: 名前が本の一覧表と違う" % x["id"]
        b = by.get(x["id"], {})
        ms = {m["period"]: m for m in x["metrics"]}
        assert set(ms) == set(b), "No.%d: 期間の並びが本の CSV と違う" % x["id"]
        for p, m in ms.items():
            r = b[p]
            assert r["judgment"] == x["judgment"] and r["name"] == x["name"], "No.%d: CSV の判定・名前が違う" % x["id"]
            for k in METRIC_KEYS[1:]:
                assert same(r[k], m[k]), "No.%d %s: %s が本と違う（JSON %r / 本 %r）" % (x["id"], p, k, m[k], r[k])
            checked += 1
    assert checked == len(rows), "CSV の行のうち突き合わせていないものがある"
    return checked


def method_from_prologue():
    s = io.open(PROLOGUE, encoding="utf-8").read()
    m = re.search(r"\*\*(\d+)年(\d+)か月・([\d,]+)営業日\*\*", s)
    assert m, "序章から検証期間を読めない"
    r = re.search(r"直近10年\((\d{4})年(\d+)月〜(\d{4})年(\d+)月\)", s)
    assert r, "序章から直近10年の期間を読めない"
    return ("%s年%sか月・%s営業日" % m.groups(), "%s年%s月〜%s年%s月" % r.groups())


def check_tools_js():
    span_days, recent = method_from_prologue()
    js = io.open(TOOLS_JS, encoding="utf-8").read()
    i = js.index("const JINX_METHOD")
    block = js[i:js.index(";", i)]
    bad = [t for t in (span_days, recent) if t not in block]
    assert not bad, "tools.js の JINX_METHOD が本の序章と違う: %s が無い" % bad
    return span_days, recent


def main():
    data = clean(json.load(io.open(SRC, encoding="utf-8")))
    check_shape(data)
    n = check_against_book(data)
    span_days, recent = check_tools_js()
    text = js_dump(data) + "\n"
    old = io.open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else ""
    from collections import Counter
    cnt = Counter(x["judgment"] for x in data)
    print("本と突き合わせた metrics: %d 件 / 判定の内訳: %s / 期間: %s・直近10年 %s" % (
        n, " ".join("%s%d" % (k, cnt[k]) for k in "◎○▲△×?→" if cnt[k]), span_days, recent))
    if "--check" in sys.argv:
        if old != text:
            print("docs/anomaly_results.json が正本と違う（python mcp/tools/build_anomaly_results.py で作り直す）")
            return 1
        print("docs/anomaly_results.json は正本と同じ")
        return 0
    io.open(OUT, "w", encoding="utf-8", newline="\n").write(text)
    print("書き出し: %s (%d bytes)%s" % (OUT, len(text.encode("utf-8")), "" if old != text else "（変化なし）"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
