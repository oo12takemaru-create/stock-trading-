# -*- coding: utf-8 -*-
"""朝の1通（notify_morning.py）の文面と日付の窓のテスト。docs/ は一時フォルダの偽物を使う"""
import json
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import notify_morning as N   # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"NG {label}: {got!r} != {want!r}")


def ok(cond, label):
    eq(bool(cond), True, label)


tmp = Path(tempfile.mkdtemp())
N.DOCS = tmp


def put(name, obj):
    p = tmp / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


# 今日 2026-11-11（水）→ P1=11/10・P2=11/9・P3=11/6
put("jpx_listed_codes.json", {"codes": ["1111", "2222", "3333", "4444"], "names": ["甲", "乙", "丙", "丁"]})
put("prices.json", {"trade_date": "2026-11-10", "items": {
    "1111": {"p": 1000, "c": 6.2}, "2222": {"p": 500, "c": -4.9}, "3333": {"p": 300, "c": 20.0}, "4444": {"p": 10, "c": -7, "stale": True}}})
put("stophigh.json", {"recent": {"2026-11-10": [{"c": "3333", "k": "close_high", "chg": 20.0}]}})
put("kessan_flash.json", {"days": [
    {"d": "2026-11-09", "items": [{"c": "2222", "q": "2Q", "sales": 100}]},               # P2 は窓の外
    {"d": "2026-11-10", "items": [{"c": "1111", "q": "2Q", "sales": 25000, "sales_yoy": 3.2, "op": 1500, "verdict": "増収増益"},
                                  {"c": "4444", "q": "2Q", "sales": 1, "suspect": True}]}]})
put("edinet_latest.json", {"by_issuer": {
    "2222": [{"d": "2026-11-09", "type": "大量保有", "filer": "テスト株式会社", "ratio": 5.1}],   # (P3, P2] に入る
    "1111": [{"d": "2026-11-10", "type": "変更", "filer": "X", "ratio": 6.0}]}})                    # P1 は翌日に回る
put("karauri.json", {"report_date": "2026-11-10", "moves": [{"c": "2222", "kind": "new"}], "stocks": [{"c": "2222", "d1": 0.6}]})
put("kessan.json", {"days": [{"d": "2026-11-11", "items": [{"c": "4444", "n": "丁社", "q": "第２四半期"}]},
                             {"d": "2026-11-13", "items": [{"c": "2222", "q": "第２四半期"}]}]})   # 週の最初でないので「今週」は出さない
put("radar.json", {"regime": "NEUTRAL", "scanner_timestamp": "2026-11-10T18:01:00"})

F = N.Facts(date(2026, 11, 11))
F.build()
eq((F.p1.isoformat(), F.p2.isoformat(), F.p3.isoformat()), ("2026-11-10", "2026-11-09", "2026-11-06"), "営業日の窓")
L1 = F.lines("1111")
eq(len(L1), 2, "1111 は2行")
ok(L1[0].startswith("決算の発表（第2四半期・11/10）：売上高 250.0億円（前年同期比 +3.2%）"), "決算の数字1行")
ok("前日比 +6.2%" in L1[1], "±5%")
eq(F.lines("3333"), ["終値ストップ高（11/10・前日比 +20.0%）"], "ストップ高の日は値動きを重ねない")
L2 = F.lines("2222")
eq(L2[0], "大口の空売り残高の新しい報告がありました（新規の報告あり・合計が増加・11/10公表）", "空売りは数値なし")
eq(L2[1], "大量保有の報告（新規・11/9提出）：テスト 新規 5.10%", "大量保有は (P3,P2]・新規は「新規 ◯%」")
ok(all("4.9" not in x for x in L2), "−4.9% は出さない")
L4 = F.lines("4444")
eq(L4, ["今日 決算発表の予定（第２四半期）"], "疑わしい決算・約定なしの値動きは出さない")
eq(F.names["4444"], "丁社", "決算予定の社名を使う")

m = N.compose(F, ["1111", "9999"], "a" * 64)
ok(m and m["n"] == 1, "出来事のある銘柄だけ")
ok("a=nstop&t=" + "a" * 64 in m["text"] and "a=nstop&t=" in m["html"], "停止のリンク")
ok("中立（NEUTRAL）" in m["text"], "温度計の1行")
ok("大量保有の報告は1営業日遅れで載ります" in m["text"], "大量保有の遅れの1行")
eq(N.DAILY_CAP, 60, "1日の上限 60 通")
ok("hold.html" in m["text"] and "ai.html" in m["text"], "AI朝刊・AIに聞く")
# 1通型（2026-11-15）: 出来事が無い日も地合いの1通が届き、「あなたの銘柄」の節に1行
m0 = N.compose(F, ["9999"], "a" * 64)
ok(m0 and m0["n"] == 0, "出来事が無くても地合いの1通を作る")
ok("・今日は登録銘柄に予定・大きな動きはありません" in m0["text"] and "今日は登録銘柄に予定・大きな動きはありません" in m0["html"], "出来事なしの1行")
eq(m0["subject"], "【株レーダー】11/11 の地合い｜中立", "件名（出来事なし＝銘柄に触れない）")
ok("ai.html?utm_source=notify" in m0["text"], "AI朝刊の号が無い日も AI朝刊の入口")
ok(not any(N.BANNED.search(x) for c in F.ev for x in F.lines(c)), "出来事の行に使わない言葉が入らない")
# 増収増益などの札: 営業利益が無い会社（IFRS 等）は記録にある利益で判定・判定できなければ付けない
eq(N.flash_verdict({"sales_yoy": 7.4, "op_yoy": 84.3, "np_yoy": 98.9, "verdict": "増収増益"}), "増収増益", "札（営業利益あり）")
eq(N.flash_verdict({"sales_yoy": 8.8, "op_yoy": None, "np_yoy": 40.0, "verdict": None}), "増収増益", "札（営業利益なし→純利益）")
eq(N.flash_verdict({"sales_yoy": 8.8, "ord_yoy": -3.0, "np_yoy": 40.0}), "増収減益", "札（経常利益を純利益より先に）")
eq(N.flash_verdict({"sales_yoy": -1.0, "np_yoy": 5.0}), "減収増益", "札（減収）")
eq(N.flash_verdict({"sales_yoy": 8.8, "op_yoy": None, "np_yoy": None}), None, "札（利益の比較なし→付けない）")
eq(N.flash_verdict({"sales_yoy": None, "np_yoy": 5.0}), None, "札（売上の比較なし→付けない）")

# 並び: 決算の発表 → ストップ高/安・±5% → 空売り/大量保有/分割/配当 → 決算の予定（同じ段はボードの順）
m2 = N.compose(F, ["4444", "2222", "3333", "1111"], "b" * 64)
order = [m2["text"].index(f"（{c}）") for c in ("1111", "3333", "2222", "4444")]
eq(order, sorted(order), "重い出来事の銘柄から並ぶ")
eq(m2["subject"], "【株レーダー】甲：決算の発表ほか3銘柄｜11/11 朝の1通", "件名（出来事のある日はいちばん重い銘柄の名前を前に・2026-12-12）")
eq(m["subject"], "【株レーダー】甲：決算の発表｜11/11 朝の1通", "件名（1銘柄）")

# 「あなたの銘柄」の節の頭にマイボードのボタン・地合いはその上・utm・文字の大きさ
H = "https://kaburadar.jp/hold.html?utm_source=notify&utm_medium=email"
tl = m["text"].splitlines()
i = tl.index("■■ あなたの銘柄（前営業日 11/10（火） までの出来事・1銘柄）")
eq(tl[i + 1], f"マイボードで損益を見る → {H}", "節の頭にマイボード")
ok(i == 2 and "■ 今日の地合い（相場の温度計）" in tl[i:] and m["html"].index("あなたの銘柄") < m["html"].index("今日の地合い（相場の温度計）"), "出来事のある日は銘柄が上・地合いが下（2026-12-12）")
ok(m["html"].index("（1111）") < m["html"].index("マイボードで損益を見る →") < m["html"].index("今日の地合い（相場の温度計）"), "ボタンは銘柄の下・地合いの上")
ok(m["html"].count("display:inline-block") == 1, "大きなボタンは1つだけ")
ok("カルテを見る →" not in m["html"] and "開く →" not in m["html"], "行ごとの「開く →」「カルテを見る →」は出さない")
ok(m0["html"].index("今日の地合い（相場の温度計）") < m0["html"].index("あなたの銘柄（"), "出来事の無い日は地合いが上")
ok(f'href="{H}"' in m["html"], "ボタンの URL")
for u in ("radar.html", "ai.html", "hold.html", "stocks/1111.html"):
    ok(f"{u}?utm_source=notify&utm_medium=email" in m["html"], f"utm: {u}")
ok("max-width:600px" in m["html"] and "padding:0 16px" in m["html"], "幅 600px・余白 16px")
ok("font-size:15px;line-height:1.7" in m["html"], "本文 15px・行間 1.7")
ok('font-size:16px;font-weight:bold' in m["html"], "銘柄名 16px 太字")
ok("utm" not in m["stop"], "停止のリンクに utm は付けない")
# 注記の打ち消し（売買の推奨ではありません）・空売り・配当予想は事実の言葉なので除いて見る
body = re.sub("売買の推奨ではありません|空売り|配当予想", "", m2["text"] + m2["html"])
eq([w for w in ("買い", "売り", "推奨", "おすすめ", "必ず", "リアルタイム", "予想", "狙い目") if w in body], [],
   "文面に使わない言葉を足さない")

F.add("1111", 9, "x")
F.add("1111", 9, "y")
ok("（ほか2件はカルテで）" in F.lines("1111")[1], "3件目からはほか n 件")
F.add("1111", 0, "今が買い時")
ok(all("買い時" not in x for x in F.lines("1111")), "使わない言葉の行は落とす")

# 地合いと AI朝刊の結論だけ（銘柄を登録していない人・2026-11-13）
put("ai_analysis.json", {"latest": {"date": "2026-11-11", "updated": "2026-11-11T06:18:00+09:00", "stance": "lean_defense",
                                    "headline": "金利上昇でやや守り"}})
F3 = N.Facts(date(2026, 11, 11))
F3.build()
mm = N.compose(F3, [], "c" * 64)
ok(mm and mm["n"] == 0, "銘柄なしでも地合いの1通を作る")
ok("中立（NEUTRAL）" in mm["text"] and "見立て「やや守り」：金利上昇でやや守り" in mm["text"], "温度計と AI朝刊の結論")
ok("radar.html?utm_source=notify" in mm["html"] and "ai.html?utm_source=notify" in mm["html"], "温度計・AI朝刊へのリンク")
ok("a=nstop&t=" + "c" * 64 in mm["text"], "停止のリンク（地合いだけ）")
eq(mm["subject"], "【株レーダー】金利上昇でやや守り｜11/11 朝の1通", "件名（地合いだけ・AI朝刊の見出しを前に）")
ok(mm["html"].count("display:inline-block") == 1 and "ai.html?utm_source=notify&utm_medium=email\" style=\"display:inline-block" in mm["html"], "大きなボタンは AI朝刊の1つ")
bodym = re.sub("売買の推奨ではありません", "", mm["text"] + mm["html"])
eq([w for w in ("買い", "売り", "推奨", "おすすめ", "必ず", "リアルタイム", "予想", "狙い目") if w in bodym], [], "地合いの1通に使わない言葉を足さない")
put("ai_analysis.json", {"latest": {"date": "2026-11-10", "stance": "attack", "headline": "x"}})
F4 = N.Facts(date(2026, 11, 11))
F4.build()
m4 = N.compose(F4, [], "d" * 64)
ok(m4 and "AI朝刊" not in m4["subject"] and "見立て「" not in m4["text"], "昨日の AI朝刊は出さない（温度計だけ）")
put("ai_analysis.json", {"latest": {"date": "2026-11-11", "stance": "attack", "headline": "今が買い時"}})
F5 = N.Facts(date(2026, 11, 11))
F5.build()
ok("買い時" not in N.compose(F5, [], "e" * 64)["text"] and "見立て「攻め」" in N.compose(F5, [], "e" * 64)["text"], "使わない言葉の1行は落とし見立てだけ")
F5.regime = None
F5.ai = None
eq(N.compose(F5, [], "e" * 64), None, "温度計も AI朝刊も無い日は送らない")

# ─── 1通型（銘柄ありの人にも毎朝の地合い・2026-11-15）
put("ai_analysis.json", {"latest": {"date": "2026-11-11", "updated": "2026-11-11T06:18:00+09:00", "stance": "lean_defense",
                                    "headline": "金利上昇でやや守り"}})
G = N.Facts(date(2026, 11, 11))
G.build()
mk = N.compose(G, [], "f" * 64)
g1 = N.compose(G, ["2222", "1111"], "f" * 64)
g0 = N.compose(G, ["9999"], "f" * 64)
eq(mk["subject"], "【株レーダー】金利上昇でやや守り｜11/11 朝の1通", "銘柄なしの件名（見出しを前に）")
ok("あなたの銘柄" not in mk["text"] and "今日は登録銘柄に" not in mk["text"], "銘柄なしの1通に銘柄の節は無い")
for g, lab in ((g1, "出来事あり"), (g0, "出来事なし")):
    for row in N.market_rows(G):              # 上の段は銘柄なしの1通と同じ中身
        ok(f"■ {row[0]}" in g["text"] and f"・{row[1]}" in g["text"] and f"■ {row[0]}" in mk["text"], f"{lab}: 地合いの行 {row[0]}")
    ok("見立て「やや守り」：金利上昇でやや守り" in g["text"], f"{lab}: AI朝刊の結論")
    ok("a=nstop&t=" + "f" * 64 in g["text"] and "a=nstop&t=" + "f" * 64 in g["html"], f"{lab}: 停止のリンク")
    ok("通知の銘柄を変える" in g["text"] and "通知の銘柄を変える" in g["html"], f"{lab}: 設定（通知の銘柄）を変えるリンク")
    ok("お知らせ" not in g["text"], f"{lab}: 案内は notice のときだけ")
    b = re.sub("売買の推奨ではありません|空売り|配当予想", "", g["text"] + g["html"])
    eq([w for w in ("買い", "売り", "推奨", "おすすめ", "必ず", "リアルタイム", "予想", "狙い目", "有望", "チャンス", "面白い") if w in b], [],
       f"{lab}: 使わない言葉")
    ok(not re.search(r"信用倍率|信用残|投資部門", g["text"]), f"{lab}: JPX 由来の数値の項目を出さない")
eq(g1["n"], 2, "出来事あり: 2銘柄")
eq(g1["subject"], "【株レーダー】甲：決算の発表ほか1銘柄｜11/11 朝の1通", "件名（出来事あり・2銘柄）")
eq(g0["subject"], "【株レーダー】金利上昇でやや守り｜11/11 朝の1通", "件名（出来事なし・見出しを前に）")
ka = [x for x in g1["text"].splitlines() if "空売り残高" in x][0]
eq(re.sub(r"\d+/\d+", "", ka).strip("・"), "大口の空売り残高の新しい報告がありました（新規の報告あり・合計が増加・公表）", "空売りの行は日付のほか数字なし")
eq(N.compose(G, ["9999"], "f" * 64)["n"], 0, "出来事なしでも送る")
G.regime = G.ai = None
eq(N.compose(G, ["9999"], "f" * 64), None, "地合いも AI朝刊も出来事も無い日は送らない")
ok(N.compose(G, ["1111"], "f" * 64)["n"] == 1, "地合いが無くても出来事があれば送る")

# 切り替えの案内（初回だけ）: kr_notify の列を足さず last_sent と confirmed_at で判定
S = "2026-11-16"
eq(N.needs_notice({"codes": [], "last_sent": None, "confirmed_at": "2026-11-12T01:00:00Z"}), None, "銘柄なしの人には出さない")
eq(N.needs_notice({"codes": ["1111"], "last_sent": "2026-11-13T22:31:00+00:00", "confirmed_at": "2026-11-12T01:00:00Z"}), "old",
   "旧方式で受け取っていた人（last_sent が切替日より前）")
eq(N.needs_notice({"codes": ["1111"], "last_sent": None, "confirmed_at": "2026-11-12T01:00:00Z"}), "old", "旧方式で登録・まだ1通も届いていない人")
eq(N.needs_notice({"codes": ["1111"], "last_sent": "2026-11-15T22:31:00+00:00", "confirmed_at": "2026-11-12T01:00:00Z"}), None,
   "1通型で1通届いたら出さない（11/16 7:31 JST）")
eq(N.needs_notice({"codes": ["1111"], "last_sent": None, "confirmed_at": "2026-11-17T03:00:00Z"}), "new", "1通型で始めた人の最初の1通")
eq(N.ONE_MAIL_SINCE.isoformat(), S, "切替日")
G2 = N.Facts(date(2026, 11, 11))
G2.build()
go = N.compose(G2, ["1111"], "f" * 64, "old")
gn = N.compose(G2, ["9999"], "f" * 64, "new")
ok(go["text"].splitlines()[2].startswith("お知らせ：これまでは登録銘柄に出来事がある日だけ") and "11/16から" in go["text"], "旧方式の人への案内（冒頭）")
ok(go["text"].splitlines()[3].startswith("配信を止める") and "a=nstop&t=" + "f" * 64 in go["text"].splitlines()[3], "案内のすぐ下に止めるリンク")
ok(go["html"].index("お知らせ") < go["html"].index("今日の地合い（相場の温度計）"), "HTML でも案内は地合いより上")
ok(gn["text"].splitlines()[2].startswith("お知らせ：この1通は毎朝") and "これまでは" not in gn["text"], "新しく始めた人への案内")
for g in (go, gn):
    b = re.sub("売買の推奨ではありません|空売り|配当予想", "", g["text"] + g["html"])
    eq([w for w in ("買い", "売り", "推奨", "おすすめ", "必ず", "リアルタイム", "予想", "狙い目", "有望", "チャンス", "面白い") if w in b], [],
       "案内つきの1通に使わない言葉")

# ─── 送信者の表示（特定電子メール法・2026-11-29）
for g, lab in ((mk, "銘柄なし"), (g1, "銘柄あり")):
    ok("送信者：株レーダー（kaburadar.jp）運営 らいでぃん" in g["text"] and "株レーダー（kaburadar.jp）運営 らいでぃん" in g["html"], f"{lab}: 送信者の名称")
    ok("https://kaburadar.jp/contact.html" in g["text"] and "https://kaburadar.jp/contact.html" in g["html"], f"{lab}: 問合せ先")
    ok("住所" not in g["text"] and "住所" not in g["html"], f"{lab}: 住所のページを公開するまではリンクを出さない")
N.SENDER_URL = "https://kaburadar.jp/about.html#sender"
g2 = N.compose(G2, ["1111"], "f" * 64)
ok("送信者の情報（住所）：https://kaburadar.jp/about.html#sender" in g2["text"] and 'href="https://kaburadar.jp/about.html#sender"' in g2["html"],
   "SENDER_URL を入れたら住所のページへのリンクが出る")
N.SENDER_URL = ""


# ─── 大量保有の行に前回の保有割合（2026-12-02）。メールのほかの中身・件名は変えない
eq(N.holding_txt({"type": "大量保有", "ratio": 5.09, "ratio_prev": None}), " 新規 5.09%", "新規")
eq(N.holding_txt({"type": "変更", "ratio": 6.21, "ratio_prev": 5.06}), " 保有割合 5.06% → 6.21%（増えた）", "増えた")
eq(N.holding_txt({"type": "変更", "ratio": 17.47, "ratio_prev": 19.13}), " 保有割合 19.13% → 17.47%（減った）", "減った")
eq(N.holding_txt({"type": "訂正", "ratio": 7.0, "ratio_prev": 7.001}), " 保有割合 7.00% → 7.00%（変わらず）", "表示の桁で同じなら変わらず")
eq(N.holding_txt({"type": "変更", "ratio": 4.8, "ratio_prev": 5.3}), " 保有割合 5.30% → 4.80%（減った）", "5%未満への報告も同じ形")
eq(N.holding_txt({"type": "変更", "ratio": 12.83}), " 12.83%", "前回の割合が無ければ今までどおり")
eq(N.holding_txt({"type": "変更", "ratio": None, "ratio_prev": 5.0}), "", "割合が無ければ出さない")
put("edinet_latest.json", {"by_issuer": {
    "2222": [{"d": "2026-11-09", "type": "大量保有", "filer": "テスト株式会社", "ratio": 5.09, "ratio_prev": None}],
    "3333": [{"d": "2026-11-07", "type": "変更", "filer": "乙商事株式会社", "ratio": 6.21, "ratio_prev": 5.06},
             {"d": "2026-11-06", "type": "変更", "filer": "窓の外", "ratio": 9.0, "ratio_prev": 8.0}],      # P3 は窓の外
    "4444": [{"d": "2026-11-09", "type": "変更", "filer": "丙", "ratio": 11.82, "ratio_prev": 12.83}]}})
H1 = N.Facts(date(2026, 11, 11))
H1.build()
big = [t for c in ("2222", "3333", "4444") for r, t in H1.ev.get(c, []) if r == 4]
eq(big, ["大量保有の報告（新規・11/9提出）：テスト 新規 5.09%",
         "大量保有の報告（変更・11/7提出）：乙商事 保有割合 5.06% → 6.21%（増えた）",
         "大量保有の報告（変更・11/9提出）：丙 保有割合 12.83% → 11.82%（減った）"], "メールの大量保有の行")
hm = N.compose(H1, ["3333", "4444"], "h" * 64)
ok("乙商事 保有割合 5.06% → 6.21%（増えた）" in hm["text"] and "保有割合 5.06% → 6.21%（増えた）" in hm["html"], "文面（テキスト・HTML）に前回→今回")
eq(hm["subject"], "【株レーダー】丙：ストップ高ほか1銘柄｜11/11 朝の1通", "件名（ストップ高の銘柄が前）")
ok(not re.search(r"買い増し|売却|買い集め|手放", hm["text"] + hm["html"]), "買い増し・売却などの言葉を使わない")
ok(not any(N.BANNED.search(t) for t in big), "使わない言葉に当たらない")


# ─── 件名の見出し・決算のあと◯営業日・前回の値動き・前年の時期（2026-12-12）
put("ai_analysis.json", {"latest": {"date": "2026-11-11", "updated": "2026-11-11T06:18:00+09:00", "stance": "defense", "headline": "米株安で底を探る朝"}})
J = N.Facts(date(2026, 11, 11)); J.build()
eq(N.subject_hook(J), None, "件名の網に当たる見出し（底）は件名に入れない")
ok(N.compose(J, [], "j" * 64)["subject"].startswith("株レーダー 朝の1通（11/11）"), "見出しを使えない日は今までの件名")
put("ai_analysis.json", {"latest": {"date": "2026-11-11", "stance": "defense", "headline": "あ" * 31}})
J = N.Facts(date(2026, 11, 11)); J.build()
eq(N.subject_hook(J), None, "長すぎる見出しは件名に入れない")
# 11/11（水）: あと3営業日＝11/16（月）・あと5営業日＝11/18（水）。今週のほかの日は週の最初でないので出さない
put("kessan.json", {"days": [{"d": "2026-11-13", "items": [{"c": "2222", "q": "第２四半期"}]},
                             {"d": "2026-11-16", "items": [{"c": "6666", "q": "第２四半期"}]},
                             {"d": "2026-11-18", "items": [{"c": "7777", "q": "本決算"}]},
                             {"d": "2026-11-17", "items": [{"c": "4444", "q": "本決算"}]}]})
put("kessan_ato/6666.json", {"cols": ["発表日", "時刻", "時間帯", "四半期", "決算期", "窓", "翌営業日", "5営業日後", "前の終値→翌営業日の終値"],
                             "rows": [["2026-08-05", "15:00", "引け後", "1Q", "2027-03", 1.0, 2.0, 3.0, -4.56], ["2026-05-08", "15:00", "引け後", "本決算", "2026-03", 0, 0, 0, 2.0]]})
put("kessan_ato/5555.json", {"cols": ["発表日", "時刻", "時間帯", "四半期", "決算期", "窓", "翌営業日", "5営業日後", "前の終値→翌営業日の終値"],
                             "rows": [["2025-11-20", "15:00", "引け後", "2Q", "2026-03", 0, 0, 0, 1.0]]})
K = N.Facts(date(2026, 11, 11)); K.build()
k1 = N.compose(K, ["6666", "7777", "2222", "4444"], "k" * 64)
ok("・あと3営業日 11/16（月） 決算発表の予定（第２四半期）・前回（8/5）は発表前の終値→翌営業日の終値 -4.6%" in k1["text"], "あと3営業日＋前回の値動き")
ok("あと5営業日 11/18（水） 決算発表の予定（本決算）" in k1["text"], "あと5営業日")
ok("11/17" not in k1["text"] and "11/13（" not in k1["text"], "あと4営業日・今週のほかの日（週の最初でない）は出さない")
eq(N.subject_label(K, "6666"), "あと3営業日で決算", "件名の呼び名（あと◯営業日）")
# 予定が未発表で、前年の同じ時期（今日の翌日〜14日後）に発表していた銘柄: 週の最初の営業日（11/16 月）だけ1行
K2 = N.Facts(date(2026, 11, 16)); K2.build()
k2 = N.compose(K2, ["5555"], "k" * 64)
ok("決算の時期：前年は 11/20（木）に第2四半期を発表（今年の日付はまだ発表されていません）" in k2["text"], "前年の時期の1行（週の最初）")
eq(N.subject_label(K2, "5555"), "決算の時期", "件名の呼び名（前年の時期）")
K3 = N.Facts(date(2026, 11, 17)); K3.build()
ok(N.compose(K3, ["5555"], "k" * 64)["n"] == 0, "週の最初でない日は前年の時期の行を出さない")
for g in (k1, k2):
    b = re.sub("売買の推奨ではありません|空売り|配当予想", "", g["text"] + g["html"] + g["subject"])
    eq([w for w in ("買い", "売り", "推奨", "おすすめ", "必ず", "リアルタイム", "予想", "狙い目", "有望", "チャンス", "面白い", "警戒", "要注意") if w in b], [], "決算の行に使わない言葉")


# ─── まとめ送り（2026-11-29）: Resend を偽物に差し替え（本当には送らない）
def todo_of(n):
    m = N.compose(G2, ["1111"], "f" * 64)
    return [({"id": i + 1, "email": f"u{i + 1}@example.invalid"}, m, None) for i in range(n)]


class FakeResend:
    def __init__(self, plan=None):
        self.calls, self.plan = [], list(plan or [])

    def __call__(self, key, path, body, idem=None):
        self.calls.append((path, len(body) if isinstance(body, list) else 1, idem, body))
        return self.plan.pop(0) if self.plan else (200, '{"data":[]}', 0)


def nosleep(x):
    return None


fr, marked = FakeResend(), []
s, f = N.send_all("k", todo_of(250), "2026-11-11", post=fr, mark=marked.extend, sleep=nosleep)
eq((s, f), (250, 0), "250人は全員送る")
eq([c[1] for c in fr.calls], [100, 100, 50], "1回100通ずつ3回")
ok(all(c[0] == "/emails/batch" for c in fr.calls), "まとめ送りの口")
eq(sorted(marked), list(range(1, 251)), "送れた人は全員 last_sent を書く")
b0 = fr.calls[0][3][0]
ok(b0["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
   and b0["headers"]["List-Unsubscribe"].startswith("<https://kaburadar.jp/api/board?a=nstop&t="), "1通ごとにワンクリック解除のヘッダー")
ok(b0["to"] == ["u1@example.invalid"] and b0["from"] == N.FROM, "宛先は1通に1人・送信元は設定の FROM")
eq(len({c[2] for c in fr.calls}), 3, "組ごとに違う Idempotency-Key")
eq(N.idem_key("2026-11-11", [1, 2]), N.idem_key("2026-11-11", [1, 2]), "同じ日・同じ組なら同じ鍵（走り直しで二重に届かない）")
ok(N.idem_key("2026-11-12", [1, 2]) != N.idem_key("2026-11-11", [1, 2]), "日が変われば別の鍵")
ok(len(N.idem_key("2026-11-11", list(range(100)))) <= 256, "鍵は256字まで")

# 429 と 500 はやり直す（同じ鍵）
fr, marked = FakeResend([(429, "rate", 0), (500, "x", 0), (200, "ok", 0), (200, "ok", 0)]), []
s, f = N.send_all("k", todo_of(150), "2026-11-11", post=fr, mark=marked.extend, sleep=nosleep)
eq((s, f), (150, 0), "429・500 はやり直して送る")
eq(len({c[2] for c in fr.calls[:3]}), 1, "やり直しは同じ鍵")

# 1日の枠を使い切ったら止める（残りは送らない・やり直さない）
fr, marked = FakeResend([(200, "ok", 0), (429, '{"name":"daily_quota_exceeded"}', 0)]), []
s, f = N.send_all("k", todo_of(250), "2026-11-11", post=fr, mark=marked.extend, sleep=nosleep)
eq((s, f, len(fr.calls)), (100, 150, 2), "枠を使い切ったら止める")
eq(len(marked), 100, "送れなかった人の last_sent は書かない")

# 組の中に受け付けられない宛先 → その組だけ1通ずつ
fr, marked = FakeResend([(422, "invalid to", 0), (200, "", 0), (422, "bad", 0), (200, "", 0)]), []
s, f = N.send_all("k", todo_of(3), "2026-11-11", post=fr, mark=marked.extend, sleep=nosleep)
eq((s, f), (2, 1), "1通ずつに分けて、送れない1通だけ失敗")
eq([c[0] for c in fr.calls], ["/emails/batch", "/emails", "/emails", "/emails"], "分けて送る口")
eq(sorted(marked), [1, 3], "送れた2人だけ last_sent")

# 通信がやり直しても通らない組は失敗（last_sent を書かない＝次の走りで送り直す）
fr, marked = FakeResend([(0, "timeout", 0)] * 4), []
s, f = N.send_all("k", todo_of(5), "2026-11-11", post=fr, mark=marked.extend, sleep=nosleep)
eq((s, f, len(fr.calls), marked), (0, 5, 4, []), "通信の失敗は4回で諦めて次に回す")

# 宛先0件
fr = FakeResend()
eq(N.send_all("k", [], "2026-11-11", post=fr, mark=nosleep, sleep=nosleep), (0, 0), "宛先0件")
eq(fr.calls, [], "宛先0件は Resend を呼ばない")

# 2,000人: 20組・待ちは 0.3秒×20＝6秒（前は 0.6秒×2,000＝20分）
waits = []
N.send_all("k", todo_of(2000), "2026-11-11", post=FakeResend(), mark=nosleep, sleep=waits.append)
eq((len(waits), round(sum(waits), 1)), (20, 6.0), "2,000人は20回・待ちは合計6秒")

# 読み込みは1,000行ずつ分けて全員
pages = []


def fake_sb(path, *a, **k):
    off = int(re.search(r"offset=(\d+)", path).group(1))
    pages.append(off)
    return [{"id": i} for i in range(off, min(off + N.PAGE, 2345))]


real_sb, N.sb = N.sb, fake_sb
eq(len(N.read_confirmed()), 2345, "1,000行を超えても全員読む")
eq(pages, [0, 1000, 2000], "1,000行ずつ3回")
N.sb = real_sb

# 後始末: 順番待ちの行は7日で消さない
from datetime import datetime as _dt, timezone as _tz   # noqa: E402
qs = N.cleanup(now=_dt(2026, 11, 29, tzinfo=_tz.utc), run=nosleep)
ok("last_sent=is.null&created_at=lt.2026-11-22" in qs[0], "普通の申込みは申込みから7日")
ok("last_sent=gt.1970-01-02" in qs[1] and "last_sent=lt.2026-11-22" in qs[1], "順番が来た人は確認メールから7日")
ok("last_sent=lt.1970-01-02" in qs[2] and "created_at=lt.2026-08-31" in qs[2], "順番待ちは90日")
ok(all("confirmed=eq.false" in q for q in qs), "確認済みの行は消さない")
eq((N.DAILY_CAP, N.WARN_AT), (60, 50), "今の上限は60通のまま")


# ─── 今日・次の営業日の相場の予定（event_score.json の schedule・2026-12-13）
def ev(d, k, t, tm, hm):
    return {"d": d, "k": k, "t": t, "time": tm, "iso": f"{d}T{hm}:00+09:00"}


SCH = [ev("2026-12-10", "fomc", "FOMC結果発表（12/8-9開催）", "午前4:00", "04:00"),
       ev("2026-12-10", "cpi", "米CPI（11月分）", "22:30", "22:30"),
       ev("2026-12-11", "sq", "メジャーSQ（12月限）", "寄付", "09:00"),
       ev("2026-12-14", "payroll", "米雇用統計（テスト）", "22:30", "22:30"),
       ev("2026-12-18", "boj", "日銀会合 結果発表（12/17-18開催）", "昼ごろ", "12:00"),
       ev("2027-01-11", "cpi", "米CPI（休場日のテスト）", "22:30", "22:30"),
       ev("2027-01-12", "sq_minor", "マイナーSQ（テスト）", "寄付", "09:00"),
       ev("2027-01-28", "fomc", "FOMC結果発表（1/26-27開催）", "午前4:00", "04:00"),
       ev("2027-01-29", "topix", "次期TOPIX 段階的ウエイト低減（移行係数87.5%）", "大引け", "15:30"),
       {"d": "2026-12-11", "k": "daikai", "t": "対象外の種類", "time": "", "iso": "2026-12-11T09:00:00+09:00"}]
ES = {"updated": "2026-12-02T15:53:34+00:00", "schedule": SCH}
Y = N.yotei_line
eq(Y(ES, date(2026, 12, 18)), "今日 昼ごろ: 日銀会合 結果発表（12/17-18開催）", "予定: 今日だけ")
eq(Y(ES, date(2026, 12, 17)), "次の営業日 12/18（金）昼ごろ: 日銀会合 結果発表（12/17-18開催）", "予定: 次の営業日だけ")
eq(Y(ES, date(2026, 12, 10)), "今日 午前4:00（発表済み）: FOMC結果発表（12/8-9開催）、22:30: 米CPI（11月分）／次の営業日 12/11（金）寄付: メジャーSQ（12月限）",
   "予定: 今日と次の営業日（朝4時の FOMC は発表済み）・対象外の種類は出さない")
eq(Y(ES, date(2026, 12, 9)), "次の営業日 12/10（木）午前4:00: FOMC結果発表（12/8-9開催）、22:30: 米CPI（11月分）", "予定: FOMC は前の営業日の朝に「次の営業日」")
eq(Y(ES, date(2026, 12, 16)), None, "予定: 無い日は行を出さない")
eq(Y(ES, date(2026, 12, 11)), "今日 寄付: メジャーSQ（12月限）／次の営業日 12/14（月）22:30: 米雇用統計（テスト）", "予定: 金曜の朝に月曜の予定")
ES2 = dict(ES, updated="2027-01-02T05:00:00+00:00")
# 1/8（金）の次の営業日は 1/12（火）（1/11 成人の日）。間の休場日の米国の指標も日付つきで載る
eq(Y(ES2, date(2027, 1, 8)), "1/11（月・東証休場）22:30: 米CPI（休場日のテスト）／次の営業日 1/12（火）寄付: マイナーSQ（テスト）", "予定: 祝日またぎ")
eq(Y(ES2, date(2027, 1, 27)), "次の営業日 1/28（木）午前4:00: FOMC結果発表（1/26-27開催）", "予定: 1/27 の朝に1/28 午前4:00 の FOMC")
ok(Y(ES2, date(2027, 1, 28)).startswith("今日 午前4:00（発表済み）: FOMC結果発表（1/26-27開催）／次の営業日 1/29（金）大引け: "), "予定: 1/28 の朝は発表済み")
eq(Y(ES2, date(2027, 2, 1)), None, "予定: 過ぎた予定は出さない")
# 古い・壊れている
eq(Y(dict(ES, updated="2026-10-01T00:00:00+00:00"), date(2026, 12, 10)), None, "予定: 予定表が45日より古いときは出さない")
eq(Y({"updated": "x", "schedule": SCH}, date(2026, 12, 10)), None, "予定: updated が読めない")
eq(Y({"updated": ES["updated"], "schedule": {"a": 1}}, date(2026, 12, 10)), None, "予定: schedule の形が違う")
eq(Y(None, date(2026, 12, 10)), None, "予定: 予定表が無い")
eq(Y({"updated": ES["updated"], "schedule": [None, 3, {"d": "2026-12-10", "k": "fomc", "t": "必ず上がる", "time": "", "iso": ""},
                                              {"d": "2026-12-10", "k": "cpi", "t": "米CPI", "time": "22:30", "iso": "2026-12-11T22:30:00+09:00"}]},
      date(2026, 12, 10)), None, "予定: 使わない言葉・日付の食い違う行は落とす")
many = {"updated": ES["updated"], "schedule": [ev("2026-12-10", "cpi", f"米CPI（{i}）", "22:30", "22:30") for i in range(6)]}
ok(Y(many, date(2026, 12, 10)).endswith("（ほか2件は相場の暦で）"), "予定: 多い日は4件まで")
# 文面: 地合いの段に入る（銘柄なし・銘柄あり・一斉配信の共通の本文）
put("event_score.json", ES)
put("ai_analysis.json", {"latest": {"date": "2026-12-09", "updated": "2026-12-09T06:18:00+09:00", "stance": "neutral", "headline": "様子見の朝"}})
put("radar.json", {"regime": "NEUTRAL", "scanner_timestamp": "2026-12-08T18:01:00"})
P = N.Facts(date(2026, 12, 9)); P.build()
ok(P.yotei and P.yotei.startswith("次の営業日 12/10（木）午前4:00: FOMC"), "Facts が予定の行を読む")
pm, pc = N.compose(P, [], "p" * 64), N.compose(P, ["9999"], "p" * 64)
for g, lab in ((pm, "銘柄なし"), (pc, "銘柄あり")):
    ok("■ 今日・次の営業日の相場の予定" in g["text"] and f"・{P.yotei}" in g["text"] and "calendar.html?utm_source=notify" in g["html"], f"{lab}: 予定の行")
    eq(g["subject"], "【株レーダー】様子見の朝｜12/9 朝の1通", f"{lab}: 件名は変えない")
    b = re.sub("売買の推奨ではありません|売買のすすめではありません", "", g["text"] + g["html"])
    eq([w for w in ("買い", "売り", "推奨", "おすすめ", "必ず", "リアルタイム", "予想", "狙い目", "有望", "チャンス", "面白い", "過熱", "警戒", "要注意", "候補", "割安", "割高")
        if w in b], [], f"{lab}: 予定の行に使わない言葉")
import notify_broadcast as NBC   # noqa: E402
bc = NBC.compose_broadcast(P)
ok(f"・{P.yotei}" in bc["text"] and N.escape(P.yotei) in bc["html"], "一斉配信の本文にも同じ予定の行")
P.regime = P.ai = None
eq(N.compose(P, [], "p" * 64), None, "予定だけの日は送らない（今までどおり）")
eq(NBC.compose_broadcast(P), None, "一斉配信も予定だけの日は送らない")
P2 = N.Facts(date(2026, 12, 16)); P2.build()
ok(P2.yotei is None and all("相場の予定" not in r[0] for r in N.market_rows(P2)), "予定の無い日は行が無い")
(tmp / "event_score.json").write_text("{壊れた", encoding="utf-8")
P3 = N.Facts(date(2026, 12, 9)); P3.build()
ok(P3.yotei is None and N.compose(P3, [], "p" * 64)["subject"] == "【株レーダー】様子見の朝｜12/9 朝の1通", "予定表が壊れていても1通は今までどおり")

# ── 前の営業日の答え合わせの1行（2026-12-20・ai_record.json の call.rows が正本）
CR = {"call": {"n": 3, "arthur": {"win": 2, "lose": 1}, "rows": [
    {"d": "2026-12-16", "a": "down", "f": "down", "ret": -0.28},
    {"d": "2026-12-17", "a": "up", "f": "up", "ret": 2.99},
    {"d": "2026-12-18", "a": "up", "f": "up", "ret": -1.2}]}}
PC = N.prev_call_line
eq(PC(CR, date(2026, 12, 21)), "12/18（金）の問い: 日経平均は前日の終値より上で引ける → × 外れ（日経平均 −1.20%・通算 2勝1敗）", "答え合わせ: 月曜の朝は金曜の分・外れも同じ形")
eq(PC(CR, date(2026, 12, 18)), "12/17（木）の問い: 日経平均は前日の終値より上で引ける → ○ 当たり（日経平均 +2.99%）", "答え合わせ: 表の最新が前の営業日でないときは通算を付けない")
eq(PC(CR, date(2026, 12, 17)), "12/16（水）の問い: 日経平均は前日の終値より下で引ける → ○ 当たり（日経平均 −0.28%）", "答え合わせ: 下の予想")
eq(PC(CR, date(2026, 12, 22)), None, "答え合わせ: 前の営業日の行が無い日は出さない")
eq(PC({"call": {"rows": [{"d": "2026-12-18", "a": "up", "ret": 0.0}], "arthur": {"win": 0, "lose": 1}}}, date(2026, 12, 21)),
   "12/18（金）の問い: 日経平均は前日の終値より上で引ける → × 外れ（日経平均 ±0.00%・通算 0勝1敗）", "答え合わせ: 同じ値は外れ（ai_record.call_hit と同じ）")
eq(PC({"call": {"rows": [{"d": "2026-12-18", "a": "up", "ret": None}]}}, date(2026, 12, 21)), None, "答え合わせ: 騰落が無い日は出さない")
eq(PC({"call": {"rows": [{"d": "2026-12-18", "a": None, "ret": 1.0}]}}, date(2026, 12, 21)), None, "答え合わせ: 向きが無い日は出さない")
eq(PC(None, date(2026, 12, 21)), None, "答え合わせ: ai_record.json が無い")
eq(PC({"call": {"rows": "x"}}, date(2026, 12, 21)), None, "答え合わせ: 形が違う")
put("ai_analysis.json", {"latest": {"date": "2026-12-21", "updated": "2026-12-21T06:18:00+09:00", "stance": "defense", "headline": "様子見の朝",
                                    "today_call": {"side": "down", "line": 60482.35}}})
put("ai_record.json", CR)
Q = N.Facts(date(2026, 12, 21)); Q.build()
qr = N.market_rows(Q)
ql = [r[0] for r in qr]
eq(ql[ql.index("アーサーの今日の予想") - 1], "前の営業日の答え合わせ", "答え合わせは今日の予想の直前（月曜は「前の営業日」）")
qm = N.compose(Q, [], "p" * 64)
ok(f"・{Q.prev_call}" in qm["text"] and N.escape(Q.prev_call) in qm["html"] and "record-ai.html?utm_source=notify" in qm["html"], "答え合わせ: 文面のテキストと HTML")
eq(qm["subject"], "【株レーダー】様子見の朝｜12/21 朝の1通", "答え合わせ: 件名は変えない")
put("ai_record.json", dict(CR, call=dict(CR["call"], rows=CR["call"]["rows"] + [{"d": "2026-12-21", "a": "down", "ret": -0.5}])))
Q2 = N.Facts(date(2026, 12, 22)); Q2.build()
ok(Q2.prev_call.startswith("12/21（月）の問い") and "昨日の答え合わせ" in [r[0] for r in N.market_rows(Q2)], "火曜の朝は「昨日の答え合わせ」")
(tmp / "ai_record.json").write_text("{壊れた", encoding="utf-8")
Q3 = N.Facts(date(2026, 12, 21)); Q3.build()
ok(Q3.prev_call is None and all("答え合わせ" not in r[0] for r in N.market_rows(Q3)), "ai_record.json が壊れていたら行を出さない")
Q3.regime = Q3.ai = None
Q3.prev_call = "x"
eq(N.compose(Q3, [], "p" * 64), None, "答え合わせだけの日は送らない（今までどおり）")

# 届くメールの実例（2026-12-22）: 停止のリンク・token を外す・14日ぶんだけ残す・送らない日は書かない
sd = Path(tempfile.mkdtemp())
eq(N.write_sample(Q3, docs=sd), 0, "実例: 地合いも AI朝刊も無い日は書かない")
ok(not (sd / N.SAMPLE_DIR).exists(), "実例: 送らない日はフォルダも作らない")
put("ai_record.json", CR)
Q4 = N.Facts(date(2026, 12, 21)); Q4.build()
for k in range(16):   # 古い日付の版を先に16個
    p = sd / N.SAMPLE_DIR / f"2026-11-{k + 1:02d}.html"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("old", encoding="utf-8")
eq(N.write_sample(Q4, docs=sd), 3, "実例: 3ファイル")
lt = (sd / N.SAMPLE_DIR / "latest.html").read_text(encoding="utf-8")
ok(lt.startswith("<!doctype html>") and "nstop" not in lt and "0" * 64 not in lt and "配信を止める" in lt, "実例: 停止のリンクと token を外す（文字は残す）")
ok("今日の地合い" in lt and "前の営業日の答え合わせ" in lt and "noindex" in lt, "実例: 地合いと答え合わせの行が実物どおり・noindex")
eq(lt, (sd / N.SAMPLE_DIR / "2026-12-21.html").read_text(encoding="utf-8"), "実例: 日付つきの版と latest は同じ")
ix = json.loads((sd / N.SAMPLE_DIR / "index.json").read_text(encoding="utf-8"))
eq(ix, {"d": "2026-12-21", "s": "【株レーダー】様子見の朝｜12/21 朝の1通"}, "実例: index.json は日付と件名だけ")
eq(len(list((sd / N.SAMPLE_DIR).glob("????-??-??.html"))), N.SAMPLE_KEEP, "実例: 日付つきの版は14日ぶん")
ok((sd / N.SAMPLE_DIR / "2026-12-21.html").exists() and not (sd / N.SAMPLE_DIR / "2026-11-01.html").exists(), "実例: 古い順に消す")
try:
    N.compose_market, _cm = (lambda F, t: {"subject": "x", "html": '<p>to a@b.jp</p>', "text": ""}), N.compose_market
    N.sample_doc(Q4)
    ok(False, "実例: メールアドレスらしきものがあれば書かない")
except ValueError:
    pass
finally:
    N.compose_market = _cm

print("OK" if not NG else f"{NG} 件 NG")
sys.exit(1 if NG else 0)
