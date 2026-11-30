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


def texts(out):
    return [t for _, _, _, t in A.iter_texts(out["sections"])]


# 1. ふつうの朝
o = A.build(copy.deepcopy(BASE))
ok([s["key"] for s in o["sections"]] == ["open", "three", "after", "horizon", "stance"], "5段の順")
ok(not o["checks"]["dropped_lines"], f"機械の文は検査に通る {o['checks']['dropped_lines']}")
allt = " ".join(texts(o))
ok("58,970円" in allt and "+0.44%" in allt and "2,407回のうち1,754回（73%）" in allt, "段1の数字")
ok("非鉄金属が市場平均より高く始まった朝が、過去81回のうち61回" in allt, "段1の業種の記録")
ok("香港ハンセン（前日）" in allt, "名前の書き方")
s2 = o["sections"][1]
ok(len(s2["items"]) == 3 and all(it["what"] is None for it in s2["items"]), "段2は3つ・何があったかは書かない（機械の版）")
ok("ほかにも" in s2.get("more", ""), "4つ目以降は数だけ")
ok("ほぼ五分五分" in allt and "280回" in allt, "段3は五分五分を数字つきで")
ok("54,337円〜63,529円" in allt and "12月4日（金）" in allt and "1,075回のうち385回（36%）" in allt, "段4の帯と深い下げ")
ok("守り" in allt and "当日の○×には入れません" in allt, "段5は○×の外")
for w in A.BANNED:
    ok(w not in allt, f"機械の文に「{w}」が無い")

# 段3: 五分五分から離れた箱は割合を出さない（強かった側を出さない）
b = copy.deepcopy(BASE); b["box"].update(pct=57, up=120, n=211)
o2 = A.build(b)
t3 = " ".join(o2["sections"][2]["lines"])
ok("57%" not in t3 and "211回" in t3 and "手がかりにはしません" in t3, "五分五分から離れた箱は割合を出さない")

# 2. 先物が取れない朝
b = copy.deepcopy(BASE)
b["missing"] = ["fut", "spx"]; b.pop("fut"); b.pop("gap_stat"); b.pop("box"); b["movers"] = []; b["movers_all"] = 0
b["horizon"]["start_kind"] = "前日の終値（先物が取れなかったため）"; b["horizon"]["start"] = 58711
o3 = A.build(b)
t = " ".join(texts(o3))
ok("先物の値が取れませんでした" in t and o3["sections"][0].get("missing"), "段1: 取れませんでした")
ok("寄ったあとの記録は出しません" in t, "段3: 出さない")
ok("起点は前日の終値の58,711円（先物が取れなかったため）" in t, "段4: 前日の終値を起点に")
ok("米国の市場が休み" in o3["sections"][1].get("empty", ""), "段2: 米国の休み")
ok(not o3["checks"]["dropped_lines"], "取れない朝も検査に通る")

# 3. 大きく動いたものが無い朝
b = copy.deepcopy(BASE); b["movers"] = []; b["movers_all"] = 0
o4 = A.build(b)
ok(o4["sections"][1].get("empty") == "今朝は、ふだんより大きく動いたものはありません。" and not o4["sections"][1]["items"], "0の朝は水増ししない")
b = copy.deepcopy(BASE); b["movers"] = b["movers"][:1]; b["movers_all"] = 1
o5 = A.build(b)
ok(o5["sections"][1].get("few") == "今朝は1つだけです。" and len(o5["sections"][1]["items"]) == 1, "1つの朝は1つだけ")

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
its = o6["sections"][1]["items"]
ok(its[0]["what"] and its[0]["urls"] == ["https://www.example-news.com/a"] and its[0]["url"] == "https://www.example-news.com/a",
   "URL つきの文は載る（禁止のドメインの URL だけ外す）")
ok(any("x.com" in w for w in o6["checks"]["warn"]), "外した URL は注意に残す")
ok(its[1]["what"] is None, "URL の無い文は落とす")
ok(its[2]["what"] is None, "https でない URL の文は落とす")
ok(len(o6["checks"]["dropped_answer"]) == 2 and o6["kind"] == "routine+machine", "落とした数と種類")
ok("ふだんの2.7倍" == its[0]["ratio"] and its[0]["related"][0].startswith("非鉄金属"), "数字は next_stats から（routine は書かない）")


def one(what, urls=("https://www.example-news.com/a",), ref=1, reach=None, date="2026-11-30"):
    o = A.build(copy.deepcopy(BASE), {"date": date, "three": [{"ref": ref, "what": what, "urls": list(urls)}]}, reach=reach)
    return o["sections"][1]["items"][0]["what"], o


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
ok(sum(1 for it in o9["sections"][1]["items"] if it["what"]) == 2, "同じ番号の2つ目は落とす・3つまでしか読まない")
ok(any("同じドメインばかり" in w for w in o9["checks"]["warn"]), "同じドメインばかりは注意だけ")
ok(A.denied("https://www.reuters.com/x") is None and A.denied("https://m.facebook.com/x") == "facebook.com"
   and A.denied("https://www.boj.or.jp/x") is None, "禁止の一覧の当たり方")
ok(A.answer_urls(ans) == ["https://www.example-news.com/a"], "確かめに行く URL は https で禁止のドメインでないものだけ")
p = A.next_prompt(BASE)
ok("1. 銅: +3.5%（ふだんの2.7倍" in p and "2026-11-27 の日本時間16時ごろ" in p and '"ref": 1' in p, "NEXT_PROMPT の材料")
b0 = copy.deepcopy(BASE); b0["movers"] = []
ok("今朝は検索しない" in A.next_prompt(b0), "動きの無い朝は検索しない")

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
ok(lg["summary"]["5"] == {"n": 1, "in80": 1, "deep": 1}, "集計（見本は入れない）")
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
    ok(names[-len(nx):] == [s["name"] for s in nx], "新しい手順は最後")
    ok(all("ai_analysis.json" not in str(s.get("run", "")) and not re.search(r"(?<!NEXT_)PROMPT\.txt", str(s.get("run", ""))) and "inputs.txt" not in str(s.get("run", ""))
           for s in nx), "新しい手順はいまの朝刊のファイルに触らない")
except ImportError:
    print("（yaml が無いので workflow の確かめは飛ばした）")

print("NG" if NG else "OK", f"(不一致 {NG})")
sys.exit(1 if NG else 0)
