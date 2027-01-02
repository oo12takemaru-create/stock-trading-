# -*- coding: utf-8 -*-
"""東証の休場日の AI朝刊（2026-12-31〜）

12/31（休場）の号が「今日は前日の終値より下で引ける」と予想を出した。prep も routine も平日なら祝日でも動くため。
休場日の号は予想を出さず、「今日は東証は休み。次に開くのは◯/◯（◯）」と海外の動きだけにする。

■ 2段で防ぐ
  prep   ai_analysis.build_prompt が休場日用の短い指示（closed_prompt）を渡す
  ingest apply_closed が、AI の回答に予想が入っていても必ず外す（こちらが本当の守り。prep が古い指示のままでも効く）
■ 休場日の判定は jp_bizday（採点・号数と同じ暦）
"""
from __future__ import annotations

import re
from datetime import date

from jp_bizday import is_bizday, next_bizday

# 休場日の号に載せない欄（予想・日本株の見立て・採点の対象になるもの）
DROP = ("today_call", "x_morning", "week_question", "week_answer", "call_note", "reader_vote", "scene", "changes",
        "debate", "review", "turn_attack", "turn_defense", "caution")
MARK = "【東証は休場・予想は採点しません】"

# 日本株の今日の向きを言う文。「市場予想に反し」（経済指標の事前予想）は残す
CALL_RE = re.compile(r"(?<!市場)予想(?!に反|を上回|を下回|より|どおり|通り)|引け[るたまそ]|引けの?値?は|で終わ[るりっ]|寄り付|寄りが|寄りの|"
                     r"9:00|15:30|見立て|構え|私の負け|私の勝ち|外しました")
LEAD_RE = re.compile(r"東証[はがも]?.{0,6}休|次に(?:取引が)?開く")


def is_closed(d) -> bool:
    return not is_bizday(date.fromisoformat(d) if isinstance(d, str) else d)


def md_w(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.month}/{d.day}（{'月火水木金土日'[d.weekday()]}）"


def lead(d: str) -> str:
    return f"今日は東証は休み。次に開くのは{md_w(next_bizday(d))}"


def _sents(s):
    return [x for x in re.findall(r"[^。\n]+。?", s if isinstance(s, str) else "") if x.strip()]


def strip_calls(s) -> str:
    """予想の文と、休みの知らせの重複（知らせは機械が頭に付ける）を文ごと外す"""
    return "".join(x for x in _sents(s) if not CALL_RE.search(x) and not LEAD_RE.search(x)).strip()


# world_flow が1つも残らないときの控え（入力データの「市場の値動き」の海外の行を並べるだけ）
FLOW_RE = re.compile(r"^(S&P500|ナスダック|VIX|ドル円|米10年債利回り|金先物|WTI原油): (\S+) \((.+?)\)", re.M)


def _flow_from_inputs(src):
    xs = [f"{n}は{v}（{c.replace(' / ', '・')}）。" for n, v, c in FLOW_RE.findall(src or "")]
    return [{"theme": "海外の値動き", "body": "".join(xs)}] if xs else []


def apply_closed(data: dict, today_s: str, machine=None, src=""):
    """休場日なら回答を「休みの知らせ＋海外の動き」だけに直す。営業日は何もしない。戻り値: 直したか"""
    if not isinstance(data, dict) or not is_closed(today_s):
        return False
    for k in DROP:
        data.pop(k, None)
    ld = lead(today_s)
    data["headline"] = ld
    if machine:                     # 構えは機械の判定のまま（休場日は採点しない）
        data["stance"] = machine
    data["stance_shift"] = ""
    data["stance_reason"] = f"{ld}。" + strip_calls(data.get("stance_reason"))
    data["today_watch"] = f"{ld}。" + strip_calls(data.get("today_watch"))
    data["sectors"] = []            # 業種の風向きも翌日の採点の対象なので出さない
    flow = []
    for f in data.get("world_flow") if isinstance(data.get("world_flow"), list) else []:
        if isinstance(f, dict):
            body = strip_calls(f.get("body"))
            if body and not CALL_RE.search(str(f.get("theme") or "")):
                flow.append({**f, "body": body})
    data["world_flow"] = flow or _flow_from_inputs(src)
    for k in ("one_line", "arthur_note"):
        if k in data:
            data[k] = strip_calls(data[k])
            if not data[k]:
                data.pop(k)
    dp = data.get("deep")
    if dp is not None and (not isinstance(dp, dict) or dp.get("type") != "world"
                           or CALL_RE.search(f"{dp.get('q')}{dp.get('body')}")):
        data.pop("deep", None)
    data["market_closed"] = {"next_open": next_bizday(today_s), "note": f"{ld}。この号に予想は無い"}
    return True


def mark_past(entry):
    """予想を出してしまった過去の休場日の号に印を付ける（元の文は消さない・何度通しても同じ）"""
    if not isinstance(entry, dict) or not entry.get("date") or entry.get("market_closed") or not is_closed(entry["date"]):
        return entry
    entry["market_closed"] = {"next_open": next_bizday(entry["date"]),
                              "note": "この日は東証は休場でした。この号の予想は採点・成績に入れません（文は当日のまま）"}
    entry["headline"] = MARK + (entry.get("headline") or "")
    return entry


def last_open_entry(doc):
    """答え合わせの相手＝いちばん新しい営業日の号。(号, 飛ばした休場日の号の日付)"""
    skipped = []
    for e in [(doc or {}).get("latest")] + list((doc or {}).get("history") or []):
        if not isinstance(e, dict) or not e.get("date"):
            continue
        if not is_closed(e["date"]):
            return e, skipped
        skipped.append(e["date"])
    return None, skipped


CLOSED_PROMPT = """あなたは株レーダーのエコノミスト、アーサー・グレイとして、東証の休場日の短い号を日本語で書きます。一人称は「私」、です・ます調。

# ★今日は東証の休場日★
{lead}。
- 日経平均・日本株・業種の今日の予想は**書かない**。上で引ける／下で引ける、寄り付き、9:00・15:30、勝ち負け、前回の答え合わせも書かない
- 書くのは**海外の動きだけ**（米国株・為替・金利・原油・金など）。起きた事実と、そのわけ・つながりを書く
- today_call・x_morning・week_question・review・debate・turn_attack・turn_defense は**キーごと書かない**（書いても機械が外す）。別の指示に「毎日書く」とあっても、休場日はこちらが優先
- 休みの知らせ（見出し・各欄の1文目）は機械が付けるので、stance_reason と today_watch には海外の話だけを書く

{rules}
{deep_guide}
# 今朝の客観データ

{inputs}

# 出力
次のJSONだけを出力すること（JSON以外は出力しない）。

{{
  "headline": "{lead}",
  "stance": "入力データの機械の判定をそのまま写す",
  "stance_shift": "",
  "stance_reason": "海外の動きの要点を1〜2文（100字まで・入力の数字を引く）",
  "today_watch": "休みのあいだに海外で見ておく数字を1文",
  "world_flow": [{{"theme": "流れのタイトル（米国株・金利・為替・原油など）", "body": "起きたこととそのわけを1〜2文で（入力の数字を引く）"}}],
  "sectors": [],
  "deep": {{"type": "world", "q": "海外の動きの問い(30字以内・末尾は？か「か」)", "body": "4文だけ・数字は5つまで・200〜300字"}},
  "one_line": "海外の動きを1文（40字まで・数字は1つまで）",
  "arthur_note": "アーサー自身の一言（80字まで・日本株の予想は書かない）",
  "ichimen": {{"tate": "海外の今日の主役を言い切る大見出し（8〜10字・数字と句読点なし）", "lead": "海外の動きのアーサーの一言（60字まで・日本株の予想は書かない）"}}
}}

world_flowは2〜4個。JSONのみを出力すること。"""


def closed_prompt(today_s, inputs, template, deep_guide=""):
    """rules は営業日の指示の「厳守事項」をそのまま使う（禁止語の表を2か所に書かない）"""
    a, b = template.find("# 厳守事項"), template.find("# 書き方の方針")
    rules = template[a:b] if 0 <= a < b else ""
    return CLOSED_PROMPT.format(lead=lead(today_s), rules=rules, deep_guide=deep_guide, inputs=inputs)
