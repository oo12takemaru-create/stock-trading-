# -*- coding: utf-8 -*-
"""`docs/candlestick_verdict.json` を**元CSVまで遡って**確かめる。

■ なぜ元CSVまで遡るか
中間の `ruletrade_sakata_rules.json` と突き合わせるだけでは、その中間ファイルが
ずれていた場合に両方そろって間違う。検証を回した生の出力
（`sakata_all_periods.csv` 3,372行）と照合すれば、間に何段あっても効く。

■ 何を見るか
  1. 12本そろっているか
  2. 数字が元CSVと1つずつ合うか（取引回数・勝率・PF・平均超過・p値／3窓すべて）
     ── 数字を残している形だけ。測り直し中の形は数字を持たない
  3. **verdict が not_adopted と under_recheck だけか**（採用はゼロ本）
     **測り直し中の顔ぶれが、検出コードから決めた「山と谷を使う形」と同じか**
     **測り直し中の形に数字が1つも無いか**（決めた欄のほかを持たない）
  4. 「別枠で保持」の印（filter_candidate）が残っていないか
  5. **三空叩き込みの不採用理由が全文で入っているか**
     ── PF が最も高くても落ちた理由がこのツールで最も価値のある答えなので、
        要約されていたら不合格にする
  6. **取り下げた言い切りが残っていないか**
     ── 逆三尊の「通説と正反対」「すべてで符号が変わらなかった」「別枠で保持」の類。
        元の文にあった「回避フィルターの候補」という検証者の設計メモも
  7. 法務の線: 銘柄コード・銘柄名・推奨語が1つも無いか
  8. 応答サイズ（要約版と1件 detail の両方）

    python mcp/tools/verify_candlestick_verdict.py
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BASE = os.path.join(r"C:\Users\kawamura takeshi\書籍販売", "32_本間宗久_酒田五法", "検証")
CSV_SRC = os.path.join(BASE, "sakata_all_periods.csv")
JSON_SRC = os.path.join(BASE, "ruletrade_sakata_rules.json")
DOC = os.path.join(ROOT, "docs", "candlestick_verdict.json")

# 出力の pattern_id → 元CSV の pattern 列（規定値の回＝ __main）
TO_CSV = {
    "sakata_sanzan": "sanzan__main",
    "sakata_sanzon": "sanzon__main",
    "sakata_sankawa_triple_bottom": "sankawaTB__main",
    "sakata_gyaku_sanzon": "gyakusanzon__main",
    "sakata_morning_star": "morning_star__main",
    "sakata_evening_star": "evening_star__main",
    "sakata_sanku_tatakikomi": "sanku_tataki__main",
    "sakata_sanku_fumiage": "sanku_fumiage__main",
    "sakata_aka_sanpei": "aka_sanpei__main",
    "sakata_kuro_sanpei": "kuro_sanpei__main",
    "sakata_age_sanpo": "age_sanpo__main",
    "sakata_sage_sanpo": "sage_sanpo__main",
}

# 出してはいけない語。投資助言に読める言い回し
NG_WORDS = [
    "推奨", "おすすめ", "お勧め", "買うべき", "売るべき", "買いましょう",
    "売りましょう", "買いです", "売りです", "買わない方", "狙い目", "必勝",
    "儲か", "利益が出ます", "有望",
]

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from legal_check import find_codes  # noqa: E402
import build_candlestick_verdict as B  # noqa: E402  山谷を使う形の決め方は build と同じものを使う

# 測り直し中の形が持ってよい欄（これ以外＝数字が入っていたら不合格）。
# primary（空の箱）と rejection_reason（取り下げの理由）は、旧いサーバーが読む欄
WITHDRAWN_KEYS = {"pattern_id", "name", "aliases", "direction", "direction_note",
                  "verdict", "status", "recheck_reason", "primary", "rejection_reason"}
# 取り下げた言い切り。どこにも残さない
RETRACTED = ["正反対", "すべてで符号が変わらなかった", "別枠", "回避フィルター", "買わない",
             "ビルダー側", "filter_candidate"]

fails = []
ok = lambda m: print("OK   %s" % m)


def ng(m):
    print("NG   %s" % m)
    fails.append(m)


def main():
    if not os.path.exists(CSV_SRC):
        print("元CSVが見つかりません（別の端末では検証をとばします）: %s" % CSV_SRC)
        return 0
    doc = json.load(io.open(DOC, encoding="utf-8"))
    pats = doc["patterns"]

    # 元CSV を (pattern, horizon) で引けるように。規定値・全期間・全局面の回だけ
    csv_rows = {}
    for r in csv.DictReader(io.open(CSV_SRC, encoding="utf-8-sig")):
        if r["period"] == "full" and r["context"] == "all":
            csv_rows[(r["pattern"], int(r["horizon"]))] = r

    # ---- 1. 本数
    if len(pats) == 12:
        ok("形が12本そろっている")
    else:
        ng("本数が違う: %d 本（12 のはず）" % len(pats))

    withdrawn_ids, _ = B.peak_trough_rule_ids()
    kept = [p for p in pats if p["pattern_id"] not in withdrawn_ids]

    # ---- 2. 数字が元CSVと合うか（3窓すべて。数字を残している形だけ）
    bad = 0
    checked = 0
    for p in kept:
        key = TO_CSV.get(p["pattern_id"])
        if not key:
            ng("%s: 元CSVとの対応が TO_CSV に無い" % p["pattern_id"])
            continue
        for w in p["by_horizon"]:
            r = csv_rows.get((key, w["hold_days"]))
            if not r:
                ng("%s h=%d: 元CSVに行が無い" % (p["pattern_id"], w["hold_days"]))
                bad += 1
                continue
            checked += 1
            if w["trades"] != int(r["n"]):
                ng("%s h=%d: 取引回数 %s ≠ CSV %s"
                   % (p["name"], w["hold_days"], w["trades"], r["n"]))
                bad += 1
            if abs(float(r["win"]) * 100 - w["win_rate_pct"]) > 0.005:
                ng("%s h=%d: 勝率が違う" % (p["name"], w["hold_days"]))
                bad += 1
            if abs(float(r["pf"]) - w["pf"]) > 0.0005:
                ng("%s h=%d: PF %s ≠ CSV %s"
                   % (p["name"], w["hold_days"], w["pf"], round(float(r["pf"]), 3)))
                bad += 1
            if abs(float(r["excess"]) * 100 - w["mean_excess_pct"]) > 0.0005:
                ng("%s h=%d: 平均超過 %s ≠ CSV %s"
                   % (p["name"], w["hold_days"], w["mean_excess_pct"],
                      round(float(r["excess"]) * 100, 3)))
                bad += 1
            if abs(float(r["p"]) - w["p_value"]) > 0.00005:
                ng("%s h=%d: p値が違う" % (p["name"], w["hold_days"]))
                bad += 1
    if bad == 0:
        ok("すべての数字が元CSVと一致（%d 窓）" % checked)

    # primary が by_horizon のどれかと同じであること
    for p in kept:
        hs = {w["hold_days"]: w for w in p["by_horizon"]}
        pr = p["primary"]
        if hs.get(pr["hold_days"]) != pr:
            ng("%s: primary が by_horizon の同じ窓と食い違う" % p["name"])
            break
    else:
        ok("primary が by_horizon の該当窓と一致")

    # ---- 3. ★採用はゼロ本・測り直し中の形は数字を持たない★
    verdicts = {}
    for p in pats:
        verdicts[p["verdict"]] = verdicts.get(p["verdict"], 0) + 1
    want = {"not_adopted": len(kept), "under_recheck": len(withdrawn_ids)}
    if verdicts == want:
        ok("verdict の内訳: %s（採用ゼロ本）" % verdicts)
    else:
        ng("verdict の内訳が想定と違う: %s（想定 %s）" % (verdicts, want))
    got_ids = sorted(p["pattern_id"] for p in pats if p["verdict"] == "under_recheck")
    if got_ids == withdrawn_ids:
        ok("測り直し中は、検出コードで山と谷を使う形と同じ: %s" % got_ids)
    else:
        ng("測り直し中の顔ぶれが検出コードと違う: %s / %s" % (got_ids, withdrawn_ids))
    for p in pats:
        if p["verdict"] != "under_recheck":
            continue
        extra = sorted(set(p) - WITHDRAWN_KEYS)
        if extra or p["primary"] != {} or p.get("status") != "under_recheck" or not p.get("recheck_reason"):
            ng("%s: 測り直し中なのに数字か余分な欄がある: %s" % (p["name"], extra or p["primary"]))
            break
    else:
        ok("測り直し中の形に数字が1つも無い")
    s = doc["summary"]
    if (s["adopted"], s["not_adopted"], s["under_recheck"], s["patterns_tested"]) == \
            (0, len(kept), len(withdrawn_ids), len(pats)):
        ok("summary の数え方が合う: %s" % s)
    else:
        ng("summary が items と合わない: %s" % s)
    notice = doc.get("recheck_notice") or {}
    if notice.get("message", "").startswith("この検証は測り直し中です") and \
            all(p["name"] in notice["message"] for p in pats if p["verdict"] == "under_recheck"):
        ok("測り直し中の知らせに、取り下げた形の名前がすべて入っている")
    else:
        ng("測り直し中の知らせが無いか、取り下げた形の名前が欠けている")

    # 元JSONの adoption が全部 rejected であることも見る（元が変わったら気づく）
    if os.path.exists(JSON_SRC):
        src = json.load(io.open(JSON_SRC, encoding="utf-8"))
        adoptions = set(r.get("adoption") for r in src["rules"])
        if adoptions == {"rejected"}:
            ok("元データ側も全12本 adoption=rejected")
        else:
            ng("元データの adoption が変わっている: %s → verdict を見直すこと"
               % sorted(adoptions))

    # ---- 4. 「別枠で保持」の印が残っていないか
    filters = [p["pattern_id"] for p in pats if "filter_candidate" in p or "filter_note" in p]
    if not filters:
        ok("別枠の印（filter_candidate）が無い")
    else:
        ng("別枠の印が残っている: %s" % filters)

    # ---- 5. ★三空叩き込みの理由が全文か★
    tataki = next(p for p in pats if p["pattern_id"] == "sakata_sanku_tatakikomi")
    reason = tataki["rejection_reason"]
    for phrase in ("発見期", "確認期", "符号が反転", "全期間の平均だけが良く見える"):
        if phrase not in reason:
            ng("三空叩き込みの理由から「%s」が落ちている（要約せず全文で返すこと）" % phrase)
            break
    else:
        ok("三空叩き込みの不採用理由が全文で入っている（%d 文字）" % len(reason))
    if tataki["pattern_id"] in withdrawn_ids:
        ng("三空叩き込みが山と谷を使う形に入っている（key_finding を見直す）")
    else:
        ok("三空叩き込みは山と谷を使わない形（数字を残してよい）")
    top = max(kept, key=lambda p: p["primary"]["pf"])
    if top is tataki and ("PF %.2f" % tataki["primary"]["pf"]) in doc["key_finding"]:
        ok("三空叩き込みの PF %.2f が、数字を残す形で最も高く、key_finding と合う"
           % tataki["primary"]["pf"])
    else:
        ng("三空叩き込みの PF が最も高くないか、key_finding の数字と違う")
    if tataki["primary"]["checks_failed"]:
        ok("どの基準で落ちたかが出ている: %s" % tataki["primary"]["checks_failed"])
    else:
        ng("三空叩き込みの checks_failed が空")

    # ---- 6. ★取り下げた言い切りが残っていないか★
    left = [w for w in RETRACTED if w in json.dumps(doc, ensure_ascii=False)]
    if left:
        ng("取り下げた言い切り・社内向けの語が残っている: %s" % left)
    else:
        ok("取り下げた言い切り・社内向けの語が無い（%d 語と照合）" % len(RETRACTED))

    # ---- 7. ★法務の線★
    blob = json.dumps(doc, ensure_ascii=False)

    # ★数値の中を探さない★ p値 0.0135 の小数部が銘柄コードに見えるため、
    # 文字列の値とキーだけを集めて調べる
    texts = []

    def walk(v):
        if isinstance(v, str):
            texts.append(v)
        elif isinstance(v, dict):
            for k, x in v.items():
                texts.append(k)
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(doc)
    joined = " ".join(texts)
    codes = find_codes(doc)   # 共通の検査（legal_check.py）
    if codes:
        ng("銘柄コードらしき4桁が文字列に混ざっている: %s" % sorted(set(codes))[:10])
    else:
        ok("銘柄コードが無い（文字列中の4桁はすべて年号）")

    hit = [w for w in NG_WORDS if w in joined]
    if hit:
        ng("投資助言に読める語が入っている: %s" % hit)
    else:
        ok("推奨語が1つも無い（%d 語と照合）" % len(NG_WORDS))

    # ---- 8. 返すべきものが揃っているか
    for key, label in (("disclaimer", "免責"), ("source_book", "出所の書籍"),
                       ("headline", "結論の1行"), ("key_finding", "高PFでも不採用の理由"),
                       ("criteria", "採用基準"), ("policy", "不採用も開示する方針"),
                       ("recheck_notice", "測り直し中の知らせ")):
        if doc.get(key):
            ok("%s がある" % label)
        else:
            ng("%s が無い" % label)

    # ---- 9. 応答サイズ（起動文 §9: 1ツール 50KB）
    size = len(blob.encode("utf-8"))
    print("")
    print("参考: ファイル全体 %s バイト" % f"{size:,}")

    # サーバが返す2つの形を実際に組んで測る
    light = dict(doc)
    light["patterns"] = [{k: v for k, v in p.items()
                          if k not in ("by_horizon", "regime", "size_reference",
                                       "params_tested")} for p in doc["patterns"]]
    n_light = len(json.dumps(light, ensure_ascii=False).encode("utf-8"))
    n_one = max(len(json.dumps(p, ensure_ascii=False).encode("utf-8")) for p in doc["patterns"])
    for label, n in (("一覧（既定）", n_light), ("1件の詳細", n_one)):
        if n <= 51200:
            ok("%s %s バイト（50KB 以内）" % (label, f"{n:,}"))
        else:
            ng("%s %s バイト。50KB を超える" % (label, f"{n:,}"))

    print("")
    print("判定: %s" % ("合格" if not fails else "不合格（%d 件）" % len(fails)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
