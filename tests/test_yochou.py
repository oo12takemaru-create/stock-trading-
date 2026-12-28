# -*- coding: utf-8 -*-
"""予兆レーダーのテスト: 日付単位の検定・ステータス・文面の禁止語・分割の物差し・p 値

python -X utf8 tests/test_yochou.py
（本番の場所には何も書かない。合成の値はこのファイルの中だけ）
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import yochou as Y                 # noqa: E402

NG = 0


def eq(got, want, label, tol=None):
    global NG
    ok = (abs(got - want) <= tol) if tol is not None and got is not None else got == want
    if not ok:
        NG += 1
        print(f"  NG {label}\n     期待={want}\n     実際={got}")


# ── p 値（t 分布の両側）: 表の値
eq(round(Y.t_pvalue(2.228, 10), 3), 0.050, "t=2.228, df=10 → p=0.05")
eq(round(Y.t_pvalue(1.96, 1000), 3), 0.050, "t=1.96, df=1000 → p≒0.05")
eq(round(Y.t_pvalue(0.0, 5), 3), 1.0, "t=0 → p=1")

# ── 日付単位: 同じ日の銘柄は平均にまとめる（3銘柄が同じ日 → 1観測）
obs = [("2026-01-05", 3.0, "backfill"), ("2026-01-05", 1.0, "backfill"), ("2026-01-05", 2.0, "backfill"),
       ("2026-01-06", -1.0, "backfill")]
ordinal = {"2026-01-05": 0, "2026-01-06": 1}
r = Y.stat_record("volume_surge", "all", 1, obs, ordinal)
eq(r["n"], 4, "件数は銘柄ごと")
eq(r["days"], 2, "発生日数は日付")
eq(r["day_mean"], 0.5, "日付の平均 = (2.0 + (−1.0)) / 2")
eq(r["mean"], 1.25, "件数の平均 = 5/4")
eq(r["status"], "insufficient", "30日未満は insufficient")

# ── 小さな例の検定（手計算）: 日ごとの値 1,2,−0.5,3,1.5 → 平均1.4・標準偏差1.3416・t=1.4/(1.3416/√5)=2.3333…
vals = [1.0, 2.0, -0.5, 3.0, 1.5]
m, t, p, pn = Y.date_level_test(vals, [0, 1, 2, 3, 4], 1)
sd = math.sqrt(sum((x - 1.4) ** 2 for x in vals) / 4)
eq(round(t, 6), round(1.4 / (sd / math.sqrt(5)), 6), "窓1は素朴な t 検定と同じ")
eq(round(p, 4), round(pn, 4), "窓1は補正なし")

# ── 窓の重なり（正の相関）は p を大きくする（控えめ）。手計算: lag = Σ 2·w·e_i·e_j（w = 1 − 距離/h）
vals = [1.0, 1.2, 1.1, 0.9, 1.0, -0.2, -0.1, 0.0, 0.1, -0.3]
pos = list(range(10))
m, t, p, pn = Y.date_level_test(vals, pos, 5)
mu = sum(vals) / 10
e = [x - mu for x in vals]
s0 = sum(x * x for x in e)
lag = sum(2 * (1 - (i - j) / 5) * e[i] * e[j] for i in range(10) for j in range(i) if i - j < 5)
eq(round(t, 6), round(mu / math.sqrt((s0 + lag) / 9 / 10), 6), "Bartlett の重みの手計算と一致")
eq(p > pn, True, "重なりの補正で p が大きくなる")

# ── ステータス: 前半と後半で向きが違えば confirmed にしない
days = [f"2020-{m:02d}-{d:02d}" for m in range(1, 13) for d in (6, 13, 20, 27)][:40]
ordd = {d: i * 10 for i, d in enumerate(days)}
obs = [(d, 1.0 + 0.1 * (i % 3), "backfill") for i, d in enumerate(days)]
r = Y.stat_record("high52_close", "all", 1, obs, ordd)
eq(r["status"], "confirmed", "40日すべてプラス → confirmed")
obs2 = [(d, (2.0 if i < 20 else -0.5) + 0.1 * (i % 3), "backfill") for i, d in enumerate(days)]
r2 = Y.stat_record("high52_close", "all", 1, obs2, ordd)
eq(r2["status"] != "confirmed", True, "後半の向きが逆 → confirmed にしない")
eq(r2["hypothesis_dir"], 1, "仮説の向き")

# ── live の印: 20件未満は live_ok にならない
obs3 = obs + [(days[0], 1.0, "live")] * 5
eq(Y.stat_record("high52_close", "all", 1, obs3, ordd)["live_ok"], False, "live 5件 → live_ok=False")

# ── 文面: 禁止語を含まない・件数・期間・窓が入る
rec = {"n": 312, "days": 118, "median": -1.8, "pos_rate": 39.0, "neg_rate": 61.0, "window": 20,
       "period": ["2021-11-19", "2026-11-17"], "median_vs_all": -0.7}
for t in list(Y.PHRASE) + ["thermo_stage_change"]:
    e = {"event_type": t, "code": "MKT" if t in ("thermo_stage_change", "gauge_stage_up") else "7203",
         "event_params": {"from": "NEUTRAL", "to": "BEARISH"}}
    txt = Y.make_text(e, rec)
    eq(Y.banned_in(txt), [], f"禁止語なし: {txt}")
    eq(all(s in txt for s in ("312回", "118日", "20営業日後", "過去5年")), True, f"件数・期間・窓: {txt}")
eq(Y.banned_in("信用買残が前回比30%以上増加"), [], "買残は可")
eq(Y.banned_in("空売り残高の報告"), [], "空売り残高（JPX の統計の名前）は可")
eq(Y.banned_in("空売りが増えた"), ["売り"], "空売り残高以外の「売り」は不可")
eq(Y.banned_in("買いが増えた"), ["買い"], "買いは不可")
eq(Y.make_text({"event_type": "volume_surge", "code": "7203"}, rec),
   "【予兆】7203 出来高が20日平均の3倍以上に。過去5年で同じ条件は312回（118日）。20営業日後の対TOPIXは中央値-1.8%"
   "（同じ日の全銘柄との差は中央値-0.7%）、マイナスだった割合61%。",
   "設計書6章の型＋全銘柄との差（統括 2026-11-18）")
eq("全銘柄との差" in Y.make_text({"event_type": "gauge_stage_up", "code": "MKT"}, rec), False, "市場全体には全銘柄との差を入れない")

# ── 全銘柄との差（vs_all）: 起点の日の全銘柄の平均を引いて検定。予兆は両方 confirmed かつ同じ向きだけ
base = {d: (-1.0, -1.5) for d in days}
obs4 = [(d, -1.2 + 0.05 * (i % 3), "backfill", d) for i, d in enumerate(days)]   # 対TOPIX は −、全銘柄との差は ほぼ −0.15
va = Y.vs_all(obs4, base, ordd, 1)
eq(va["base_median"], -1.5, "全銘柄の中央値")
eq(round(va["median_vs_all"], 2), -0.15, "全銘柄との差の中央値")
eq(va["vs_all_status"], "confirmed", "差が小さくても向きがそろえば confirmed（足切りは入れない）")
obs5 = [(d, -1.0 + (0.3 if i % 2 else -0.3), "backfill", d) for i, d in enumerate(days)]   # 全銘柄と同じ
eq(Y.vs_all(obs5, base, ordd, 1)["vs_all_status"] != "confirmed", True, "全銘柄と同じなら confirmed にならない")

# ── 温度計の段階は、起点の日（base_date の始値）より前に確定した温度で付ける（2026-12-07〜）
#    温度は翌朝8時に確定するので、寄り付き前に分かる出来事（起点＝その日の始値）はその日の温度を使えない
sbd = {"2026-01-05": "BULLISH", "2026-01-06": "PANIC", "2026-01-07": "BEARISH"}
eq(Y.stage_at({"date": "2026-01-06", "base_date": "2026-01-06"}, sbd), "BULLISH", "寄り付き前の出来事は前の営業日の温度")
eq(Y.stage_at({"date": "2026-01-06", "base_date": "2026-01-07"}, sbd), "PANIC", "引け後の出来事はその日の温度（翌朝に確定・起点は翌営業日の始値）")
eq(Y.stage_at({"date": "2026-01-06"}, sbd), "PANIC", "base_date が無い出来事は出来事の日の温度")
eq(Y.stage_at({"date": "2026-01-02", "base_date": "2026-01-05"}, sbd), None, "温度の記録より前は段階なし")
eq(Y.stage_at({"date": "2026-02-02", "base_date": "2026-02-02"}, sbd), None, "温度の記録が7日より古いときは段階なし")
eq(Y.band_keys({"date": "2026-01-06", "base_date": "2026-01-06", "event_type": "volume_surge"}, sbd),
   ["all", "regime:BULLISH"], "band_keys も同じ決め方")

# ── 仮説は検出関数の種類をすべて覆う（集計の前に書く約束）
import ledger2_detect as L        # noqa: E402
eq(sorted(set(L.TYPES) - set(Y.HYPOTHESES)), [], "仮説が無い種類")

# ── 記録の答えの「全銘柄との差」と、②の3種類の全件（moves）（2026-12-12）
class FakeAM(Y.AllMean):
    def __init__(self, baseline, raw):
        super().__init__(baseline, data=None)
        self.raw = raw

    def raw_mean(self, base_d, end_d):
        return self.raw.get((base_d, end_d))


am = FakeAM({20: {"2026-11-19": (0.5, None)}}, {("2026-11-20", "2026-12-18"): 1.0})
eq(am.vs_all(20, {"ret": -3.0, "raw_ret": -2.0, "end_date": "2026-12-17"}, "2026-11-19"), -3.5, "遡及の物差しにある日はその平均を引く")
eq(am.vs_all(20, {"ret": -3.0, "raw_ret": -2.0, "end_date": "2026-12-18"}, "2026-11-20"), -3.0, "無い日は data/bars の生の平均を生の値から引く")
eq(am.vs_all(20, {"ret": -3.0, "raw_ret": -2.0, "end_date": "2026-12-21"}, "2026-11-23"), None, "どちらも無ければ None")
eq(am.vs_all(20, {"ret": None, "raw_ret": None}, "2026-11-19"), None, "答えが無ければ None")


def mev(d, code, t, origin="live", **kw):
    return {"event_id": f"{d}_{code}_{t}", "date": d, "code": code, "event_type": t, "origin": origin,
            "base_date": L.next_bizday(d), **kw}


evs = [mev("2026-11-18", "1111", "stop_high", origin="backfill"),     # 前の営業日（遡及）
       mev("2026-11-19", "1111", "stop_high"),                        # → 2日続いた
       mev("2026-11-19", "1111", "gap_up"), mev("2026-11-19", "1111", "volume_surge"),   # ストップ高が先
       mev("2026-11-19", "2222", "stop_high"),                        # 1日目
       mev("2026-11-19", "3333", "stop_low"),
       mev("2026-11-19", "4444", "gap_up"), mev("2026-11-19", "4444", "volume_surge"),   # 窓＋出来高
       mev("2026-11-19", "5555", "gap_up"),                           # 窓だけ → 入らない
       mev("2026-11-19", "6666", "volume_surge"),                     # 出来高だけ → 入らない
       mev("2026-11-19", "7777", "stop_high", origin="backfill"),     # 遡及 → 入らない
       mev("2026-11-19", "8888", "stop_high", imported_from="x"),     # 取り込み → 入らない
       mev("2026-11-20", "2222", "stop_high")]                        # 前の営業日も → 2日続いた
evd = {e["event_id"]: e for e in evs}
eq([(d, c, k) for d, c, k, _ in Y.move_rows(evd)],
   [("2026-11-19", "1111", "stop_high2"), ("2026-11-19", "2222", "stop_high"), ("2026-11-19", "3333", "stop_low"),
    ("2026-11-19", "4444", "gapvol"), ("2026-11-20", "2222", "stop_high2")], "moves の種類と順")
sc = {("2026-11-19_2222_stop_high", 20): {"ret": -8.0, "raw_ret": -7.0, "status": "scored", "end_date": "2026-12-17"},
      ("2026-11-19_2222_stop_high", 1): {"ret": 2.0, "raw_ret": 2.5, "status": "open", "end_date": "2026-11-21"},
      ("2026-11-19_4444_gap_up", 20): {"ret": 1.0, "raw_ret": 2.0, "status": "scored", "end_date": "2026-12-17"}}
am2 = FakeAM({20: {"2026-11-20": (0.5, None)}}, {})
mv, summ = Y.build_moves(evd, sc, {"2026-11-19_3333_stop_low": "上場廃止"}, {"2222": "テスト"}, am2)
m2 = [x for x in mv if x["code"] == "2222" and x["date"] == "2026-11-19"][0]
eq(m2["name"], "テスト", "銘柄名")
eq(m2["result"]["20"], {"ret": -8.0, "end_date": "2026-12-17", "vs_all": -8.5}, "20営業日の答え（ret と vs_all）")
eq(m2["result"]["1"]["vs_all"], None, "物差しの無い窓は vs_all=None（ret は出す）")
eq([x.get("invalid") for x in mv if x["code"] == "3333"], ["上場廃止"], "答えを出せなかった理由")
eq(summ["stop_high"], {"label": "ストップ高", "n": 1, "answered": 1, "weaker_vs_all": 1, "stronger_vs_all": 0, "invalid": 0},
   "種類ごとの件数（ストップ高）")
eq(summ["gapvol"]["stronger_vs_all"], 1, "種類ごとの件数（窓＋出来高）")
eq(summ["stop_high2"]["n"], 2, "2日続いた")
for k, ja, _ in Y.MOVE_KINDS:
    eq(Y.banned_in(ja), [], f"種類名に禁止語なし: {ja}")

# ── 5年の集計の回数（2026-12-15）: 上・下・同じの和が件数と合い、割合と回数が合う
vals = [1.0, -2.0, 0.0, 3.0, -1.0, 2.5, -0.5]
obs6 = [(d, v, "backfill") for d, v in zip(days, vals)]
r6 = Y.stat_record("stop_high", "all", 1, obs6, ordd)
eq((r6["pos_n"], r6["neg_n"]), (3, 3), "対TOPIX のプラス・マイナスの回数")
eq(r6["pos_n"] + r6["neg_n"] + sum(1 for v in vals if v == 0), r6["n"], "プラス＋マイナス＋0 ＝ n")
eq(round(r6["pos_n"] / r6["n"] * 100, 1), r6["pos_rate"], "pos_rate と pos_n が合う")
eq(round(r6["neg_n"] / r6["n"] * 100, 1), r6["neg_rate"], "neg_rate と neg_n が合う")
base6 = {d: (0.5, None) for d in days[:6]}                       # 最後の日は物差しなし → vs_all_n は n より少ない
va6 = Y.vs_all([(d, v, "backfill", d) for d, v in zip(days, vals)], base6, ordd, 1)
eq((va6["vs_all_up"], va6["vs_all_down"], va6["vs_all_even"], va6["vs_all_n"]), (3, 3, 0, 6), "全銘柄より上・下・同じの回数")
eq(va6["vs_all_up"] + va6["vs_all_down"] + va6["vs_all_even"], va6["vs_all_n"], "上＋下＋同じ ＝ vs_all_n")
eq(round(va6["vs_all_up"] / va6["vs_all_n"] * 100, 1), va6["pos_rate_vs_all"], "pos_rate_vs_all と vs_all_up が合う")
eq(round(va6["vs_all_down"] / va6["vs_all_n"] * 100, 1), va6["neg_rate_vs_all"], "neg_rate_vs_all と vs_all_down が合う")
va7 = Y.vs_all([(days[0], 0.5, "backfill", days[0]), (days[1], 0.6, "backfill", days[1])], base6, ordd, 1)
eq(va7["vs_all_even"], 1, "全銘柄と同じだった回は even に数える")

# ── 5年の集計に足す組み合わせの種類（stop_high2・gapvol）: moves と同じ見つけ方を、遡及も含めた全部の出来事に当てる
ev2, sc2 = Y.derived_events(evd, sc)
eq(sorted(ev2), ["2026-11-19_1111_stop_high#stop_high2", "2026-11-19_4444_gap_up#gapvol",
                 "2026-11-20_2222_stop_high#stop_high2"], "組み合わせの出来事（ストップ高が先・窓だけ/出来高だけは入らない）")
eq(ev2["2026-11-19_4444_gap_up#gapvol"]["event_type"], "gapvol", "種類")
eq(ev2["2026-11-19_4444_gap_up#gapvol"]["base_date"], evd["2026-11-19_4444_gap_up"]["base_date"], "起点は元の出来事と同じ")
eq(sc2, {("2026-11-19_4444_gap_up#gapvol", 20): sc[("2026-11-19_4444_gap_up", 20)]}, "答えは元の出来事の答え")
eq("2026-11-19_4444_gap_up#gapvol" in evd, False, "元の dict は変えない")
bf = [mev("2026-11-18", "9999", "stop_high", origin="backfill"), mev("2026-11-19", "9999", "stop_high", origin="backfill"),
      mev("2026-11-19", "9998", "gap_up", origin="backfill"), mev("2026-11-19", "9998", "volume_surge", origin="backfill")]
ev3, _ = Y.derived_events({e["event_id"]: e for e in bf}, {})
eq(sorted(e["event_type"] for e in ev3.values()), ["gapvol", "stop_high2"], "遡及の出来事も数える（当日記録の moves とちがう）")
recs = Y.build_stats({**evd, **ev2}, {**sc, **sc2}, {}, {20: {"2026-11-20": (0.5, None)}})
rg = [r for r in recs if r["event_type"] == "gapvol" and r["band"] == "all" and r["window"] == 20][0]
eq((rg["n"], rg["vs_all_n"], rg["vs_all_up"], rg["label"]), (1, 1, 1, "窓を開けて高く寄り付き＋出来高の急増"), "組み合わせの統計の行")
for t in Y.DERIVED_TYPES:
    eq(Y.banned_in(Y.label_of(t)), [], f"組み合わせの名前に禁止語なし: {t}")

print("NG", NG) if NG else print("OK")
sys.exit(1 if NG else 0)
