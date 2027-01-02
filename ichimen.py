# -*- coding: utf-8 -*-
"""朝の一面のデータ → docs/ichimen.json（2027-01-03）

サイトの新しいページ「朝の一面」が読む1ファイル。朝刊の取り込み（ai-morning-ingest.yml）の中で作る。
7時すぎまでに朝刊が来ない日は ichimen.yml が、アーサーの欄を空にした版を出す（前の日の物を残さない）。

■ 決まり
  - AI が書くのは arthur（tate・lead・reason）と forks だけ。検査に落ちた欄はその欄だけ null。朝刊の本体には影響しない
  - 構え・予想・採点は作り直さない。予想は ai_analysis.json、当たり外れは ai_record.json をそのまま写す
  - 直近の営業日の物でないデータは使わない（null にする）
  - 一報は yochou/stats.json の強い記録だけ。「でたらめに選んだ場合」（data/ichimen/base5.json・ichimen_base.py）と
    数えた回数がそろわなければ出さない
  - 先物の向きは、15分足で「現物の引けより後の値・同じ向き」と確かめられた日だけ（data/ichimen/futures.json）

■ 先物の fut_stale が12月のほぼ全部の日に付いていたわけ
  score3.py は日足の日付で「先物が現物より新しいか」を見る。朝6時の NIY=F の最新の足は、シカゴの取引日の日付
  （＝日本の前営業日と同じ日付）なので、中身が朝6時の値でも「新しくない」になる。印は値の古さを表していない。
  本当に古かったのは 2026-12-28 だけ（クリスマスで CME が休み・最後の値が前営業日の引けより前）。

使い方:
  python ichimen.py build [--ai ichimen_ai.json]   # 朝刊の取り込みの直後
  python ichimen.py build --if-missing             # 今日の版が無いときだけ（ichimen.yml）
  python ichimen.py thermo                         # 温度だけ直す（thermo100-daily.yml。米国の引けのあと final になる）
"""
import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import us_bizday
from jp_bizday import is_bizday, next_bizday

JST = timezone(timedelta(hours=9))
HERE = Path(__file__).resolve().parent
DOCS, DATA = HERE / "docs", HERE / "data" / "ichimen"
RECORD_FROM = "2026-12-09"
REGIME_JP = {"PANIC": "総崩れ", "BEARISH": "弱気", "NEUTRAL": "中立", "BULLISH": "強気"}


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def warn(msg):
    print(f"::warning::朝の一面: {msg}", file=sys.stderr)


def prev_bizday(d):
    x = date.fromisoformat(d) - timedelta(days=1)
    while not is_bizday(x):
        x -= timedelta(days=1)
    return x.isoformat()


def biz_between(a, b):
    """a と b の間（両端を含まない）の営業日の数"""
    x, n = date.fromisoformat(a) + timedelta(days=1), 0
    while x.isoformat() < b:
        n += is_bizday(x)
        x += timedelta(days=1)
    return n


# ────────────────────────── AI の欄（朝刊の回答の ichimen）の指示と検査 ──────────────────────────
TATE_LEN = (8, 10)
LEAD_MAX, REASON_MAX = 60, 90
ROAD_NAME_MAX, ROAD_NOTE_MAX = 9, 18
AI_KEYS = ("tate", "lead", "reason", "forks")

# 朝刊の検査（ai_morning_extra・deep_material）に足す、この面で使わない言葉
NG = re.compile(r"割安|割高|勝て[るまた]|儲か|最高のタイミング")
_UP = r"(?:上で(?:引け|終わ)(?!たら|れば|なら)|(?:上がる|上昇(?:する)?|上げる|上昇を)と?(?:予想|見て)|予想は上)"
_DN = r"(?:下で(?:引け|終わ)(?!たら|れば|なら)|(?:下がる|下落(?:する)?|下げる|下落を)と?(?:予想|見て)|予想は下)"
DIR_RE = {"up": re.compile(_UP), "down": re.compile(_DN)}

GUIDE = """
# 朝の一面（ichimen・別のページに載る短い欄）
毎日書く。上の欄の言い換えでよい。検査に落ちた欄はその欄だけ載らない（朝刊の本体には影響しない）。使わない言葉は本文と同じで、割安・割高・勝てる も書かない。
- tate: 縦書きの大見出し。8〜10字ちょうどの範囲・数字と句読点は入れない。今日の主役を言い切る（例「主役は米国の金利」）
- lead: アーサーの一言。60字まで・1〜2文。today_call と同じ向き
- reason: 今日の予想の根拠。90字まで。today_call と同じ向き。数字は入力にあるものだけ
- forks: この先の分かれ道。入力の「大型イベント」「先の予定」にある予定を1つだけ選び、date に日付、event に予定の名前を入力のとおり一字一句写す（時刻は書かない）。roads は2〜3本で、name（9字まで・「金利が下がる道」の形）と note（18字まで・その道で何が起きやすいか）。数字は入力にあるものだけ。これからの予定が入力に1つも無い日は forks を null にする"""

SCHEMA = """,
  "ichimen": {"tate": "縦の大見出し（8〜10字）", "lead": "アーサーの一言（60字まで）", "reason": "今日の予想の根拠（90字まで）",
    "forks": {"date": "YYYY-MM-DD", "event": "入力の予定の名前をそのまま", "roads": [{"name": "道の名前（9字まで）", "note": "その道で起きやすいこと（18字まで）"}]}}"""


def _text(v, lo, hi, what, src, bp, side, closed):
    import ai_morning_extra as X
    import kyujo
    if not isinstance(v, str) or not v.strip():
        return f"{what} が空"
    if not lo <= len(v) <= hi:
        return f"{what} は{lo}〜{hi}字（{len(v)}字）"
    err = X._a_err(v, src, bp)
    if err:
        return err
    m = NG.search(v)
    if m:
        return f"使わない言葉「{m.group(0)}」"
    if closed and kyujo.CALL_RE.search(v):
        return "休場日に日本株の予想"
    for d, rx in DIR_RE.items():
        m = rx.search(v)
        if m and side != d:
            return f"今日の予想（{side}）と逆・または予想の無い日の向き「{m.group(0)}」"
    return None


def check_forks(v, src, bp, schedule, now):
    """戻り値: (エラー, 通った形)。日時と名前は予定表（event_score.json）の値で上書きする"""
    if not isinstance(v, dict):
        return "forks が dict でない", None
    name = str(v.get("event") or "").strip()
    e = next((e for e in schedule if e.get("d") == v.get("date") and name and
              name in (e.get("t"), f"{e.get('t')} {e.get('time')}")), None)
    if not e:
        return f"予定表に無い予定: {v.get('date')} {name}", None
    if e["t"] not in src:
        return f"入力の材料に無い予定: {name}", None
    at = datetime.fromisoformat(e["iso"])
    if not now < at <= now + timedelta(days=31):
        return f"これからの予定ではない: {e['iso']}", None
    roads = v.get("roads")
    if not isinstance(roads, list) or not 2 <= len(roads) <= 3:
        return "roads は2〜3本", None
    out = []
    for r in roads:
        if not isinstance(r, dict):
            return "roads の中が dict でない", None
        err = (_text(r.get("name"), 1, ROAD_NAME_MAX, "roads.name", src, bp, None, False)
               or _text(r.get("note"), 1, ROAD_NOTE_MAX, "roads.note", src, bp, None, False))
        if err:
            return err, None
        out.append({"name": r["name"], "note": r["note"]})
    if len({r["name"] for r in out}) != len(out):
        return "roads の名前が重なっている", None
    f = {"when": at.astimezone(JST).strftime("%Y-%m-%d %H:%M"), "event": e["t"], "roads": out}
    if not re.fullmatch(r"(午前)?\d{1,2}:\d{2}", str(e.get("time") or "")):
        f["time_text"] = e.get("time")        # 「昼ごろ」「寄付」など。when の時刻は目安
    return None, f


def check_ai(v, src, call, closed, schedule, now, bp=()):
    """朝刊の回答の ichimen を検査する。戻り値: (通った欄, {落ちた欄: 理由})"""
    out, why = dict.fromkeys(AI_KEYS), {}
    if not isinstance(v, dict):
        return out, {"ichimen": "書かれていない"}
    if not src:
        return out, {"ichimen": "入力データが無いので確かめられない"}
    side = (call or {}).get("side")
    for k, lo, hi in (("tate", *TATE_LEN), ("lead", 1, LEAD_MAX), ("reason", 1, REASON_MAX)):
        if k == "reason" and not side:
            why[k] = "予想の無い日"
            continue
        try:
            err = _text(v.get(k), lo, hi, k, src, bp, side, closed)
            if not err and k == "tate" and re.search(r"[0-9０-９、。！!？?\s]", v[k]):
                err = "tate に数字・句読点"
        except Exception as e:
            err = f"検査中の例外: {e}"
        if err:
            why[k] = err
        else:
            out[k] = v[k]
    if v.get("forks") is not None:
        try:
            err, out["forks"] = check_forks(v["forks"], src, bp, schedule, now)
        except Exception as e:
            err = f"検査中の例外: {e}"
        if err:
            why["forks"] = err
    return out, why


def take_ai(data, src, now, bp=(), write=None):
    """朝刊の回答から ichimen を抜き取って検査する（朝刊の本体の検査より先に抜く。ここで朝刊は止めない）。
    write: 通った欄を置くファイル（ichimen.py build が読む）"""
    import kyujo
    v = data.pop("ichimen", None) if isinstance(data, dict) else None

    def finish():
        d = now.astimezone(JST).strftime("%Y-%m-%d")
        try:
            sched = (jload(DOCS / "event_score.json") or {}).get("schedule") or []
            out, why = check_ai(v, src, data.get("today_call"), kyujo.is_closed(d), sched, now, bp)
            if write:
                Path(write).write_text(json.dumps({"date": d, **out}, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            why = {"ichimen": f"例外: {e}"}
        for k, w in why.items():
            print(f"朝の一面の欄を外した（朝刊は出す）: {k}: {w}", file=sys.stderr)
        return why
    return finish


# ────────────────────────── 温度・予想・成績 ──────────────────────────
def thermo_of(docs, d):
    """直近の営業日の終値の温度。まだその日の物になっていなければ None"""
    doc, hist = jload(docs / "thermo100.json") or {}, jload(docs / "thermo100_hist.json") or {}
    items = [x for x in hist.get("items") or [] if x.get("d") and x["d"] < d]
    pbd = prev_bizday(d)
    if len(items) < 2 or items[-1]["d"] != pbd:
        warn(f"温度計が {pbd} の物ではない（出さない）: {items[-1]['d'] if items else None}")
        return None
    a, b = items[-1], items[-2]
    try:            # その日の米国の終値まで入っているか（米国が休みの日は待つものが無い）
        final = not us_bizday.is_us_session(pbd) or us_bizday.session_closed(pbd, datetime.fromisoformat(doc["updated"]))
    except Exception:
        final = False
    return {"c": a["tc"], "prev_c": b["tc"], "label": REGIME_JP.get(a["r"], ""), "close_date": pbd, "final": final}


def call_rows(docs, d):
    """アーサーの今日の予想の採点の行（ai_record.json のまま）。まだ入っていない前営業日だけ夕方の答え合わせで足す"""
    rows = [dict(r) for r in ((jload(docs / "ai_record.json") or {}).get("call") or {}).get("rows") or []
            if r.get("d") and RECORD_FROM <= r["d"] < d]
    t = jload(docs / "ai_today_result.json") or {}
    c = t.get("call")
    if isinstance(c, dict) and c.get("side") and t.get("n225_ret") is not None and \
            RECORD_FROM <= (t.get("date") or "") < d and t["date"] not in {r["d"] for r in rows}:
        rows.append({"d": t["date"], "a": c["side"], "f": c.get("fut_side"), "line": c.get("line"), "ret": t["n225_ret"]})
    return sorted(rows, key=lambda r: r["d"])


def verify_future(d, side, line, h15):
    """朝刊に使った先物の向きが、その朝6:05 までに閉じた15分足で確かめられるか。戻り値: 記録の1行（足が無ければ None）"""
    import pandas as pd
    if h15 is None or not len(h15) or not line or side not in ("up", "down"):
        return None
    cut = pd.Timestamp(f"{d} 06:05", tz="Asia/Tokyo")
    z = h15[h15.index + pd.Timedelta(minutes=15) <= cut]
    pc = pd.Timestamp(f"{prev_bizday(d)} 15:30", tz="Asia/Tokyo")
    if not len(z) or h15.index[0] > pc:           # 足の履歴の外の日は決めない
        return None
    end, v = z.index[-1] + pd.Timedelta(minutes=15), float(z.iloc[-1])
    row = {"d": d, "side": side, "bar": end.strftime("%Y-%m-%d %H:%M"), "gap": round((v / line - 1) * 100, 2)}
    why = None
    if end <= pc:
        why = "最後の先物の値が、前営業日の引けより前"
    elif v == line or ("up" if v > line else "down") != side:
        why = "15分足の向きと食い違う"
    if why and h15.index[-1] < cut:               # 配信の遅れかもしれない。あとの朝にもう一度見る
        return None
    return {**row, "ok": not why, **({"why": why} if why else {})}


def futures_book(book, rows, today_call, d, h15):
    """先物の向きの確かめの記録（1日1行・確かめ終えた日は変えない）に、まだの日を足す"""
    book = {r["d"]: r for r in book or []}
    todo = [(r["d"], r.get("f"), r.get("line")) for r in rows]
    if today_call:
        todo.append((d, today_call.get("fut_side"), today_call.get("line")))
    for day, side, line in todo:
        if day not in book:
            r = verify_future(day, side, line, h15)
            if r:
                book[day] = r
    return [book[k] for k in sorted(book)]


# ────────────────────────── 一報 ──────────────────────────
WINDOW = 5
MIN_N = 3000            # 数千回以上
MIN_DAYS = 1000         # 5年ぶんの営業日（約1,210日）のうち、起きた日がこれ以上
MIN_DIFF = 2.0          # でたらめに選んだ場合との差（ポイント）
GAP_DAYS = 3            # 同じ種類はこの営業日の数だけあける
COLD_C = -4
# 年初来の高値・安値は使わない（52週と重なる・年の初めは「年初来」に意味が無い）
KINDS = {
    "stop_high": ("ストップ高で終えた会社", "終値がストップ高だった会社"),
    "stop_high_touch": ("一時ストップ高になった会社", "取引の途中でストップ高をつけ、終値では届かなかった会社"),
    "gapvol": ("高く始まり、出来高も急に増えた会社", "前の日の終値より5%以上高く始まり、出来高が20日平均の3倍以上だった会社"),
    "gap_up": ("大きく高く始まった会社", "前の日の終値より5%以上高く始まった会社"),
    "gap_down": ("大きく安く始まった会社", "前の日の終値より5%以上安く始まった会社"),
    "high52_close": ("52週の高値で終えた会社", "終値が、この52週でいちばん高かった会社"),
    "low52_close": ("52週の安値で終えた会社", "終値が、この52週でいちばん安かった会社"),
    "volume_surge": ("出来高が急に増えた会社", "出来高が20日平均の3倍以上だった会社"),
}


def md_jp(d):
    return f"{int(d[5:7])}月{int(d[8:])}日"


def event_counts(doc, day):
    """その日に起きた種類ごとの会社の数（events_today.json）。日付が違えば {}"""
    if (doc or {}).get("date") != day:
        return {}
    by = {}
    for code, evs in (doc.get("items") or {}).items():
        ts = {e.get("type") for e in evs if e.get("d") == day}
        if {"gap_up", "volume_surge"} <= ts and not ts & {"stop_high", "stop_low"}:
            ts.add("gapvol")                    # yochou.derived_events と同じ決まり
        for t in ts:
            by.setdefault(t, set()).add(code)
    return {t: len(s) for t, s in by.items()}


def strong(stats, base):
    """使ってよい記録 {種類: {k, n, base_pct, diff, from, to}}"""
    out = {}
    for t in (stats or {}).get("types") or []:
        k, b = t.get("type"), ((base or {}).get("types") or {}).get(t.get("type"))
        r = next((r for r in t.get("rows") or [] if r.get("band") == "all" and r.get("window") == WINDOW), None)
        if k not in KINDS or not r or not b or not r.get("vs_all_n"):
            continue
        n, up = r["vs_all_n"], r["vs_all_up"]
        # confirmed ＝ 日付単位の検定で p<0.05 かつ前半・後半が同じ向き。signal_ok は2つの物差しの両方
        if not (r.get("signal_ok") and r.get("vs_all_status") == "confirmed") or n < MIN_N or b["days"] < MIN_DAYS:
            continue
        # 基準は同じ回数・同じ当たり方を数え直した表だけ。1%より大きくずれたら、作り直すまで使わない
        if abs(n - b["n"]) > b["n"] * 0.01 or abs(up / n - b["k"] / b["n"]) > 0.005:
            warn(f"一報の基準の表と回数がそろわない（{k}: {n} と {b['n']}）。ichimen_base.py で作り直す")
            continue
        out[k] = {"n": n, "k": up, "base_pct": b["rand_pct"], "from": b["from"], "to": b["to"],
                  "diff": abs(up / n * 100 - b["rand_pct"])}
    return out


def cold_record(docs):
    """温度計 −4℃以下の日のあと20営業日の、日経平均の1日の値動きの平均（翌営業日の始値から・1990年〜。radar.html と同じ数え方）"""
    doc = jload(docs / "thermo_long_hist.json") or {}
    it = doc.get("items") or []
    cold, al = [], []
    mv = [None] + [abs(b["c"] / a["c"] - 1) * 100 for a, b in zip(it, it[1:])]
    for i in range(len(it) - 20):
        o = it[i + 1].get("o")
        if not o:
            continue
        x = (abs(it[i + 1]["c"] / o - 1) * 100 + sum(mv[i + 2:i + 21])) / 20
        al.append(x)
        if it[i]["tc"] <= COLD_C:
            cold.append(x)
    if len(cold) < 1000:
        return None
    return {"n": len(cold), "move_pct": round(sum(cold) / len(cold), 2), "move_base_pct": round(sum(al) / len(al), 2),
            "from": it[0]["d"], "to": it[-1]["d"], "updated_at": doc.get("updated")}


def past_ippou(docs, d):
    """今日より前に出した一報 [(朝の日付, 種類, 出来事の日)]"""
    out = []
    for p in sorted((docs / "ichimen_days").glob("????-??-??.json")):
        x = jload(p) or {}
        if x.get("date") and x["date"] < d and x.get("ippou"):
            out.append((x["date"], x["ippou"]["kind"], x["ippou"]["event_date"]))
    return out


def ippou_of(docs, base, d, thermo):
    pbd = prev_bizday(d)
    past = past_ippou(docs, d)
    if any(e == pbd for _, _, e in past):         # 休場の続く朝: 同じ日の出来事を2回出さない
        return None
    rest = {k for m, k, _ in past if biz_between(m, d) < GAP_DAYS}
    stats = jload(docs / "yochou" / "stats.json")
    cnt = event_counts(jload(docs / "yochou" / "events_today.json"), pbd)
    ok = {k: v for k, v in strong(stats, base).items() if cnt.get(k) and k not in rest and v["diff"] >= MIN_DIFF}
    if ok:
        k = max(ok, key=lambda x: ok[x]["diff"])
        v, (head, note) = ok[k], KINDS[k]
        return {"kind": k, "event_date": pbd, "count": cnt[k], "head": f"{md_jp(pbd)}、{head}は{cnt[k]}社",
                "n": v["n"], "k": v["k"], "base_pct": v["base_pct"], "from": v["from"], "to": v["to"],
                "updated_at": stats.get("updated"),
                "note": f"{note}が、{WINDOW}営業日後に全銘柄の平均を上回った回数。いまは上場していない会社は入っていません"}
    if thermo and thermo["c"] <= COLD_C and "thermo_cold" not in rest:
        r = cold_record(docs)
        if r:
            c = f"{'−' if thermo['c'] < 0 else ''}{abs(thermo['c'])}℃"
            return {"kind": "thermo_cold", "event_date": pbd, "count": None, "head": f"{md_jp(pbd)}の温度計は{c}",
                    "n": r["n"], "k": None, "base_pct": None, "from": r["from"], "to": r["to"], "updated_at": r["updated_at"],
                    "move_pct": r["move_pct"], "move_base_pct": r["move_base_pct"],
                    "note": "−4℃以下の日のあと20営業日の、日経平均の1日の値動きの平均。上げ下げの向きは分かりません"}
    return None


# ────────────────────────── 組み立て ──────────────────────────
def build(now, docs=DOCS, data=DATA, ai=None, h15=None):
    """戻り値: (ichimen.json の中身, 先物の確かめの記録)"""
    docs, data = Path(docs), Path(data)
    now = now.astimezone(JST)
    d = now.strftime("%Y-%m-%d")
    open_today = is_bizday(now.date())
    pbd = prev_bizday(d)
    latest = (jload(docs / "ai_analysis.json") or {}).get("latest") or {}
    issue = latest if latest.get("date") == d else {}
    if not issue:
        warn(f"今日の朝刊がまだ無い（最新 {latest.get('date')}）。アーサーの欄と予想は空にする")
    tc = issue.get("today_call") if open_today else None
    ai = ai if issue and (ai or {}).get("date") == d else {}

    rows = call_rows(docs, d)
    book = futures_book(jload(data / "futures.json", []), rows, tc, d, h15)
    good = {r["d"]: r for r in book if r["ok"]}

    def hit(side, ret):
        return ret > 0 if side == "up" else ret < 0
    arthur = [{"date": r["d"], "hit": hit(r["a"], r["ret"])} for r in rows]
    futures = [{"date": r["d"], "hit": hit(r["f"], r["ret"])} for r in rows
               if r["d"] in good and good[r["d"]]["side"] == r.get("f")]
    y = next((r for r in rows if r["d"] == pbd), None)
    thermo = thermo_of(docs, d)
    doc = {
        "schema": 1, "date": d, "generated_at": now.isoformat(timespec="seconds"),
        "open_today": open_today, "next_open": next_bizday(d),
        "thermo": thermo,
        "arthur": {k: ai.get(k) for k in ("tate", "lead", "reason")} if issue else None,
        "yosou": {"dir": tc["side"], "line": tc["line"], "futures_dir": tc.get("fut_side") if d in good else None}
        if tc and tc.get("side") in ("up", "down") and tc.get("line") else None,
        "yesterday": {"date": pbd, "arthur": hit(y["a"], y["ret"]),
                      "futures": next((r["hit"] for r in futures if r["date"] == pbd), None), "chg_pct": y["ret"]} if y else None,
        "record": {"from": RECORD_FROM, "arthur": arthur, "futures": futures,
                   "futures_unknown": [r["d"] for r in rows if r["d"] not in {x["date"] for x in futures}]},
        "forks": ai.get("forks"),
        "ippou": None,
    }
    try:
        doc["ippou"] = ippou_of(docs, jload(data / "base5.json"), d, thermo)
    except Exception as e:
        warn(f"一報を作れず（出さない）: {e}")
    return doc, book


def write(doc, book, docs=DOCS, data=DATA):
    docs, data = Path(docs), Path(data)
    txt = json.dumps(doc, ensure_ascii=False, indent=1)
    (docs / "ichimen_days").mkdir(parents=True, exist_ok=True)
    (docs / "ichimen.json").write_text(txt, encoding="utf-8")
    (docs / "ichimen_days" / f"{doc['date']}.json").write_text(txt, encoding="utf-8")
    data.mkdir(parents=True, exist_ok=True)
    (data / "futures.json").write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in book) + "\n]\n",
                                       encoding="utf-8")


def refresh_thermo(now, docs=DOCS):
    """今日の版の温度だけを今の thermo100 に合わせる。今日の版が無ければ何もしない"""
    docs = Path(docs)
    d = now.astimezone(JST).strftime("%Y-%m-%d")
    doc = jload(docs / "ichimen.json")
    t = thermo_of(docs, d) if (doc or {}).get("date") == d else None
    if not t or t == doc.get("thermo"):
        return False
    doc["thermo"] = t
    txt = json.dumps(doc, ensure_ascii=False, indent=1)
    (docs / "ichimen.json").write_text(txt, encoding="utf-8")
    (docs / "ichimen_days" / f"{d}.json").write_text(txt, encoding="utf-8")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "thermo"])
    ap.add_argument("--ai", help="朝刊の取り込みが置いた、検査を通った欄（ichimen_ai.json）")
    ap.add_argument("--if-missing", action="store_true", help="今日の版がもうあれば何もしない")
    a = ap.parse_args()
    now = datetime.now(JST)
    if a.cmd == "thermo":
        print("朝の一面の温度:", "直した" if refresh_thermo(now) else "変わりなし")
        return
    if a.if_missing and (jload(DOCS / "ichimen.json") or {}).get("date") == now.strftime("%Y-%m-%d"):
        print("今日の版がもうある")
        return
    try:
        from morning_stats import intraday_15m
        h15 = intraday_15m("NIY=F", "1mo")
    except Exception as e:
        h15 = None
        warn(f"先物の15分足を取れず（先物の向きは出さない）: {e}")
    doc, book = build(now, ai=jload(a.ai) if a.ai else None, h15=h15)
    write(doc, book)
    print(json.dumps(doc, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
