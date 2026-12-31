# -*- coding: utf-8 -*-
"""月次売上の読み取りの部品のテスト（PDF は再配布しないので、表の形を作って確かめる）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import getsuji_parse as P   # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want}\n     実際={got}")


# 数字
eq(P.num_of("105.4%"), 105.4, "％つき")
eq(P.num_of("１１０．３％"), 110.3, "全角")
eq(P.num_of("+12.0%"), 12.0, "増減率")
eq(P.num_of("▲1.5"), -1.5, "▲")
eq(P.num_of("1,389"), 1389.0, "カンマ")
eq(P.num_of("既存店"), None, "文字")

# 対象月
eq(P.target_month("月次速報（2026年11月度）", "2026-12-07"), "2026-11", "年つき")
eq(P.target_month("2027年3月期11月度 店舗月次売上", "2026-12-07"), "2026-11", "決算期つき")
eq(P.target_month("2027年３月期 11月度 月次売上概況", "2026-12-07"), "2026-11", "全角の決算期")
eq(P.target_month("12月度 月次売上高", "2027-01-08"), "2026-12", "年またぎ")
eq(P.target_month("2026年２月期12 月度売上高速報", "2026-01-06"), "2025-12", "決算期と月の間の空白")
eq(P.target_month("20024年4月 月次売上高", "2024-05-02"), "2024-04", "年の打ち間違い")
eq(P.target_month("月次IRニュース", "2026-12-04"), None, "月なし")
eq(P.target_month("2027年２月期売上高前年比速報（12月度）", "2026-12-21"), "2026-12", "決算期のあとに語が入る（当月）")
eq(P.target_month("2027年３月期 月次動向（11月度）", "2026-12-10"), "2026-11", "決算期のあとに語が入る（前月）")
eq(P.target_month("［2026年12月期］2026年11月度 直営店月次売上速報", "2026-12-03"), "2026-11", "決算期のあとに年月")
eq(P.target_month("【2022年1月期】2021.5月度月次売上速報", "2021-06-03"), "2021-05", "決算期のあとに 年.月")
eq(P.month_ok("2026-11", "2026-12-07"), True, "前月")
eq(P.month_ok("2026-12", "2026-12-25"), True, "当月")
eq(P.month_ok("2026-09", "2026-12-07"), False, "古い")
eq(P.prev_month("2027-01-08"), "2026-12", "前月の年またぎ")

# 検査
ok, bad = P.check({"kizon_sales": 25.0, "zen_sales": 104.0, "stores": 120})
eq(sorted(ok), ["stores", "zen_sales"], "30%未満は捨てる")
eq(len(bad), 1, "捨てた理由")

# 月が横に並ぶ表（単語の位置を作る）: 見出し 10月 11月 12月 平均 / 既存店 売上高 98.0 104.2 - 101.1
W = []
for x, t in ((100, "10月"), (150, "11月"), (200, "12月"), (250, "平均")):
    W.append((x, 10, x + 20, 18, t))
for x, t in ((10, "売上高"), (100, "105.0%"), (150, "103.0%"), (250, "104.0%")):
    W.append((x, 30, x + 30, 38, t))
for x, t in ((10, "売上高"), (100, "98.0%"), (150, "104.2%"), (250, "101.1%")):
    W.append((x, 50, x + 30, 58, t))
spec = {"type": "grid", "fields": {"zen_sales": {"label": "売上高", "nth": 0}, "kizon_sales": {"label": "売上高", "nth": 1}}}
eq(P.read_one([W], ["x"], 11, spec), {"zen_sales": 103.0, "kizon_sales": 104.2}, "grid の11月")
eq(P.read_one([W], ["x"], 12, spec), {}, "空の月は読まない（数字を作らない）")

# 同じ月が見出しに2つある表（前年11月〜今年11月の13列）: 既定は左、"month_col": "last" で右（今年）
W2 = []
for x, t in ((100, "11月"), (150, "12月"), (200, "1月"), (250, "11月")):
    W2.append((x, 10, x + 20, 18, t))
for x, t in ((10, "売上高"), (100, "102.2"), (150, "103.3"), (200, "98.6"), (250, "103.5")):
    W2.append((x, 30, x + 30, 38, t))
spec2 = {"type": "grid", "fields": {"kizon_sales": {"label": "売上高", "nth": 0}}}
eq(P.read_one([W2], ["x"], 11, spec2), {"kizon_sales": 102.2}, "同じ月が2つ: 既定は左")
eq(P.read_one([W2], ["x"], 11, {**spec2, "month_col": "last"}), {"kizon_sales": 103.5}, "同じ月が2つ: last は右")

# 見出しの月が取れない表（seq）: 決算期の並びで対象月の位置を数える。届かなければ読まない
sq = {"type": "seq", "order": [3, 4, 5, 6, 7, 8, "H", 9, 10, 11, 12, 1, 2, "H", "Y"],
      "fields": {"kizon_sales": "既存店売上高"}}
txt = ["26/3月 4月 … 既存店売上高 101.9 107.0 113.2 90.9 98.4 97.2 101.0 100.0 96.8 101.0 99.2 100.5 客数 103.1"]
eq(P.read_one([[(0, 0, 1, 1, "x")]], txt, 11, sq), {"kizon_sales": 101.0}, "seq の11月（上期累計を飛ばして数える）")
eq(P.read_one([[(0, 0, 1, 1, "x")]], txt, 3, sq), {"kizon_sales": 101.9}, "seq の3月")
eq(P.read_one([[(0, 0, 1, 1, "x")]], txt, 12, sq), {"kizon_sales": 99.2}, "seq は並びの位置で取る（12月の位置＝下期累計の値になる例）")
sq2 = {**sq, "order_if": [{"re": r"\d{2}/4月", "order": [4, 5, 6, 7, 8, 9, "H", 10, 11, 12, 1, 2, 3, "H", "Y"]}]}
txt2 = ["16/4月 5月 … 既存店売上高 107.1 101.2 103.7 105.4 97.3 100.0 102.4 103.2 104.2 103.7 102.7 客数 98.8"]
eq(P.read_one([[(0, 0, 1, 1, "x")]], txt2, 11, sq2), {"kizon_sales": 104.2}, "seq: 決算期が4月始まりの年は order_if の並び")
eq(P.read_one([[(0, 0, 1, 1, "x")]], txt, 11, sq2), {"kizon_sales": 101.0}, "seq: order_if に当たらない年はもとの並び")
eq(P.read_one([[(0, 0, 1, 1, "x")]], ["店舗売上 ※2・5 124.1 156.2 108.3"], 4,
              {"type": "seq", "order": [4, 5, 6], "fields": {"zen_sales": "店舗売上 ※2"}}), {}, "seq: 注の番号（・5）を数字に数えない")

# なぜの材料: サイトの文に使わない言葉が入る抜き出しは出さない
w = P.why_line(["前年は気温が高かった反動で客数が減少したため、既存店売上高は前年を下回りました。"])
eq(bool(w and "天候" in w["tags"]), True, "天候の札")
w = P.why_line(["新商品が好調に推移したことにより既存店売上高は前年を上回りました。"])
eq(w, None, "好調は出さない")

# 取得の控え: 取れた PDF は二度取らない・「取れず」は3回まで取り直す
import getsuji_fetch as F   # noqa: E402
eq(F.skip_fetch(None), False, "控えに無い → 取る")
eq(F.skip_fetch({"result": "ok"}), True, "取れた → 二度取らない")
eq(F.skip_fetch({"result": "読めず"}), True, "取れたが読めず → 二度取らない")
eq(F.skip_fetch({"result": "取れず: HTTP Error 404"}), False, "前の版の「取れず」（回数なし）→ 取り直す")
eq(F.skip_fetch({"result": "取れず: timeout", "fails": 2}), False, "2回失敗 → まだ取り直す")
eq(F.skip_fetch({"result": "取れず: timeout", "fails": 3}), True, "3回失敗 → もう取らない")

print("OK" if NG == 0 else f"NG {NG}件")
sys.exit(1 if NG else 0)
