# -*- coding: utf-8 -*-
"""テクニカル指標26種の検証結果を MCP が返せる JSON にする（書籍21・2026-12-20 から再点検の判定）。

■ 何に使うか
「RSI は日本株でどうだったか」「MACD はどうか」に、**教科書どおりに売買したら
どうなったか**で答えるための元データ。
`docs/indicator_verdict.json` → MCP の `get_indicator_verdict`。

■ 判定と数字の出どころは1か所
  株式投資開発/physics_dex_recheck_2026-10/results_v2/results.json（再点検の結果。読むだけ）
判定と数字はすべてここから機械的に作る。手で打たない。
物差しの決まりは 株関係全体の統括/検証の物差し_統括決定_2026-10-21.md。

  ① ランダムに買った場合との差   … results.json の「ランダム比_差%」「ランダム比_p」
  ② 同じ日の全銘柄平均との差     … 「同日平均比_差%_日付平均」「同日平均比_p」
     （差は日付平均。検定の単位と同じ）
  各出口で、差の向きと p<0.05 から符号を組み直し、results.json の「符号」と照合する。
  符号から記号（◎○▲△×）を組み直し、「判定v2」と照合する。
  総合の判定は出口A・Bの弱い方（「判定v2_総合_両出口の弱い方」と照合）。

■ サイトと同じ決まりで作る
ruletrade.jp のテクニカル検証ページ（ruletrade-site の _tools/technical_source.py・
build_technical.py → assets/data/technical.json）と、読む欄・記号・言葉・根拠の文を
そろえている。**MCP の判定と数字がサイトと食い違わないこと**を
`verify_indicator_verdict.py` が technical.json と1つずつ突き合わせて確かめる。

■ 出すもの・出さないもの（サイトの公開の線と同じ）
  出す   … 指標名・分類・総合の判定（記号）・出口A・Bそれぞれの記号・
           出口Aの売買の数・勝率（参考値）・2つの物差しの差・判定の根拠の文
  出さない … 出口Bの数字・相場環境別や時期別の成績・p値・順位・
           書籍本文の判定と一言・銘柄名・銘柄コード・価格系列

★書籍の原稿から読むのは「検証の方法」だけ★（期間・対象）。
原稿の判定・一言・スコアカードの数字は旧いので読まない。

    python mcp/tools/build_indicator_verdict.py
"""
from __future__ import annotations

import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from legal_check import assert_clean  # noqa: E402

RECHECK = os.path.join(r"D:\マイドキュメント\Claude\Projects\株式投資開発",
                       "physics_dex_recheck_2026-10")
RESULTS = os.path.join(RECHECK, "results_v2", "results.json")
# 検証エンジンの条件（売り方の日数・幅・コスト）。読むだけ
ENGINE_CONFIG = os.path.join(RECHECK, "physics_dex", "config.py")
BOOK = os.path.join(r"C:\Users\kawamura takeshi\書籍販売",
                    "21_本当に使えるテクニカル指標", "結合原稿_第3稿.md")
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "docs", "indicator_verdict.json")

# 判定を改めた日（サイトの technical.json の meta.revised と同じ）
REVISED = "2026-12-20"

# 記号の並び（強い順）。総合は出口A・Bの弱い方
MARKS = ("◎", "○", "▲", "△", "×")
ALPHA = 0.05

# 記号の名前（サイトの build_technical.py の LABEL と同じ）
LABEL = {"◎": "両方の物差しで差あり", "○": "片方の物差しでだけ差あり", "▲": "後半5年だけ差あり",
         "△": "差は確かめられず", "×": "教科書と逆向きの差"}
CAUTION = "片方の物差しでだけ残る差は、指標が銘柄を選ぶ力ではなく、相場全体の動きを拾っている可能性があります。"
NAME_R = "ランダムに買った場合"
NAME_S = "同じ日の全銘柄平均"

# 英語での問い合わせに応えるための別名。指標名は英語で聞かれることが多い
ALIASES = {
    "SMA25クロス": ["sma", "移動平均", "ゴールデンクロス", "moving average cross"],
    "EMA25クロス": ["ema", "指数移動平均", "exponential moving average"],
    "MACD": ["macd", "マックディー"],
    "一目均衡表(雲上抜け)": ["一目", "雲", "ichimoku", "kumo"],
    "パラボリックSAR": ["パラボリック", "sar", "parabolic"],
    "ADX/DMI": ["adx", "dmi", "方向性指数"],
    "エンベロープ": ["envelope", "包絡線"],
    "グランビル第1法則": ["グランビル", "granville"],
    "RSI": ["rsi", "相対力指数", "relative strength index"],
    "ストキャスティクス": ["ストキャス", "stochastic", "stochastics"],
    "RCI": ["rci", "順位相関"],
    "CCI": ["cci", "commodity channel index"],
    "ウィリアムズ%R": ["ウィリアムズ", "williams", "%r"],
    "モメンタム": ["momentum"],
    "移動平均乖離率": ["乖離率", "乖離", "deviation", "disparity"],
    "ボリンジャー-2σ": ["ボリンジャー", "bollinger", "2シグマ", "bollinger bands"],
    "ATRブレイク": ["atr", "average true range", "ブレイク"],
    "ケルトナーチャネル": ["ケルトナー", "keltner"],
    "ドンチャン20日高値": ["ドンチャン", "donchian", "20日高値"],
    "HVスクイーズ": ["hv", "スクイーズ", "squeeze", "historical volatility"],
    "出来高急増": ["出来高", "volume spike", "volume surge"],
    "OBV": ["obv", "on balance volume"],
    "移動VWAP": ["vwap", "出来高加重"],
    "MFI": ["mfi", "money flow index"],
    "価格帯別出来高POC": ["poc", "価格帯別出来高", "volume profile"],
    "A/Dライン": ["a/d", "adライン", "accumulation distribution"],
}


# ------------------------------------------------------------------ results.json を読む
def sign(diff, p):
    """差の向き。有意（p<0.05）でなければ 0。"""
    if p >= ALPHA:
        return 0
    return 1 if diff > 0 else -1


def judge(sg):
    """results.json の rule の文のとおりに、符号から記号を組み直す。"""
    r, s, r2, s2 = sg["ランダム"], sg["同日"], sg["後半ランダム"], sg["後半同日"]
    if -1 in (r, s):
        return "×"
    if r == 1 and s == 1:
        return "◎"
    if 1 in (r, s):
        return "○"
    if 1 in (r2, s2):
        return "▲"
    return "△"


def load_results():
    s = json.load(io.open(RESULTS, encoding="utf-8"))
    # 判定の決まりが、この道具の想定と同じかを先に確かめる（決まりが変わったら止める）
    for t in ("ランダム比", "同日全銘柄平均比", "p<0.05", "◎", "片方 ○", "逆向きに有意 → ×",
              "後半(2021〜25)", "▲", "△", "総合=出口A・Bの弱い方"):
        assert t in s["rule"], "results.json の判定の決まりに「%s」が無い（決まりが変わった？）" % t
    return s


def load_items(s):
    inds = s["indicators"]
    assert len(inds) == 26, "results.json の指標が26ではない: %d" % len(inds)
    out = []
    for n, d in enumerate(inds, 1):
        o = {"order": n, "name": d["指標"], "category": d["カテゴリ"]}
        for ex in ("A", "B"):
            e = d[ex]
            sg = {"ランダム": sign(e["ランダム比_差%"], e["ランダム比_p"]),
                  "同日": sign(e["同日平均比_差%_日付平均"], e["同日平均比_p"]),
                  "後半ランダム": sign(e["後半_ランダム比_差%"], e["後半_ランダム比_p"]),
                  "後半同日": sign(e["後半_同日平均比_差%_日付平均"], e["後半_同日平均比_p"])}
            assert sg == e["符号"], "%s 出口%s: 差と p から組んだ符号が results.json と違う %s / %s" % (
                o["name"], ex, sg, e["符号"])
            assert judge(sg) == e["判定v2"], "%s 出口%s: 符号から組んだ判定 %s が results.json の %s と違う" % (
                o["name"], ex, judge(sg), e["判定v2"])
            o["judge_" + ex.lower()] = e["判定v2"]
            o["sign_" + ex.lower()] = sg
        weak = max(o["judge_a"], o["judge_b"], key=MARKS.index)
        assert weak == d["判定v2_総合_両出口の弱い方"], "%s: 総合の判定が出口A・Bの弱い方と違う" % o["name"]
        o["mark"] = weak
        a = d["A"]
        o["trades_a"] = int(a["n"])
        o["winrate_a"] = float(a["勝率%"])
        o["diff_random_a"] = float(a["ランダム比_差%"])
        o["diff_sameday_a"] = float(a["同日平均比_差%_日付平均"])
        out.append(o)
    return out


def method_facts(s):
    """比べ方の説明の材料（results.json の data・control_random・rule）。"""
    m = re.search(r"休場日の行 ([\d,]+)・前日コピー ([\d,]+) を削除。(\d+)銘柄", s["data"])
    assert m, "results.json の data から、除いた行の数を読めない: %s" % s["data"]
    m2 = re.search(r"s=0\.\.(\d+)", s["control_random"])
    assert m2, "results.json の control_random から回数を読めない"
    m3 = re.search(r"日次(\d+)%で買い", s["control_random"])
    assert m3, "results.json の control_random から買う割合を読めない"
    for t in ("銘柄ごとに別の種", "重複禁止", "30回を合わせた全トレードの平均"):
        assert t in s["control_random"], "control_random に「%s」が無い" % t
    for t in ("その日に入った場合の全銘柄平均損益", "同じ出口規則・同じコスト", "重複禁止は掛けない",
              "日付で平均", "日付を単位に1標本 t"):
        assert t in s["control_sameday"], "control_sameday に「%s」が無い" % t
    m5 = re.search(r"後半\((\d{4})〜(\d{2})\)", s["rule"])
    assert m5, "rule から後半の年を読めない"
    return {"fake_rows": int(m.group(1).replace(",", "")), "copy_rows": int(m.group(2).replace(",", "")),
            "n_stocks": int(m.group(3)), "random_runs": int(m2.group(1)) + 1,
            "random_pct": int(m3.group(1)),
            "late_from": int(m5.group(1)), "late_to": 2000 + int(m5.group(2))}


def engine_exits():
    """出口A・Bの決まり（検証エンジンの config.py）。読むだけ。"""
    s = io.open(ENGINE_CONFIG, encoding="utf-8").read()

    def num(k):
        m = re.search(r"^%s\s*=\s*([\d.]+)" % k, s, flags=re.M)
        assert m, "config.py に %s が無い" % k
        return float(m.group(1))
    return {"hold_a": int(num("EXIT_A_HOLDING_DAYS")),
            "trail_b_pct": int(round(num("EXIT_B_TRAIL_PCT") * 100)),
            "max_b": int(num("EXIT_B_MAX_HOLDING_DAYS")),
            "cost_pct": num("ROUND_TRIP_COST") * 100}


def book_conditions():
    """原稿の「検証条件の一覧」から、期間・対象・買いの決まり・コスト（方法の説明だけ）。
    ★「比較基準」の行は使わない★ 作り直す前の基準の説明だから。"""
    lines = io.open(BOOK, encoding="utf-8").read().splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith("## 検証条件の一覧"))
    out = {}
    for l in lines[i + 1:]:
        if l.startswith("## "):
            break
        m = re.match(r"\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*$", l)
        if m and m.group(1) != "項目" and not m.group(1).startswith("---"):
            out[m.group(1)] = m.group(2)
    for k in ("検証期間", "対象銘柄", "買いのルール", "売買コスト"):
        assert k in out, "原稿の検証条件に「%s」が無い" % k
    return out


# ------------------------------------------------------------------ 言葉（サイトと同じ）
def meaning(mark, mt):
    return {"◎": "2つの物差しの両方で、教科書の向きに差があった",
            "○": "片方の物差しでだけ、教科書の向きに差があった（相場全体の動きを拾っている可能性がある）",
            "▲": "10年通しでは差がなく、後半の5年（%d〜%d年）だけ差があった" % (mt["late_from"], mt["late_to"]),
            "△": "どちらの物差しでも、差は確かめられなかった",
            "×": "教科書と逆の向きに差があった"}[mark]


def describe(sg):
    """出口1つ分の、2つの物差しの結果を文にする（10年通し。差がなければ後半の5年も見る）。"""
    r, s = sg["ランダム"], sg["同日"]
    up = [n for n, v in ((NAME_R, r), (NAME_S, s)) if v == 1]
    down = [n for n, v in ((NAME_R, r), (NAME_S, s)) if v == -1]
    zero = [n for n, v in ((NAME_R, r), (NAME_S, s)) if v == 0]
    if len(up) == 2:
        return "%s・%sのどちらと比べても、上回る差がありました" % (NAME_R, NAME_S)
    if len(down) == 2:
        return "%s・%sのどちらと比べても、下回る差がありました" % (NAME_R, NAME_S)
    if up and down:
        return "%sは上回りましたが、%sは下回る差がありました" % (up[0], down[0])
    if up:
        return "%sは上回りましたが、%sとの差は確かめられませんでした" % (up[0], zero[0])
    if down:
        return "%sを下回る差がありました（%sとの差は確かめられませんでした）" % (down[0], zero[0])
    if 1 in (sg["後半ランダム"], sg["後半同日"]):
        return "10年通しでは、どちらの物差しでも差は確かめられず、後半の5年だけ上回る差がありました"
    return "どちらの物差しでも、差は確かめられませんでした"


def reason(d, ex):
    a = "出口A（買ってから%d営業日後に売る）では、%s。" % (ex["hold_a"], describe(d["sign_a"]))
    exit_b = "出口B：買ってからの高値から%d%%下がったら売る" % ex["trail_b_pct"]
    if d["judge_b"] == d["judge_a"]:
        b = "売り方をもう1通り（%s）試しても、判定は同じ%sでした。" % (exit_b, d["judge_b"])
    else:
        b = ("売り方をもう1通り（%s）試した判定は%s（%s）で、総合の判定は、2つのうち弱い方の%sにしています。"
             % (exit_b, d["judge_b"], LABEL[d["judge_b"]], d["mark"]))
    out = [a, b]
    if "○" in (d["mark"], d["judge_a"]):
        out.append(CAUTION)
    return out


# ------------------------------------------------------------------ 組み立て
def build_item(d, ex):
    return {
        "order": d["order"],
        "indicator": d["name"],
        "category": d["category"],
        "aliases": ALIASES.get(d["name"], []),
        # 総合の判定（出口A・Bの弱い方）
        "verdict": d["mark"],
        "verdict_label": LABEL[d["mark"]],
        "exit_a": {
            "rule": "買ってから%d営業日後に売る" % ex["hold_a"],
            "verdict": d["judge_a"],
            "trades": d["trades_a"],
            # 勝率は参考値（判定には使っていない）
            "win_rate_pct": d["winrate_a"],
            "diff_vs_random_pct": d["diff_random_a"],
            "diff_vs_sameday_pct": d["diff_sameday_a"],
        },
        # 出口Bは記号だけ。数字はサイトでも出していない
        "exit_b": {
            "rule": "買ってからの高値から%d%%下がったら売る（最長%d営業日）" % (ex["trail_b_pct"], ex["max_b"]),
            "verdict": d["judge_b"],
        },
        "reason": reason(d, ex),
    }


def main():
    for p in (RESULTS, ENGINE_CONFIG, BOOK):
        if not os.path.exists(p):
            print("元データが見つかりません: %s" % p, file=sys.stderr)
            return 1
    s = load_results()
    data = load_items(s)
    mt = method_facts(s)
    ex = engine_exits()
    cd = book_conditions()

    m = re.search(r"\((\d+)年間\)", cd["検証期間"])
    assert m, "検証期間から年数を読めない: %s" % cd["検証期間"]
    years = int(m.group(1))
    m = re.match(r"(.+?)構成銘柄\((\d+)銘柄が有効\)", cd["対象銘柄"])
    assert m, "対象銘柄の書き方が想定と違う: %s" % cd["対象銘柄"]
    universe, n_stocks = m.group(1), int(m.group(2))
    assert n_stocks == mt["n_stocks"], "原稿の銘柄数 %d と results.json の %d が違う" % (n_stocks, mt["n_stocks"])
    m = re.search(r"往復([\d.]+)%", cd["売買コスト"])
    assert m and float(m.group(1)) == round(ex["cost_pct"], 6), "コストが原稿とエンジンでそろわない"
    m = re.match(r"(\d{4})年\d+月〜(\d{4})年\d+月", cd["検証期間"])
    assert m and int(m.group(2)) == mt["late_to"] and mt["late_to"] - mt["late_from"] + 1 == years // 2, \
        "後半の5年が検証期間と合わない"

    items = [build_item(d, ex) for d in data]
    counts = {k: 0 for k in MARKS}
    for it in items:
        counts[it["verdict"]] += 1
    assert sum(counts.values()) == 26
    counts_text = "・".join("%s%d" % (k, counts[k]) for k in MARKS)

    # 結論の1行。数は counts から作る（手で書かない）
    headline = ("テクニカル指標26種を、教科書どおりの買い方で%s（有効%d銘柄）・%d年の売買として検証し、"
                "2つの物差しで判定した結果は %s。"
                % (universe, n_stocks, years, counts_text))
    if counts["◎"] == 0:
        headline += "両方の物差しで教科書の向きに差があった指標は1つも無かった。"

    doc = {
        "schema": "indicator_verdict/2",
        # ★判定を改めた知らせ★ 旧い判定を覚えている相手が食い違いに気づけるように
        "revision_notice": {
            "date": REVISED,
            "message": ("判定を改めました（2026年10月の再点検。%s 反映）。"
                        "比べる相手を2つ（%s・%s）にして測り直し、記号 %s で判定しています。"
                        "以前この道具が返していた判定と、書籍21の本文の判定とは違います。"
                        % (REVISED, NAME_R, NAME_S, "".join(MARKS))),
        },
        "source_book": "テクニカル指標の検証（書籍21）",
        "book_note": "本の中の旧い判定は、この再点検で変わりました。本は訂正版を準備中です。",
        "source_file": "株式投資開発/physics_dex_recheck_2026-10/results_v2/results.json",
        "source_generated": s["generated"],
        "universe": "%s（有効%d銘柄）" % (universe, n_stocks),
        "period": cd["検証期間"],
        "method": {
            "entry": cd["買いのルール"],
            "exit_a": "買ってから%d営業日後に売る" % ex["hold_a"],
            "exit_b": "買ってからの高値から%d%%下がったら売る（最長%d営業日）" % (ex["trail_b_pct"], ex["max_b"]),
            "cost": cd["売買コスト"],
            "comparisons": [
                "①%s：銘柄ごとに別の乱数で、毎営業日%d%%の確率で買う売買を%d回くり返し、その全売買の平均と比べた"
                "（売り方・コスト・同じ銘柄を重ねて持たない決まりは、シグナルの売買と同じ）"
                % (NAME_R, mt["random_pct"], mt["random_runs"]),
                "②%s：シグナルで買った日に、全銘柄を同じ売り方・同じコストで買った場合の平均損益"
                "（重ねて持たない決まりは掛けない）。売買ごとに差をとって日付ごとに平均し、日付を単位に検定した"
                % NAME_S,
            ],
            "judging": ("①②のそれぞれで、差が統計的に有意か（p<0.05）を確かめて記号を決めた。"
                        "総合の判定は、出口A・Bの2つのうち弱い方"),
            "data_cleaning": ("価格データから、休場日の偽の行%s行と、前日の値をそのまま写した行%s行を除いて検証した"
                              % (format(mt["fake_rows"], ","), format(mt["copy_rows"], ","))),
            "survivorship": ("対象は、データを取った時点の%s構成銘柄。その銘柄で過去%d年をさかのぼっているので、"
                             "途中で上場廃止になった銘柄や指数から外れた銘柄は入っていない（生存者の偏り）"
                             % (universe, years)),
            "units": "差は1回の売買あたりの%（往復コスト控除後）",
        },
        "verdict_values": {k: {"label": LABEL[k], "meaning": meaning(k, mt)} for k in MARKS},
        "headline": headline,
        "summary": {
            "indicators_tested": len(items),
            "by_verdict": counts,
        },
        "key_finding": CAUTION,
        "not_included": ("銘柄名・銘柄コード・価格系列、出口Bの数字、相場環境別・時期別の成績、p値は含まない。"
                         "返すのは指標ごとの判定（記号）と、出口Aの売買の数・勝率（参考値）・2つの物差しの差、"
                         "判定の根拠の文だけ。"),
        "items": items,
        "disclaimer":
            "過去の値動きへの当てはめであり、将来の値動きを示すものではありません。"
            "特定の銘柄や売買を勧めるものでもありません。"
            "判定は上の物差しに対するもので、指標そのものの優劣を決めるものではありません。",
    }

    # ★旧い判定の語を残さない★（使える／条件付き／捨てろ）
    blob = json.dumps(doc, ensure_ascii=False)
    for w in ("使える", "条件付き", "捨てろ", "usable", "conditional"):
        assert w not in blob, "旧い判定の語「%s」が JSON に残っている" % w

    # ★書き出す前に止める★ 伏せ字は最後の砦であって、そこに頼らない
    assert_clean(doc)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with io.open(OUT, "w", encoding="utf-8") as fp:
        json.dump(doc, fp, ensure_ascii=False, indent=1)

    size = os.path.getsize(OUT)
    print("→ %s" % OUT)
    print("   指標 %d 種 / %s バイト（1ツール50KB の上限に対して %.0f%%）"
          % (len(items), format(size, ","), size / 51200 * 100))
    print("   判定 %s" % counts_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
