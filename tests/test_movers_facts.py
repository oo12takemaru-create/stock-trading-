# -*- coding: utf-8 -*-
"""movers.json の事実文（信用残・空売り）の書き方のテスト（2026-12-02 比較の相手の取り違えを直す）
  信用残の bd/sd は「5営業日前比」（前週比ではない）・100倍超の信用倍率は数字を出さない・過去の文の直し"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import movers_daily as M   # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"NG {label}: {got!r} != {want!r}")


# ─── 今日の文
sh = {"1111": {"b": 1100, "bd": 100, "s": 100, "sd": -10},          # 倍率 11.0
      "2222": {"b": 383520, "bd": 15000, "s": 100, "sd": None},     # 倍率 3835.2 → 数字を出さない
      "3333": {"b": 5000, "bd": -500, "s": 0, "sd": None},          # 売り残0 → 倍率を書かない
      "4444": {"b": 10000, "bd": 0, "s": 100, "sd": None},          # ちょうど100倍は出す
      "5555": {"b": 100, "bd": None, "s": 10, "sd": None}}          # 5日そろわない → 文なし
eq(M.shinyo_fact(sh, "2026-12-01", "1111")["t"],
   "信用買い残は5営業日前比+10%、信用売り残は5営業日前比−9%（2026-12-01申込分・信用倍率11.0倍）", "5営業日前比・申込分")
eq(M.shinyo_fact(sh, "2026-12-01", "2222")["t"],
   "信用買い残は5営業日前比+4%（2026-12-01申込分・信用倍率100倍超（売り残がごく少ない））", "100倍超は数字を出さない")
eq(M.shinyo_fact(sh, "2026-12-01", "3333")["t"], "信用買い残は5営業日前比−9%（2026-12-01申込分）", "売り残0は倍率なし")
eq(M.shinyo_fact(sh, "2026-12-01", "4444")["t"], "信用買い残は5営業日前比±0%（2026-12-01申込分・信用倍率100.0倍）", "ちょうど100倍は出す")
eq(M.shinyo_fact(sh, "2026-12-01", "5555"), None, "5日そろわない銘柄は文なし")
for c in sh:
    f = M.shinyo_fact(sh, "2026-12-01", c)
    eq("前週" in (f or {}).get("t", ""), False, f"{c}: 前週と書かない")

kr = {"1111": {"total": 1.23, "cnt": 2, "d1": -0.7}, "2222": {"total": 0.51, "cnt": 1, "d1": 0}}
eq(M.karauri_fact(kr, "2026-12-02", "1111")["t"], "大口空売り残高の合計は1.23%（2社・JPX公表 2026-12-02）、前回の報告から−0.70pt", "空売りは前回の報告から")
eq(M.karauri_fact(kr, "2026-12-02", "2222")["t"], "大口空売り残高の合計は0.51%（1社・JPX公表 2026-12-02）", "変化0は書かない")

# ─── 過去の文を直す（何度走らせても同じ）
old = [
    ("信用買い残は前週比+4%（2026-12-01時点・信用倍率3835.2倍）",
     "信用買い残は5営業日前比+4%（2026-12-01申込分・信用倍率100倍超（売り残がごく少ない））"),
    ("信用買い残は前週比+42%、信用売り残は前週比−10%（2026-12-01時点・信用倍率10.9倍）",
     "信用買い残は5営業日前比+42%、信用売り残は5営業日前比−10%（2026-12-01申込分・信用倍率10.9倍）"),
    ("信用買い残は前週比−7%（2026-12-01時点）", "信用買い残は5営業日前比−7%（2026-12-01申込分）"),
    ("信用買い残は前週比+1%（2026-10-05時点・信用倍率100.0倍）", "信用買い残は5営業日前比+1%（2026-10-05申込分・信用倍率100.0倍）"),
]
for before, after in old:
    f = {"k": "shinyo", "t": before}
    eq(M.relabel_fact(f), True, f"直す: {before}")
    eq(f["t"], after, f"直した文: {before}")
    eq(M.relabel_fact(f), False, f"2回目は何もしない: {before}")
wk = {"k": "shinyo", "t": "信用買い残は前週比+3%（2026-09-18時点・信用倍率5.0倍）"}
eq((M.relabel_fact(wk), wk["t"]), (False, "信用買い残は前週比+3%（2026-09-18時点・信用倍率5.0倍）"), "週次の頃の文は本当に前週比なので触らない")
f = {"k": "karauri", "t": "大口空売り残高の合計は0.51%（1社・JPX公表 2026-12-02）、前回公表から+0.51pt"}
eq(M.relabel_fact(f), True, "空売りを直す")
eq(f["t"], "大口空売り残高の合計は0.51%（1社・JPX公表 2026-12-02）、前回の報告から+0.51pt", "空売りの直した文")
for k, t in (("sector", "同業種（小売業・320銘柄）の平均は+0.1%"), ("tdnet", "前週比のお知らせ"), ("shinyo", M.shinyo_fact(sh, "2026-12-01", "1111")["t"])):
    g = {"k": k, "t": t}
    eq(M.relabel_fact(g), False, f"{k}: 直す所が無い文は触らない")
    eq(g["t"], t, f"{k}: 文はそのまま")

# ファイルごと（直した所があるファイルだけ書く）
tmp = Path(tempfile.mkdtemp())
M.HIST, M.MOVERS = tmp / "movers_hist", tmp / "movers.json"
M.HIST.mkdir()
day = {"trade_date": "2026-12-02", "up": [{"c": "2222", "facts": [{"k": "shinyo", "t": old[0][0]}, {"k": "sector", "t": "同業種（小売業・320銘柄）の平均は+0.1%"}]}], "down": []}
(M.HIST / "2026-12-02.json").write_text(json.dumps(day, ensure_ascii=False), encoding="utf-8")
(M.HIST / "2026-12-01.json").write_text(json.dumps({"up": [], "down": []}), encoding="utf-8")
M.MOVERS.write_text(json.dumps(day, ensure_ascii=False), encoding="utf-8")
before = (M.HIST / "2026-12-01.json").read_text(encoding="utf-8")
eq(M.relabel_hist(), 2, "直したのは2ファイル（movers.json と 12/02）")
got = json.loads((M.HIST / "2026-12-02.json").read_text(encoding="utf-8"))
eq(got["up"][0]["facts"][0]["t"], old[0][1], "ファイルの中の文が直る")
eq(got["up"][0]["facts"][1]["t"], "同業種（小売業・320銘柄）の平均は+0.1%", "ほかの文はそのまま")
eq((M.HIST / "2026-12-01.json").read_text(encoding="utf-8"), before, "直す所の無いファイルは書かない")
eq(M.relabel_hist(), 0, "2回目は0ファイル")

print("OK" if not NG else f"{NG} 件 NG")
sys.exit(1 if NG else 0)
