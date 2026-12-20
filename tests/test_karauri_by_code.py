# -*- coding: utf-8 -*-
"""空売りの機関別の履歴（karauri_by_code.py）のテスト。ネットに出ない・docs/ に書かない"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from karauri_by_code import build, write          # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want!r}\n     実際={got!r}")


def ev(pub, calc, code, seller, ratio, prev, event, **kw):
    e = {"pub": pub, "calc": calc, "code": code, "name": "テスト", "seller": seller,
         "ratio": ratio, "prev": prev, "event": event}
    e.update(kw)
    return e


def pos(code, seller, r, d):
    return {f"{code}||{seller}": {"c": code, "n": "テスト", "s": seller, "r": r, "sh": 1, "d": d}}


A, B, C, D = "GOLDMAN SACHS INTERNATIONAL", "Barclays Capital Securities Ltd", "Some Fund", "Old Holder"
SELLERS = {A: {"id": "goldman-sachs-international", "display": "ゴールドマン・サックス・インターナショナル"}}

evs = [
    # A: 6/2 に新規 0.6% → 6/10 増加 0.8% → 6/20 減少 0.7%（いま 0.7%）
    ev("2026-06-02", "2026-05-29", "1111", A, 0.006, None, "新規", d5=-1.0, d20=-3.0),
    ev("2026-06-10", "2026-06-08", "1111", A, 0.008, 0.006, "増加", d20=1.0),
    ev("2026-06-20", "2026-06-18", "1111", A, 0.007, 0.008, "減少"),
    # B: 記録の始め（6/1）より前から 1.0% → 6/5 に解消（0.4%）。いまは報告なし
    ev("2026-06-01", "2026-05-28", "1111", B, 0.006, 0.006, "増加"),   # 記録の最初の公表日を作るだけ（別銘柄）
    ev("2026-06-05", "2026-06-03", "1111", B, 0.004, 0.010, "解消"),
    # C: 2222 で 6/3 新規 0.55%（1回だけ）。いま 0.55%
    ev("2026-06-03", "2026-06-01", "2222", C, 0.0055, 0.003, "新規"),
]
# B の 6/1 の行は銘柄 1111 の B として扱われるので、別銘柄に移して「記録の最初の公表日」だけ作る
evs[3]["code"] = "9999"
positions = {}
positions.update(pos("1111", A, 0.0072, "2026-06-25"))      # 6/20 のあと 0.1pt 未満の小さな報告で 0.72%
positions.update(pos("2222", C, 0.0055, "2026-06-01"))
positions.update(pos("3333", D, 0.0120, "2026-05-01"))      # 記録の間に変化の報告が無い（6月より前から）
positions.update(pos("9999", B, 0.006, "2026-05-28"))

# 計算日 6/25 の報告がどの公表日に出たか（いちばん多い公表日）を決める行
evs.append(ev("2026-06-29", "2026-06-25", "8888", C, 0.009, 0.007, "増加"))
evs.append(ev("2026-06-29", "2026-06-25", "8888", C, 0.009, 0.009, "増加"))
evs.append(ev("2026-06-30", "2026-06-25", "7777", C, 0.009, 0.007, "増加"))

out = build(evs, positions, SELLERS, stock_codes=None)

# ---- 1111: A がいま報告中・B は解消
d = out["1111"]
eq(d["from"], "2026-06-01", "記録の始め＝履歴の最初の公表日")
eq([r["n"] for r in d["s"]], [A, B], "並び: 報告中（割合の大きい順）→ 外れた機関")
a = d["s"][0]
eq((a["id"], a["nm"]), ("goldman-sachs-international", "ゴールドマン・サックス・インターナショナル"), "名寄せ表のIDと表示名")
eq(a["r"], 0.72, "今の割合は state の値（小さな変化も入った最新）")
eq(a["d"], "2026-06-25", "今の割合の計算日")
eq(a["f"], "2026-06-02", "記録の中で初めての新規の公表日")
eq(a["p"], [["2026-06-02", 0.6], ["2026-06-10", 0.8], ["2026-06-20", 0.7], ["2026-06-29", 0.72]],
   "段: 新規→増加→減少→今の割合（計算日 6/25 はいちばん多く出た公表日 6/29 に置く）")
eq((a["c"], a["k"], a["lp"]), (0.02, "up", "2026-06-29"), "前回からの増減は段の1つ前との差")
b = d["s"][1]
eq((b["r"], b["k"], b["o"], b["f"]), (None, "out", "2026-06-05", None), "解消: 今の割合なし・解消日・6月より前から")
eq(b["p"], [["2026-06-01", 1.0], ["2026-06-05", 0.0]], "最初の報告が新規でなければ、記録の始めに前回の割合を置く")
eq(d["t"], [["2026-06-01", 1.0], ["2026-06-02", 1.6], ["2026-06-05", 0.6], ["2026-06-10", 0.8],
            ["2026-06-20", 0.7], ["2026-06-29", 0.72]], "合計は変わった公表日だけ・最後は今の合計")

# ---- 2222: 新規が1回だけ
c = out["2222"]["s"][0]
eq((c["r"], c["c"], c["k"], c["f"], c["lp"]), (0.55, 0.55, "new", "2026-06-03", "2026-06-03"), "新規1回だけ: 増減＝今の割合・種類 new")

# ---- 3333: 6月より前から変化なし
o = out["3333"]["s"][0]
eq((o["r"], o["c"], o["k"], o["f"], o["lp"], o["p"]), (1.2, None, None, None, None, [["2026-06-01", 1.2]]),
   "6月より前から変化なし: 増減も初めの報告も出さない")

# ---- 有料用の材料（報告のあとの株価）は入れない
blob = json.dumps(out, ensure_ascii=False)
eq(("d20" in blob, "d5" in blob), (False, False), "報告のあとの株価（d5・d20）は出力に入れない")

# ---- 個別株に絞る
eq(sorted(build(evs, positions, SELLERS, stock_codes={"1111"})), ["1111"], "個別株のコードだけに絞れる")
eq(build([], positions), {}, "履歴が無ければ何も作らない")

# ---- 書き出し: 同じ中身なら書き換えない
with tempfile.TemporaryDirectory() as td:
    p = Path(td)
    eq(write(out, p), (len(out), 0), "初回は全部書く")
    eq(write(out, p), (0, len(out)), "2回目は同じ中身なので書かない")
    eq(json.loads((p / "1111.json").read_text(encoding="utf-8")), out["1111"], "書いた JSON を読み戻せる")

print(f"{'NG ' + str(NG) + '件' if NG else '全て一致 ✓'}")
sys.exit(1 if NG else 0)
