# -*- coding: utf-8 -*-
"""次の波（局面の地図）→ docs/wave.json と docs/wave_history.json（株レーダー wave.html が読む）

■ 何を出すか（起動文 `起動文_実務_次の波_2026-10-16.md`）
  1. いまの波の位置：温度計の判定と連続日数／日経・TOPIX(1306.T)の直近高値からの距離と高値日／
     VIX／傾斜計の点灯数／信用買い残の全体の前週比／次の大波
  2. 3つの分岐（上抜け・横ばい・崩れ）と、その引き金（数値）。今日の値と並べて「あと◯」を出す
  3. 過去の似た局面（過去5年）のその後20営業日：分岐の割合・20日後リターンの中央値・最大下落率の中央値
  4. 動き方の型（文章は data/wave_rules.json。本人が直せる）
  5. 答え合わせ：毎日の地図を docs/wave_history.json に追記し、20営業日後に結果を埋める

■ 新しい外部データ源は足さない
  指数（^N225・^GSPC・^VIX・1306.T）は verify.py と同じ yfinance の同じ銘柄。
  温度計の過去の判定は verify.py と同じく daily_scanner_v2_8_0.detect_market_regime() を
  過去の日付で呼び直したもの（＝verify.json の遡及判定と同じ計算。再実装しない）。
  傾斜計の過去の点灯数は verify_crash.json の series を読む。
  今日の値は radar.json・radar_history.json・gauge.json・shinyo.json・event_score.json から。

■ ルールは先に固定する（2026-10-16）。結果を見てから変えない。変えるときは変える前の結果も残す
  しきい値は下の定数と RULE_HISTORY にだけ書く。

■ 用語（v2・2026-10-16 Fable 判断で改定。v1 の結果も残す）
  3分岐は「今日の終値を起点にした、この先20営業日の出来事」で決める（状態ではなく出来事）。
  上抜け   = 20営業日以内に、日経の終値が判定日の終値の +5% 以上
  崩れ     = 20営業日以内に、日経の終値が判定日の終値の −5% 以下、
             または 温度計が BEARISH/PANIC を2営業日連続
  横ばい   = 20営業日以内にどちらも起きない（±5%の帯の中）
  先に起きたほうをその日の結果とする。同じ日に両方起きたら「崩れ」（守る側に倒す）
  節目     = 直近20営業日の高値・52週高値。距離（あと◯円）を出すだけで引き金にはしない
  傾斜計3つ以上 = 引き金にしない（過去5年の93.8%の日が該当）。参考に点灯数を出し、
             入れた場合の結果は similar.alt_with_gauge に記録だけ続ける
  似た局面の帯（連続日数・高値からの距離・VIX）は v1 のまま（状態の記述なので）

■ v1（2026-10-16 の初版）→ v2 の理由
  v1 は「判定日の直近高値を上回る＝上抜け／直近高値から−5%＝崩れ」だった。高値からの距離は
  状態なので、すでに−5%より下の日は初日に崩れ、高値の日は翌日少し上がるだけで上抜けになり、
  横ばいがほぼ出なかった（条件なし61件で 1.6%）。v1 の結果は similar.v1 と
  wave_history.json の version:1 の行に残す。
"""
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))
from daily_scanner_v2_8_0 import detect_market_regime  # noqa: E402
from verify import dl  # noqa: E402  verify.py と同じ取り方
from jp_bizday import is_bizday  # noqa: E402

DOCS = REPO / "docs"
OUT = DOCS / "wave.json"
HIST = DOCS / "wave_history.json"
RULES = REPO / "data" / "wave_rules.json"
JST = timezone(timedelta(hours=9))

# ───────────── 先に固定したルール（2026-10-16）。結果を見てから変えない
YEARS = 5              # 似た局面を探す期間
RULE_VERSION = 2       # 2026-10-16 v1→v2（下の RULE_HISTORY）
HIGH_WIN = 20          # 直近高値（節目・距離の帯）を見る営業日数（当日を含む）
HIGH52_WIN = 250       # 52週高値（節目）
HORIZON = 20           # 分岐を見る営業日数
UP_PCT = 5.0           # 上抜け：判定日の終値から（%）
DOWN_PCT = -5.0        # 崩れ：判定日の終値から（%）
BEAR_RUN = 2           # 崩れ：温度計 BEARISH/PANIC の連続営業日数
GAUGE_MIN = 3          # 傾斜計の点灯数（参考。引き金には使わない）
V1_DOWN_PCT = -5.0     # v1：直近高値からの下げ（記録用）
SPACING = 20           # 同じ局面が続くときは20営業日おきに1件
N_HIDE = 10            # これ未満は数字を出さない
N_SANKOU = 30          # これ未満は「参考値」
CUT = "2026-05-24"     # 作った期間と確かめる期間の境目（温度計の判定条件が最後に変わった日・verify.py と同じ）
                       # 2026-10-24 本番を検証エンジンのルールに統一。検証エンジンの条件は 2026-05-24 から不変なので境目はそのまま
# 入力の温度計の定義（2026-10-24〜 "bt"＝検証エンジンと同じルール・PR #716）。
# これより前に書いた wave_history の行には regime_rule が無い（＝旧ルール "scanner"）。行は書き換えない。
# 分岐の定義・しきい値は v2 のまま（比較対象＝条件なしの割合は統一の前後で同じ 26.2/23.0/50.8 だったので v2.1 は立てない）
REGIME_RULE = "bt"
BEAR = {"BEARISH", "PANIC"}
# 連続日数の数え方（2026-12-26）。それまでは夕方の判定（radar_history）で数えていて、確定した温度計で段階が変わった日
# （11/20 は総崩れ）を挟んでも続けて数えていた。過去の似た局面（df["streak"]）と同じ、終値の段階で数える。
# 直した後の行には streak_rule を付ける。前の行は書き換えない。連続日数の帯がずれていた期間（全行を数え直して確かめた）は↓
STREAK_RULE = "close"
MISBAND = [("2026-11-24", "2026-11-30"), ("2026-12-04", "2026-12-21")]

STREAK_BANDS = [("1–5日", 1, 5), ("6–20日", 6, 20), ("21日以上", 21, 10 ** 9)]
DIST_BANDS = [("0〜−2%", -2.0), ("−2〜−5%", -5.0), ("−5〜−10%", -10.0), ("−10%超", None)]
VIX_BANDS = [("15未満", 15), ("15–20", 20), ("20–30", 30.0001), ("30超", None)]
BIG_KINDS = {"boj", "fomc", "cpi", "payroll", "sq", "topix"}   # events.js の「次の大波」と同じ種類

RULE_HISTORY = [
    {"v": 1, "d": "2026-10-16", "change": "初期値で固定（起動文の値）。上抜け＝判定日の直近高値（20営業日の終値の最高値）を上回る／"
                                          "崩れ＝直近高値から−5%以下 または 温度計 BEARISH/PANIC 2営業日連続。"
                                          "傾斜計3つ以上の条項は、過去5年の9割超の日が該当するため判定から外し保留"},
    {"v": 2, "d": "2026-10-16", "change": "3分岐を判定日の終値を起点にした出来事に改定：上抜け＝+5%以上／崩れ＝−5%以下 または "
                                          "温度計 BEARISH/PANIC 2営業日連続／横ばい＝どちらも起きない。直近高値・52週高値は節目として"
                                          "距離を出すだけにした。傾斜計3つ以上は引き金にしない（参考表示）。理由：高値基準は状態を引き金にして"
                                          "いて、初日から崩れ・横ばいがほぼ出なかった"},
]

BRANCH_JP = {"up": "上抜け", "flat": "横ばい", "down": "崩れ"}
BANNED = ["買い", "売り", "買え", "売れ"]


def band_of(bands, v, kind):
    if v is None:
        return None
    if kind == "streak":
        for lab, lo, hi in bands:
            if lo <= v <= hi:
                return lab
        return None
    if kind == "dist":            # v は 0 以下の%
        for lab, lim in bands:
            if lim is None or v > lim:
                return lab
    if kind == "vix":
        for lab, lim in bands:
            if lim is None or v < lim:
                return lab
    return None


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def r2(v, n=2):
    return None if v is None or pd.isna(v) else round(float(v), n)


# ───────────── 過去の局面
def history_frame():
    """日経の日次（終値・始値）＋ その日の温度計の遡及判定・連続日数・高値からの距離・VIX"""
    g = {t: dl(t) for t in ("^N225", "^GSPC", "^VIX")}
    n = g["^N225"]
    now = datetime.now(JST)
    # 手動で場中に回したとき、当日の途中の足を終値として使わない
    if len(n) and n.index[-1].date() == now.date() and (now.hour, now.minute) < (15, 45):
        n = n.iloc[:-1]
        g["^N225"] = n
    df = pd.DataFrame({"open": n["Open"].astype(float), "close": n["Close"].astype(float)})
    df["high"] = df["close"].rolling(HIGH_WIN, min_periods=1).max()
    # 高値日
    hd = []
    cl = df["close"].tolist()
    for i in range(len(cl)):
        lo = max(0, i - HIGH_WIN + 1)
        w = cl[lo:i + 1]
        hd.append(df.index[lo + max(range(len(w)), key=lambda k: (w[k], k))])
    df["high_d"] = hd
    df["dist"] = (df["close"] / df["high"] - 1) * 100

    # 温度計（遡及）。MA200 が出る日から
    days = df.index[200:]
    reg = {}
    for d in days:
        reg[d] = detect_market_regime(g, d.date())[0]
    df["regime"] = pd.Series(reg)
    # 連続日数（同じ判定が何日続いているか・当日を含む）
    st, prev, run = [], None, 0
    for r in df["regime"]:
        if r is None or pd.isna(r):
            run, prev = 0, None
        elif r == prev:
            run += 1
        else:
            run, prev = 1, r
        st.append(run)
    df["streak"] = st
    # VIX：その日までに出ていた最後の終値（日本の夕方の時点で、米国の当日の終値はまだ無い）
    vx = g["^VIX"]["Close"].astype(float)
    vals = []
    for d in df.index:
        s = vx[vx.index < d]
        vals.append(float(s.iloc[-1]) if len(s) else None)
    df["vix"] = vals
    return df, g


def gauge_series():
    v = jload(DOCS / "verify_crash.json", {}) or {}
    s = v.get("series") or {}
    if not s.get("d") or not s.get("on"):
        return None
    return pd.Series([int(c) for c in s["on"]], index=pd.to_datetime(s["d"]))


def levels(df, i, version=RULE_VERSION):
    """判定日 i の引き金の水準（上抜けの水準・崩れの水準・上抜けを「以上」で見るか）"""
    if version == 1:
        hi = float(df["high"].iloc[i])
        return hi, hi * (1 + V1_DOWN_PCT / 100), False        # v1: 直近高値を「上回る」
    c = float(df["close"].iloc[i])
    return c * (1 + UP_PCT / 100), c * (1 + DOWN_PCT / 100), True   # v2: 終値の+5%「以上」


def walk(closes, regs, i, up_lv, dn_lv, up_ge, n, dates, lit=None):
    """i の翌営業日から n 営業日、先に起きたほうを返す。同じ日に両方なら崩れ"""
    for k in range(1, n + 1):
        j = i + k
        c = closes[j]
        bear = regs[j] in BEAR and regs[j - 1] in BEAR
        gz = lit is not None and lit[j] is not None and lit[j] >= GAUGE_MIN
        if c <= dn_lv or bear or gz:
            return ("down", k, dates[j])
        if (c >= up_lv) if up_ge else (c > up_lv):
            return ("up", k, dates[j])
    return ("flat", n, dates[i + n])


def outcome(df, i, regimes=None, lit=None, version=RULE_VERSION):
    """判定日 i（位置）からその後 HORIZON 営業日で、どの分岐になったか。
    regimes: 温度計の判定の並び（None なら df の遡及判定）／lit: 点灯数の並び（傾斜計条項を入れた参考計算のときだけ）"""
    if i + HORIZON >= len(df):
        return None
    reg = df["regime"].tolist() if regimes is None else regimes
    up_lv, dn_lv, up_ge = levels(df, i, version)
    res, k, d = walk(df["close"].astype(float).tolist(), reg, i, up_lv, dn_lv, up_ge, HORIZON,
                     [str(x.date()) for x in df.index], lit)
    return {"res": res, "k": k, "d": d}


def fwd(df, i):
    """翌営業日の始値から：20営業日後の終値までのリターンと、その間の最大下落（%）"""
    if i + HORIZON >= len(df):
        return None, None
    o = float(df["open"].iloc[i + 1])
    if not o:
        return None, None
    c20 = float(df["close"].iloc[i + HORIZON])
    lo = float(df["close"].iloc[i + 1:i + HORIZON + 1].min())
    return (c20 / o - 1) * 100, (lo / o - 1) * 100


def similar(df, cond, lit_series=None, version=RULE_VERSION):
    """条件3つが一致する日を、20営業日おきに1件ずつ拾ってその後を数える"""
    end = df.index[-1]
    start = end - pd.Timedelta(days=int(365.25 * YEARS))
    lit = None
    if lit_series is not None:
        lit = [int(lit_series.get(d)) if d in lit_series.index else None for d in df.index]
    picked, last = [], -10 ** 9
    for i, d in enumerate(df.index):
        if d < start or pd.isna(df["regime"].iloc[i]):
            continue
        if i + HORIZON >= len(df):
            break                    # その後20営業日がまだ無い
        if cond is not None:          # cond=None は比較対象（条件なし＝5年の全日から20営業日おき）
            if df["regime"].iloc[i] != cond["regime"]:
                continue
            if band_of(STREAK_BANDS, int(df["streak"].iloc[i]), "streak") != cond["streak_band"]:
                continue
            if band_of(DIST_BANDS, float(df["dist"].iloc[i]), "dist") != cond["dist_band"]:
                continue
            if band_of(VIX_BANDS, df["vix"].iloc[i], "vix") != cond["vix_band"]:
                continue
        if i - last < SPACING:
            continue
        last = i
        o = outcome(df, i, lit=lit, version=version)
        r20, dd20 = fwd(df, i)
        picked.append({"d": str(d.date()), "res": o["res"], "res_d": o["d"], "k": o["k"],
                       "ret20": r2(r20), "dd20": r2(dd20),
                       "dist": r2(df["dist"].iloc[i]), "vix": r2(df["vix"].iloc[i]),
                       "streak": int(df["streak"].iloc[i])})
    return picked


def agg(rows):
    n = len(rows)
    out = {"n": n, "enough": n >= N_HIDE, "sankou": n < N_SANKOU}
    if n < N_HIDE:
        out.update({"up": None, "flat": None, "down": None, "ret20_med": None, "dd20_med": None,
                    "major": None})
        return out
    for b in ("up", "flat", "down"):
        out[b] = round(sum(1 for x in rows if x["res"] == b) / n * 100, 1)
    r = [x["ret20"] for x in rows if x["ret20"] is not None]
    dd = [x["dd20"] for x in rows if x["dd20"] is not None]
    out["ret20_med"] = r2(pd.Series(r).median()) if r else None
    out["dd20_med"] = r2(pd.Series(dd).median()) if dd else None
    top = max(("up", "flat", "down"), key=lambda b: out[b])
    # 同率1位があるときは多数派なし
    out["major"] = top if sum(1 for b in ("up", "flat", "down") if out[b] == out[top]) == 1 else None
    return out


def count_streak(regime, pub_biz, df):
    """いまの判定が何営業日続いているか（最新の判定日を含む）。最新の判定日より前は、終値で決まる温度計の段階で数える。
    指数の足が欠けた営業日だけは、その日に公開した判定を使う"""
    day = pub_biz[-1]["d"]
    reg = {x["d"]: x.get("regime") for x in pub_biz}
    reg.update({str(d.date()): r for d, r in df["regime"].items() if not pd.isna(r)})
    n = 1
    for d in sorted((d for d in reg if d < day), reverse=True):
        if reg[d] != regime:
            break
        n += 1
    return n


def misband(d):
    return any(a <= d <= b for a, b in MISBAND)


# ───────────── 今日の値
def published_items():
    """温度計の公開した判定の並び（radar_history.json ＋ 当日の radar.json）"""
    h = jload(DOCS / "radar_history.json", {"items": []}) or {"items": []}
    items = list(h.get("items") or [])
    rd = jload(DOCS / "radar.json", {}) or {}
    today = (rd.get("updated") or "")[:10]
    if today and rd.get("regime") and (not items or items[-1]["d"] != today):
        items.append({"d": today, "regime": rd["regime"], "vix": rd.get("vix"), "n225": rd.get("n225")})
    return items, rd


def topix_pos():
    t = dl("1306.T", adjust=True)
    med = t["Close"].rolling(11, center=True, min_periods=3).median()
    t = t[~((t["Close"] / med - 1).abs() > 0.30)]       # verify.py と同じ異常足の除外
    c = t["Close"].astype(float)
    w = c.iloc[-HIGH_WIN:]
    hi = float(w.max())
    return {"name": "TOPIX（1306.T で代用）", "close": r2(c.iloc[-1]), "high": r2(hi),
            "high_d": str(w.idxmax().date()), "dist": r2((float(c.iloc[-1]) / hi - 1) * 100),
            "asof": str(c.index[-1].date())}


def next_event(now):
    es = jload(DOCS / "event_score.json", {}) or {}
    for e in es.get("schedule") or []:
        if e.get("k") not in BIG_KINDS:
            continue
        try:
            dt = datetime.fromisoformat(e["iso"])
        except Exception:
            continue
        if dt > now:
            days = (dt.astimezone(JST).date() - now.date()).days
            return {"t": e.get("t"), "iso": e["iso"], "time": e.get("time"), "days": days}
    return None


def shinyo_pos():
    s = jload(DOCS / "shinyo.json", {}) or {}
    b, c = s.get("buy_oku"), s.get("buy_chg_oku")
    if b is None or c is None or not (b - c):
        return None
    return {"buy_oku": b, "chg_oku": c, "chg_pct": round(c / (b - c) * 100, 2), "asof": s.get("date")}


def load_rules():
    r = jload(RULES, {}) or {}
    types = r.get("types") or {}
    bad = []
    for k, lines in types.items():
        for ln in lines:
            for w in BANNED:
                if w in ln:
                    bad.append((k, w, ln))
            if re.search(r"\d{4}", ln):
                bad.append((k, "4桁の数字（銘柄コード?）", ln))
    if bad:
        for x in bad:
            print(f"::error::動き方の型に使えない語: {x}", file=sys.stderr)
        # 型だけ出さない（数字の部分は出す）
        types = {k: [] for k in types}
    return {"types": {k: list(v)[:3] for k, v in types.items()},
            "link": r.get("link") or {}, "note": r.get("note")}


# ───────────── 答え合わせ（追記のみ）
SCORE_KEYS = {"res", "res_d", "res_k", "hit", "res_note"}
VERSION_KEY = "version"      # v1 の行に後から付けた（2026-10-16・採点前なので可）。一度付いた値は書き換えない


def score_history(hist, df, pub):
    pos = {d.date().isoformat(): i for i, d in enumerate(df.index)}
    reg_by_d = {x["d"]: x.get("regime") for x in pub}
    regs = [reg_by_d.get(str(d.date())) for d in df.index]
    changed = 0
    for row in hist:
        if row.get("res") is not None:
            continue
        i = pos.get(row["d"])
        if i is None or i + HORIZON >= len(df):
            continue                       # 20営業日たっていない
        # 判定日に出していた水準そのもので採点する（あとから計算し直さない）
        up_ge = row.get("version", 1) >= 2
        res = walk(df["close"].astype(float).tolist(), regs, i, row["up_level"], row["down_level"],
                   up_ge, HORIZON, [str(x.date()) for x in df.index])
        row["res"], row["res_k"], row["res_d"] = res
        major = (row.get("sim") or {}).get("major")
        row["hit"] = (major == res[0]) if major else None
        if any(regs[i + k] is None for k in range(0, HORIZON + 1)):
            row["res_note"] = "温度計の公開記録が欠けた日を含む（欠けた日は BEARISH/PANIC でない扱い）"
        changed += 1
    return changed


def record_of(hist):
    # 通算は今のルール（version）の行だけで数える。前のルールの行は v_old に件数だけ
    old = [r for r in hist if r.get("version", 1) != RULE_VERSION]
    hist = [r for r in hist if r.get("version", 1) == RULE_VERSION]
    # 2026-10-24 の温度計のルール統一で、同じ日に旧ルールの行と新ルール（regime_rule:"bt"）の行が並ぶ日がある。
    # 1日1件で数える：bt の行があればそれを優先し、外した行は bt_dup に件数だけ（行は消さない・読む側で選ぶ）
    # 2026-10-16〜10-22 は旧ルールの行しかないので、その行を数える（2026-10-24 Fable 判断）
    best = {}
    for r in hist:
        cur = best.get(r["d"])
        if cur is None or (r.get("regime_rule") == REGIME_RULE and cur.get("regime_rule") != REGIME_RULE):
            best[r["d"]] = r
    dup = len(hist) - len(best)
    hist = [r for r in hist if best.get(r["d"]) is r]
    scored = [r for r in hist if r.get("res") is not None]
    judged = [r for r in scored if r.get("hit") is not None]
    hits = sum(1 for r in judged if r["hit"])
    by = {}
    for b in ("up", "flat", "down"):
        xs = [r for r in judged if r["sim"]["major"] == b]
        by[b] = {"n": len(xs), "hit": sum(1 for r in xs if r["hit"])}
    off = [r for r in hist if misband(r["d"])]
    off_j = [r for r in judged if misband(r["d"])]
    off_h = sum(1 for r in off_j if r["hit"])
    fixed = [r["d"] for r in hist if r.get("streak_rule") == STREAK_RULE]
    return {"version": RULE_VERSION,
            # 連続日数の帯がずれていた期間。通算（days・judged・hits）には入れたまま、その期間の数と除いた数を並べて出す
            "misband": {"periods": MISBAND, "days": len(off), "judged": len(off_j), "hits": off_h,
                        "rest_judged": len(judged) - len(off_j), "rest_hits": hits - off_h,
                        "fixed_from": min(fixed) if fixed else None},
            "v_old": {"days": len(old), "scored": sum(1 for r in old if r.get("res"))},
            "bt_dup": dup,
            "days": len(hist), "scored": len(scored), "judged": len(judged), "hits": hits,
            "pct": round(hits / len(judged) * 100, 1) if judged else None,
            "by_major": by,
            "res_count": {b: sum(1 for r in scored if r["res"] == b) for b in ("up", "flat", "down")},
            "rows": [{"d": r["d"], "major": r["sim"].get("major"), "n": r["sim"].get("n"),
                      "res": r["res"], "res_d": r["res_d"], "hit": r["hit"],
                      **({"misband": True} if misband(r["d"]) else {})} for r in scored]}


def main():
    now = datetime.now(JST)
    print("指数を取得中…", file=sys.stderr)
    df, g = history_frame()
    pub, rd = published_items()
    if not rd.get("regime"):
        sys.exit("::error::radar.json が読めない")
    asof = str(df.index[-1].date())

    # ── 1. いまの波の位置
    # 温度計は公開した判定。連続日数の数え方は count_streak（2026-12-26 から温度計のページと同じ）
    # 連続日数は「営業日」で数える（過去の似た局面も営業日で数えているので、同じ物差しにする）。
    # radar_history には休場日にも記録が入る（例: 2026-09-23 秋分の日に NEUTRAL）。休場日の記録は数えない。
    # streak_radar は休場日の記録も入れた行の数（2026-12-26 まで温度計のページが出していた数。比べるために残す）
    regime = rd["regime"]
    pub_biz = [x for x in pub if is_bizday(date.fromisoformat(x["d"]))]
    streak = count_streak(regime, pub_biz, df)
    streak_radar = 0
    for x in reversed(pub):
        if x.get("regime") != regime:
            break
        streak_radar += 1
    last = df.iloc[-1]
    close, high = float(last["close"]), float(last["high"])
    dist = (close / high - 1) * 100
    vix = rd.get("vix")
    gz = jload(DOCS / "gauge.json", {}) or {}
    lit, total = gz.get("lit"), gz.get("total", 5)
    pos = {
        "regime": regime, "streak": streak, "streak_radar": streak_radar,
        "streak_replay": int(df["streak"].iloc[-1]) if df["regime"].iloc[-1] == regime else 0,
        "regime_replay": df["regime"].iloc[-1],
        "regime_asof": (rd.get("updated") or "")[:10],
        "n225": {"close": r2(close), "high": r2(high), "high_d": str(last["high_d"].date()),
                 "dist": r2(dist), "asof": asof, "radar_n225": rd.get("n225")},
        "topix": None,
        "vix": vix,
        "gauge": {"lit": lit, "total": total, "asof": (gz.get("updated") or "")[:10]},
        "shinyo": shinyo_pos(),
        "next_event": next_event(now),
    }
    try:
        pos["topix"] = topix_pos()
    except Exception as e:
        print(f"  1306.T を取れない: {e}", file=sys.stderr)

    cond = {"regime": regime,
            "streak_band": band_of(STREAK_BANDS, streak, "streak"),
            "dist_band": band_of(DIST_BANDS, dist, "dist"),
            "vix_band": band_of(VIX_BANDS, vix, "vix")}

    # ── 節目（引き金ではない）：直近20営業日の高値・52週高値までの距離
    c_all = df["close"].astype(float)
    w52 = c_all.iloc[-HIGH52_WIN:]
    h52, h52d = float(w52.max()), str(w52.idxmax().date())
    pos["fushime"] = [
        {"label": "直近20営業日の高値", "level": r2(high), "d": str(last["high_d"].date()),
         "gap": r2(high - close), "gap_pct": r2((high / close - 1) * 100)},
        {"label": "52週高値", "level": r2(h52), "d": h52d,
         "gap": r2(h52 - close), "gap_pct": r2((h52 / close - 1) * 100)},
    ]

    # ── 2. 3つの分岐と引き金（今日の終値を起点に。今日の値と並べる）
    up_lv, dn_lv, _ = levels(df, len(df) - 1)
    last_bear = 1 if regime in BEAR else 0
    bear_need = 0 if (last_bear and len(pub_biz) > 1 and pub_biz[-2].get("regime") in BEAR) else (BEAR_RUN - last_bear)
    rules = load_rules()
    branches = [
        {"key": "up", "label": "上抜け",
         "triggers": [{"text": f"日経平均の終値が {up_lv:,.0f}円（今日の終値の+{UP_PCT:.0f}%）以上",
                       "level": r2(up_lv), "today": r2(close), "gap": r2(up_lv - close), "unit": "円",
                       "gap_pct": r2((up_lv / close - 1) * 100), "met": False}]},
        {"key": "flat", "label": "横ばい",
         "triggers": [{"text": f"{HORIZON}営業日のうちに、上抜けも崩れも起きない（終値が {dn_lv:,.0f}〜{up_lv:,.0f}円の帯の中）", "level": None,
                       "today": None, "gap": None, "unit": None, "met": False}]},
        {"key": "down", "label": "崩れ",
         "triggers": [
             {"text": f"温度計が BEARISH/PANIC を{BEAR_RUN}営業日連続", "level": BEAR_RUN,
              "today": regime, "gap": bear_need, "unit": "営業日", "met": bear_need == 0},
             {"text": f"日経平均の終値が {dn_lv:,.0f}円（今日の終値の{DOWN_PCT:.0f}%）以下",
              "level": r2(dn_lv), "today": r2(close), "gap": r2(close - dn_lv), "unit": "円",
              "gap_pct": r2((dn_lv / close - 1) * 100), "met": False},
             {"text": f"傾斜計が{GAUGE_MIN}つ以上点灯", "level": GAUGE_MIN, "today": lit,
              "gap": (max(0, GAUGE_MIN - lit) if lit is not None else None), "unit": "つ",
              "met": lit is not None and lit >= GAUGE_MIN,
              "ref": True,
              "ref_note": "参考（引き金には使わない）。過去5年の93.8%の日が3つ以上点灯しているため、引き金になりません"},
         ]},
    ]
    for b in branches:
        b["type"] = rules["types"].get(b["key"], [])

    # ── 3. 過去の似た局面
    rows = similar(df, cond)
    cut = CUT
    built = [x for x in rows if x["d"] < cut]
    tested = [x for x in rows if x["d"] >= cut]
    lit_s = gauge_series()
    alt = None
    if lit_s is not None:
        arows = similar(df, cond, lit_series=lit_s)
        alt = {"note": "傾斜計3つ以上の条項を崩れに入れた場合（記録だけ。引き金には使わない）",
               "base": agg(similar(df, None, lit_series=lit_s)),
               "whole": agg(arows),
               "gauge_series_period": [str(lit_s.index[0].date()), str(lit_s.index[-1].date())]}
    sim = {"cond": cond, "cut": cut,
           "whole": agg(rows), "built": agg(built), "tested": agg(tested),
           # 比較対象：条件をつけずに5年の全日から20営業日おきに拾った場合
           "base": agg(similar(df, None)),
           "cases": rows, "alt_with_gauge": alt,
           # 変える前（v1：直近高値基準）の結果も残す
           "v1": {"rule": RULE_HISTORY[0]["change"],
                  "whole": agg(similar(df, cond, version=1)),
                  "base": agg(similar(df, None, version=1))},
           "period": [str((df.index[-1] - pd.Timedelta(days=int(365.25 * YEARS))).date()), asof]}

    # ── 5. 答え合わせ（追記のみ）
    hist = (jload(HIST, {"items": []}) or {"items": []}).get("items", [])
    orig = json.loads(json.dumps(hist))
    # version の無い行は v1（2026-10-16 の初版）。印だけ付けて残す
    for r in hist:
        r.setdefault("version", 1)
    changed = score_history(hist, df, pub)
    if not any(r["d"] == asof and r.get("version") == RULE_VERSION
               and r.get("regime_rule", "scanner") == REGIME_RULE for r in hist):
        hist.append({
            "d": asof, "version": RULE_VERSION, "regime_rule": REGIME_RULE, "regime": regime, "streak": streak, "streak_rule": STREAK_RULE, "n225": r2(close), "high": r2(high),
            "dist": r2(dist), "vix": vix, "lit": lit,
            "up_level": r2(up_lv), "down_level": r2(dn_lv), "bear_need": bear_need,
            "cond": cond,
            "sim": {k: sim["whole"][k] for k in ("n", "up", "flat", "down", "major")},
            "res": None, "res_d": None, "res_k": None, "hit": None,
        })
        print(f"wave_history.json: {asof} を追記")
    else:
        print(f"wave_history.json: {asof} は記録済み（追記しない）")
    # 採点の欄以外が変わっていないことを確かめてから書く
    if len(hist) < len(orig):
        sys.exit("::error::wave_history.json の行が減った。書き込みを止めます")
    for a, b in zip(orig, hist):
        if a.get(VERSION_KEY) is not None and a.get(VERSION_KEY) != b.get(VERSION_KEY):
            sys.exit(f"::error::{a.get('d')} の version が変わった。書き込みを止めます")
        if {k: v for k, v in a.items() if k not in SCORE_KEYS | {VERSION_KEY}} != \
           {k: v for k, v in b.items() if k not in SCORE_KEYS | {VERSION_KEY}}:
            sys.exit(f"::error::{a.get('d')} の採点以外の欄が変わった。書き込みを止めます")
    HIST.write_text(json.dumps({"items": hist}, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")

    out = {
        "updated": now.isoformat(timespec="seconds"),
        "asof": asof,
        "position": pos,
        "branches": branches,
        "similar": sim,
        "record": record_of(hist),
        "rules": {
            "version": RULE_VERSION,
            "high_win": HIGH_WIN, "high52_win": HIGH52_WIN, "horizon": HORIZON,
            "up_pct": UP_PCT, "down_pct": DOWN_PCT, "bear_run": BEAR_RUN,
            "gauge_min": GAUGE_MIN, "gauge_clause": False, "spacing": SPACING,
            "n_hide": N_HIDE, "n_sankou": N_SANKOU, "years": YEARS,
            "streak_bands": [x[0] for x in STREAK_BANDS], "dist_bands": [x[0] for x in DIST_BANDS],
            "vix_bands": [x[0] for x in VIX_BANDS],
            "fixed_on": RULE_HISTORY[-1]["d"], "history": RULE_HISTORY, "regime_rule": REGIME_RULE,
        },
        "link": rules["link"],
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    w = sim["whole"]
    print(f"wave.json: {asof} {regime} {streak}日 / 高値から {dist:+.2f}% / VIX {vix} / "
          f"似た局面 n={w['n']}（作った期間 {sim['built']['n']}・確かめる期間 {sim['tested']['n']}）"
          f" 上{w['up']} 横{w['flat']} 下{w['down']} / 採点を更新 {changed}件")


if __name__ == "__main__":
    main()
