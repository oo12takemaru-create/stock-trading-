# -*- coding: utf-8 -*-
"""アーサーの声と予想（2026-12-09・_設計_アーサーの声_戦う朝刊_2026-12-08.md）のテスト。ネットにつながない・数字は作り物
python -X utf8 tests/test_arthur_call.py

  1. 入力データから前日の終値・先物の差を読む
  2. 今日の予想（today_call）: 向き・根拠・外れ線は機械が入れる・先物と逆の印
  3. X の朝の1本（x_morning）: 1行目は予想・節目・先物と逆の印・幅・数字3つ・問いかけ・ハッシュタグ・リンク・AI/朝刊/構え/守り
  4. 今週の予想の途中経過（call_note）: 材料のある日だけ・向きを変えるのは週1回まで
  5. 「予想」はアーサーの文だけ通す・ほかの使わない言葉は止める・本体の語の検査（穴をふさぐ）
  6. 機械の構えと逆の印（finalize）・プロンプトの形
  7. 採点: 夕方の速報（ai_today_result.call_result）・成績表（ai_record.build_calls / build_week_calls）
  8. 朝の1通の1行（notify_morning.call_line）
"""
import json
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai_morning_extra as X  # noqa: E402
import ai_analysis  # noqa: E402

NG = 0
TMP = Path(tempfile.mkdtemp())
JST = timezone(timedelta(hours=9))


def ok(cond, label):
    global NG
    if not cond:
        NG += 1
        print("  NG", label)


SRC = "\n".join([
    "# AI朝刊 入力データ",
    "## 市場の値動き",
    "日経平均: 57,434.77 (前日-6.0% / 5日-11.2%)",
    "VIX: 25.64 (前日-9.0% / 5日+32.0%)",
    "## 日経先物(CME)と寄り付き想定",
    "CME日経先物(円建て): 58,235円 / 現物終値: 57,435円 / 乖離 +1.39%",
    "→ 先物ベースの寄り付き想定: 現物比+1.4%程度(58,235円近辺)でのスタートが示唆される",
    "## 機関投資家・投機筋データ(当サイト独自集計・週次)",
    "[JPX投資部門別売買 11/2〜11/6]", "  海外投資家: ネット+304億円 (前週-1,234億円)",
    "## 深掘りの材料（当サイトの集計・数字だけ）",
    "SOX: 前日+4.21%。同じ動きの翌日に日経平均が上がったのは過去179回で78.2%",
])
SRC_DN = SRC.replace("乖離 +1.39%", "乖離 -1.39%")

# ── 1. 入力から読む ──
ok(X.prev_close(SRC) == 57434.77, f"前日の終値 {X.prev_close(SRC)}")
ok(X.futures_gap(SRC) == 1.39 and X.futures_gap(SRC_DN) == -1.39, "先物の差")
ok(X.prev_close("日経平均の話") is None and X.futures_gap("") is None, "無ければ None")
ok(X.fut_side(1.39) == "up" and X.fut_side(-0.1) == "down" and X.fut_side(0) is None and X.fut_side(None) is None, "先物の向き")
ok(X.call_hit("up", 0.5) is True and X.call_hit("up", 0) is False and X.call_hit("down", -0.1) is True
   and X.call_hit("down", 0) is False and X.call_hit("up", None) is None, "採点（同値は外れ）")


def run(d, src=SRC, today="2026-11-09", dst=None):
    return X.check_extras(d, src, str(dst or TMP / "none.json"), today)


# ── 2. 今日の予想 ──
TC = {"side": "up", "reason": "SOXが前日+4.21%。この翌日に日経平均が上がったのは過去179回で78.2%。", "line": 1}
d = {"today_call": dict(TC)}
ok(run(d) == {} and d["today_call"]["line"] == 57434.77 and d["today_call"]["vs_futures"] is False
   and d["today_call"]["fut_side"] == "up" and d["today_call"]["fut_gap"] == 1.39, f"今日の予想は通り、外れ線は機械が入れる {d}")
d = {"today_call": dict(TC)}
run(d, SRC_DN)
ok(d["today_call"]["vs_futures"] is True, "先物と逆の向きなら印")


def drop(field, value, src=SRC, want=None, extra=None, today="2026-11-09"):
    d = dict(extra or {})
    d[field] = value
    r = run(d, src, today)
    good = field in r and field not in d
    if want:
        good = good and want in r[field]
    ok(good, f"{field} が外れる（{want}） → {r}")


drop("today_call", dict(TC, side="flat"), want="up か down")
drop("today_call", dict(TC, reason="SOXが前日+9.87%"), want="入力に無い数字")
drop("today_call", dict(TC, reason="あ" * 61), want="60字")
drop("today_call", dict(TC, reason="上げの好機。狙い目です"), want="狙い目")
drop("today_call", TC, src=SRC.replace("日経平均: 57,434.77", "日経: 57,434.77"), want="前日の終値")
# 個別銘柄の予想の形（目標株価）は号ごと止める（BANNED_PATTERNS）
d = {"today_call": dict(TC, reason="目標株価は上")}
ai_analysis.check_extras(d, SRC, str(TMP / "none.json"), "2026-11-09")
ok("today_call" not in d, "目標株価は外れる（朝刊の禁止パターン）")

# ── 3. X の朝の1本 ──
XM = ("今日の日経平均、私の予想は「上で引ける」です。\n"
      "根拠は昨夜の米半導体指数+4.21%。この翌日に日経が上がったのは78.2%。\n"
      "外れの線は金曜の終値57,435円。15:30にこれより下なら、私の負けです。\n"
      "#日経平均")
d = {"today_call": dict(TC), "x_morning": XM}
r = run(d)
ok(r == {} and d["x_morning"] == XM, f"よい X の文は通る {r}")
ok(X.x_len(XM) <= 280, f"X の重み {X.x_len(XM)}")
# 先物と逆を張る日は印を機械が足す
d = {"today_call": dict(TC), "x_morning": XM}
run(d, SRC_DN)
ok("x_morning" in d and d["x_morning"].splitlines()[1] == "先物と逆を張ります。", f"先物と逆の印 {d.get('x_morning')}")
d = {"today_call": dict(TC), "x_morning": XM.replace("です。\n", "です。先物と逆を張ります。\n", 1)}
run(d, SRC_DN)
ok(d.get("x_morning", "").count("先物と逆") == 1, "印を自分で書いていれば足さない")
TCX = {"today_call": dict(TC)}
drop("x_morning", "根拠はSOX+4.21%。\n今日の予想は「上で引ける」。\n外れの線は57,435円。\n#日経平均", want="1行目", extra=TCX)
drop("x_morning", XM.replace("上で引ける", "下で引ける"), want="1行目", extra=TCX)
drop("x_morning", XM + "\n下で引けるかもしれない", want="逆の向き", extra=TCX)
drop("x_morning", XM.replace("78.2%", "77.7%"), want="入力に無い数字", extra=TCX)
drop("x_morning", XM.replace("金曜の終値57,435円", "金曜の終値"), want="節目", extra=TCX)
drop("x_morning", XM.replace("#日経平均", "#日経平均 #株式投資"), want="ハッシュタグ", extra=TCX)
drop("x_morning", XM.replace("#日経平均", ""), want="ハッシュタグ", extra=TCX)
drop("x_morning", XM.replace("私の負けです。", "私の負けです。https://kaburadar.jp"), want="リンク", extra=TCX)
drop("x_morning", XM.replace("私の予想", "AIの予想"), want="AI", extra=TCX)
drop("x_morning", XM.replace("根拠は", "朝刊の根拠は"), want="朝刊", extra=TCX)
drop("x_morning", XM.replace("根拠は", "構えは守り。根拠は"), want="構え", extra=TCX)
drop("x_morning", XM.replace("私の負けです。", "私の負けです。上げ幅は1%"), want="幅", extra=TCX)
drop("x_morning", XM.replace("78.2%。", "78.2%。VIXは25.64。"), want="3つまで", extra=TCX)
drop("x_morning", XM.replace("私の負けです。", "私の負けです。あなたは？"), want="週の最初", extra=TCX, today="2026-11-11")
d = {"today_call": dict(TC), "x_morning": XM.replace("私の負けです。", "私の負けです。あなたは？")}
ok(run(d, today="2026-11-09") == {}, "週の最初の号（月曜）は問いかけを通す")
drop("x_morning", XM.replace("根拠は", "海外投資家+304億円。根拠は").replace("この翌日に日経が上がったのは78.2%。", ""),
     want="JPX", extra=TCX)
drop("x_morning", XM, want="today_call が無い")
drop("x_morning", XM + "\n" + "あ" * 80, want="280", extra=TCX)
drop("x_morning", XM.replace("根拠は", "チャンスです。根拠は"), want="チャンス", extra=TCX)

# ── 4. 今週の予想の途中経過 ──
SRC_P = SRC + "\n## 今週の問い（機械で判定できる形）\n" + X.WEEKP_MARK + "（11/10 の終値）: 終値 58,000円 → いまは上回っている"
d = {"call_note": {"body": "いまは負け側です。それでも変えません。", "change": "x"}}
ok(run(d, SRC_P, "2026-11-11") == {} and d["call_note"] == {"body": "いまは負け側です。それでも変えません。", "change": False},
   f"途中経過は通る（change は true だけ真） {d}")
drop("call_note", {"body": "いまは負け側です。"}, want="途中経過が入力に無い")
drop("call_note", {"body": "い" * 61}, src=SRC_P, want="60字", today="2026-11-11")
dstc = TMP / "cn.json"
dstc.write_text(json.dumps({"latest": {"date": "2026-11-10", "call_note": {"body": "変えます", "change": True}},
                            "history": [{"date": "2026-11-06", "call_note": {"body": "先週", "change": True}}]},
                           ensure_ascii=False), encoding="utf-8")
ok(X.week_changes(str(dstc), "2026-11-09", "2026-11-11") == 1, "今週の向きの変更を数える（先週の分は数えない）")
d = {"call_note": {"body": "もう一度変えます。", "change": True}}
r = X.check_extras(d, SRC_P, str(dstc), "2026-11-11")
ok("call_note" in r and "週1回" in r["call_note"], f"週2回目の変更は外れる {r}")

# ── 5. 「予想」はアーサーの文だけ・ほかの言葉 ──
ok(X.banned_word("今日の予想は上です", X.ARTHUR_ALLOW) is None, "アーサーの文では予想を通す")
ok(X.banned_word("今日の予想は上です") == "予想", "allow を渡さない所（ほかのページ用）では止める")
for w, t in [("過熱", "上げが過熱"), ("天井", "天井が近い"), ("警戒", "警戒が要る"), ("要注意", "要注意の日"),
             ("儲かる", "儲かる日"), ("資金流入", "資金流入が続く"), ("資金流入", "資金の流出"), ("候補", "候補は3つ"),
             ("リアルタイム", "リアルタイムで"), ("底", "底打ちの形"), ("底", "底堅い"), ("面白い", "面白い形"),
             ("有望", "有望な業種"), ("チャンス", "好機でチャンス")]:
    ok(X.banned_word(t, X.ARTHUR_ALLOW) == w, f"「{t}」→ {w}")
for t in ["到底届かない", "徹底して見る", "根底にある", "底流にある金利"]:
    ok(X.banned_word(t, X.ARTHUR_ALLOW) is None, f"「{t}」は通す")
BASE = {"headline": "6%の急落の翌朝です。今週は戻す週と予想します", "stance": "defense", "stance_shift": "",
        "stance_reason": "構えは守りのままです。日経平均は5日で11.2%下げました。ただ、今日の予想は上です。",
        "turn_attack": "日経が25日線を回復すれば", "turn_defense": "VIXが30を超えれば",
        "today_watch": "15:30に57,434円を上回るか。外国人の売り越しが続くかも見たい。",
        "review": {"prev_date": "2026-11-06", "prev_stance": "defense", "result": "前回の守りは当たりました。"},
        "world_flow": [{"theme": "金利", "body": "米10年債は4.86%。円売りは一服、海外投資家の週次売買は買い越しに戻った。"}],
        "sectors": [{"name": "半導体", "bias": "up", "match": [], "reason": "SOX+4.21%。大口の売り増しは減った"}],
        "debate": {"bull": ["SOX+4.21%で寄りは高い", "先物は+1.39%"], "bear": ["5日で-11.2%", "VIX25.64"],
                   "verdict": "機械の判定は守りで、最下段のため据え置き。"}}
ok(X.body_words_err(BASE) is None, f"本体: 予想・需給の名詞（売り越し・円売り・売り増し・海外投資家の）は通る {X.body_words_err(BASE)}")
ok(ai_analysis.validate(json.loads(json.dumps(BASE))) is None, "caution が無くても本体は通る（today_watch に吸収）")
for k, v, want in [("headline", "上げが過熱した朝", "過熱"), ("stance_reason", "今日は押し目買いの日です", "買い"),
                   ("today_watch", "戻り売りに気をつけたい", "売り"), ("caution", "天井が近い", "天井"),
                   ("review", {"prev_date": "x", "prev_stance": "x", "result": "警戒が当たりました"}, "警戒"),
                   ("world_flow", [{"theme": "資金流入", "body": "x"}], "資金流入"),
                   ("sectors", [{"name": "銀行", "bias": "up", "match": [], "reason": "おすすめの業種"}], "おすすめ"),
                   ("debate", {"bull": ["底打ちの形で+1%", "x1"], "bear": ["y1", "y2"], "verdict": "z"}, "底"),
                   ("headline", "評論家の山田氏が言うには上", "人")]:
    b = json.loads(json.dumps(BASE))
    b[k] = v
    e = ai_analysis.validate(b, strict_body=True)
    ok(e is not None and want in e, f"本体の {k} に「{want}」→ 厳しくすると号ごと落ちる {e}")
    # 2026-12-09 統括: 当面は止めない（既定）。落ちた語は記録だけで朝刊は出す
    b = json.loads(json.dumps(BASE))
    b[k] = v
    ok(ai_analysis.validate(b) is None, f"本体の {k} に「{want}」→ 既定（STRICT_BODY_WORDS なし）では止めない")
import os  # noqa: E402
os.environ["STRICT_BODY_WORDS"] = "1"
b = json.loads(json.dumps(BASE))
b["headline"] = "上げが過熱した朝"
ok("過熱" in (ai_analysis.validate(b) or ""), "STRICT_BODY_WORDS=1 なら本体の語で号ごと止める")
del os.environ["STRICT_BODY_WORDS"]
b = json.loads(json.dumps(BASE))
b["headline"] = "目標株価の話"
ok("目標株価" in (ai_analysis.validate(b) or ""), "目標株価は（既定でも）号ごと落ちる")
# アーサーの新しい欄は今までどおり厳しい: 落ちたらその欄だけ外し、本体は出す
b = json.loads(json.dumps(BASE))
b["one_line"] = "上げが過熱した朝"
dr = X.check_extras(b, "日経平均: 59,623.36 (前日比 -0.54%)\n", str(Path(tempfile.mkdtemp()) / "none.json"), "2026-12-08")
ok("one_line" in dr and "one_line" not in b and ai_analysis.validate(b) is None, f"新しい欄に禁止語 → その欄だけ外して本体は出す {dr}")

# ── 6. 構えと逆の印・プロンプト ──
# finalize のうちネットを使う所（スコアボード・号数・今日の記録）は止める
import types  # noqa: E402
ai_analysis.build_scoreboard = lambda now: {}
ai_analysis.issue_no = lambda *a, **k: None
sys.modules["day_record"] = types.SimpleNamespace(today_record=lambda: None)
dst = TMP / "ai_analysis.json"
data = json.loads(json.dumps(BASE))
data["today_call"] = {"side": "up", "reason": "x", "line": 57434.77}
now = datetime(2026, 11, 9, 6, 20, tzinfo=JST)
try:
    ai_analysis.finalize(data, "test", {"total": -4, "axes": []}, "defense", None, str(dst), now)
    L = json.loads(dst.read_text(encoding="utf-8"))["latest"]
    ok(L["today_call"]["vs_stance"] is True, "構え（守り）と逆の予想（上）に印")
except Exception as e:
    ok(False, f"finalize が動かない: {e}")
data = json.loads(json.dumps(BASE))
data["stance"] = "neutral"
data["today_call"] = {"side": "down", "reason": "x", "line": 1.0}
try:
    ai_analysis.finalize(data, "test", {"total": 0, "axes": []}, "neutral", None, str(dst), now)
    L = json.loads(dst.read_text(encoding="utf-8"))["latest"]
    ok(L["today_call"]["vs_stance"] is False, "中立の日は逆の印を付けない")
except Exception as e:
    ok(False, f"finalize が動かない: {e}")
p = ai_analysis.build_prompt(str(TMP / "none.json"), SRC, "2026-11-09")
ok("マクロアナリスト" not in p and "アーサー・グレイ" in p and "株レーダーのエコノミスト" in p, "冒頭はアーサーの声")
ok("〜の可能性」「〜になりやすい」の表現を使う" not in p and "外しました" in p, "厳守と review の書き方")
ok("先の値動きを言い当てる言い方" not in p, "新しい欄の「言い当てない」の指示は外した")
sch = p.split("# 出力")[1]
ok('"today_call"' in sch and '"x_morning"' in sch and '"caution"' not in sch and '"call_note"' in sch, "スキーマ")
body = sch[sch.index("{"):sch.rindex("}") + 1]
ok(body.count("{") == body.count("}"), "スキーマの括弧が釣り合う")
ok("資金が流入した" not in ai_analysis.PROMPT_TEMPLATE, "入力の見出しに「資金が流入した」を使わない")

# ── 7. 採点 ──
import ai_today_result as R  # noqa: E402
L = {"date": "2026-11-10", "stance": "defense",
     "today_call": {"side": "up", "line": 57434.77, "fut_side": "up", "vs_futures": False, "vs_stance": True}}
rec = {"call": {"rows": [{"d": "2026-11-09", "a": "down", "f": "up", "ret": 2.33},
                         {"d": "2026-10-31", "a": "up", "f": None, "ret": 1.0}]}}
c = R.call_result(L, rec, [], 2.0, "2026-11-10")
ok(c and c["hit"] is True and c["fut_hit"] is True and c["month"] == {"win": 1, "lose": 1}
   and c["total"] == {"win": 2, "lose": 1} and c["fut_total"] == {"win": 2, "lose": 0} and c["vs_stance"] is True,
   f"夕方の速報: 今日の予想と先物の基準 {c}")
ok(R.call_result({"date": "x"}, rec, [], 1.0, "x") is None, "今日の予想が無い号は出さない")
import ai_record as AR  # noqa: E402
st = {"2026-11-09": {"stance": "defense", "call": {"side": "up", "fut_side": "up", "vs_stance": True}},
      "2026-11-10": {"stance": "defense", "call": {"side": "down", "fut_side": "up", "vs_futures": True}},
      "2026-11-11": {"stance": "defense", "call": None},
      "2026-11-12": {"stance": "defense", "call": {"side": "up", "fut_side": None}}}
same = {"2026-11-09": 2.33, "2026-11-10": 0.5, "2026-11-11": -1.0, "2026-11-12": 0.0}
b = AR.build_calls(st, same)
ok(b["n"] == 3 and b["arthur"]["win"] == 1 and b["arthur"]["lose"] == 2 and b["futures"]["win"] == 2
   and b["futures"]["lose"] == 0 and b["against_futures"]["n"] == 1 and b["against_futures"]["lose"] == 1
   and b["against_stance"]["n"] == 1, f"成績表: アーサーと先物の基準（先物が0の日は基準に数えない） {b}")
closes = {}
d0 = date(2026, 10, 1)
for i in range(60):
    dd = d0 + timedelta(days=i)
    if dd.weekday() < 5:
        closes[dd.isoformat()] = 50000 + i * 10.0
wq = {"id": "week_up", "kind": "level", "level": 50300.0, "q": "先週末を上回るか", "side": "no"}
wk = AR.build_week_calls({"2026-11-09": {"wq": wq}, "2026-11-10": {"wq": wq}}, closes)
r0 = wk["rows"][0] if wk["rows"] else {}
ok(len(wk["rows"]) == 1 and r0.get("judge_on") == "2026-11-13" and r0.get("hit") is True and r0.get("a_hit") is False
   and wk["lose"] == 1, f"今週の予想は週の最後の営業日の終値で採点（同じ週は1本） {wk}")

# ── 8. 朝の1通の1行 ──
import notify_morning as N  # noqa: E402
ok(N.call_line({"side": "up", "line": 59623.36}, date(2026, 12, 9)) == "上（12/8 の終値59,623円より上で引ける）",
   f"朝の1通の1行 {N.call_line({'side': 'up', 'line': 59623.36}, date(2026, 12, 9))}")
ok(N.call_line({"side": "down", "line": 59623.36}, date(2026, 12, 7)).startswith("下（12/4 の終値"), "月曜は前の金曜の終値")
ok(N.call_line(None, date(2026, 12, 9)) is None and N.call_line({"side": "flat", "line": 1}, date(2026, 12, 9)) is None, "無い日は None")
ok(not N.BANNED.search(N.call_line({"side": "up", "line": 1.0}, date(2026, 12, 9))), "使わない言葉に当たらない")

print("NG" if NG else "OK", f"(不一致 {NG})")
sys.exit(1 if NG else 0)
