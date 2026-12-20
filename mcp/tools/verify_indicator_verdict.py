# -*- coding: utf-8 -*-
"""`docs/indicator_verdict.json` を、再点検の結果 results.json と、
サイトの `assets/data/technical.json` の両方と突き合わせる。

■ 何を見るか
  1. 26種そろっているか（results.json と同じ並び・同じ名前）
  2. **判定が results.json から組み直したものと一致するか**
     ── 差の向きと p<0.05 から符号を組み、符号から記号（◎○▲△×）を組み、
        出口A・Bの弱い方を総合とする。3段とも results.json の値と照合する
  3. 数字（出口Aの売買の数・勝率・2つの差）が results.json と1つずつ一致するか
  4. **サイトの technical.json と、判定26件と返す数字の全部が一致するか**
     ── 記号・名前・出口A/Bの記号・売買の数・勝率・2つの差・根拠の文、
        記号の名前と意味。MCP とサイトが食い違わないことをここで止める
  5. 集計（by_verdict）が items と合うか
  6. 旧い判定の語（使える／条件付き／捨てろ）が残っていないか
  7. 出さない数字（出口Bの数字・時期別の成績・p値）が入っていないか
  8. 銘柄コード・推奨語が無いか / 応答サイズ

    python mcp/tools/verify_indicator_verdict.py
    python mcp/tools/verify_indicator_verdict.py --site <ruletrade-site>/assets/data/technical.json

--site を省略したときは、集客サイト企画の site/ の technical.json を読む。
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DOC = os.path.join(ROOT, "docs", "indicator_verdict.json")
SITE_DEFAULT = os.path.join(r"D:\マイドキュメント\Claude\Projects\集客サイト企画",
                            "site", "assets", "data", "technical.json")

sys.path.insert(0, HERE)
import build_indicator_verdict as B  # noqa: E402  決まり（符号・記号）は build と同じものを使う
from legal_check import find_codes  # noqa: E402

NG_WORDS = ["推奨", "おすすめ", "お勧め", "買うべき", "売るべき", "買い時", "売り時",
            "儲か", "必勝", "狙い目", "勝てる", "買え", "注目"]
OLD_WORDS = ["使える", "条件付き", "捨てろ", "usable", "conditional", "not_usable"]
# 出さない数字の欄（旧い版にあったもの）
DROPPED_KEYS = ["regimes", "below_bar", "below_bar_count", "pf", "payoff", "expectancy_pct",
                "excess_expectancy_pct", "p_value", "benchmark"]

fails = []
ok = lambda m: print("OK   %s" % m)


def ng(m):
    print("NG   %s" % m)
    fails.append(m)


def keys_of(v, acc):
    if isinstance(v, dict):
        for k, x in v.items():
            acc.add(k)
            keys_of(x, acc)
    elif isinstance(v, list):
        for x in v:
            keys_of(x, acc)
    return acc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=SITE_DEFAULT, help="サイトの assets/data/technical.json")
    args = ap.parse_args()

    if not os.path.exists(B.RESULTS):
        print("results.json が見つかりません（別の端末では検証をとばします）: %s" % B.RESULTS)
        return 0
    doc = json.load(io.open(DOC, encoding="utf-8"))
    items = doc["items"]
    src = B.load_items(B.load_results())   # ここで符号・記号の照合（assert）も走る
    by_name = {d["name"]: d for d in src}

    # ---- 1. 本数と並び
    if [it["indicator"] for it in items] == [d["name"] for d in src] and len(items) == 26:
        ok("26種が results.json と同じ並びでそろっている")
    else:
        ng("指標の顔ぶれか並びが results.json と違う")

    # ---- 2・3. 判定と数字が results.json と一致するか
    bad = 0
    for it in items:
        d = by_name.get(it["indicator"])
        if not d:
            ng("%s: results.json に無い" % it["indicator"])
            bad += 1
            continue
        pairs = [("総合の判定", it["verdict"], d["mark"]),
                 ("出口Aの判定", it["exit_a"]["verdict"], d["judge_a"]),
                 ("出口Bの判定", it["exit_b"]["verdict"], d["judge_b"]),
                 ("記号の名前", it["verdict_label"], B.LABEL[d["mark"]]),
                 ("売買の数", it["exit_a"]["trades"], d["trades_a"]),
                 ("勝率", it["exit_a"]["win_rate_pct"], d["winrate_a"]),
                 ("ランダムとの差", it["exit_a"]["diff_vs_random_pct"], d["diff_random_a"]),
                 ("同じ日の全銘柄平均との差", it["exit_a"]["diff_vs_sameday_pct"], d["diff_sameday_a"]),
                 ("分類", it["category"], d["category"])]
        for label, a, b in pairs:
            if a != b:
                ng("%s: %s %r ≠ results.json %r" % (it["indicator"], label, a, b))
                bad += 1
        if max(it["exit_a"]["verdict"], it["exit_b"]["verdict"], key=B.MARKS.index) != it["verdict"]:
            ng("%s: 総合が出口A・Bの弱い方になっていない" % it["indicator"])
            bad += 1
    if bad == 0:
        ok("判定26件と数字（売買の数・勝率・2つの差）が results.json と一致")

    # ---- 4. ★サイトの technical.json と突き合わせる★
    if not os.path.exists(args.site):
        ng("サイトの technical.json が見つからない: %s（--site で渡す）" % args.site)
    else:
        site = json.load(io.open(args.site, encoding="utf-8"))
        if "legend" not in site or "indicators" not in site:
            ng("サイトの technical.json が旧い形（再点検の判定がまだ入っていない版？）: %s" % args.site)
        else:
            sind = {x["name"]: x for x in site["indicators"]}
            if set(sind) != {it["indicator"] for it in items}:
                ng("サイトと MCP で指標の顔ぶれが違う: %s"
                   % sorted(set(sind) ^ {it["indicator"] for it in items}))
            n_verdict = n_num = 0
            sbad = 0
            for it in items:
                x = sind.get(it["indicator"])
                if not x:
                    continue
                checks = [("order", it["order"], x["order"]),
                          ("category", it["category"], x["category"]),
                          ("mark", it["verdict"], x["mark"]),
                          ("label", it["verdict_label"], x["label"]),
                          ("judge_a", it["exit_a"]["verdict"], x["judge_a"]),
                          ("judge_b", it["exit_b"]["verdict"], x["judge_b"]),
                          ("trades_a", it["exit_a"]["trades"], x["trades_a"]),
                          ("winrate_a", it["exit_a"]["win_rate_pct"], x["winrate_a"]),
                          ("diff_random_a", it["exit_a"]["diff_vs_random_pct"], x["diff_random_a"]),
                          ("diff_sameday_a", it["exit_a"]["diff_vs_sameday_pct"], x["diff_sameday_a"]),
                          ("reason", it["reason"], x["reason"])]
                for label, a, b in checks:
                    if a != b:
                        ng("%s: %s が サイト %r ≠ MCP %r" % (it["indicator"], label, b, a))
                        sbad += 1
                    elif label == "mark":
                        n_verdict += 1
                    elif label in ("trades_a", "winrate_a", "diff_random_a", "diff_sameday_a"):
                        n_num += 1
            leg = {x["mark"]: x for x in site["legend"]}
            for k, v in doc["verdict_values"].items():
                if leg.get(k, {}).get("label") != v["label"] or leg.get(k, {}).get("meaning") != v["meaning"]:
                    ng("記号 %s の名前か意味がサイトと違う" % k)
                    sbad += 1
            if site.get("meta", {}).get("revised") != doc["revision_notice"]["date"]:
                ng("判定を改めた日がサイトと違う: サイト %s / MCP %s"
                   % (site.get("meta", {}).get("revised"), doc["revision_notice"]["date"]))
                sbad += 1
            if sbad == 0:
                ok("サイトの technical.json と一致（判定 %d 件・数字 %d 個・根拠の文・記号の名前と意味）"
                   % (n_verdict, n_num))
            print("     照合したファイル: %s" % args.site)

    # ---- 5. 集計
    c = {k: 0 for k in B.MARKS}
    for it in items:
        c[it["verdict"]] += 1
    if doc["summary"]["by_verdict"] == c and doc["summary"]["indicators_tested"] == len(items):
        ok("集計が items と合う: %s" % "・".join("%s%d" % (k, c[k]) for k in B.MARKS))
    else:
        ng("集計が items と合わない: %s / %s" % (doc["summary"], c))
    text_all = json.dumps(doc, ensure_ascii=False)
    if "・".join("%s%d" % (k, c[k]) for k in B.MARKS) in doc["headline"]:
        ok("見出しの個数が集計と同じ")
    else:
        ng("見出しの個数が集計と違う")

    # ---- 6. 旧い判定の語
    hit = [w for w in OLD_WORDS if w in text_all]
    if hit:
        ng("旧い判定の語が残っている: %s" % hit)
    else:
        ok("旧い判定の語（使える／条件付き／捨てろ）が無い")
    if doc.get("revision_notice", {}).get("message", "").startswith("判定を改めました"):
        ok("判定を改めた知らせがある")
    else:
        ng("判定を改めた知らせが無い")

    # ---- 7. 出さない数字
    leaked = sorted(keys_of(doc, set()) & set(DROPPED_KEYS))
    if leaked:
        ng("出さない欄が入っている: %s" % leaked)
    else:
        ok("出口Bの数字・時期別の成績・p値の欄が無い")

    # ---- 8. 法務の線
    codes = find_codes(doc)
    if codes:
        ng("銘柄コードらしき4桁が文字列に混ざっている: %s" % codes[:10])
    else:
        ok("銘柄コードが無い（文字列中の4桁はすべて年号）")
    hit = [w for w in NG_WORDS if w in text_all]
    if hit:
        ng("投資助言に読める語が入っている: %s" % hit)
    else:
        ok("推奨語が1つも無い（%d 語と照合）" % len(NG_WORDS))
    size = len(text_all.encode("utf-8"))
    if size <= 51200:
        ok("ファイル全体 %s バイト（50KB 以内）" % format(size, ","))
    else:
        ng("ファイル全体 %s バイト。50KB を超える" % format(size, ","))

    print("")
    print("判定: %s" % ("合格" if not fails else "不合格（%d 件）" % len(fails)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
