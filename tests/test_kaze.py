# -*- coding: utf-8 -*-
"""相場の風予報（kaze.py）のテスト。ネットにつながない・日足は作り物
python -X utf8 tests/test_kaze.py

  1. 今週の残り・来週の分け方（曜日・年末年始）と、週の作り（0_L・L_5）がそろっていること
  2. 発表が値動きに出る日（雇用統計 22:30 → 翌営業日・FOMC 4:00 → その日・日銀 昼 → その日・SQ → その日）と倍率（差なしは None）
  3. 12/1 の朝の値（検証の報告と同じ入力）で、来週 74%・今週の残り 68%・日ごと 26/28/29/30/29% になる
  4. 作れない朝（日足が足りない・VIX が無い・温度が無い）は missing で、公開 JSON を書かない
  5. 答え合わせ: 日の値幅・段・大きく動いたか・温度が幅に入ったか・週の「あった／なかった」・立会の無い日
  6. 成績: さかのぼった分と公開してからの分を分けて出す・見本は公開の記録に入れない・答えが付き始めた控えは書き直さない
  7. 書き出し: docs/kaze* だけを書く（いまの朝刊・新しい形のファイルを作らない）
  8. workflow: 風予報の手順は ai-morning-prep の最後・continue-on-error・if: always()・新しい cron なし／
     答え合わせは thermo-plus-daily の中で、失敗しても止めない
  9. 言葉: 名前と札に使わない言葉が無い
"""
import json
import math
import re
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import kaze as K  # noqa: E402
from jp_bizday import is_bizday, next_bizday  # noqa: E402
from morning_stats import prev_bizday  # noqa: E402

NG = 0


def ok(cond, label):
    global NG
    print(("OK  " if cond else "NG  ") + label)
    if not cond:
        NG += 1


T = json.loads(K.TABLES.read_text(encoding="utf-8"))

# 1. 週の分け方
this, nxt, _ = K.week_split(date(2026, 12, 1))
ok([d.isoformat() for d in this] == ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"], "火曜: 今週の残りは4日")
ok(nxt[0] == date(2026, 12, 7) and nxt[-1] == date(2026, 12, 11) and len(nxt) == 5, "火曜: 来週は 12/7〜12/11")
this, nxt, _ = K.week_split(date(2026, 12, 7))
ok(len(this) == 5 and nxt[0] == date(2026, 12, 14), "月曜: 今週の残りは5日")
this, nxt, _ = K.week_split(date(2026, 12, 4))
ok(len(this) == 1 and nxt[0] == date(2026, 12, 7), "金曜: 今週の残りは今日だけ")
this, nxt, _ = K.week_split(date(2026, 12, 28))
ok([d.isoformat() for d in this] == ["2026-12-28", "2026-12-29", "2026-12-30"] and nxt[0] == date(2027, 1, 4), "年末: 12/31〜1/3 は休み")
for L in range(1, 6):
    ok(f"0_{L}" in T["week"] and f"{L}_5" in T["week"], f"週の作り 0_{L}・{L}_5 がある")

# 2. 発表の日
ok(K.effect_day("2026-12-04T22:30:00+09:00", is_bizday) == date(2026, 12, 7), "雇用統計（金 22:30）→ 月曜")
ok(K.effect_day("2026-12-10T04:00:00+09:00", is_bizday) == date(2026, 12, 10), "FOMC（4:00）→ その日")
ok(K.effect_day("2026-12-18T12:00:00+09:00", is_bizday) == date(2026, 12, 18), "日銀（昼）→ その日")
ok(K.effect_day("2026-12-10T22:30:00+09:00", is_bizday) == date(2026, 12, 11), "CPI（22:30）→ 翌営業日")
sch = [{"d": "2026-12-04", "k": "payroll", "t": "米雇用統計（11月分）", "time": "22:30", "iso": "2026-12-04T22:30:00+09:00"},
       {"d": "2026-12-10", "k": "fomc", "t": "FOMC結果発表", "time": "午前4:00", "iso": "2026-12-10T04:00:00+09:00"},
       {"d": "2026-12-11", "k": "sq", "t": "メジャーSQ（12月限）", "time": "寄付", "iso": "2026-12-11T09:00:00+09:00"},
       {"d": "2026-12-11", "k": "sq_minor", "t": "x", "time": "寄付", "iso": "2026-12-11T09:00:00+09:00"},
       {"d": "2026-12-10", "k": "cpi", "t": "米CPI（11月分）", "time": "22:30", "iso": "2026-12-10T22:30:00+09:00"}]
ds = [date(2026, 11, 30) + timedelta(days=i) for i in range(14)]
ds = [d for d in ds if is_bizday(d)]
ev = K.events_for(ds, sch, is_bizday, prev_bizday, next_bizday)
lab = {d.isoformat(): [(e["label"], e["mult"]) for e in v] for d, v in ev.items() if v}
ok(lab.get("2026-12-07") == [("米雇用統計の翌日", None)], "雇用統計の翌日は「ふだん並み」（倍率なし）")
ok(("FOMCの翌日", 1.16) in lab.get("2026-12-10", []), "FOMC 1.16倍")
ok(("メジャーSQ", 1.30) in lab.get("2026-12-11", []) and ("米CPIの翌日", None) in lab.get("2026-12-11", []), "メジャーSQ 1.30倍・CPI はふだん並み")
ok(lab.get("2026-12-01") == [("月初", 1.08)] and ("月末", None) in lab.get("2026-11-30", []), "月初 1.08倍・月末はふだん並み")
ok(not any(e["k"] == "sq_minor" for v in ev.values() for e in v), "毎月のSQ（マイナー）は札にしない")


# 3. 12/1 の朝（検証の報告: 温度 −6℃ 弱気・VIX 21.5・前20日 2.65%・ふだん 1.68%）
def mk_bars(D, n=400, seed=1):
    import random
    r = random.Random(seed)
    out, d, c = [], D - timedelta(days=n * 2), 50000.0
    while len(out) < n:
        d += timedelta(days=1)
        if not is_bizday(d) or d >= D:
            if d >= D:
                break
            continue
        o = c * (1 + r.uniform(-0.005, 0.005)); h = o * (1 + r.uniform(0.004, 0.02)); lo = o * (1 - r.uniform(0.004, 0.02))
        c = r.uniform(lo, h)
        out.append((d.isoformat(), o, h, lo, c))
    return out


f = {"norm": 1.681074, "prng20": 2.645, "prng5": 2.5224, "ret5": 6.4414, "dd": -16.9913}
X = K.xvec(f, 21.5, "BEARISH", T["feat"])
pn = K.sigmoid(K.lin(T["week"]["4_5"]["w"], X)); pt = K.sigmoid(K.lin(T["week"]["0_4"]["w"], X))
ok(round(pn * 100) == 74 and round(pt * 100) == 68, f"12/1: 来週 {pn * 100:.1f}%・今週の残り {pt * 100:.1f}%（検証の報告 74%・68%）")
pd5 = [round(K.sigmoid(K.lin(T["t4"][str(k)]["w"], X)) * 100) for k in range(5)]
ok(pd5 == [26, 28, 29, 30, 29], f"12/1: 日ごと {pd5}（検証の報告 26/28/29/30/29%）")
st = [K.stage_of(math.exp(K.lin(T["t4"][str(k)]["wo"], X)), T["stage_cuts"]) for k in range(5)]
ok(st == [1, 2, 2, 2, 2], "12/1: 段は ふつう・やや大きい×4")

D = date(2026, 12, 1)
bars = mk_bars(D)
th = [{"d": "2026-11-30", "tc": -6, "r": "BEARISH"}, {"d": "2026-12-01", "tc": 5, "r": "NEUTRAL"}]
stats = {"date": "2026-12-01", "horizon": {"start": 59955, "start_kind": "朝の先物の水準",
                                          "5": {"end_date": "2026-12-07", "lo80": 55273, "hi80": 64562, "lo50": 57821, "hi50": 62560}}}
fc = K.forecast(D, bars, 21.5, K.thermo_before(th, D), sch, T, stats, made_at="2026-12-01 06:06")
ok(not fc["missing"] and fc["inputs"]["tc"] == -6 and fc["inputs"]["thermo_date"] == "2026-11-30", "温度は前営業日の引けの値（今日の分は使わない）")
ok(len(fc["days"]) == 5 and all(0 < x["p"] < 1 for x in fc["days"]), "日ごと5日・確率は0〜1")
ok(fc["week"]["this"]["key"] == "0_4" and fc["week"]["next"]["key"] == "4_5", "火曜の朝は 0_4・4_5")
ok(fc["n225"]["lo80"] == 55273 and fc["def"]["base"] == 59955, "日経平均の幅と起点は next_stats（#982 の朝の先物）のまま")
ok(fc["valid_until"] == "2026-12-02T09:00:00+09:00", "見せてよいのは翌営業日の9時まで")
ok(fc["temp_end"]["d"] == "2026-12-11" and fc["temp_end"]["h"] == 9, "来週末の温度の幅は9営業日先")
ok([e["d"] for e in fc["events_next"]] == ["2026-12-07", "2026-12-10", "2026-12-11", "2026-12-11"], "来週の予定")
ok("events_note" in K.forecast(D, bars, 21.5, K.thermo_before(th, D), [], T, stats) and
   "events_note" in K.forecast(D, bars, 21.5, K.thermo_before(th, D), sch[:1], T, stats), "予定の一覧が無い・足りないときはそう書く")
fc2 = K.forecast(D, bars, 21.5, K.thermo_before(th, D), sch, T, None)
ok("n225" not in fc2 and fc2["def"]["base_kind"] == "前日の終値", "next_stats が無い朝は日経平均の幅を出さない")
fd = K.forecast(date(2026, 12, 4), mk_bars(date(2026, 12, 4)), 21.5, K.thermo_before(th, date(2026, 12, 4)), sch, T, None)
ok(fd["week"]["this"]["key"] == "0_1" and fd["week"]["next"]["key"] == "1_5" and fd["temp_end"]["h"] == 6, "金曜の朝は 0_1・1_5・来週末は6営業日先")

# 4. 作れない朝
ok("n225" in K.forecast(D, bars[:50], 21.5, K.thermo_before(th, D), sch, T)["missing"], "日足が足りない → 作らない")
ok("vix" in K.forecast(D, bars, None, K.thermo_before(th, D), sch, T)["missing"], "VIX が無い → 作らない")
ok("thermo" in K.forecast(D, bars, 21.5, None, sch, T)["missing"], "温度が無い → 作らない")

# 5. 答え合わせ
log = K.add_to_log({"items": []}, fc)
e = log["items"][0]
thr = e["thr_pct"]
O = 60000.0
gb = [("2026-12-01", O, O * (1 + thr / 100 * 1.2), O, O), ("2026-12-02", O, O * 1.005, O, O)]
tm = [{"d": "2026-12-01", "tc": -5}, {"d": "2026-12-02", "tc": 30}]
n = K.grade(log, gb, tm)
d0, d1 = e["days"][0], e["days"][1]
ok(d0["act"]["big"] is True and d1["act"]["big"] is False and n >= 3, "大きく動いた日・動かなかった日")
ok(d0["act"]["stage_i"] == 3 and d0["act"]["stage_hit"] is False, "段の答え（大きい・外れ）")
ok(d0["t_in"] is True and d1["t_in"] is False, "温度が幅に入ったか")
ok(e["this"].get("big") is True and e["this"]["big_days"] == ["2026-12-01"], "今週の残りは1日目で「あった」が決まる")
ok("big" not in e["next"], "来週はまだ決まらない")
log2 = K.add_to_log({"items": []}, fc)
calm = [(d, O, O * 1.003, O, O) for d in fc["week"]["next"]["dates"]] + [("2026-12-14", O, O * 1.003, O, O)]
K.grade(log2, calm, [])
ok(log2["items"][0]["next"]["big"] is False, "来週の5日がすべて出て、大きく動いた日が無ければ「なかった」")
log3 = K.add_to_log({"items": []}, fc)
K.grade(log3, [("2026-12-01", O, O * 1.003, O, O), ("2026-12-03", O, O * 1.003, O, O)], [])
ok(log3["items"][0]["days"][1]["act"].get("no_bar") is True and "act" not in log3["items"][0]["days"][3], "立会の無かった日（間の欠け）と、まだ来ていない日")
K.grade(log3, [("2026-12-01", O, O * 1.003, O, O)], [])
ok(log3["items"][0]["days"][0]["act"]["rng"] is not None, "答えは書き直さない")

# 6. 成績
fs = dict(fc, sample=True, date="2026-11-30")
lg = K.add_to_log(K.add_to_log({"items": []}, fc), fs)
K.grade(lg, gb, tm)
rec = K.build_record(lg, T)
ok(rec["live"]["mornings"] == 1 and rec["live"]["since"] == "2026-12-01", "見本は公開の記録に入れない")
ok(rec["backfill"]["label"] == "さかのぼって数えた分" and "実際に毎朝公開した記録ではありません" in rec["backfill"]["note"], "さかのぼった分は、そうと書く")
ok(rec["backfill"]["week_next"]["n"] > 1000 and rec["backfill"]["week_next"]["boxes"], "さかのぼった分の箱がある")
ok(rec["live"]["day0"]["n"] == 1 and rec["live"]["week_next"]["n"] == 0, "公開してからの分は、答えが出たものだけ")
lg["items"][1]["days"][0]["p"] = 0.99
K.add_to_log(lg, dict(fc, made_at="x"))
ok(lg["items"][1]["days"][0]["p"] == 0.99, "答えが付き始めた控えは、同じ日の見込みで書き直さない")
real = K.add_to_log({"items": []}, fc)
K.add_to_log(real, dict(fc, sample=True))
ok(real["items"][0]["sample"] is False, "本番の控えを見本で上書きしない")

# 7. 書き出し
with tempfile.TemporaryDirectory() as td:
    K.write_forecast(fc, td)
    K.write_log_record(log, td)
    K.write_forecast(dict(fc, sample=True), td)
    files = sorted(str(p.relative_to(td)).replace("\\", "/") for p in Path(td).rglob("*") if p.is_file())
    ok(files == ["kaze.json", "kaze/2026-12-01.json", "kaze_log.json", "kaze_record.json"], f"書くのは docs/kaze* だけ {files}")
    ok(json.loads((Path(td) / "kaze.json").read_text(encoding="utf-8"))["sample"] is False, "見本は同じ日の本番の最新を上書きしない")
src = (ROOT / "kaze.py").read_text(encoding="utf-8")
ok(not re.search(r"""["'](?:docs/)?(?:ai_analysis|ai_record|ai_today_result|ai_next)\.json["']|["'](?:PROMPT|inputs)\.txt["']|ai-prompt/|ai-morning/""", src),
   "kaze.py はいまの朝刊・新しい形のファイルとブランチを名指ししない")

# 8. workflow
try:
    import yaml
    y = yaml.safe_load((ROOT / ".github" / "workflows" / "ai-morning-prep.yml").read_text(encoding="utf-8"))
    steps = y["jobs"]["prep"]["steps"]
    kz = [s for s in steps if s["name"].startswith("Kaze")]
    ok(len(kz) == 1 and steps[-1] is kz[0], "風予報の手順は ai-morning-prep の最後に1つ")
    ok(kz[0].get("continue-on-error") is True and "always()" in kz[0]["if"] and "steps.nx.outputs.go == '1'" in kz[0]["if"], "失敗しても止めない・時刻の見張りと同じ")
    run = kz[0]["run"]
    ok(not re.search(r"ai_analysis|(?<!NEXT_)PROMPT\.txt|inputs\.txt|ai-prompt|ai_next\.json|docs/ai_next", run), "風予報の手順は朝刊・新しい形のファイルに触らない")
    ok(re.search(r"git add -f docs/kaze\.json docs/kaze docs/kaze_log\.json docs/kaze_record\.json\n", run) is not None, "add するのは docs/kaze* だけ")
    on = y.get("on") or y.get(True)
    ok([c["cron"] for c in on["schedule"]] == ["35 20 * * 0-4", "5 21 * * 0-4"], "prep の cron は増やしていない")
    tp = (ROOT / ".github" / "workflows" / "thermo-plus-daily.yml").read_text(encoding="utf-8")
    ok("kaze.py score --docs docs --src docs ||" in tp and "[ -f docs/kaze_log.json ]" in tp, "答え合わせは thermo-plus-daily の中・失敗しても止めない")
    ty = yaml.safe_load(tp)
    ok([c["cron"] for c in (ty.get("on") or ty.get(True))["schedule"]] == ["10 14 * * 1-5"], "thermo-plus の cron は増やしていない")
except ImportError:
    print("（yaml が無いので workflow の確かめは飛ばした）")

# 9. 言葉
BANNED = ["予想", "必ず", "買い", "売り", "おすすめ", "狙い目", "チャンス"]
words = " ".join([x[0] for x in K.EVENT_KIND.values()] + [K.MONTH_FIRST[0], K.MONTH_LAST[0]] + K.STAGE_NAMES + T["weakness"] + [T["backfill"]["note"]])
ok(not any(w in words for w in BANNED), "札・段・注記に使わない言葉が無い")

print(f"\n不一致 {NG}")
sys.exit(1 if NG else 0)
