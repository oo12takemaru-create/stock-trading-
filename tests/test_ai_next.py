# -*- coding: utf-8 -*-
"""AI朝刊の新しい形（試し）のテスト。ネットにつながない・数字は作り物
python -X utf8 tests/test_ai_next.py

  1. ふつうの朝: 5段がそろう・検査で落ちる行が無い・数字が next_stats と同じ
  2. 先物が取れない朝（米国の祝日明け）: 段1・段3は「取れませんでした」、段4は前日の終値を起点に
  3. 大きく動いたものが無い朝: 段2は水増ししない
  4. 検査: 使わない言葉・言い切り・銘柄コード・next_stats に無い数字
  5. routine の段2の文: URL（https・禁止のドメイン・開けるか）・使わない言葉・言い切り・銘柄・routine の数字・長さ・番号・日付で落とし、通ったものだけ載せる
  6. 書き出し: docs/ai_next* だけを書く（いまの朝刊の ai_analysis.json などは作らない・触らない）。見本は本番を上書きしない
  7. 答え合わせ: 5・10営業日が過ぎた見立てに「帯に入ったか」「深い下げ」を付ける
  8. 時刻の見張り: 営業日の 4:30〜8:50 だけ
  9. workflow: 新しい手順は最後にあり、すべて continue-on-error・if: always()（いまの朝刊の手順より前に無い）
"""
import copy
import re
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai_next as A  # noqa: E402

NG = 0


def SK(o, key):
    """段を名前で引く（2026-12-02〜 並びを変えたので番号で引かない）"""
    return next(s for s in o["sections"] if s["key"] == key)


def ok(cond, label):
    global NG
    if not cond:
        NG += 1
        print("NG:", label)


BASE = {
    "date": "2026-11-30", "prev_date": "2026-11-27", "live": True, "made_at": "2026-11-30 06:06", "missing": [],
    "tables_made": "2026-11-30", "prev_close": 58711.11, "prev_close_date": "2026-11-27", "prng20": 2.661,
    "n225_recent": [["2026-11-26", 57000, 57800, 56800, 57499], ["2026-11-27", 57500, 58900, 57400, 58711.11]],
    "fut": {"value": 58970, "date": "2026-11-27", "source": "CME", "gap": 0.44},
    "gap_stat": {"lo": 0.3, "hi": 1, "n": 2407, "same": 1754, "pct": 73, "period_from": "2004"},
    "night": [], "movers_all": 4,
    "movers": [
        {"name": "銅", "date": "2026-11-27", "value": 3.46, "unit": "%", "ratio": 2.71, "level": 5.1,
         "sectors": [{"sector": "非鉄金属", "n": 81, "hit": 61, "dir": 1, "med": 0.5}]},
        {"name": "米10年金利", "date": "2026-11-27", "value": 0.09, "unit": "pt", "ratio": 2.1, "level": 4.1, "sectors": []},
        {"name": "香港ハンセン(前日)", "date": "2026-11-27", "value": 2.11, "unit": "%", "ratio": 2.33, "level": 26000,
         "sectors": [{"sector": "小売業", "n": 81, "hit": 56, "dir": -1, "med": -0.2}]},
    ],
    "box": {"us": "米国株（S&P500）+1%以上", "fg": "先物0〜+1%", "spx": 1.6, "n": 280, "up": 135, "pct": 48, "med": -0.03,
            "n_e": 238, "up_e": 113, "pct_e": 47},
    "horizon": {"start": 58970, "start_kind": "朝の先物の水準", "prng20": 2.66, "vix": 23.81, "prng20_q": 5, "period": "x",
                "5": {"lo80": 54337, "hi80": 63529, "lo50": 56859, "hi50": 61548, "end_date": "2026-12-04", "deep_line": 57201,
                      "deep_prng": {"q": 5, "n": 1075, "k": 385, "pct": 36}, "deep_vix": {"bin": "20〜30", "n": 1246, "k": 335, "pct": 27},
                      "deep_all": {"n": 5372, "k": 1177, "pct": 22}},
                "10": {"lo80": 52096, "hi80": 65887, "lo50": 56123, "hi50": 62822, "end_date": "2026-12-11", "deep_line": 57201,
                       "deep_prng": {"q": 5, "n": 1075, "k": 518, "pct": 48}, "deep_vix": {"bin": "20〜30", "n": 1246, "k": 530, "pct": 43},
                       "deep_all": {"n": 5372, "k": 1922, "pct": 36}}},
    "stance": {"key": "defense", "jp": "守り", "total": -5, "axes": {"trend": -2, "risk": -2, "flow": -1}},
    "news_hints": {"tried": True, "items": [{"url": "https://example.org/a", "domain": "example.org", "seen": "x", "kw": "copper prices"}]},
}
# 夜の動きの一覧（morning_stats と同じく movers は night の同じ dict。並びは取った順のまま＝大きい順は ai_next が並べる）
BASE["night"] = [
    {"name": "S&P500", "date": "2026-11-27", "value": 1.6, "unit": "%", "ratio": 1.85, "level": 7000},
    BASE["movers"][1],
    {"name": "ナスダック", "date": "2026-11-27", "value": 1.2, "unit": "%", "ratio": 1.1, "level": 24000},
    BASE["movers"][0],
    {"name": "VIX", "date": "2026-11-27", "value": -9.6, "unit": "%", "ratio": -1.18, "level": 23.81},
    BASE["movers"][2],
    {"name": "原油WTI", "date": "2026-11-27", "value": -0.45, "unit": "%", "ratio": -0.2, "level": 82.7},
]
# 静かな朝（2倍以上が0）
QUIET = copy.deepcopy(BASE)
for _m in QUIET["night"]:
    _m["ratio"] = round(_m["ratio"] / 2, 2)
    _m.pop("sectors", None)
QUIET["movers"] = []
QUIET["movers_all"] = 0


def texts(out):
    return [t for _, _, _, t in A.iter_texts(out["sections"])]


# 1. ふつうの朝
o = A.build(copy.deepcopy(BASE))
ok([s["key"] for s in o["sections"]] == ["three", "open", "after", "horizon", "stance"], "5段の順（2026-12-02〜 ニュースがいちばん上）")
ok(not o["checks"]["dropped_lines"], f"機械の文は検査に通る {o['checks']['dropped_lines']}")
allt = " ".join(texts(o))
ok("58,970円" in allt and "+0.44%" in allt and "2,407回のうち1,754回（73%）" in allt, "段1の数字")
ok("非鉄金属が市場平均より高く始まった朝が、過去81回のうち61回" in allt, "段1の業種の記録")
ok("香港ハンセン（前日）" in allt, "名前の書き方")
s2 = SK(o, "three")
ok(len(s2["items"]) == 3 and all(it["what"] is None for it in s2["items"]) and s2["mode"] == "machine", "段2は3つ・何があったかは書かない（機械の版）")
ok([it["name"] for it in s2["items"]] == ["銅", "香港ハンセン(前日)", "米10年金利"], "段2の機械の版は夜の動きの大きい順")
ok(s2.get("night_top", "").startswith("夜の動きの大きい順: 銅 +3.5%（2.7倍）・香港ハンセン（前日） +2.1%（2.3倍）"), "大きい順の1行")
ok("ほかにも" in s2.get("more", ""), "4つ目以降は数だけ")
ok("ほぼ五分五分" in allt and "280回" in allt, "段3は五分五分を数字つきで")
# 2026-12-02〜 段4は真ん中の5割の帯が主役・8割は添える・「途中で−3%以上下げた割合」は出さない
s4t = SK(o, "horizon")
ok("真ん中の5割の帯は56,859円〜61,548円（8割の帯は54,337円〜63,529円）" in allt and "12月4日（金）" in allt, "段4は5割の帯が主役・8割は添える")
ok("1,075回のうち385回" not in allt and all("deep" not in r and "deep_line" not in r for r in s4t["rows"]), "段4に途中で−3%以上下げた割合を出さない")
ok("5割の帯に入ったか・8割の帯に入ったか" in s4t["answer_note"], "段4の答え合わせは5割・8割")
ok("1日の終わりの値で数えた記録" in SK(o, "open").get("note", ""), "段1の割合の甘さの注記")
ok("守り" in allt and "当日の○×には入れません" in allt, "段5は○×の外")
for w in A.BANNED:
    ok(w not in allt, f"機械の文に「{w}」が無い")

# 段3: 五分五分から離れた箱は割合を出さない（強かった側を出さない）
b = copy.deepcopy(BASE); b["box"].update(pct=57, up=120, n=211)
o2 = A.build(b)
t3 = " ".join(SK(o2, "after")["lines"])
ok("57%" not in t3 and "211回" in t3 and "手がかりにはしません" in t3, "五分五分から離れた箱は割合を出さない")

# 2. 先物が取れない朝
b = copy.deepcopy(BASE)
b["missing"] = ["fut", "spx"]; b.pop("fut"); b.pop("gap_stat"); b.pop("box"); b["movers"] = []; b["movers_all"] = 0
b["horizon"]["start_kind"] = "前日の終値（先物が取れなかったため）"; b["horizon"]["start"] = 58711
o3 = A.build(b)
t = " ".join(texts(o3))
ok("先物の値が取れませんでした" in t and SK(o3, "open").get("missing"), "段1: 取れませんでした")
ok("寄ったあとの記録は出しません" in t, "段3: 出さない")
ok("起点は前日の終値の58,711円（先物が取れなかったため）" in t, "段4: 前日の終値を起点に")
ok("米国の市場が休み" in SK(o3, "three").get("few", ""), "段2: 米国の休み")
ok(not o3["checks"]["dropped_lines"], "取れない朝も検査に通る")

# 3. 大きく動いたものが無い朝
# 2026-12-01 夜〜: 静かな朝も、機械の版は夜の動きの大きい順に3つ（何倍かつき）。2倍未満には業種の記録を出さない
o4 = A.build(copy.deepcopy(QUIET))
s4_ = SK(o4, "three")
ok(len(s4_["items"]) == 3 and s4_["items"][0]["ratio"] == "ふだんの1.4倍" and "2倍以上動いたものはありません" in s4_.get("few", ""), "静かな朝も大きい順に3つ")
ok(s4_["items"][0]["related"] == ["ふだんの2倍に届かない動きなので、業種の記録は出しません"], "2倍未満は業種の記録を出さない")
ok("いちばん大きかったのは銅" in " ".join(SK(o4, "open")["lines"]), "段1: 静かな朝はいちばん大きかった動きを添える")
ok(not o4["checks"]["dropped_lines"], f"静かな朝も検査に通る {o4['checks']['dropped_lines']}")
b = copy.deepcopy(BASE); b["movers"] = b["movers"][:1]; b["movers_all"] = 1
o5 = A.build(b)
ok("2倍以上動いたものは1つです" in SK(o5, "three").get("few", "") and len(SK(o5, "three")["items"]) == 3, "2倍以上が1つの朝も3つ（残りは次に大きい動き）")
b = copy.deepcopy(BASE); b["night"] = []; b["movers"] = []; b["missing"] = ["night"]
ok(SK(A.build(b), "three").get("empty") == "今朝は、夜の値動きが取れませんでした。", "夜の値動きが取れない朝")

# 4. 検査
al = A._allowed_numbers(BASE)
ok(A.check_text("今日は買いの朝です。", al), "「買い」を落とす")
ok(A.check_text("狙い目の業種です。", al), "「狙い目」を落とす")
ok(A.check_text("日経平均は明日も上がる。", al), "言い切りを落とす")
ok(A.check_text("電気機器（6857）が高い。", al), "銘柄コードを落とす")
ok(A.check_text("先物は59,999円でした。", al), "next_stats に無い数字を落とす")
ok(not A.check_text("先物は58,970円でした。", al), "next_stats にある数字は通す")
ok(not A.check_text("S&P500が+1.6%の朝でした。", al), "名前の中の数字（S&P500）は数えない")

# 5. routine の段2の文（ニュース3つ・別の routine が ai-next/日付 に push する ai_next_answer.json）
b = copy.deepcopy(BASE)
ans = {"date": "2026-11-30", "three": [
    {"ref": 1, "what": "南米の大きな鉱山が操業を止めたと報じられている。", "urls": ["https://www.example-news.com/a", "https://x.com/someone/status/1"]},
    {"ref": 2, "what": "米国の雇用の指標が発表された。", "urls": []},
    {"ref": 3, "what": "中国が景気対策を発表した。", "urls": ["http://www.example-news.com/b"]},
]}
o6 = A.build(b, ans)
its = SK(o6, "three")["items"]
ok(its[0]["what"] and its[0]["urls"] == ["https://www.example-news.com/a"] and its[0]["url"] == "https://www.example-news.com/a",
   "URL つきの文は載る（禁止のドメインの URL だけ外す）")
ok(any("x.com" in w for w in o6["checks"]["warn"]), "外した URL は注意に残す")
ok(len(its) == 1 and SK(o6, "three")["mode"] == "news" and "1つでした" in SK(o6, "three").get("few", ""),
   "URL の無い文・https でない文は落とし、水増ししない")
ok(SK(o6, "three").get("night_top", "").startswith("夜の動きの大きい順"), "ニュースの朝も大きい順の1行は残す")
ok(len(o6["checks"]["dropped_answer"]) == 2 and o6["kind"] == "routine+machine", "落とした数と種類")
ok("ふだんの2.7倍" == its[0]["ratio"] and its[0]["related"][0].startswith("非鉄金属"), "数字は next_stats から（routine は書かない）")


def one(what, urls=("https://www.example-news.com/a",), ref=1, reach=None, date="2026-11-30"):
    o = A.build(copy.deepcopy(BASE), {"date": date, "three": [{"ref": ref, "what": what, "urls": list(urls)}]}, reach=reach)
    its_ = SK(o, "three")["items"]
    return (its_[0]["what"] if SK(o, "three")["mode"] == "news" else None), o


ok(one("非鉄金属は買いのチャンスと報じられている。")[0] is None, "使わない言葉の文は落とす")
ok(one("銅の値段は明日も上がる。")[0] is None, "言い切りは落とす")
ok(one("住友金属鉱山（5713）の増産が報じられている。")[0] is None, "銘柄コードは落とす")
ok(one("銅は3.9%上げたと報じられている。")[0] is None, "routine が書いた数字は落とす")
ok(one("ＦＲＢ高官が２回の利下げに触れた。")[0] is None, "全角の数字も落とす")
ok(one("11月28日に南米の鉱山が操業を止めたと報じられている。")[0] is not None, "月日は書いてよい")
ok(one("あ" * 71)[0] is None and one("あ" * 60 + "と報じられている。")[0] is not None, "長さの上限（70字）")
ok(one("鉱山の操業停止が報じられている。", urls=["https://news.google.com/x"])[0] is None, "転載の集まりは出どころにしない")
ok(one("鉱山の操業停止が報じられている。", urls=["https://kabu-matome.example.jp/x"])[0] is None, "まとめのドメインは落とす")
ok(one("鉱山の操業停止が報じられている。", ref=9)[0] is None and one("鉱山の操業停止が報じられている。", ref=True)[0] is None, "番号に無い ref は落とす")
ok(one("鉱山の操業停止が報じられている。", date="2026-11-27")[0] is None, "日付の違う答えは使わない")
reach = {"https://www.example-news.com/a": {"ok": False, "code": 404}}
ok(one("鉱山の操業停止が報じられている。", reach=reach)[0] is None, "開けない URL（404）は落とす")
reach = {"https://www.example-news.com/a": {"ok": True, "code": 403}}
ok(one("鉱山の操業停止が報じられている。", reach=reach)[0] is not None, "開ける URL は通す")
o9 = A.build(copy.deepcopy(BASE), {"date": "2026-11-30", "three": [
    {"ref": 1, "what": "鉱山の操業停止が報じられている。", "urls": ["https://same.example.com/a"]},
    {"ref": 1, "what": "別の記事で同じ話が報じられている。", "urls": ["https://same.example.com/b"]},
    {"ref": 2, "what": "米国債の入札が低調だったと報じられている。", "urls": ["https://same.example.com/c"]},
    {"ref": 3, "what": "四つ目は読まない。", "urls": ["https://same.example.com/d"]}]})
ok(sum(1 for it in SK(o9, "three")["items"] if it["what"]) == 2, "同じ番号の2つ目は落とす・3つまでしか読まない")
ok(any("同じドメインばかり" in w for w in o9["checks"]["warn"]), "同じドメインばかりは注意だけ")
ok(A.denied("https://www.reuters.com/x") is None and A.denied("https://m.facebook.com/x") == "facebook.com"
   and A.denied("https://www.boj.or.jp/x") is None, "禁止の一覧の当たり方")
ok(A.answer_urls(ans) == ["https://www.example-news.com/a"], "確かめに行く URL は https で禁止のドメインでないものだけ")
p = A.next_prompt(BASE)
ok("1. 銅: +3.5%（上げ・ふだんの2.7倍・2026-11-27 の値）　★2倍以上" in p and "2026-11-27 の日本時間16時ごろ" in p and '"ref": 1' in p, "NEXT_PROMPT の材料")
ok("## 夜の動きの一覧" in p and "7. 原油WTI: −0.5%（下げ・ふだんの0.2倍" in p and '"v": 2' in p, "一覧は全部（大きい順・向きつき）")
ok("1. 銅: +3.5%（ふだんの2.7倍" in p.split("## 夜にふだんの2倍以上動いたもの")[1], "古い節（2倍以上）も同じ番号で残す（古い指示文でも壊れない）")
pq = A.next_prompt(QUIET)
ok("なし（静かな朝" in pq and "検索しない" in pq, "動きの無い朝: 古い形では検索しない・v2 は米国の出来事・今日の予定からも")
CTX = copy.deepcopy(BASE)
CTX["context"] = {"events": {"night": [{"d": "2026-11-28", "time": "午前4:00", "t": "FOMC結果発表"}], "today": [], "week": [{"d": "2026-12-04", "time": "22:30", "t": "米雇用統計"}]},
                  "kessan": {"n": 12, "major": 1, "major_names": ["大きな会社"]},
                  "jp_prev": {"date": "2026-11-27", "n225": 1.2, "topix_etf": 0.8, "up": [{"s": "非鉄金属", "v": 3.1}], "down": [{"s": "陸運業", "v": -1.1}], "stop_high": 5, "stop_low": 1}}
pc = A.next_prompt(CTX)
ok("FOMC結果発表" in pc and "決算の発表予定（JPX に届け出があったもの）: 12社（大きな会社: 大きな会社）" in pc and "値上がりの業種の上位: 非鉄金属 +3.10%" in pc
   and "ストップ高（終値）: 5" in pc and "米雇用統計" in pc.split("この先1週間")[1], "予定・決算・前日の日本株の材料")

# 5b. v2 の答え（kind・ref は夜の動きの一覧の番号・ref 無しの出来事）
V2 = {"v": 2, "date": "2026-11-30", "three": [
    {"kind": "us", "what": "米国の大手小売の決算が発表された。", "urls": ["https://www.example-news.com/r"]},
    {"kind": "night", "ref": 4, "what": "米国の株高に半導体の上げが重なったと報じられている。", "urls": ["https://www.example-news.com/s"]},
    {"kind": "night", "ref": 1, "what": "南米の鉱山の操業停止が報じられている。", "urls": ["https://www.example-news.com/c"]}]}
o7 = A.build(copy.deepcopy(BASE), copy.deepcopy(V2))
i7 = SK(o7, "three")["items"]
ok([(x["kind"], x["ref"]) for x in i7] == [("night", 1), ("night", 4), ("us", None)], f"並びは ref の小さい順→ref 無し {[(x['kind'], x['ref']) for x in i7]}")
ok(i7[1]["name"] == "S&P500" and i7[1]["ratio"] == "ふだんの1.9倍" and i7[1]["related"][0].startswith("ふだんの2倍に届かない"), "v2 の ref は一覧の番号（2倍未満も指せる）")
ok(i7[2]["move"] is None and i7[2]["trace"].startswith("値段の跡は小さい") and i7[2]["kind_label"] == "米国の出来事", "ref 無しは「値段の跡は小さい」")
ok(not o7["checks"]["dropped_answer"] and not o7["checks"]["dropped_lines"], f"v2 は検査に通る {o7['checks']}")
legacy4 = {"date": "2026-11-30", "three": [{"ref": 4, "what": "南米の鉱山の操業停止が報じられている。", "urls": ["https://www.example-news.com/c"]}]}
ok(A.build(copy.deepcopy(BASE), legacy4)["checks"]["dropped_answer"], "v の無い古い答えは 2倍以上の番号（3つ）までしか指せない")
v2bad = {"v": 2, "date": "2026-11-30", "three": [{"kind": "night", "ref": 99, "what": "鉱山の話が報じられている。", "urls": ["https://www.example-news.com/c"]}]}
ok(A.build(copy.deepcopy(BASE), v2bad)["checks"]["dropped_answer"], "v2 でも一覧に無い番号は落とす")
w = {"v": 2, "date": "2026-11-30", "three": [{"kind": "today", "what": "日本時間の今夜22時30分に米国の雇用の統計が出る予定。", "urls": ["https://www.example-news.com/t"]}]}
ok(SK(A.build(copy.deepcopy(BASE), w), "three")["items"][0]["kind"] == "today", "時刻（何時何分）は書いてよい")
w = {"v": 2, "date": "2026-11-30", "three": [{"kind": "us", "what": "米国の長期金利が10年ぶりの水準と報じられている。", "urls": ["https://www.example-news.com/t"]}]}
ok(A.build(copy.deepcopy(BASE), w)["checks"]["dropped_answer"], "月日時分のほかの数字は v2 でも落とす")
o8 = A.build(copy.deepcopy(QUIET), {"v": 2, "date": "2026-11-30", "three": [
    {"kind": "us", "what": "米国の中央銀行の高官が講演した。", "urls": ["https://www.example-news.com/u"]}]})
ok(SK(o8, "three")["mode"] == "news" and len(SK(o8, "three")["items"]) == 1 and not o8["checks"]["dropped_lines"], "静かな朝でも米国の出来事から出せる")

# 5c. 二重に取り込んでも同じ結果（answer_sha）
with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    (tdp / "st.json").write_text(json.dumps(BASE, ensure_ascii=False), encoding="utf-8")
    (tdp / "ans.json").write_text(json.dumps(V2, ensure_ascii=False), encoding="utf-8")
    argv0 = sys.argv
    try:
        sys.argv = ["ai_next.py", "build", str(tdp / "st.json"), "--answer", str(tdp / "ans.json"), "--docs", str(tdp / "docs")]
        A.main()
        day = tdp / "docs" / "ai_next" / "2026-11-30.json"
        first = day.read_bytes()
        ok(json.loads(first).get("answer_sha"), "answer_sha を残す")
        A.main()
        ok(day.read_bytes() == first, "同じ答えの2回目は書き直さない")
    finally:
        sys.argv = argv0

# 6. 書き出し
with tempfile.TemporaryDirectory() as td:
    docs = Path(td) / "docs"
    docs.mkdir()
    (docs / "ai_analysis.json").write_text('{"latest": {"date": "2026-11-30"}}', encoding="utf-8")
    before = {p.name: p.read_bytes() for p in docs.iterdir()}
    A.write_docs(A.build(copy.deepcopy(BASE)), BASE, docs)
    names = sorted(str(p.relative_to(docs)).replace("\\", "/") for p in docs.rglob("*") if p.is_file())
    ok(names == ["ai_analysis.json", "ai_next.json", "ai_next/2026-11-30.json", "ai_next/index.json", "ai_next_log.json"], f"書くのは ai_next* だけ {names}")
    ok((docs / "ai_analysis.json").read_bytes() == before["ai_analysis.json"], "いまの朝刊の JSON に触らない")
    # 見本は本番を上書きしない
    smp = copy.deepcopy(BASE); smp["horizon"]["start"] = 1
    A.write_docs(A.build(smp, sample=True), smp, docs, sample=True)
    idx = json.loads((docs / "ai_next" / "index.json").read_text(encoding="utf-8"))
    log = json.loads((docs / "ai_next_log.json").read_text(encoding="utf-8"))
    ok(idx["items"][0]["sample"] is False and log["items"][0]["start"] == 58970, "見本は本番の記録を上書きしない")

# 7. 答え合わせ
st = copy.deepcopy(BASE)
st["date"] = "2026-11-16"
st["horizon"]["5"].update(lo80=55000, hi80=60000, deep_line=57000)
st["n225_recent"] = [["2026-11-16", 58800, 59000, 58500, 58900], ["2026-11-17", 58000, 58100, 56900, 57000],
                     ["2026-11-18", 57000, 57200, 56500, 56800], ["2026-11-19", 56800, 57000, 56000, 56500],
                     ["2026-11-20", 56500, 56700, 55800, 56437]]
lg = A.update_log({}, st)
r5 = lg["items"][0]["5"]["result"]
ok(r5["close"] == 56437 and r5["in80"] is True and r5["deep"] is True and "result" not in lg["items"][0]["10"], "5営業日の答え合わせ・10営業日はまだ")
ok(lg["summary"]["5"] == {"n": 1, "in50": int(r5["in50"]), "in80": 1, "deep": 1}, "集計（見本は入れない・5割の帯も数える）")
ok(lg["items"][0]["day1"]["same_dir"] is True, "当日の終値が先物と同じ向きか")

# 8. 時刻の見張り
J = A.JST
ok(A.guard(datetime(2026, 12, 1, 6, 6, tzinfo=J)), "火曜 6:06 は書く")
ok(not A.guard(datetime(2026, 12, 1, 11, 39, tzinfo=J)), "遅れた定時（11:39）は書かない")
ok(not A.guard(datetime(2026, 11, 29, 6, 6, tzinfo=J)), "日曜は書かない")
ok(not A.guard(datetime(2026, 11, 23, 6, 6, tzinfo=J)), "祝日（勤労感謝の日の振替）は書かない")

# 9. workflow
try:
    import yaml
    y = yaml.safe_load((ROOT / ".github" / "workflows" / "ai-morning-prep.yml").read_text(encoding="utf-8"))
    steps = y["jobs"]["prep"]["steps"]
    names = [s["name"] for s in steps]
    k = names.index("Push prompt branch")
    nx = [s for s in steps if s["name"].startswith("Next form")]
    ok(len(nx) == 4 and all(names.index(s["name"]) > k for s in nx), "新しい手順はいまの朝刊の手順のあと")
    ok(all(s.get("continue-on-error") is True and "always()" in str(s.get("if", "")) for s in nx), "新しい手順は失敗しても job を落とさない")
    # 2026-12-02〜 そのあとに相場の風予報（Kaze）の1手順（tests/test_kaze.py で確かめる）
    tail = [n for n in names if n.startswith(("Next form", "Kaze"))]
    ok(names[-len(tail):] == tail and tail[:len(nx)] == [s["name"] for s in nx], "新しい手順は最後（風予報はさらにそのあと）")
    ok(all("ai_analysis.json" not in str(s.get("run", "")) and not re.search(r"(?<!NEXT_)PROMPT\.txt", str(s.get("run", ""))) and "inputs.txt" not in str(s.get("run", ""))
           for s in nx), "新しい手順はいまの朝刊のファイルに触らない")
    # 2026-12-01 夜〜 拾い直し（pipeline-morning.yml の別の job）。朝の関門の job はそのまま・関門を赤くしない・いまの朝刊に触らない
    pm = yaml.safe_load((ROOT / ".github" / "workflows" / "pipeline-morning.yml").read_text(encoding="utf-8"))
    gate = pm["jobs"]["morning-gate"]
    ok(gate == {"uses": "./.github/workflows/data-healthcheck.yml", "with": {"mode": "morning"}, "secrets": "inherit"}, "朝の関門の job は変えていない")
    sw = pm["jobs"].get("ai-next-sweep") or {}
    swrun = " ".join(str(s.get("run", "")) for s in sw.get("steps", []))
    ok(sw.get("continue-on-error") is True and "needs" not in sw and "needs" not in gate, "拾い直しは関門と別・待ち合わせなし・失敗しても赤くしない")
    ok("gh workflow run ai-next-ingest.yml" in swrun and "ai-next/" in swrun and not re.search(r"ai-prompt|ai-morning|ai_analysis|PROMPT\.txt|inputs\.txt", swrun),
       "拾い直しが起こすのは ai-next-ingest だけ（いまの朝刊のブランチ・ファイルに触らない）")
    ok(sw.get("permissions") == {"actions": "write", "contents": "read"}, "拾い直しの権限は workflow を起こす・読むだけ")
    ing = yaml.safe_load((ROOT / ".github" / "workflows" / "ai-next-ingest.yml").read_text(encoding="utf-8"))
    ing_on = ing.get("on") or ing.get(True)
    ing_run = " ".join(str(s.get("run", "")) for s in ing["jobs"]["ingest"]["steps"])
    ok(ing_on["push"]["branches"] == ["ai-next/**"] and ing["concurrency"]["group"] == "ai-next-ingest", "取り込みは ai-next/** だけ・いまの朝刊と別の concurrency")
    ok(not re.search(r"ai-prompt/|ai-morning/|ai_analysis|(?<!NEXT_)PROMPT\.txt|inputs\.txt|ai_record", ing_run), "取り込みはいまの朝刊のブランチ・ファイルに触らない")
    # いまの朝刊の ingest・採点・prep の前半は ai-next を知らない（新しい形の変更が入り込んでいない）
    for f in ("ai-morning-ingest.yml", "ai-record.yml", "ai-today-result.yml"):
        ok("ai-next" not in (ROOT / ".github" / "workflows" / f).read_text(encoding="utf-8") and "ai_next" not in (ROOT / ".github" / "workflows" / f).read_text(encoding="utf-8"),
           f"{f} は新しい形に触れていない")
    k_prep = [s for s in steps if not s["name"].startswith("Next form")]
    ok(not any("ai_next" in str(s.get("run", "")) or "ai-next" in str(s.get("run", "")) for s in k_prep), "prep のいまの朝刊の手順は新しい形に触れていない")
except ImportError:
    print("（yaml が無いので workflow の確かめは飛ばした）")

# 10. 新しい形のコードは、いまの朝刊のファイルを書かない（ai_next.py・morning_stats.py の中に書き込み先として出てこない）
for f in ("ai_next.py", "morning_stats.py"):
    src = (ROOT / f).read_text(encoding="utf-8")
    ok(not re.search(r"""["'](?:docs/)?(?:ai_analysis|ai_record|ai_today_result)\.json["']|["'](?:PROMPT|inputs)\.txt["']|ai-prompt/|ai-morning/""", src),
       f"{f} はいまの朝刊の inputs・PROMPT・ai_analysis・採点・ブランチを名指ししない")

# 11. 予定・前日の日本株の材料（morning_stats.day_context。ネットに出ない・公開 JSON だけ）
try:
    import morning_stats as MS
    from datetime import date as _d
    with tempfile.TemporaryDirectory() as td:
        dd = Path(td)
        (dd / "event_score.json").write_text(json.dumps({"schedule": [
            {"d": "2026-12-01", "k": "fomc", "t": "FOMC結果発表", "time": "午前4:00", "iso": "2026-12-01T04:00:00+09:00"},
            {"d": "2026-11-30", "k": "cpi", "t": "米CPI", "time": "22:30", "iso": "2026-11-30T22:30:00+09:00"},
            {"d": "2026-12-01", "k": "boj", "t": "日銀会合 結果発表", "time": "昼ごろ", "iso": "2026-12-01T12:00:00+09:00"},
            {"d": "2026-12-04", "k": "payroll", "t": "米雇用統計", "time": "22:30", "iso": "2026-12-04T22:30:00+09:00"},
            {"d": "2026-12-20", "k": "sq", "t": "遠い予定", "time": "寄付", "iso": "2026-12-20T09:00:00+09:00"}]}, ensure_ascii=False), encoding="utf-8")
        (dd / "kessan.json").write_text(json.dumps({"days": [{"d": "2026-12-01", "n": 7, "major": 1, "items": [
            {"n": "大きな会社", "maj": True}, {"n": "小さな会社", "maj": False}]}]}, ensure_ascii=False), encoding="utf-8")
        (dd / "sector_moves.json").write_text(json.dumps({"dates": ["2026-11-27", "2026-11-30"], "mkt": {"etf": [0.1, 0.76]}, "items": [
            {"s": "非鉄金属", "w": [0, 2.5]}, {"s": "陸運業", "w": [0, -1.2]}, {"s": "銀行業", "w": [0, 0.3]}]}, ensure_ascii=False), encoding="utf-8")
        (dd / "stophigh.json").write_text(json.dumps({"days": {"2026-11-30": {"close_high": 5, "close_low": 1}}}), encoding="utf-8")
        cx = MS.day_context(_d(2026, 12, 1), _d(2026, 11, 30), dd, 0.65)
        ok([x["t"] for x in cx["events"]["night"]] == ["FOMC結果発表", "米CPI"] and [x["t"] for x in cx["events"]["today"]] == ["日銀会合 結果発表"]
           and [x["t"] for x in cx["events"]["week"]] == ["米雇用統計"], f"予定を夜の窓・今日・1週間に分ける {cx.get('events')}")
        ok(cx["kessan"] == {"n": 7, "major": 1, "major_names": ["大きな会社"]}, "今日の決算の予定")
        jp = cx["jp_prev"]
        ok(jp["n225"] == 0.65 and jp["topix_etf"] == 0.76 and [x["s"] for x in jp["up"]] == ["非鉄金属", "銀行業"] and [x["s"] for x in jp["down"]] == ["陸運業"]
           and jp["stop_high"] == 5, f"前日の日本株 {jp}")
        cx2 = MS.day_context(_d(2026, 12, 2), _d(2026, 12, 1), dd)
        ok("jp_prev" not in cx2, "対象日が前営業日でない JSON は使わない")
        ok(MS.day_context(_d(2026, 12, 1), _d(2026, 11, 30), dd / "nothing") == {}, "JSON が無くても止まらない")
    # 12. 朝の先物（pick_fut）: 15分足・朝6時05分までに閉じた足・米国の最後の取引日の足・前日終値との取り違え
    import pandas as pd
    J = "Asia/Tokyo"

    def bars(rows):
        return pd.Series([v for _, v in rows], index=pd.DatetimeIndex([pd.Timestamp(t, tz=J) for t, _ in rows]))
    h = bars([("2026-11-30 15:00", 60070.0), ("2026-12-01 05:30", 59960.0), ("2026-12-01 05:45", 59955.0), ("2026-12-01 06:00", 59970.0)])
    x, why = MS.pick_fut(h, _d(2026, 12, 1), _d(2026, 11, 30), 60070.75)
    ok(x and x["value"] == 59955.0 and x["time"] == "2026-12-01 06:00" and x["bar_ct"] == "2026-11-30 15:00",
       f"6時05分までに閉じた最後の15分足（12/1 の朝は 59,955円）{x} {why}")
    x, why = MS.pick_fut(bars([("2026-11-30 15:00", 60070.0)]), _d(2026, 12, 1), _d(2026, 11, 30), 60070.75)
    ok(x is None and "古い" in why, f"前日15時の足（夜の値が無い）は使わない {why}")
    x, why = MS.pick_fut(bars([("2026-12-01 05:45", 60070.0)]), _d(2026, 12, 1), _d(2026, 11, 30), 60070.75)
    ok(x is None and "取り違え" in why, f"前日の日経平均の終値と同じ値は使わない {why}")
    x, why = MS.pick_fut(bars([("2026-11-26 13:45", 57500.0)]), _d(2026, 11, 27), _d(2026, 11, 26), 57499.16)
    ok(x is None and "古い" in why, "米国の祝日（感謝祭）で、前の取引日の足しか無い朝は使わない")
    x, why = MS.pick_fut(bars([("2026-11-28 02:45", 58995.0)]), _d(2026, 11, 30), _d(2026, 11, 27), 58711.11)
    ok(x and x["value"] == 58995.0, f"月曜の朝は金曜（米国）の短縮取引の最後の足 {why}")
    x, why = MS.pick_fut(bars([("2026-07-01 05:45", 40000.0)]), _d(2026, 7, 1), _d(2026, 6, 30), 39000.0)
    ok(x and x["bar_ct"] == "2026-06-30 16:00", f"夏時間: 6時の足はシカゴの16時 {x} {why}")
    ok(MS.pick_fut(None, _d(2026, 12, 1), _d(2026, 11, 30), 1.0)[0] is None, "15分足が取れなければ使わない")
    ok(MS.pick_fut(bars([("2026-12-01 06:00", 59970.0)]), _d(2026, 12, 1), _d(2026, 11, 30), 1.0)[0] is None, "6時05分より後に閉じる足は使わない")
    src = (ROOT / "morning_stats.py").read_text(encoding="utf-8")
    ok("CME日経先物（円建て・日足の最後の値）" not in src, "本番の朝に日足の終値を先物として使わない")
except ImportError as e:
    print(f"（{e} が無いので day_context・先物の確かめは飛ばした）")

print("NG" if NG else "OK", f"(不一致 {NG})")
sys.exit(1 if NG else 0)
