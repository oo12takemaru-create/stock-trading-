# -*- coding: utf-8 -*-
"""酒田五法12本の検証結果を MCP が返せる JSON にする（書籍32）。

■ 何に使うか
「三尊天井が出たら売りか」「赤三兵は買いか」に、**検証した結果**で答えるための
元データ。`docs/candlestick_verdict.json` → MCP の `get_candlestick_verdict`。

■ ★測り直し中（2026-12-20）★
書籍の担当が、検証コードに**先読み**を見つけた。山と谷を決めるのに、形の成立日より
先の値を使っていた。当たるのは、山と谷の検出（`_peaks` / `_troughs`）を使う形だけ。
  - 検出コード: 株式投資開発/sakata_recheck_2026-10/code/detectors_sakata.py
    `_triple_top` / `_triple_bottom` が `_peaks` / `_troughs` を呼び、
    その中の `find_peaks_simple`（common.py）が、ある日を山と決めるのに
    翌日の値と、右側で「より高い点に出会うまで」の値を使う。
  - どの形がそれを使うかは、このスクリプトが検出コードを読んで決める
    （`peak_trough_rule_ids`）。手で並べない。
取り下げた形は**数字を1つも返さない**。`verdict: "under_recheck"` と取り下げの理由だけ。
ほかの形の数字は残すが、比べ方の見直しで判定が変わる見込みであることを
`recheck_notice` で知らせる。新しい表ができたら、元の JSON ごと差し替える。

■ verdict
  not_adopted   … 採用基準を満たさなかった（数字は測り直し前のもの）
  under_recheck … 数字を取り下げて測り直している形

`adopted` は使わない。元データに1本も無いため。

■ 出すもの・出さないもの（法務の線）
  出す   … 形の名前・方向の分類・統計（取引回数・勝率・PF・平均超過・p値・
           負け年・感応度・5基準のどれで落ちたか）・不採用理由・期間・出所
           （取り下げた形は名前・方向・取り下げの理由だけ）
  出さない … 銘柄名・銘柄コード・個別銘柄の値動き・価格系列
           **行動の指示**（「買え」「買うな」「売れ」の類）
           形ごとの強い言い切り（「教えと逆」「正反対」の類）

★本32の元の JSON（書籍のフォルダ）は書き換えない★ 読むだけ。

    python mcp/tools/build_candlestick_verdict.py
"""
from __future__ import annotations

import ast
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from legal_check import assert_clean  # noqa: E402

BOOK_DIR = os.path.join(r"C:\Users\kawamura takeshi\書籍販売", "32_本間宗久_酒田五法", "検証")
SRC = os.path.join(BOOK_DIR, "ruletrade_sakata_rules.json")
# 元 JSON を作ったスクリプト（型の名前 → rule_id の対応を読む）
MAKE_MCP = os.path.join(BOOK_DIR, "コード", "make_mcp_json.py")
# 検出コード（山と谷を使う形を決めるために読む）
DETECTORS = os.path.join(r"D:\マイドキュメント\Claude\Projects\株式投資開発",
                         "sakata_recheck_2026-10", "code", "detectors_sakata.py")
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "docs", "candlestick_verdict.json")

RECHECK_DATE = "2026-12-20"
RECHECK_REASON = (
    "山と谷の検出に、形の成立日より先の値を使っていたことが分かったため、数字を取り下げた"
    "（%s）。測り直しの結果が出たら差し替える。" % RECHECK_DATE)

# 山谷の検出を使う関数（検出コードを読んで確かめる。違ったら止める）
PEAK_FUNCS = {"_peaks", "_troughs"}

# 数字を残す形の文に、形ごとの強い言い切りが入っていたら止める
STRONG_WORDS = ["教えと逆", "逆さま", "正反対", "負ける", "効く", "効かない", "通説",
                "別枠", "すべてで符号", "符号が変わらなかった"]

# 形の別名。エージェントは日本語でも英語でも聞いてくる
ALIASES = {
    "sakata_sanzan": ["三山", "さんざん", "triple top", "sanzan"],
    "sakata_sanzon": ["三尊", "三尊天井", "ヘッドアンドショルダー",
                      "head and shoulders", "head-and-shoulders top", "sanzon"],
    "sakata_sankawa_triple_bottom": ["三川", "トリプルボトム", "三尊底",
                                     "triple bottom", "sankawa"],
    "sakata_gyaku_sanzon": ["逆三尊", "ぎゃくさんぞん", "逆ヘッドアンドショルダー",
                            "inverse head and shoulders",
                            "inverted head and shoulders", "gyaku sanzon"],
    "sakata_morning_star": ["明けの明星", "あけのみょうじょう", "三川明けの明星",
                            "morning star"],
    "sakata_evening_star": ["宵の明星", "よいのみょうじょう", "三川宵の明星",
                            "evening star"],
    "sakata_sanku_tatakikomi": ["三空叩き込み", "三空", "さんくうたたきこみ",
                                "three gaps down", "sanku"],
    "sakata_sanku_fumiage": ["三空踏み上げ", "三空", "さんくうふみあげ",
                             "three gaps up", "sanku"],
    "sakata_aka_sanpei": ["赤三兵", "あかさんぺい", "three white soldiers"],
    "sakata_kuro_sanpei": ["黒三兵", "三羽烏", "さんばがらす", "くろさんぺい",
                           "three black crows"],
    "sakata_age_sanpo": ["上げ三法", "あげさんぽう", "rising three methods"],
    "sakata_sage_sanpo": ["下げ三法", "さげさんぽう", "falling three methods"],
}

DIRECTION_LABEL = {"buy": "買い方向の形として検証", "sell": "売り方向の形として検証"}


def peak_trough_rule_ids():
    """検出コードを読み、山と谷の検出を使う形の rule_id を返す。

    1. detectors_sakata.py の関数のうち、`_peaks` / `_troughs` を呼ぶものを ast で探す
    2. 登録の表 `("sanzan", _triple_top, -1, False, "三山")` から、その関数を使う型の名前を取る
    3. make_mcp_json.py の RULE_ID で、型の名前 → rule_id に直す
    """
    src = io.open(DETECTORS, encoding="utf-8-sig").read()
    tree = ast.parse(src)
    users = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name not in PEAK_FUNCS:
            called = {n.func.id for n in ast.walk(node)
                      if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
            if called & PEAK_FUNCS:
                users.add(node.name)
    assert users, "detectors_sakata.py に山谷の検出を使う関数が見つからない（形が変わった？）"
    # 山谷の検出そのものが find_peaks_simple であること（先読みの出どころ）
    for fn in PEAK_FUNCS:
        body = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == fn)
        assert "find_peaks_simple" in ast.unparse(body), "%s が find_peaks_simple を使っていない" % fn

    reg = re.findall(r'\(\s*"(\w+)",\s*(_\w+),\s*[-+]?\d+,\s*(?:True|False),\s*"([^"]+)"\)', src)
    assert reg, "detectors_sakata.py の登録の表を読めない"
    fams = sorted({fam for _, fn, fam in reg if fn in users})
    others = sorted({fam for _, fn, fam in reg if fn not in users})
    assert not others, "山谷の表に、山谷を使わない関数の型が混ざっている: %s" % others

    mk = io.open(MAKE_MCP, encoding="utf-8-sig").read()
    m = re.search(r"^RULE_ID\s*=\s*(\{.*?\})", mk, re.S | re.M)
    assert m, "make_mcp_json.py の RULE_ID を読めない"
    rule_id = ast.literal_eval(m.group(1))
    missing = [f for f in fams if f not in rule_id]
    assert not missing, "RULE_ID に無い型: %s" % missing
    return sorted(rule_id[f] for f in fams), sorted(users)


def pct(x, nd=2):
    """比率（0.4886）を %（48.86）に。"""
    return None if x is None else round(x * 100, nd)


def failed(checks):
    """5基準のうち落ちたものの名前。なぜ不採用かはここに出る。"""
    return [k for k, v in checks.items() if not v]


def stat_block(s):
    return {
        "hold_days": s["hold_days"],
        "trades": s["trades"],
        "win_rate_pct": pct(s["win_rate"]),
        "pf": s["pf"],
        "mean_excess_pct": s["mean_excess_pct"],
        "p_value": s["p_value"],
        "losing_years": s["losing_years"],
        "years": s["years"],
        # 「規定値を少しずらしても符号が変わらなかった回数 / 試した回数」
        "sensitivity_same_sign": s["sensitivity_same_sign"],
        "checks": s["checks"],
        "checks_passed": s["passed"],
        "checks_failed": failed(s["checks"]),
    }


def build_withdrawn(r):
    """取り下げた形。★数字を1つも入れない★ 名前・方向・取り下げの理由だけ。"""
    return {
        "pattern_id": r["rule_id"],
        "name": r["name"],
        "aliases": ALIASES.get(r["rule_id"], []),
        "direction": r["direction"],
        "direction_note": DIRECTION_LABEL.get(r["direction"], ""),
        "verdict": "under_recheck",
        "status": "under_recheck",
        "recheck_reason": RECHECK_REASON,
        # ↓ 2つは、この版より前のサーバー（デプロイ前）が読む欄。
        #   旧いサーバーは一覧で primary の中身を読むので、空の箱を置いて落ちないようにする。
        #   旧いサーバーは rejection_reason をそのまま返すので、取り下げの理由を入れる。
        "primary": {},
        "rejection_reason": RECHECK_REASON,
    }


def build_pattern(r):
    s = r["stats"]
    reason = r["rejection_reason"]
    p = {
        "pattern_id": r["rule_id"],
        "name": r["name"],
        "aliases": ALIASES.get(r["rule_id"], []),
        "direction": r["direction"],
        "direction_note": DIRECTION_LABEL.get(r["direction"], ""),
        "verdict": "not_adopted",
        "universe": r["universe"],
        "period": r["period"],
        "entry": r["entry"],
        "exit": r["exit"],
        "params_tested": r["params"],
        "primary": stat_block(s),
        "by_horizon": [stat_block(r["stats_by_horizon"][k])
                       for k in sorted(r["stats_by_horizon"], key=int)],
        "regime": {
            "above_75ma": r["regime"]["above_75ma"],
            "below_75ma": r["regime"]["below_75ma"],
            "note": "75日移動平均より上／下で分けた場合の平均超過収益",
        },
        "rejection_reason": reason,
    }
    notes = r.get("notes") or {}
    if notes.get("size_excess_pct_reference"):
        # ★注記ごと返す★ 数字だけ抜くと別基盤の値が採用判定に見える
        p["size_reference"] = {
            "excess_pct": notes["size_excess_pct_reference"],
            "note": notes["size_note"],
        }
    for w in STRONG_WORDS:
        for k in ("rejection_reason", "direction_note"):
            assert w not in p[k], "%s の %s に強い言い切り「%s」がある: %s" % (r["name"], k, w, p[k])
    return p


def main():
    for path in (SRC, MAKE_MCP, DETECTORS):
        if not os.path.exists(path):
            print("元データが見つかりません: %s" % path, file=sys.stderr)
            return 1
    src = json.load(io.open(SRC, encoding="utf-8"))
    rules = src["rules"]
    withdrawn_ids, peak_users = peak_trough_rule_ids()
    ids = [r["rule_id"] for r in rules]
    missing = [w for w in withdrawn_ids if w not in ids]
    assert not missing, "山谷を使う形が元 JSON に無い: %s" % missing

    patterns = [build_withdrawn(r) if r["rule_id"] in withdrawn_ids else build_pattern(r)
                for r in rules]
    withdrawn_names = [p["name"] for p in patterns if p["verdict"] == "under_recheck"]
    kept = [p for p in patterns if p["verdict"] == "not_adopted"]
    assert len(withdrawn_names) == len(withdrawn_ids) and len(kept) + len(withdrawn_names) == len(rules)

    # 数字を残す形の中で PF が最も高いもの（key_finding の例。数字は元データから読む）
    top = max(kept, key=lambda p: p["primary"]["pf"])
    assert top["pattern_id"] == "sakata_sanku_tatakikomi", \
        "数字を残す形で PF が最も高いのが三空叩き込みでなくなった: %s（key_finding を見直す）" % top["name"]
    for phrase in ("発見期", "確認期", "符号が反転"):
        assert phrase in top["rejection_reason"], "三空叩き込みの理由に「%s」が無い" % phrase

    doc = {
        "schema": "candlestick_verdict/2",
        # ★測り直し中の知らせ。最初に読ませる★
        "recheck_notice": {
            "date": RECHECK_DATE,
            "status": "under_recheck",
            "message": (
                "この検証は測り直し中です（%s）。山と谷を使う形（%s）は、"
                "形の成立日より先の値を使って山と谷を検出していたことが分かり、数字を取り下げました。"
                "ほかの形の数字も、比べ方の見直しで判定が変わる見込みです。"
                "新しい表ができたら差し替えます。" % (RECHECK_DATE, "・".join(withdrawn_names))),
            "withdrawn_patterns": withdrawn_names,
        },
        "source_book": "酒田五法の全検証（32）",
        "source_file": "32_本間宗久_酒田五法/検証/ruletrade_sakata_rules.json",
        "source_generated": src["generated"],
        "universe": "東証プライム1,550銘柄",
        "period": "2016-01〜2026-08",
        "method": {
            "entry": "シグナル成立日の翌営業日始値",
            "exit": "保有日数の経過後の終値（5・10・20営業日で検証）",
            "excess": "同じ期間の市場全体を引いた超過収益",
            "primary": "5・10・20営業日のうち、基準を最も多く通った窓を primary とした",
        },
        "criteria": {
            "min_trades": src["criteria"]["min_trades"],
            "min_pf": src["criteria"]["min_pf"],
            "max_losing_year_ratio": src["criteria"]["max_losing_year_ratio"],
            "sensitivity": src["criteria"]["sensitivity"],
            "regime": src["criteria"]["regime"],
            "note": "5つすべてを満たしたものだけを採用とした",
        },
        "policy": src["policy"],
        # ★このツールの結論★
        "headline": (
            "酒田五法12本すべてを東証プライムで検証したが、"
            "採用基準を満たしたものは1本も無かった。"),
        "summary": {
            "patterns_tested": len(rules),
            "adopted": 0,
            "not_adopted": len(kept),
            "under_recheck": len(withdrawn_names),
        },
        # ★PF が高くても採用できない理由★ 数字は元データから
        "key_finding": (
            "PF の高さだけでは採用できない。%sは PF %.2f と、"
            "数字を残している形の中で最も高い数字が出たが、期間を発見期（前半6年）と"
            "確認期（後半4年）に分けると符号が反転したため不採用とした。"
            "全期間の平均だけが良く見える型は、過去への当てはめで生まれる。"
            % (top["name"], top["primary"]["pf"])),
        "verdict_values": {
            "not_adopted": "採用基準を満たさなかった。数字は測り直し前のもので、比べ方の見直しで判定が変わる見込み",
            "under_recheck": "数字を取り下げて測り直している形。数字は返さない",
        },
        "not_included":
            "銘柄名・銘柄コード・個別銘柄の値動きは含まない。"
            "返すのは形ごとの統計と、採用しなかった理由だけ。"
            "測り直し中の形は、数字を返さない。",
        "patterns": patterns,
        "disclaimer":
            "過去の値動きへの当てはめであり、将来の値動きを示すものではありません。"
            "特定の銘柄や売買を勧めるものでもありません。"
            "ここに載っている形は、いずれも著者の採用基準を満たしていません。",
    }

    # ★書き出す前に止める★ 伏せ字は最後の砦であって、そこに頼らない
    assert_clean(doc)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with io.open(OUT, "w", encoding="utf-8") as fp:
        json.dump(doc, fp, ensure_ascii=False, indent=1)

    size = os.path.getsize(OUT)
    print("→ %s" % OUT)
    print("   形 %d 本 / %s バイト（1ツール50KB の上限に対して %.0f%%）"
          % (len(doc["patterns"]), f"{size:,}", size / 51200 * 100))
    print("   山谷の検出を使う関数（detectors_sakata.py）: %s" % ", ".join(peak_users))
    print("   測り直し中（数字を取り下げ）: %s" % " / ".join(
        "%s(%s)" % (p["name"], p["pattern_id"]) for p in patterns if p["verdict"] == "under_recheck"))
    print("   採用 0 本 / 不採用 %d 本 / 測り直し中 %d 本" % (len(kept), len(withdrawn_names)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
