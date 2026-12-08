# -*- coding: utf-8 -*-
"""AI朝刊の「ほかに無い」欄の材料と検査（2026-11-17〜）

本人の方針（11/17）: AI朝刊をサイトの一番の強みに。来た人がまた見たいと思う・気づく・他に無い中身に。
差になるのは「アーサーというキャラクター・外れも隠さない答え合わせ・ほかに無い数え上げ（1965年からの記録）・
読者の参加」。ここはその材料（prep が PROMPT.txt に入れる）と、新しい欄の検査（ingest）だけを持つ。

既存のスタンスの決め方・機械判定・答え合わせ（ai_record.py）・禁止語の検査は変えない。**足すだけ**。
どの材料も取れない日は入れない（朝刊は止めない）。材料が無い日に書かれた欄は外す。

■ 材料（ai_analysis.build_inputs が入れる節）
  - いまの場面: https://kaburadar.jp/data/bamen_now.json（サイトの Site Rebuild が焼く・日経平均の1965年以降の記録）
  - 相場の温度計: docs/thermo100.json を −20℃〜60℃ にした今日・前日・1週間前・判定の変化
  - 朝刊の成績: 前回の号の構え → 日経平均 → 当たり/外れ・今月と通算・連勝/連敗
      元は docs/ai_today_result.json（夕方の答え合わせ）→ 無ければ docs/ai_record.json
  - 読者の1タップ: 環境変数 AI_VOTE_URL の JSON（{"date","up","down"}・サイト側で形が決まったら置く）。無ければ入れない
  - 今週の問い: 週の最初の営業日に候補（機械で判定できる形だけ）→ 週の途中は途中経過 →
      翌週の最初の営業日に、週の最後の営業日の終値で機械の判定（2026-12-09〜。以前は木曜の終値＝金曜の朝の号）

■ 出力の欄（どれも任意。材料が無い日は省く）
  scene {title, body} / changes [..3] / one_line / arthur_note / week_question {id, q, side, reason, lose_if} /
  week_answer {q, hit, body} / reader_vote {body}
  2026-12-09〜 アーサーの声（_設計_アーサーの声_戦う朝刊_2026-12-08.md）:
    today_call {side, reason}（外れ線 line・先物の向き・先物と逆の印は機械が入れる）/ x_morning（X の朝の1本・サイトに出さない）/
    call_note {body, change}（今週の予想の途中経過）。week_question の side が「アーサーの今週の予想」
  落ちた欄はその欄だけ外し、朝刊の本体は出す（deep と同じ）。
  本体の語の検査（body_words_err）だけは落ちると号ごと作り直し（ai_analysis.validate）。
  「予想」はアーサーの文（朝刊の欄）でだけ通す（ARTHUR_ALLOW・2026-12-08 本人決定）。
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
SCENE_URL = "https://kaburadar.jp/data/bamen_now.json"
DOCS = Path("docs")

# 節の見出し（材料があるかどうかを ingest が入力データから見分けるのにも使う）
H_SCENE = "## いまの場面（日経平均の1965年以降の記録・kaburadar.jp/bamen）"
H_THERMO = "## 相場の温度計（−20℃〜60℃・0℃より下ほど冷え込み）"
H_RECORD = "## 朝刊の成績（機械採点・中立の日は数えない）"
H_VOTE = "## 読者の1タップ（上で終わる／下で終わる）"
H_WEEK = "## 今週の問い（機械で判定できる形）"
WEEKQ_TAG = "週の問いの候補JSON:"
WEEKA_TAG = "週の問いの判定JSON:"

STANCE_JP = {"attack": "強気", "lean_attack": "やや強気", "neutral": "中立",
             "lean_defense": "やや守り", "defense": "守り"}
UP_ST = {"attack", "lean_attack"}
DN_ST = {"defense", "lean_defense"}

# 新しい欄の字数
SCENE_TITLE_MAX = 30
SCENE_BODY_MAX = 120
SCENE_MAX_SENT = 2
CHANGE_MAX = 40
CHANGES_MAX_N = 3
ONE_LINE_MAX = 40
ONE_LINE_MAX_NUM = 1
NOTE_MAX = 80             # 2026-12-09 60→80（アーサーの声・予想の一言が入るように）
NOTE_RECENT = 5           # 直近この号数の arthur_note と同じ文は外す
WEEK_Q_MAX = 40
WEEK_A_MAX = 120
VOTE_MAX = 80
# 2026-12-09〜 アーサーの予想（_設計_アーサーの声_戦う朝刊_2026-12-08.md §5-2）
CALL_REASON_MAX = 60      # today_call.reason（根拠1つ）
WCALL_REASON_MAX = 80     # week_question.reason（今週の予想の理由2つ）
LOSE_IF_MAX = 40          # week_question.lose_if（外れ線）
CALL_NOTE_MAX = 60        # call_note.body（今週の予想の途中経過）
X_MAX = 280               # x_morning（X の重みで 280 まで＝全角140前後）
X_MAX_NUM = 3             # x_morning の数字は3つまで（日付は1つと数える）
X_TAG = "#日経平均"
SIDE_JP = {"up": "上", "down": "下"}
SIDE_PHRASE = {"up": "上で引ける", "down": "下で引ける"}

# 新しい欄でだけ追加で外す言葉（旧版。いまは下の MORNING_BANNED を当てる。名前は試験・ほかの参照のため残す）
EXTRA_BANNED = ["予想", "狙い目", "有望", "チャンス", "面白い", "過熱"]

# ★2026-12-09★ 朝刊（本体と新しい欄）で使わない言葉。deep_material.words_ok（推奨・おすすめ・必ず・確実・買い/売り 等）に加えて当てる。
#   本人の線引き（12/9）: 買い・売り（単独）・推奨・おすすめ・必ず・リアルタイム・狙い目・有望・チャンス・面白い・過熱・底・天井・
#   警戒・要注意・儲かる・資金流入・候補。「予想」は 12/8 本人決定でアーサーの文（朝刊）だけ通す＝ARTHUR_ALLOW。
#   ほかのページ（今日の発見・カルテ・週末版・質問箱）は今までどおり「予想」を止める（この allow を渡さない）
MORNING_BANNED = [
    ("予想", r"予想"),
    ("狙い目", r"狙い目"), ("有望", r"有望"), ("チャンス", r"チャンス"), ("面白い", r"面白い"),
    ("過熱", r"過熱"), ("リアルタイム", r"リアルタイム"), ("天井", r"天井"), ("警戒", r"警戒"),
    ("要注意", r"要注意"), ("儲かる", r"儲か|もうか"), ("資金流入", r"資金(?:の)?流入|資金(?:の)?流出"),
    ("候補", r"候補"),
    # 「底」は 到底・徹底・根底・海底・底流（潮の流れ）を除いて止める（下げ止まり・下げの終わり と言い換える）
    ("底", r"(?<![到徹根海])底(?!流)"),
]
ARTHUR_ALLOW = ("予想",)  # アーサーの文（朝刊の欄）でだけ通す言葉（2026-12-08 本人決定）

# JPX 由来の数字（投資部門別・信用残・空売り）が載っている行の目印。one_line（X・メールの件名）に入れない
JPX_MARKS = ("JPX", "投資部門", "海外投資家", "信用", "空売り", "裁定", "個人投資家", "信託銀行")


def _today(now=None):
    return (now or datetime.now(JST)).date()


def _md(d: str) -> str:
    try:
        x = date.fromisoformat(str(d)[:10])
        return f"{x.month}/{x.day}"
    except Exception:
        return str(d)


def _fresh(d: str, today: date, days: int = 7) -> bool:
    """d（YYYY-MM-DD）が今日より前で、days 日以内か"""
    try:
        x = date.fromisoformat(str(d)[:10])
    except Exception:
        return False
    return x < today and (today - x).days <= days


def _load_docs(name):
    p = DOCS / name
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def fetch_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (kaburadar ai-morning prep)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


# ────────────────────────── 温度計の ℃（thermo100.py と同じ式） ──────────────────────────
def celsius(v):
    """0〜100 → ℃（−20〜60）。thermo100.celsius と同じ式（thermo100 は pandas を読むのでここで持つ）"""
    if v is None:
        return None
    return int(round(float(v) * 0.8 - 20))


def c_label(c) -> str:
    return f"{'−' if c < 0 else ''}{abs(c)}℃"


# ────────────────────────── 材料 ──────────────────────────
def scene_lines(today=None, doc=None, fetch=None):
    """いまの場面（bamen_now.json）。取れない・古い・当てはまる場面が無い日は []"""
    today = today or _today()
    if doc is None:
        try:
            doc = (fetch or fetch_json)(SCENE_URL)
        except Exception as e:
            print(f"いまの場面を取れず（入れない）: {e}", file=sys.stderr)
            return []
    if not isinstance(doc, dict) or not _fresh(doc.get("date"), today):
        print(f"いまの場面が古い・空（入れない）: {doc.get('date') if isinstance(doc, dict) else doc}", file=sys.stderr)
        return []
    items = [x for x in (doc.get("today") or []) if isinstance(x, dict) and x.get("name") and x.get("count")]
    if not items:
        return []
    head = f"（{_md(doc['date'])} の終値"
    if doc.get("close") is not None:
        head += f" {float(doc['close']):,.2f}円"
    if doc.get("chg") is not None:
        head += f"・前日比{float(doc['chg']):+.2f}%"
    head += "）"
    out = [H_SCENE, f"日経平均の日足の終値から機械的に数えた過去の記録{head}。この先を示すものではない（表示側が注記を添える）"]
    for x in items[:2]:
        since = str(x.get("since") or "1965")[:4]
        s = f"- {x['name']}"
        if x.get("drawdown_now") is not None:
            s += f"（{_md(doc['date'])} の終値は52週高値から{float(x['drawdown_now']):+.2f}%）"
        elif x.get("mark"):
            s += f"（{x['mark']}）"
        s += f": {since}年以降{int(x['count'])}回"
        if x.get("clusters") and x["clusters"] != x["count"]:
            s += f"（続いた日をまとめると{int(x['clusters'])}回）"
        parts = []
        for a in x.get("after") or []:
            try:
                p = f"{a['label']}に上がっていたのは{int(a['n'])}回中{int(a['up'])}回（下がった{int(a['down'])}回"
                if a.get("median") is not None:
                    p += f"・中央値{float(a['median']):+.2f}%"
                parts.append(p + "）")
            except Exception:
                continue
        if parts:
            s += "。" + "。".join(parts)
        if x.get("last_hit"):
            s += f"。この前に当てはまったのは {x['last_hit']}"
        if x.get("few"):
            s += "。※件数が少ない参考値"
        out.append(s)
    return out


def thermo_lines(today=None, doc=None):
    """相場の温度計の ℃。thermo100.json が無い・古い日は []"""
    today = today or _today()
    doc = doc if doc is not None else _load_docs("thermo100.json")
    if not isinstance(doc, dict) or doc.get("value") is None or not _fresh(doc.get("trade_date"), today):
        return []
    v = (doc.get("celsius") or {}).get("value")
    v = celsius(doc["value"]) if v is None else v
    cmp = doc.get("compare") or {}
    s = f"- {_md(doc['trade_date'])} の終値時点: {c_label(v)}（{doc.get('regime_jp', '')}）"
    for k, lab in (("yesterday", "前日"), ("week", "1週間前")):
        h = cmp.get(k)
        if h and h.get("value") is not None:
            s += f"／{lab}（{_md(h['d'])}） {c_label(celsius(h['value']))}（{h.get('regime_jp', '')}）"
    out = [H_THERMO, s]
    y = cmp.get("yesterday")
    if doc.get("regime_changed") and y:
        out.append(f"- 判定が前日の{y.get('regime_jp', '')}から{doc.get('regime_jp', '')}に変わった")
    else:
        out.append("- 判定は前日から変わっていない")
    out.append("- 帯: 総崩れ −20〜−9℃／弱気 −8〜11℃／中立 12〜27℃／強気 28〜60℃（0〜100 の温度を ℃ = 値×0.8−20 で読み替えたもの）")
    return out


def hit_of(stance, ret):
    """ai_record.py の aggregate・ai_analysis._hit と同じ判定。中立は None（数えない）。騰落0は外れ"""
    if ret is None:
        return None
    if stance in UP_ST:
        return ret > 0
    if stance in DN_ST:
        return ret < 0
    return None


def streak_of(rows):
    """直近から数えた連勝(+n)・連敗(-n)。rows は [{d, s, ret}]（日付順）。中立の日は飛ばす"""
    n, sign = 0, None
    for r in reversed(rows):
        h = hit_of(r["s"], r["ret"])
        if h is None:
            continue
        if sign is None:
            sign = h
        if h != sign:
            break
        n += 1
    return (n if sign else -n) if n else 0


def tally(rows, rec_stats=None, rec_days=()):
    """勝ち・負け。rec_stats（ai_record.json の ai.stats）があれば通算はそこに rows の新しい日（rec_days に無い日）を足す"""
    hs = [hit_of(r["s"], r["ret"]) for r in rows]
    win = sum(1 for h in hs if h is True)
    lose = sum(1 for h in hs if h is False)
    if rec_stats is None:
        return win, lose
    tw = sum(int(g.get("hit") or 0) for g in rec_stats.values())
    tl = sum(int(g.get("judged") or 0) - int(g.get("hit") or 0) for g in rec_stats.values())
    for r in rows:
        if r["d"] in rec_days:
            continue
        h = hit_of(r["s"], r["ret"])
        tw += h is True
        tl += h is False
    return tw, tl


def merged_rows(rec, result, before):
    """ai_record.json の採点の行（before より前）＋ 夕方の答え合わせ（ai_today_result.json）の日（無ければ足す）"""
    rows = [{"d": r["d"], "s": r["s"], "ret": r["ret"]} for r in ((rec or {}).get("ai") or {}).get("rows") or []
            if r.get("d") and r.get("s") and r.get("ret") is not None and r["d"] < before]
    have = {r["d"] for r in rows}
    if isinstance(result, dict) and result.get("date") and result.get("date") < before \
            and result["date"] not in have and result.get("stance") and result.get("n225_ret") is not None:
        rows.append({"d": result["date"], "s": result["stance"], "ret": result["n225_ret"]})
    return sorted(rows, key=lambda r: r["d"])


def streak_text(k: int) -> str:
    return f"{k}連勝" if k > 0 else (f"{-k}連敗" if k < 0 else "連続なし")


def record_lines(today=None, prev=None, rec=None, result=None):
    """前回の号の構え → その日の日経平均 → 当たり/外れ・今月と通算・連勝/連敗。
    review の材料（前回の構え・見出し）と重ならないよう、採点の結果だけを出す"""
    today = today or _today()
    ts = today.isoformat()
    rec = rec if rec is not None else _load_docs("ai_record.json")
    result = result if result is not None else _load_docs("ai_today_result.json")
    rows = merged_rows(rec, result, ts)
    if not rows:
        return []
    out = [H_RECORD]
    pd_ = (prev or {}).get("date")
    last = next((r for r in rows if r["d"] == pd_), None) if pd_ else None
    if pd_ and last:
        h = hit_of(last["s"], last["ret"])
        res = "当たり" if h is True else ("外れ" if h is False else "中立の日なので勝敗に数えない")
        out.append(f"- 前回（{_md(pd_)}）の構え: {STANCE_JP.get(last['s'], last['s'])} → その日の日経平均 {last['ret']:+.2f}% → {res}")
    elif pd_:
        out.append(f"- 前回（{_md(pd_)}）の号はまだ採点されていない（採点が済んでいない日は勝敗に数えない）")
    month = ts[:7]
    mw, ml = tally([r for r in rows if r["d"][:7] == month])
    days = {r["d"] for r in ((rec or {}).get("ai") or {}).get("rows") or []}
    stats = ((rec or {}).get("ai") or {}).get("stats")
    tw, tl = tally(rows, stats, days) if isinstance(stats, dict) else tally(rows)
    k = streak_of(rows)
    out.append(f"- 今月（{int(month[5:])}月）: {mw}勝{ml}敗／通算: {tw}勝{tl}敗／いまの流れ: {streak_text(k)}")
    out += call_record_lines(rows, prev, rec, ts)
    return out


def call_rows(rec, stance_rows, prev=None, before=None):
    """アーサーの今日の予想の採点の行 [{d, a, ret}]。ai_record.json の call.rows ＋ 前回の号の today_call（採点がまだなら足す）"""
    rows = [{"d": r["d"], "a": r["a"], "ret": r["ret"]} for r in ((rec or {}).get("call") or {}).get("rows") or []
            if r.get("d") and r.get("a") in ("up", "down") and r.get("ret") is not None and (not before or r["d"] < before)]
    have = {r["d"] for r in rows}
    tc = (prev or {}).get("today_call")
    pd_ = (prev or {}).get("date")
    if isinstance(tc, dict) and tc.get("side") in ("up", "down") and pd_ and pd_ not in have:
        ret = next((r["ret"] for r in stance_rows if r["d"] == pd_), None)
        if ret is not None:
            rows.append({"d": pd_, "a": tc["side"], "ret": ret})
    return sorted(rows, key=lambda r: r["d"])


def call_record_lines(stance_rows, prev, rec, ts):
    """前回のアーサーの今日の予想 → 当たり/外れ・今月と通算（構えの成績とは別に数える）"""
    rows = call_rows(rec, stance_rows, prev, ts)
    out = []
    pd_ = (prev or {}).get("date")
    tc = (prev or {}).get("today_call") if isinstance((prev or {}).get("today_call"), dict) else None
    last = next((r for r in rows if r["d"] == pd_), None) if pd_ else None
    if tc and last:
        h = call_hit(last["a"], last["ret"])
        out.append(f"- 前回（{_md(pd_)}）のアーサーの今日の予想: {SIDE_JP[last['a']]}で引ける → 日経平均 {last['ret']:+.2f}% → "
                   f"{'当たり' if h else '外れ'}")
    if rows:
        hs = [call_hit(r["a"], r["ret"]) for r in rows]
        mh = [call_hit(r["a"], r["ret"]) for r in rows if r["d"][:7] == ts[:7]]
        out.append(f"- アーサーの今日の予想（構えとは別に数える）: 今月 {sum(1 for h in mh if h)}勝{sum(1 for h in mh if h is False)}敗"
                   f"／通算 {sum(1 for h in hs if h)}勝{sum(1 for h in hs if h is False)}敗")
    return out


H_CALL = "## アーサーの今日の予想の物差し（機械で採点）"


def call_lines(src_hint=None):
    """今日の予想の物差し（prep の入力データ。前日の終値は「市場の値動き」の日経平均の行）"""
    return [H_CALL,
            "- 今日の予想（today_call）は「今日の日経平均の終値が、前日の終値より上で引けるか下で引けるか」。"
            "採点は構えと同じ物差し（終値÷前日の終値・同値は外れ）。外れの線（前日の終値）は機械が入れる",
            "- 先物（CME）の向きにそのまま乗った場合の成績も、基準として成績表に並べる（先物と逆を張る日は機械が印を付ける）"]


def vote_lines(today=None, doc=None, fetch=None):
    """読者の1タップの結果。AI_VOTE_URL が無い・読めない・古い日は []（欄を出さない）"""
    today = today or _today()
    if doc is None:
        url = os.environ.get("AI_VOTE_URL", "").strip()
        if not url:
            return []
        try:
            doc = (fetch or fetch_json)(url)
        except Exception as e:
            print(f"読者の1タップを取れず（入れない）: {e}", file=sys.stderr)
            return []
    try:
        up, dn = int(doc.get("up") or 0), int(doc.get("down") or 0)
    except Exception:
        return []
    if not _fresh(doc.get("date"), today) or up + dn <= 0:
        return []
    n = up + dn
    return [H_VOTE,
            f"- {_md(doc['date'])} の読者の1タップ（{n}人）: 上で終わる {up}人（{round(up / n * 100)}%）／"
            f"下で終わる {dn}人（{round(dn / n * 100)}%）"]


# ────────────────────────── 今週の問い ──────────────────────────
def week_days(today: date):
    """今日の週（月〜金）の最初と最後の営業日。営業日が無ければ (None, None)"""
    import jp_bizday
    mon = today - timedelta(days=today.weekday())
    biz = [mon + timedelta(days=i) for i in range(5) if jp_bizday.is_bizday(mon + timedelta(days=i))]
    return (biz[0], biz[-1]) if biz else (None, None)


def _ma(closes, n):
    return sum(closes[-n:]) / n if len(closes) >= n else None


def week_candidates(series, monday: date):
    """問いの候補（どれも「週の判定日の終値が水準を上回るか」で機械的に判定できる形）。
    series は [(YYYY-MM-DD, 終値)]（今日より前・日付順）"""
    cl = [c for _, c in series]
    if len(cl) < 30:
        return []
    c = cl[-1]
    out = []
    ma25, ma200 = _ma(cl, 25), _ma(cl, 200)
    if ma25:
        out.append({"id": "ma25", "kind": "ma", "n": 25,
                    "rule": "判定日の終値が、その日の25日移動平均（終値の単純平均）を上回るか",
                    "now": f"直近の終値 {c:,.0f}円・25日線 {ma25:,.0f}円（いまは{'上' if c > ma25 else '下'}）"})
    if ma200:
        out.append({"id": "ma200", "kind": "ma", "n": 200,
                    "rule": "判定日の終値が、その日の200日移動平均を上回るか",
                    "now": f"直近の終値 {c:,.0f}円・200日線 {ma200:,.0f}円（いまは{'上' if c > ma200 else '下'}）"})
    prev_week = [v for d, v in series if d < monday.isoformat()]
    if prev_week:
        lv = round(prev_week[-1], 2)
        out.append({"id": "week_up", "kind": "level", "level": lv,
                    "rule": f"判定日の終値が、先週末の終値 {lv:,.2f}円 を上回るか（週でプラスか）",
                    "now": f"先週末の終値 {lv:,.2f}円"})
    floor = math.floor(c / 1000) * 1000
    out.append({"id": "hold", "kind": "level", "level": float(floor),
                "rule": f"判定日の終値が {floor:,}円 を上回るか（いまの千円台を保つか）",
                "now": f"直近の終値 {c:,.0f}円"})
    out.append({"id": "reach", "kind": "level", "level": float(floor + 1000),
                "rule": f"判定日の終値が {floor + 1000:,}円 を上回るか（1つ上の千円台に届くか）",
                "now": f"直近の終値 {c:,.0f}円"})
    return out


def judge(spec, series):
    """問いを判定する。series は判定日までの [(d, 終値)]。戻り値: {hit, asof, close, level}"""
    if not series:
        return None
    cl = [c for _, c in series]
    d, c = series[-1]
    if spec.get("kind") == "ma":
        lv = _ma(cl, int(spec["n"]))
        if lv is None:
            return None
    else:
        lv = float(spec["level"])
    return {"hit": bool(c > lv), "asof": d, "close": round(c, 2), "level": round(lv, 2)}


def find_week_question(dst, monday: date, today: date):
    """今週（monday 以降・今日より前）の号で立てた week_question。無ければ None"""
    try:
        doc = json.loads(Path(dst).read_text(encoding="utf-8"))
    except Exception:
        return None
    for e in [doc.get("latest") or {}] + list(doc.get("history") or []):
        if not isinstance(e, dict):
            continue
        d = e.get("date") or ""
        wq = e.get("week_question")
        if monday.isoformat() <= d < today.isoformat() and isinstance(wq, dict) and wq.get("id"):
            return dict(wq, set_on=wq.get("set_on") or d)
    return None


def n225_series(today: date, period="1y"):
    """日経平均の終値 [(d, 終値)]（今日より前）。取れなければ []"""
    try:
        import yfinance as yf
        from yf_latest import fill_latest
        df = yf.download("^N225", period=period, progress=False, auto_adjust=False, threads=False)
        c = fill_latest("^N225", df["Close"], verbose=False)
        return [(i.strftime("%Y-%m-%d"), float(v)) for i, v in c.items()
                if i.strftime("%Y-%m-%d") < today.isoformat() and v == v]
    except Exception as e:
        print(f"日経平均の終値を取れず（今週の問いを入れない）: {e}", file=sys.stderr)
        return []


WEEKP_MARK = "- 今週の予想の途中経過"


def _week_answer_lines(dst, today, first, series):
    """週の最初の号: 先週の予想（week_question）を先週の最後の営業日の終値で判定する（2026-12-09〜）"""
    prev_mon = first - timedelta(days=first.weekday()) - timedelta(days=7)
    pf, pl = week_days(prev_mon)
    if pf is None:
        return []
    wq = find_week_question(dst, pf, pl + timedelta(days=1))
    if not wq:
        return []
    ser = [x for x in series if x[0] <= pl.isoformat()]
    j = judge(wq, ser)
    if not j or j["asof"] != pl.isoformat():
        return []
    lv = "25日線" if wq.get("id") == "ma25" else ("200日線" if wq.get("id") == "ma200" else "水準")
    m = {"id": wq["id"], "q": wq.get("q", ""), "hit": j["hit"], "asof": j["asof"], "close": j["close"],
         "level": j["level"], "set_on": wq.get("set_on")}
    out = [f"- 先週の問い（{_md(wq['set_on'])}に立てた）: {wq.get('q', '')}",
           f"- 判定（先週の最後の営業日 {_md(j['asof'])} の終値で）: 終値 {j['close']:,.2f}円・{lv} {j['level']:,.2f}円 → "
           f"{'上回った' if j['hit'] else '上回らなかった'} → {'達成' if j['hit'] else '未達'}"]
    if wq.get("side") in ("yes", "no"):
        a_hit = j["hit"] == (wq["side"] == "yes")
        m.update({"side": wq["side"], "a_hit": a_hit})
        out.append(f"- アーサーの今週の予想は「{'上回る' if wq['side'] == 'yes' else '上回らない'}」→ {'当たり' if a_hit else '外れ'}。"
                   "今日の号の week_answer で答え合わせする（外れなら1文目で『外しました』）")
    else:
        out.append("- 今日の号の week_answer で答え合わせする")
    out.append(WEEKA_TAG + " " + json.dumps(m, ensure_ascii=False))
    return out


def week_lines(today=None, dst="docs/ai_analysis.json", series=None):
    """今週の問い（＝アーサーの今週の予想）の材料。
    週の最初の営業日=先週の予想の判定（先週の最後の営業日の終値）＋今週の候補、途中と最後の営業日=途中経過。
    判定は 2026-12-09〜 週の最後の営業日の終値（以前は木曜の終値＝金曜の朝の号）。1日しか営業日の無い週・データが取れない日は []"""
    today = today or _today()
    import jp_bizday
    first, last = week_days(today)
    if first is None or not jp_bizday.is_bizday(today):
        return []
    if today == first:
        series = series if series is not None else n225_series(today)
        out = []
        ans = _week_answer_lines(dst, today, first, series)
        cands = week_candidates(series, first) if first != last else []
        if not ans and not cands:
            return []
        out.append(H_WEEK)
        out += ans
        if cands:
            out.append(f"今日は週の最初の号。今週の問いを1つ立て、アーサーの予想（上回る=yes／上回らない=no）を言い切る（下の候補から id を1つ選ぶ）。"
                       f"判定は週の最後の営業日（{_md(last.isoformat())}）の終値で、機械が来週の最初の号の入力に出す")
            for x in cands:
                out.append(f"- [{x['id']}] {x['rule']}／{x['now']}")
            out.append(WEEKQ_TAG + " " + json.dumps(
                [{k: v for k, v in x.items() if k in ("id", "kind", "n", "level", "rule")} for x in cands],
                ensure_ascii=False))
        return out
    wq = find_week_question(dst, first, today)
    if not wq:
        return []
    series = series if series is not None else n225_series(today)
    j = judge(wq, series)
    if not j:
        return []
    side = "上回っている" if j["hit"] else "上回っていない"
    lv = "25日線" if wq.get("id") == "ma25" else ("200日線" if wq.get("id") == "ma200" else "水準")
    out = [H_WEEK, f"- 今週の問い（{_md(wq['set_on'])}に立てた）: {wq.get('q', '')}",
           f"- 決まり: {wq.get('rule', '')}"]
    pos = ""
    if wq.get("side") in ("yes", "no"):
        win = j["hit"] == (wq["side"] == "yes")
        out.append(f"- アーサーの今週の予想: 「{'上回る' if wq['side'] == 'yes' else '上回らない'}」")
        pos = f"アーサーの予想はいま{'勝ち側' if win else '負け側'}。"
    out.append(f"{WEEKP_MARK}（{_md(j['asof'])} の終値）: 終値 {j['close']:,.2f}円・{lv} {j['level']:,.2f}円 → いまは{side}。{pos}"
               f"call_note か arthur_note で一言だけ触れてよい（判定は週の最後の営業日 {_md(last.isoformat())} の終値）")
    return out


def material_lines(dst, prev=None, today=None):
    """build_inputs に足す節（取れたものだけ）。ここで朝刊は止めない"""
    today = today or _today()
    out = []
    for name, fn in (("いまの場面", lambda: scene_lines(today)),
                     ("温度計", lambda: thermo_lines(today)),
                     ("朝刊の成績", lambda: record_lines(today, prev)),
                     ("読者の1タップ", lambda: vote_lines(today)),
                     ("今週の問い", lambda: week_lines(today, dst)),
                     ("今日の予想の物差し", lambda: call_lines())):
        try:
            ls = fn()
        except Exception as e:
            print(f"{name}の材料を作れず（入れない）: {e}", file=sys.stderr)
            ls = []
        if ls:
            out += [""] + ls
    return out


# ────────────────────────── 検査（ingest） ──────────────────────────
def _tag_json(src, tag):
    for ln in (src or "").splitlines():
        if ln.startswith(tag):
            try:
                return json.loads(ln[len(tag):].strip())
            except Exception:
                return None
    return None


def jpx_numbers(src):
    """入力データのうち JPX 由来の行にだけ出てくる数字（正規化した文字列の集合）"""
    import deep_material as dm
    jpx, other = set(), set()
    in_jpx = False
    for ln in (src or "").splitlines():
        s = ln.strip()
        if s.startswith("[") or s.startswith("## "):
            in_jpx = s.startswith("[JPX")
        nums = {dm._canon(x) for x in dm._nums(ln)}
        if in_jpx or any(m in ln for m in JPX_MARKS):
            jpx |= nums
        else:
            other |= nums
    return jpx - other


def banned_word(text, allow=()):
    """MORNING_BANNED に当たる語（allow に入れた語は通す）。無ければ None"""
    import deep_material as dm
    n = dm._norm(text)
    for w, pat in MORNING_BANNED:
        if w in allow:
            continue
        if re.search(pat, n):
            return w
    return None


def _text_err(text, src, banned_patterns=(), allow=()):
    """入力に無い数字・人名・禁止語（words_ok）・使わない言葉（MORNING_BANNED）・禁止パターン。
    allow は朝刊（アーサーの文）の欄から呼ぶときだけ ARTHUR_ALLOW を渡す"""
    import deep_material as dm
    err = dm._check_text(text, src)
    if err:
        return err
    w = banned_word(text, allow)
    if w:
        return f"使わない言葉「{w}」"
    for pat in banned_patterns:
        if re.search(pat, text):
            return f"禁止パターン検出: {pat}"
    return None


def _a_err(text, src, bp):
    """アーサーの文（朝刊の欄）の検査。「予想」だけ通す"""
    return _text_err(text, src, bp, allow=ARTHUR_ALLOW)


# ────────────────────────── 朝刊の本体の語の検査（2026-12-09・穴をふさぐ） ──────────────────────────
def body_texts(data):
    """朝刊の本体のうち、読み手に出る文（欄の名前, 文）"""
    out = []
    for k in ("headline", "stance_shift", "stance_reason", "turn_attack", "turn_defense", "today_watch", "caution"):
        v = data.get(k)
        if isinstance(v, str) and v:
            out.append((k, v))
    rv = data.get("review")
    if isinstance(rv, dict) and isinstance(rv.get("result"), str):
        out.append(("review.result", rv["result"]))
    for i, f in enumerate(data.get("world_flow") or []):
        if isinstance(f, dict):
            for kk in ("theme", "body"):
                if isinstance(f.get(kk), str):
                    out.append((f"world_flow[{i}].{kk}", f[kk]))
    for i, s in enumerate(data.get("sectors") or []):
        if isinstance(s, dict):
            for kk in ("name", "reason"):
                if isinstance(s.get(kk), str):
                    out.append((f"sectors[{i}].{kk}", s[kk]))
    db = data.get("debate")
    if isinstance(db, dict):
        for side in ("bull", "bear"):
            for j, x in enumerate(db.get(side) or []):
                if isinstance(x, str):
                    out.append((f"debate.{side}[{j}]", x))
        if isinstance(db.get("verdict"), str):
            out.append(("debate.verdict", db["verdict"]))
    return out


# 本体（需給・為替の事実を書く欄）でだけ先に取り除く「買い」「売り」の名詞（deep_material.BUYSELL_ALLOW に加えて）。
#   入力の大量保有の集計（「売り増し」）・投機筋の持ち高（「売り持ち」）・為替（「円売り」）は事実の言い方。
#   過去91号を当てた結果で決めた（2026-12-09）。「戻り売り」「利益確定売り」のような売買の勧めに読める形は入れない
BODY_BUYSELL_ALLOW = ["売り増し", "買い増し", "売り持ち", "買い持ち", "買い手", "売り手",
                      "円売り", "円買い", "ドル売り", "ドル買い"]
# 「海外投資家の週次売買」「アナリストの予想」は人名ではない（names_ok の「投資家の◯◯」の形に当たるので先に外す）
BODY_NAME_STRIP = re.compile(r"(?:投資家|アナリスト|ストラテジスト|評論家)の")


def body_words_err(data):
    """朝刊の本体の語の検査。words_ok（推奨・おすすめ・必ず・確実・買い/売り 等）＋ MORNING_BANNED（予想は通す）＋人名。
    数字の照合はしない（本体は入力の数字を言い換えて書くため・今までどおり）。戻り値: エラー（合格なら None）"""
    import deep_material as dm
    for k, t in body_texts(data):
        u = dm._norm(t)
        for a in BODY_BUYSELL_ALLOW:
            u = u.replace(a, "")
        err = dm.words_ok(u) or dm.names_ok(BODY_NAME_STRIP.sub("", u))
        if err:
            return f"本体 {k}: {err}"
        w = banned_word(t, ARTHUR_ALLOW)
        if w:
            return f"本体 {k}: 使わない言葉「{w}」"
    return None


# ────────────────────────── アーサーの予想（2026-12-09） ──────────────────────────
PREV_CLOSE_RE = re.compile(r"^日経平均:\s*([\d,]+(?:\.\d+)?)\s*\(前日", re.M)
FUT_GAP_RE = re.compile(r"CME日経先物\(円建て\):.*?乖離\s*([+\-−]?[\d.]+)%")


def prev_close(src):
    """入力データの「市場の値動き」の日経平均（前営業日の終値）。無ければ None"""
    m = PREV_CLOSE_RE.search(src or "")
    if not m:
        return None
    try:
        return round(float(m.group(1).replace(",", "")), 2)
    except ValueError:
        return None


def futures_gap(src):
    """入力データの CME 日経先物と現物の乖離（%）。無ければ None"""
    m = FUT_GAP_RE.search(src or "")
    if not m:
        return None
    try:
        return float(m.group(1).replace("−", "-"))
    except ValueError:
        return None


FUT_STALE_RE = re.compile(r"CME先物ギャップ: [^\n]*使用しない")


def futures_stale(src):
    """3軸スコア（score3）が先物の差を「新しくない・異常」として使わなかった日か（入力の節に注記が出る）"""
    return bool(FUT_STALE_RE.search(src or ""))


def fut_side(gap):
    """先物の向き（上・下）。乖離0・不明は None"""
    if gap is None or gap == 0:
        return None
    return "up" if gap > 0 else "down"


def call_hit(side, ret):
    """今日の予想の採点。構えと同じ物差し（終値÷前日の終値）。騰落0は外れ"""
    if ret is None or side not in ("up", "down"):
        return None
    return ret > 0 if side == "up" else ret < 0


def stance_side(stance):
    if stance in UP_ST:
        return "up"
    if stance in DN_ST:
        return "down"
    return None


def check_today_call(v, src, bp):
    pc = prev_close(src)
    if pc is None:
        return "前日の終値（日経平均）が入力に無い"
    if not isinstance(v, dict):
        return "today_call が dict でない"
    side = v.get("side")
    if side not in ("up", "down"):
        return f"today_call.side は up か down（{side}）"
    err = _str_ok(v.get("reason"), CALL_REASON_MAX, "today_call.reason") or _a_err(v["reason"], src, bp)
    if err:
        return err
    gap = futures_gap(src)
    fs = fut_side(gap)
    reason = v["reason"]
    v.clear()
    # 外れ線は機械が入れる（AI の書いた数字は使わない）。先物の向きは「先物に乗った場合」の基準の採点に使う
    # fut_stale: score3 が先物の差を使わなかった日（成績表で基準を見るときの注記用。基準の採点には朝の入力のとおり使う）
    v.update({"side": side, "reason": reason, "line": pc, "fut_gap": gap, "fut_side": fs,
              "fut_stale": futures_stale(src), "vs_futures": bool(fs and fs != side)})
    return None


def _x_lines(x):
    return [ln for ln in x.splitlines() if ln.strip()]


def x_len(s):
    """X の重みつきの文字数（Latin・一般の記号は1、それ以外（日本語）は2。URL は無い前提）"""
    n = 0
    for ch in s:
        o = ord(ch)
        n += 1 if (o <= 0x10FF or 0x2000 <= o <= 0x200D or 0x2010 <= o <= 0x201F or 0x2032 <= o <= 0x2037) else 2
    return n


# 検査は NFKC 後の文に当てる（全角ＡＩも AI になる）
X_NG = [("AI", r"(?<![A-Za-z])AI(?![A-Za-z])"), ("朝刊", r"朝刊"), ("構え", r"構え"), ("守り", r"守り"),
        ("リンク", r"https?://|www\.|\.jp\b|\.com\b|kaburadar"), ("幅", r"幅|程度|くらい|ぐらい")]


def check_x_morning(v, src, bp, call=None, first_day=False):  # 戻り値: (エラー, 通った文)
    """X の朝の1本。決まり（X 担当と決めた形・2026-12-09）:
    1行目は予想／向き（上・下で引ける）＋節目（前日の終値）の2段／先物と逆を張る日は印／幅は言わない／数字は3つまで／
    問いかけは週の最初の号だけ／ハッシュタグは #日経平均 1つ・リンクなし／「AI」「朝刊」「構え」「守り」を使わない"""
    import deep_material as dm
    if not isinstance(call, dict) or call.get("side") not in ("up", "down"):
        return "today_call が無い（予想の無い日は X の文も出さない）", None
    if not isinstance(v, str) or not v.strip():
        return "x_morning が空", None
    x = "\n".join(ln.strip() for ln in v.strip().splitlines() if ln.strip())
    lines = _x_lines(x)
    side = call["side"]
    other = "down" if side == "up" else "up"
    if SIDE_PHRASE[side] not in lines[0] or "予想" not in lines[0]:
        return f"x_morning の1行目に予想（「{SIDE_PHRASE[side]}」）が無い: {lines[0]}", None
    if SIDE_PHRASE[other] in x:
        return f"x_morning に today_call と逆の向き（{SIDE_PHRASE[other]}）", None
    # 節目＝前日の終値（円未満切り捨て・四捨五入の表記も許す）
    pc = float(call["line"])
    cands = {f"{pc:,.2f}", f"{int(pc):,}", f"{round(pc):,}", f"{pc:.2f}", str(int(pc)), str(round(pc))}
    if not any(c in dm._norm(x) for c in cands):
        return f"x_morning に節目（前日の終値 {pc:,.2f}円）が無い", None
    # 先物と逆を張る日の印（無ければ機械が1行目の次に足す）
    if call.get("vs_futures") and "先物と逆" not in x:
        lines.insert(1, "先物と逆を張ります。")
        x = "\n".join(lines)
    # ハッシュタグは #日経平均 1つだけ（最後の行）
    tags = re.findall(r"[#＃]\S+", x)
    if tags != [X_TAG]:
        return f"x_morning のハッシュタグは {X_TAG} 1つだけ（{tags}）", None
    if not first_day and re.search(r"[？?]", x):
        return "x_morning の問いかけは週の最初の号だけ", None
    for w, pat in X_NG:
        if re.search(pat, dm._norm(x)):
            return f"x_morning に「{w}」", None
    # 時刻（15:30 など）はデータの数字ではないので、数える・照合する前に外す
    body = re.sub(r"(?<!\d)\d{1,2}:\d{2}(?!\d)", "", x.replace(X_TAG, ""))
    if dm.count_numbers(body) > X_MAX_NUM:
        return f"x_morning の数字は{X_MAX_NUM}つまで（{dm.count_numbers(body)}）", None
    bad = {dm._canon(n) for n in dm._nums(body)} & jpx_numbers(src)
    if bad:
        return f"x_morning に JPX 由来の数字: {', '.join(sorted(bad))}", None
    # 節目は「円未満切り捨て」の表記も許す（入力の 59,623.36 → 59,623円）
    err = _a_err(body, src + f"\n前日の終値（円未満切り捨て）{int(pc)}", bp)
    if err:
        return err, None
    if x_len(x) > X_MAX:
        return f"x_morning が X の重みで{X_MAX}超（{x_len(x)}）", None
    return None, x


def _str_ok(x, mx, what):
    if not isinstance(x, str) or not x.strip():
        return f"{what} が空"
    if len(x) > mx:
        return f"{what} は{mx}字まで（{len(x)}字）"
    return None


def _recent_notes(dst, today_s, n=NOTE_RECENT):
    try:
        doc = json.loads(Path(dst).read_text(encoding="utf-8"))
    except Exception:
        return []
    es = [e for e in [doc.get("latest")] + list(doc.get("history") or [])
          if isinstance(e, dict) and e.get("date") and e.get("date") < today_s]
    es.sort(key=lambda e: e["date"], reverse=True)
    return [e["arthur_note"].strip() for e in es[:n] if isinstance(e.get("arthur_note"), str)]


def check_scene(v, src, bp):
    if H_SCENE not in src:
        return "いまの場面の材料が無い日"
    if not isinstance(v, dict):
        return "scene が dict でない"
    import deep_material as dm
    err = _str_ok(v.get("title"), SCENE_TITLE_MAX, "scene.title") or _str_ok(v.get("body"), SCENE_BODY_MAX, "scene.body")
    if err:
        return err
    if dm.count_sentences(v["body"]) > SCENE_MAX_SENT:
        return f"scene.body は{SCENE_MAX_SENT}文まで"
    if "回中" not in v["body"]:
        return "scene.body に「◯回中◯回」が無い"
    return _a_err(v["title"] + "\n" + v["body"], src, bp)


def check_changes(v, src, bp):
    if not isinstance(v, list) or not (1 <= len(v) <= CHANGES_MAX_N):
        return f"changes は1〜{CHANGES_MAX_N}行"
    for x in v:
        err = _str_ok(x, CHANGE_MAX, "changes の行") or _a_err(x, src, bp)
        if err:
            return err
    return None


def check_one_line(v, src, bp):
    import deep_material as dm
    err = _str_ok(v, ONE_LINE_MAX, "one_line")
    if err:
        return err
    if dm.count_numbers(v) > ONE_LINE_MAX_NUM:
        return f"one_line の数字は{ONE_LINE_MAX_NUM}つまで"
    bad = {dm._canon(x) for x in dm._nums(v)} & jpx_numbers(src)
    if bad:
        return f"one_line に JPX 由来の数字: {', '.join(sorted(bad))}"
    return _a_err(v, src, bp)


def check_note(v, src, bp, recent=()):
    err = _str_ok(v, NOTE_MAX, "arthur_note") or _a_err(v, src, bp)
    if err:
        return err
    if v.strip() in recent:
        return "arthur_note が直近の号と同じ文"
    return None


def check_week_question(v, src, bp):
    """今週の問い＝アーサーの今週の予想（2026-12-09〜 side・reason・lose_if を足した。設計書の call）"""
    cands = _tag_json(src, WEEKQ_TAG)
    if not cands:
        return "今週の問いを立てる日ではない（候補が入力に無い）"
    if not isinstance(v, dict):
        return "week_question が dict でない"
    c = next((x for x in cands if x.get("id") == v.get("id")), None)
    if not c:
        return f"week_question.id が候補に無い: {v.get('id')}"
    import deep_material as dm
    err = _str_ok(v.get("q"), WEEK_Q_MAX, "week_question.q") or dm.q_ok(v.get("q"), "week_question")
    if err:
        return err
    err = _a_err(v["q"], src, bp)
    if err:
        return err
    side = v.get("side")
    if side not in ("yes", "no"):
        return f"week_question.side は yes か no（{side}）"
    err = (_str_ok(v.get("reason"), WCALL_REASON_MAX, "week_question.reason") or _a_err(v["reason"], src, bp)
           or _str_ok(v.get("lose_if"), LOSE_IF_MAX, "week_question.lose_if") or _a_err(v["lose_if"], src, bp))
    if err:
        return err
    # 判定に使う決まりは機械の候補で上書きする（AI が書いた数字では判定しない）
    q, reason, lose_if = v["q"], v["reason"], v["lose_if"]
    v.clear()
    v.update({"id": c["id"], "q": q, "side": side, "reason": reason, "lose_if": lose_if,
              **{k: c[k] for k in ("kind", "n", "level", "rule") if k in c}})
    return None


def check_week_answer(v, src, bp):
    """先週の予想の答え合わせ（週の最初の号・先週の最後の営業日の終値で機械が判定）"""
    m = _tag_json(src, WEEKA_TAG)
    if not m:
        return "今週の問いの答え合わせの日ではない（判定が入力に無い）"
    if not isinstance(v, dict):
        return "week_answer が dict でない"
    if v.get("hit") is not m.get("hit"):
        return f"week_answer.hit が機械の判定（{m.get('hit')}）と違う"
    err = _str_ok(v.get("body"), WEEK_A_MAX, "week_answer.body") or _a_err(v["body"], src, bp)
    if err:
        return err
    body = v["body"]
    v.clear()
    v.update({"q": m.get("q") or "", "hit": m["hit"], "body": body,
              "asof": m.get("asof"), "close": m.get("close"), "level": m.get("level"), "id": m.get("id")})
    for k in ("side", "a_hit", "set_on"):
        if k in m:
            v[k] = m[k]
    return None


def week_changes(dst, monday_s, today_s):
    """今週（monday_s 以降・今日より前）の号の call_note で向きを変えた回数"""
    try:
        doc = json.loads(Path(dst).read_text(encoding="utf-8"))
    except Exception:
        return 0
    n = 0
    for e in [doc.get("latest") or {}] + list(doc.get("history") or []):
        d = (e or {}).get("date") or ""
        cn = (e or {}).get("call_note")
        if monday_s <= d < today_s and isinstance(cn, dict) and cn.get("change") is True:
            n += 1
    return n


def check_call_note(v, src, bp, changes_before=0):
    """今週の予想の途中経過（週の途中の号・任意）。向きを変える（change）のは週1回まで。変えても最初の予想で採点する"""
    if WEEKP_MARK not in src:
        return "今週の予想の途中経過が入力に無い日"
    if not isinstance(v, dict):
        return "call_note が dict でない"
    err = _str_ok(v.get("body"), CALL_NOTE_MAX, "call_note.body") or _a_err(v["body"], src, bp)
    if err:
        return err
    ch = v.get("change") is True
    if ch and changes_before >= 1:
        return "今週の予想の向きを変えるのは週1回まで"
    body = v["body"]
    v.clear()
    v.update({"body": body, "change": ch})
    return None


def check_vote(v, src, bp):
    if H_VOTE not in src:
        return "読者の1タップの材料が無い日"
    if not isinstance(v, dict):
        return "reader_vote が dict でない"
    return _str_ok(v.get("body"), VOTE_MAX, "reader_vote.body") or _a_err(v["body"], src, bp)


# today_call は x_morning より先に検査する（x_morning は today_call と同じ向きか・前日の終値を見る）
EXTRA_KEYS = ("today_call", "scene", "changes", "one_line", "arthur_note", "week_question", "week_answer",
              "call_note", "reader_vote", "x_morning")


def check_extras(data, src, dst="docs/ai_analysis.json", today_s=None, banned_patterns=()):
    """新しい欄を1つずつ検査し、落ちた欄だけ外す（本体は出す）。戻り値: {欄: 落ちた理由}"""
    if not isinstance(data, dict):
        return {}
    today_s = today_s or _today().isoformat()
    src = src or ""
    dropped = {}
    try:
        td = date.fromisoformat(today_s)
        first, _last = week_days(td)
        first_day = first == td
        monday_s = (td - timedelta(days=td.weekday())).isoformat()
    except Exception:
        first_day, monday_s = False, today_s

    def x_check(v):
        err, x = check_x_morning(v, src, banned_patterns, data.get("today_call"), first_day)
        if not err:
            data["x_morning"] = x      # 先物と逆を張る日の印を機械が足した形
        return err
    checks = {
        "today_call": lambda v: check_today_call(v, src, banned_patterns),
        "scene": lambda v: check_scene(v, src, banned_patterns),
        "changes": lambda v: check_changes(v, src, banned_patterns),
        "one_line": lambda v: check_one_line(v, src, banned_patterns),
        "arthur_note": lambda v: check_note(v, src, banned_patterns, _recent_notes(dst, today_s)),
        "week_question": lambda v: check_week_question(v, src, banned_patterns),
        "week_answer": lambda v: check_week_answer(v, src, banned_patterns),
        "call_note": lambda v: check_call_note(v, src, banned_patterns, week_changes(dst, monday_s, today_s)),
        "reader_vote": lambda v: check_vote(v, src, banned_patterns),
        "x_morning": x_check,
    }
    for k in EXTRA_KEYS:
        if k not in data:
            continue
        if not src:
            err = "入力データが無いので数字を確かめられない"
        else:
            try:
                err = checks[k](data[k])
            except Exception as e:
                err = f"検査中の例外: {e}"
        if err:
            data.pop(k, None)
            dropped[k] = err
            print(f"警告: {k} を検査で外した（本体は出す）: {err}", file=sys.stderr)
    return dropped


# ────────────────────────── プロンプトに足す指示 ──────────────────────────
EXTRA_GUIDE = """# 新しい欄（材料がある日だけ書く・無い日はキーごと省く）
どの欄も、入力データにある数字だけで書く。検査に落ちた欄はその欄だけ載らない（朝刊の本体は載る）。
あおる言い方はしない。予想は today_call・week_question と arthur_note で、外れの線をつけて言い切る（相場全体・指数・業種・金利・為替まで。個別銘柄の予想は書かない）。
過去の数え上げ（過去◯回・上昇◯%）を引くときは、数えた条件を入力にあるとおりに書く（例: 「SOXが3%以上下げた翌日、日経平均が上がったのは過去191回で19.4%」）。その日の値（-6.40% など）だけを書いて、その値ちょうどの日を数えたように読める書き方はしない。数字の数に決まりのある欄（x_morning は3つまで）では、条件を書いたらその日の値は省いてよい。
- today_call: アーサーの今日の予想。毎日書く。side は "up"（今日の日経平均は前日の終値より上で引ける）か "down"（下で引ける）のどちらか。中立は無い。reason に根拠を1つ（60字まで・入力の数字1〜2個）。機械の構えと逆を向いてもよい（その日は本文で「構え（数日）」と「今日の予想」を1文で分けて言う）。外れの線（前日の終値）は機械が入れるので書かない
- x_morning: X に朝出す1本（4〜5行・改行で区切る・全角140字前後まで）。サイトには出さない。決まり: 1行目は「今日の日経平均、私の予想は『上で引ける』（下で引ける）です」の形で today_call と同じ向き／2段目に節目＝前日の終値の円（「外れの線は昨日の終値◯円。15:30にこれより下（上）なら、私の負けです」）／先物と逆を張る日は「先物と逆を張ります」と書く／上げ下げの幅は言わない／数字は3つまで／問いかけ（？）は週の最初の号だけ／最後の行は #日経平均 の1つだけ・リンクは書かない／「AI」「朝刊」「構え」「守り」の言葉を使わない／前日の予想を外していれば2行目で「昨日は外しました」と一言
- one_line: 今日の結論を1文（40字まで・数字は1つまで）。スマホの最初の画面とメールの件名に使う。投資部門別・信用残など JPX 由来の数字は入れない。毎日書く
- arthur_note: アーサー自身の一言（80字まで・です・ます）。前回の予想が外れなら読み違えた所を一言、当たりでもおごらない。気持ちは1号に1つまで。直近の号と同じ文は載らない。毎日書く
- changes: 昨日から変わったことを最大3行（各40字まで）。温度計の ℃・構え・その日の主役のうち、実際に変わったものだけ。変わっていなければ「変わっていない」も1行でよい
- scene: 入力に「いまの場面」の節がある日だけ。title（30字まで）と body（1〜2文・120字まで）。body に「1965年以降◯回、◯◯に上がっていたのは◯回中◯回」の形を入れる。注記（この先を示すものではない）は表示側が添えるので書かない
- week_question: 入力に「今週の問い」の選択肢がある日（週の最初の号）だけ。選択肢の id を1つ選び、q に読み手向けの問いを1つ（40字まで・末尾は「？」か「か」）。side にアーサーの今週の予想（上回る="yes"／上回らない="no"）、reason に理由2つ（80字まで）、lose_if に外れの線（40字まで・例「金曜の終値が57,434円以下なら私の負け」）。判定は機械がするので、選択肢の決まりと違う問いにしない
- week_answer: 入力に「先週の問い」の判定がある日（週の最初の号）だけ。hit は判定（達成=true・未達=false）をそのまま写し、body（120字まで）で判定の数字を引いて答え合わせする。アーサーの予想が外れなら1文目で「先週の予想は外しました」
- call_note: 入力に「今週の予想の途中経過」がある日（週の途中の号）だけ・任意。body（60字まで）で、いま勝ち側か負け側かと、変えないならその理由を一言。向きを変えるなら change を true にして理由を書く（週1回まで。変えても最初の予想で採点する）
- reader_vote: 入力に「読者の1タップ」の節がある日だけ。読者の見立てと実際の結果（またはアーサーの予想）を並べて1〜2文（80字まで）"""

SCHEMA_EXTRA = """,
  "today_call": {"side": "up | down", "reason": "根拠を1つ（60字まで）"},
  "x_morning": "X の朝の1本（4〜5行・最後の行は #日経平均）",
  "one_line": "今日の結論を1文（40字まで・数字は1つまで）",
  "arthur_note": "アーサー自身の一言（80字まで）",
  "changes": ["昨日から変わったこと（各40字まで・最大3行）"],
  "scene": {"title": "いまの場面の見出し（30字まで）", "body": "1965年以降◯回・◯回中◯回の形で1〜2文（120字まで）"},
  "week_question": {"id": "選択肢の id", "q": "今週の問い（40字まで）", "side": "yes | no", "reason": "理由2つ（80字まで）", "lose_if": "外れの線（40字まで）"},
  "week_answer": {"hit": true, "body": "判定の数字を引いた答え合わせ（120字まで）"},
  "call_note": {"body": "今週の予想の途中経過（60字まで）", "change": false},
  "reader_vote": {"body": "読者の1タップと結果を並べて（80字まで）"}"""
