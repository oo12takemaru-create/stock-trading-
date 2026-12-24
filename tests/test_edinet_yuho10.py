# -*- coding: utf-8 -*-
"""edinet_yuho10.py のテスト（有報の5期 → 10期）

API は使わない。XBRL は要る要素だけの小さな例（形は tests/test_edinet_yuho.py と同じ）。
古い有報（2018年ごろ）の名前空間の日付でも同じに読めるか・重なる期・分割の補正・印・古い有報の選び方を確かめる。
"""
import math
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import edinet_yuho10 as T   # noqa: E402
import edinet_yuho as Y     # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want}\n     実際={got}")


def ctxs(ends, solo=False):
    sfx = "_NonConsolidatedMember" if solo else ""
    out = []
    n = len(ends)
    for i, e in enumerate(ends):
        k = n - 1 - i
        p = "Current" if k == 0 else f"Prior{k}"
        y = int(e[:4]) - 1
        s = f"{y}-{int(e[5:7]) % 12 + 1:02d}-01"
        out.append(f'<xbrli:context id="{p}YearDuration{sfx}"><xbrli:entity/><xbrli:period>'
                   f'<xbrli:startDate>{s}</xbrli:startDate><xbrli:endDate>{e}</xbrli:endDate></xbrli:period></xbrli:context>')
    return "".join(out)


def doc(body, ends, solo_ends=None, tax="2018-02-28"):
    c = ctxs(ends) + (ctxs(solo_ends, True) if solo_ends else "")
    return (f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"'
            f' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
            f' xmlns:jpcrp_cor="http://disclosure.edinet-fsa.go.jp/taxonomy/jpcrp/{tax}/jpcrp_cor">'
            f'{c}{body}</xbrli:xbrl>').encode("utf-8")


def el(name, ctx, v):
    return f'<jpcrp_cor:{name} contextRef="{ctx}" decimals="-6" unitRef="JPY">{v}</jpcrp_cor:{name}>'


P = ["Prior4", "Prior3", "Prior2", "Prior1", "Current"]
E_OLD = ["2017-03-31", "2018-03-31", "2019-03-31", "2020-03-31", "2021-03-31"]

# ── 1. 古い名前空間（2018年版のタクソノミ）でも parse_xbrl と extras が読める
body = ""
for p, rev, ni, eps, div, pay, eps_s, ni_s in zip(P, [100, 110, 120, 130, 140], [10, 11, 12, 13, 14],
                                                   [50.0, 55.0, 60.0, 65.0, 70.0], [20, 22, 24, 26, 28],
                                                   [0.4, 0.4, 0.4, 0.4, 0.4], [50.0, 55.0, 60.0, 65.0, 70.0],
                                                   [8, 9, 10, 11, 12]):
    body += el("NetSalesSummaryOfBusinessResults", f"{p}YearDuration", rev)
    body += el("OrdinaryIncomeLossSummaryOfBusinessResults", f"{p}YearDuration", rev // 10)
    body += el("ProfitLossAttributableToOwnersOfParentSummaryOfBusinessResults", f"{p}YearDuration", ni)
    body += el("BasicEarningsLossPerShareSummaryOfBusinessResults", f"{p}YearDuration", eps)
    body += el("DividendPaidPerShareSummaryOfBusinessResults", f"{p}YearDuration_NonConsolidatedMember", div)
    body += el("PayoutRatioSummaryOfBusinessResults", f"{p}YearDuration_NonConsolidatedMember", pay)
    body += el("BasicEarningsLossPerShareSummaryOfBusinessResults", f"{p}YearDuration_NonConsolidatedMember", eps_s)
    body += el("NetIncomeLossSummaryOfBusinessResults", f"{p}YearDuration_NonConsolidatedMember", ni_s)
    body += el("NumberOfEmployeesSummaryOfBusinessResults", f"{p}YearDuration", 7)
xb = doc(body, E_OLD, E_OLD)
p = Y.parse_xbrl(xb)
eq((p["std"], p["cons"], len(p["fy"]), p["fy"][0]["e"], p["fy"][-1]["rev"], p["fy"][-1]["div"]),
   ("JP", True, 5, "2017-03-31", 140, 28), "古い名前空間: parse_xbrl で5期・売上・配当")
x, tags = T.extras(xb)
eq(x["2021-03-31"], {"eps_s": 70.0, "ni_s": 12.0, "pay": 0.4}, "extras: 単体の EPS・純利益・配当性向")
eq(("PayoutRatio" in tags, "NumberOfEmployees" in tags, "NetSales" in tags), (True, True, False),
   "extras: 見慣れないタグだけ数える")

# ── 2. 書類一覧の窓（提出日の5年前±120日・10年の線・昨日まで）
cand = {"7203": ["S1", "2026-06-10", "トヨタ", "2026-03-31"], "1234": ["S2", "2025-12-20", "x", "2025-09-30"]}
w = T.window(cand, date(2026, 12, 10))
eq((w[0].isoformat(), w[1].isoformat()), ("2020-08-22", "2021-10-08"), "窓: 最古の5年前−120日〜最新の5年前+120日")
w = T.window(cand, date(2031, 6, 1))
eq(w[0].isoformat(), "2021-06-08", "窓: 10年の線（今日−10年+7日）より前は見ない")
eq(T.window({}, date(2026, 12, 10)), None, "窓: 候補が無ければ None")

# ── 3. 書類一覧の行の選び方
oldc = {}
res = [
    {"ordinanceCode": "010", "docTypeCode": "120", "withdrawalStatus": "0", "xbrlFlag": "1", "secCode": "72030",
     "docID": "A", "submitDateTime": "2021-06-16 15:00", "filerName": "トヨタ", "periodEnd": "2021-03-31"},
    {"ordinanceCode": "010", "docTypeCode": "130", "withdrawalStatus": "0", "xbrlFlag": "1", "secCode": "72030",
     "docID": "B", "submitDateTime": "2021-07-01 15:00", "filerName": "トヨタ", "periodEnd": "2021-03-31"},
    {"ordinanceCode": "010", "docTypeCode": "120", "withdrawalStatus": "1", "xbrlFlag": "1", "secCode": "72030",
     "docID": "C", "submitDateTime": "2021-06-16 15:00", "filerName": "トヨタ", "periodEnd": "2021-03-31"},
    {"ordinanceCode": "010", "docTypeCode": "120", "withdrawalStatus": "0", "xbrlFlag": "1", "secCode": None,
     "docID": "D", "submitDateTime": "2021-06-16 15:00", "filerName": "非上場", "periodEnd": "2021-03-31"},
]
eq(T.add_from_list(res, oldc, "2021-06-16"), 1, "一覧: 有報（120）・取下げなし・コードありの1件だけ")
eq(T.add_from_list(res, oldc, "2021-06-16"), 0, "一覧: 同じ書類は2度足さない")
eq(oldc, {"7203": [["A", "2021-06-16", "トヨタ", "2021-03-31"]]}, "一覧: 候補の形")

# ── 4. 古い有報の選び方
new = {"doc": "N", "sub": "2026-06-10", "pe": "2026-03-31",
       "fy": [{"s": "2021-04-01", "e": "2022-03-31"}, {"s": "2025-04-01", "e": "2026-03-31"}]}
cands = [["O20", "2020-06-20", "x", "2020-03-31"], ["O21", "2021-06-20", "x", "2021-03-31"],
         ["O22", "2022-06-20", "x", "2022-03-31"], ["N", "2026-06-10", "x", "2026-03-31"]]
eq(T.choose_old(new, None, cands)[0], "O21", "選び方: 今の有報の一番古い期の前日で終わる有報")
eq(T.choose_old(new, None, cands[2:])[0], "O22", "選び方: それより前が無ければ一番古い（重なりは新が勝つ）")
eq(T.choose_old(new, None, [cands[3]]), None, "選び方: 今の有報しか無ければ None")

# ── 5. まとめる: 重なる期は新しい有報・最大10期・印
def per(s, e, std="JP", **kw):
    r = {"s": s, "e": e, "std": std}
    r.update(kw)
    return r


new = {"doc": "N", "sub": "2026-06-20", "name": "x", "pe": "2026-03-31", "std": "IFRS", "cons": True, "rev_l": "売上収益",
       "fy": [per("2021-04-01", "2022-03-31", "JP", rev=500, ni=50, eps=5.0, rev_l="売上高"),
              per("2022-04-01", "2023-03-31", "IFRS", rev=600, ni=60, eps=6.0),
              per("2023-04-01", "2024-03-31", "IFRS", rev=700, ni=70, eps=7.0),
              per("2024-04-01", "2025-03-31", "IFRS", rev=800, ni=80, eps=8.0),
              per("2025-04-01", "2026-03-31", "IFRS", rev=900, ni=90, eps=9.0)]}
old = {"doc": "O", "sub": "2021-06-20", "name": "x", "pe": "2021-03-31", "std": "JP", "cons": False, "rev_l": "売上高",
       "fy": [per("2016-04-01", "2017-03-31", rev=100, ni=10, eps=1.0),
              per("2017-04-01", "2018-03-31", rev=200, ni=20, eps=2.0),
              per("2018-04-01", "2018-12-31", rev=150, ni=15, eps=1.5),       # 9か月の期（決算期の変更）
              per("2019-01-01", "2019-12-31", rev=300, ni=30, eps=3.0),
              per("2020-01-01", "2020-12-31", rev=400, ni=40, eps=4.0),
              per("2021-01-01", "2022-03-31", rev=999, ni=99, eps=9.9)]}     # 新しい有報の期と重なる → 捨てる
o = T.merge(new, [old], {}, [], "2026-12-10")
eq([r["e"] for r in o["fy"]], ["2017-03-31", "2018-03-31", "2018-12-31", "2019-12-31", "2020-12-31",
                                "2022-03-31", "2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31"],
   "まとめ: 古い順・重なる期は捨てる・10期")
eq(o["fy"][5]["rev"], 500, "まとめ: 重なる期は新しい有報の値")
eq([r.get("std_chg") for r in o["fy"]], [None] * 6 + [True] + [None] * 3, "まとめ: 会計基準が変わった期に印")
eq(o["fy"][2].get("mon"), 9, "まとめ: 12か月でない期に月数")
eq(sum(1 for r in o["fy"] if "mon" in r), 1, "まとめ: 12か月の期には月数を付けない")
eq([r.get("rev_l") for r in o["fy"]], ["売上高"] * 6 + [None] * 4, "まとめ: 呼び名が今の有報と違う期だけ rev_l")
eq((o["fy"][0].get("cons"), "cons" in o["fy"][6]), (False, False), "まとめ: 連結の有無が今と違う期に cons")
eq((o["old_doc"], o["old_sub"], o["fy"][0]["doc"], o["fy"][-1]["doc"]), ("O", "2021-06-20", "O", "N"),
   "まとめ: 足した古い有報と期ごとの出どころ")
eq(o["fy"][0].get("eps"), 1.0, "まとめ: eps は有報の記載のまま（意味を変えない）")
eq(sorted(k for k in o if k != "fy"), sorted(["doc", "sub", "name", "pe", "std", "cons", "rev_l", "old_doc", "old_sub"]),
   "まとめ: latest.json の項目はそのまま（足すだけ）")

# 11期以上なら新しい10期
old2 = dict(old, fy=[per(f"{y}-04-01", f"{y + 1}-03-31", rev=y, ni=1, eps=1.0) for y in range(2010, 2021)])
o = T.merge(new, [old2], {}, [], "2026-12-10")
eq((len(o["fy"]), o["fy"][0]["e"]), (10, "2017-03-31"), "まとめ: 最大10期（新しい方から）")

# ── 6. 株式分割の補正（EPS）
# 2023-10 に 1→2 の分割。有報（2024-06 提出）の5期: 2024/3 は分割後、2023/3 は直してある、2022/3 は当時のまま
spl = [("2023-10-01", 2.0), ("2025-01-10", 3.0)]
f = {"doc": "N", "sub": "2024-06-20", "cons": True,
     "fy": [per("2021-04-01", "2022-03-31", ni=1000, eps=10.0, div=4.0),       # 株数100＝当時のまま（直近 200）
            per("2022-04-01", "2023-03-31", ni=1000, eps=5.0, div=2.0),        # 株数200＝直してある
            per("2023-04-01", "2024-03-31", ni=1000, eps=5.0, div=2.0)]}
out = T.adjust_filing(f, {}, spl, "2026-12-10")
# 今の株数: 提出後の 1→3 も割る
eq([r.get("eps_a") for r in out], [round(10 / 2 / 3, 2), round(5 / 3, 2), round(5 / 3, 2)],
   "分割: 当時の株数は ÷分割比、直してある期はそのまま、提出後の分割は全期 ÷3")
eq([r["eps"] for r in out], [10.0, 5.0, 5.0], "分割: 調整前の値も残る")
f2 = {"doc": "N", "sub": "2024-06-20", "cons": True,
      "fy": [per("2022-04-01", "2023-03-31", eps=5.0), per("2023-04-01", "2024-03-31", ni=1000, eps=5.0)]}
out = T.adjust_filing(f2, {}, spl, "2026-12-10")
eq((out[0].get("eps_a"), out[0].get("ng")), (None, ["eps"]), "分割: 純利益が無く決められない期は空欄＋印")
eq(T.decide(150, 200, 2.0), None, "分割: 株数がどちらにも近くなければ決めない")
eq(T.decide(100, 200, 2.0), "raw", "分割: 株数が分割比ぶん違えば当時の株数")
eq(T.decide(195, 200, 2.0), "same", "分割: 株数がほぼ同じなら直してある")

# ── 7. 株式分割の補正（配当）
# 2022/3 期の配当4円（当時の額）・2023/3 期は EPS を直してあるが配当は当時の額 2×2=4円 のまま、という会社
x = {"2022-03-31": {"eps_s": 10.0, "ni_s": 1000, "pay": 0.4},      # 4/(0.4×10)=1 → 単体 EPS と同じ（当時）→ ÷2
     "2023-03-31": {"eps_s": 5.0, "ni_s": 1000, "pay": 0.4},       # 4/(0.4×5)=2＝分割比、単体 EPS は直してある → ÷2
     "2024-03-31": {"eps_s": 5.0, "ni_s": 1000, "pay": 0.4}}
f3 = {"doc": "N", "sub": "2024-06-20", "cons": True,
      "fy": [per("2021-04-01", "2022-03-31", ni=1000, eps=10.0, div=4.0),
             per("2022-04-01", "2023-03-31", ni=1000, eps=5.0, div=4.0),
             per("2023-04-01", "2024-03-31", ni=1000, eps=5.0, div=2.0)]}
out = T.adjust_filing(f3, x, [("2023-10-01", 2.0)], "2026-12-10")
eq([r.get("div_a") for r in out], [2.0, 2.0, 2.0], "配当: 当時の額は ÷分割比（配当性向×単体 EPS で確かめる）")
eq([r["div"] for r in out], [4.0, 4.0, 2.0], "配当: 調整前の値も残る")
eq(out[2].get("ng"), None, "配当: 分割の無い期（直近期）は印なし")
# 期の途中に分割があり、中間配当が分割前の額（トヨタ 2022/3 期の形: 配当÷(性向×EPS) が 1 にならない）
f4 = {"doc": "N", "sub": "2022-06-20", "cons": True, "fy": [per("2021-04-01", "2022-03-31", ni=1000, eps=5.0, div=6.0)]}
x4 = {"2022-03-31": {"eps_s": 5.0, "ni_s": 1000, "pay": 0.6}}
out = T.adjust_filing(f4, x4, [("2021-09-29", 5.0)], "2026-12-10")
eq((out[0].get("div_a"), out[0].get("ng")), (None, ["div"]), "配当: 期中の分割で額が混ざる期は空欄＋印")
x4 = {"2022-03-31": {"eps_s": 5.0, "ni_s": 1000, "pay": 1.2}}
out = T.adjust_filing(f4, x4, [("2021-09-29", 5.0)], "2026-12-10")
eq(out[0].get("div_a"), 6.0, "配当: 期中の分割でも配当性向と合えばそのまま")
out = T.adjust_filing(f4, {}, [("2021-09-29", 5.0)], "2026-12-10")
eq(out[0].get("ng"), ["div"], "配当: 配当性向が無ければ空欄＋印")
out = T.adjust_filing(f4, {}, [], "2026-12-10")
eq((out[0].get("div_a"), out[0].get("eps_a"), out[0].get("ng")), (6.0, 5.0, None), "配当: 分割の無い銘柄はそのまま")
eq(T.div_basis(4.0, {"eps_s": 5.0, "ni_s": 1000, "pay": 0.4}, None, 1.1, False, True), None,
   "配当: 1.1 分割で 1 とも 1.1 とも言えない比は決めない")

# ── 8. 単体の値が要る銘柄（分割をまたぐ配当の期がある）
eq(T.needs_extra(f3, [("2023-10-01", 2.0)]), True, "単体の値: 分割をまたぐ配当の期があれば読む")
eq(T.needs_extra(f3, []), False, "単体の値: 分割が無ければ読まない")
eq(T.needs_extra(f4, [("2021-09-29", 5.0)]), True, "単体の値: 期の途中の分割でも読む")

# ── 9. 提出日が権利落ち日〜基準日の間の有報（456A）: 分割前の株数で書いてあるので、全部の期を割る
GAP = [("2026-04-28", 4.0, "2026-04-30")]
f9 = {"doc": "G", "sub": "2026-04-28", "fy": [
    {"s": "2022-02-01", "e": "2023-01-31", "ni": 1000, "eps": 200.0},                       # 上場前の別の分割の前（株数が20分の1）
    {"s": "2024-02-01", "e": "2025-01-31", "ni": 10000, "eps": 100.0, "div": 20.0},
    {"s": "2025-02-01", "e": "2026-01-31", "ni": 13200, "eps": 132.0, "div": 40.0}]}
out = T.adjust_filing(f9, {}, GAP, "2026-12-25")
eq([(p.get("eps_a"), p.get("div_a"), p.get("ng")) for p in out],
   [(None, None, ["eps"]), (25.0, 5.0, None), (33.0, 10.0, None)], "提出日が権利落ち日と基準日の間")
out = T.adjust_filing(dict(f9, sub="2026-05-01"), {}, GAP, "2026-12-25")
eq(out[-1].get("eps_a"), 132.0, "効力が出た後の有報は会社が直した値のまま")
eq(T.needs_extra(dict(f9, sub="2026-04-28"), GAP), False, "単体の値: 書類の後の分割だけなら読まない")

print("OK" if not NG else f"NG {NG}件")
sys.exit(1 if NG else 0)
