# -*- coding: utf-8 -*-
"""材料カルテ（月次売上の型）の部品のテスト（2026-12-18）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import getsuji_parse as P   # noqa: E402
import zairyo_build as K      # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want}\n     実際={got}")


# 立会の終わり（2024-11-05 から 15:30）
eq(K.is_intraday("2024-10-01", "15:00"), False, "15:00 は旧ルールでは引け後")
eq(K.is_intraday("2026-12-03", "15:00"), True, "15:00 は新ルールでは立会中")
eq(K.is_intraday("2026-12-03", "15:30"), False, "15:30 は引け後")
eq(K.is_intraday("2026-12-01", "09:15"), True, "朝の開示はその日の立会で受ける")

# 暦での「発表」の日
eq(K.reaction_day_cal("2026-12-04", "15:30", "after"), "2026-12-07", "金曜の引け後 → 月曜")
eq(K.reaction_day_cal("2026-12-04", "14:00", "after"), "2026-12-04", "時刻ありの立会中 → 当日")
eq(K.reaction_day_cal("2026-12-04", None, "intraday"), "2026-12-04", "時刻なし・場中の会社 → 当日")
eq(K.reaction_day_cal("2026-12-04", None, "none"), "2026-12-07", "時刻なし・習慣なし → 翌取引日")
eq(K.reaction_day_cal("2026-11-03", None, "intraday"), "2026-11-04", "祝日の開示 → 次の取引日")

# 習慣: 全部立会中なら intraday、混ざれば after
ev = [{"code": "1", "announced": "2026-11-02", "time": "09:15"}, {"code": "1", "announced": "2026-12-01", "time": "15:30"},
      {"code": "2", "announced": "2026-11-04", "time": "13:00"}, {"code": "2", "announced": "2026-12-04", "time": "13:00"},
      {"code": "3", "announced": "2026-12-04", "time": None}]
h = K.habit_of(ev)
eq(h["1"]["habit"], "after", "分かれる会社は引け後扱い")
eq(h["2"]["habit"], "intraday", "2回とも立会中")
eq("3" in h, False, "記録なし")

# 分け方
eq(K.groups_of({"kizon_sales": 104.0, "diff_prev": 6.0}), ["all", "up", "accel"], "上回り・伸び")
eq(K.groups_of({"kizon_sales": 97.0, "diff_prev": -5.0}), ["all", "down", "decel"], "下回り・落ち（ちょうど-5）")
eq(K.groups_of({"kizon_sales": 100.0}), ["all"], "ちょうど100%はどちらにも入れない")
eq(K.groups_of({"kizon_sales": 101.0, "diff_prev": 4.9}), ["all", "up"], "4.9ポイントは入らない")

# 反応の一行: 決まった型・使わない言葉
s = K.fixed_line("X", "前年を上回った", 42, 25, 19)
eq(s, "月次の既存店売上高が前年を上回った月は、発表の日に市場（TOPIX 連動 ETF）を上回った回が過去42回中25回でした（同じ日にでたらめに選んだ銘柄なら約19回）。", "型の文")
eq(K.fixed_line("X", "前年を下回った", 12, 5, 5).endswith("回数が少なく、まだ判断できません。"), True, "30回未満の添え書き")
for w in ("好調", "割安", "狙い目", "予想", "底"):
    eq(K.words_ok(f"既存店は{w}です"), False, f"使わない言葉 {w}")
eq(K.words_ok("売りが出た"), False, "売り単独")
eq(K.words_ok("既存店売上高が前年を上回った"), True, "売上は使ってよい")
for g, word in (("up", "前年を上回った"), ("down", "前年を下回った")):
    eq(K.words_ok(K.fixed_line("X", word, 50, 30, 21)), True, f"型の文そのものが検査を通る {g}")

# 読み方の期間（since/until）
eq(P.spec_fits({"since": "2020-01-01"}, "2019-12-31"), False, "since より前")
eq(P.spec_fits({"until": "2020-01-01"}, "2020-01-01"), True, "until の日は入る")
eq(P.spec_fits({}, None), True, "期間なし")

# 文の型の「増」「減」
spec = {"type": "text", "delta": True, "fields": {"kizon_sales": "既存店売上高は前年同月比(\\d{1,3}\\.\\d)[%％](増|減)"}}
eq(P.read_one([[(0, 0, 1, 1, "x")]], ["既存店売上高は前年同月比3.2％減となりました。"], 11, spec), {"kizon_sales": 96.8}, "減は前年比を下げる")
eq(P.read_one([[(0, 0, 1, 1, "x")]], ["既存店売上高は前年同月比7.8％増となりました。"], 11, spec), {"kizon_sales": 107.8}, "増")

# ---------- fill（毎日の穴埋め・ネットにつながない部品） ----------
from datetime import date as _d, timedelta as _td  # noqa: E402

_days = []
_x = _d(2026, 10, 1)
while len(_days) < 40:
    if _x.weekday() < 5:
        _days.append(_x.isoformat())
    _x += _td(days=1)
# 1306 は毎日 +1%、銘柄 A は D の日だけ +3%（ほかは 1306 と同じ）、銘柄 B は途中で 3倍（分割の取り違え）
etf = {d: 100 * 1.01 ** k for k, d in enumerate(_days)}
D_i = 5
sa = {d: 100 * 1.01 ** k * (1.03 if k >= D_i else 1) for k, d in enumerate(_days)}
sb = {d: 100 * 1.01 ** k * (3 if k >= D_i + 3 else 1) for k, d in enumerate(_days)}
px = {"1306": etf, "A": sa, "B": sb}


def _ev(i, code, ann_day, t, ann=None, aft=None, extra=None):
    e = {"id": i, "code": code, "announced": ann_day, "time": t, "D": None, "ann_vs_1306": ann, "after20_vs_1306": aft}
    e.update(extra or {})
    return e


evs = [
    _ev("a1", "A", _days[D_i], "14:00", extra={"not_counted": "x"}),     # 立会中 → 当日が D
    _ev("a2", "A", _days[D_i - 1], "15:30"),                              # 引け後 → 翌取引日が D
    _ev("a3", "A", _days[D_i], None, ann=1.234),                          # 発表は埋まっている → さわらない
    _ev("b1", "B", _days[D_i], "14:00"),                                  # 20日のあいだに 3倍 → 20営業日後は埋めない
    _ev("old", "A", "2016-11-04", None),                                  # 古すぎる → 見ない
    _ev("late", "A", _days[-1], "15:30"),                                 # 翌取引日の足がまだ無い
]
info = {"a1": {"time": "14:00", "habit": "after"}}
na, nf = K.fill_events(evs, px, info, last_day=_days[-1], today=_days[-1])
by = {e["id"]: e for e in evs}
eq(by["a1"]["ann_vs_1306"], 3.03, "立会中の発表: 当日の差（1.01×1.03−1.01）")
eq(by["a1"]["after20_vs_1306"], 0.0, "その後20営業日は 1306 と同じ → 0")
eq(by["a1"]["D"], _days[D_i], "D は株価のある日")
eq(by["a1"]["not_counted"], K.FILL_NOTE, "まだ数えていない の印を書き換える")
eq(by["a2"]["ann_vs_1306"], 3.03, "引け後の発表: 翌取引日の差")
eq(by["a2"]["D"], _days[D_i], "引け後 → 翌取引日")
eq(by["a3"]["ann_vs_1306"], 1.234, "埋まっている値は上書きしない")
eq(by["a3"]["after20_vs_1306"] is not None, True, "空の方だけ埋める")
eq(by["b1"]["ann_vs_1306"], 0.0, "B の発表の日は飛びなし")
eq(by["b1"]["after20_vs_1306"], None, "飛びのある区間は埋めない")
eq(by["old"]["ann_vs_1306"], None, "古い出来事は見ない")
eq(by["late"]["ann_vs_1306"], None, "D の足がまだ無ければ空のまま")
eq((na, nf), (3, 3), "埋めた数")

# 途中の足を使わない: last_day を D の前日にすると埋まらない
evs2 = [_ev("c1", "A", _days[D_i], "14:00")]
K.fill_events(evs2, px, {}, last_day=_days[D_i - 1], today=_days[-1])
eq(evs2[0]["ann_vs_1306"], None, "last_day より後の足は使わない")

# 1306 の1日だけの桁違い（Yahoo の飛び）は日ごと外す
etf_bad = dict(etf)
etf_bad[_days[D_i]] = etf[_days[D_i]] * 100
evs3 = [_ev("d1", "A", _days[D_i], "14:00")]
K.fill_events(evs3, {"1306": etf_bad, "A": sa}, {}, last_day=_days[-1], today=_days[-1])
eq(evs3[0]["D"], _days[D_i + 1], "1306 の飛んだ日は取引日から外す")

# 様式の確かめ
cur = {"events": [_ev("a1", "A", _days[0], None, ann=1.0)]}
eq(K.fill_shape_ok(["a1"], cur), None, "よい様式")
eq(K.fill_shape_ok(["a1", "a2"], cur) is not None, True, "出来事の数が変わったら書かない")
eq(K.fill_shape_ok(["a1"], {"events": [_ev("a1", "A", _days[0], None, ann=float("nan"))]}) is not None, True, "NaN は書かない")
eq(K.fill_shape_ok(["a1"], {"events": [_ev("a1", "A", _days[0], None, ann=500.0)]}) is not None, True, "大きすぎる値は書かない")
eq(K.fill_shape_ok(["a1"], {"events": [{"id": "a1"}]}) is not None, True, "欄が足りなければ書かない")
eq(K.fill_shape_ok(["a1"], {"x": 1}) is not None, True, "events が無ければ書かない")

print("OK" if NG == 0 else f"NG {NG}件")
sys.exit(1 if NG else 0)
