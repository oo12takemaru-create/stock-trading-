# -*- coding: utf-8 -*-
"""ヒートマップの場中の回を軽くする（2026-12-04・15分おき化）

■ なぜ
  heatmap_fetch.py は毎回、約860本 × 400日分の日足を yfinance で取り直していた（1回 約30〜50秒）。
  日足が要るのは 5日・20日・60日の騰落、出来高倍率、52週高値、MA25/MA200 だけで、どれも
  「前の営業日までの足」と「今日の値」があれば同じ式で出せる。前の営業日までの足は1日の中で変わらない。

■ しくみ
  1. その日の最初の回（と引け後の回）は今までどおり yf.download(period="400d") で取る（full）。
     そのとき「今日より前の足（終値・出来高）」を .hm_base/base.json.gz に書く（ベース）。
     workflow は actions/cache で「その日（JST）の鍵」に置き、場中の回で戻す（コミットはしない）。
  2. 場中の回（light）は、Yahoo の spark（1回20銘柄まで）で「今の値・前日終値・今日の出来高」だけ取り、
     ベースの最後に今日の1行を足した DataFrame を作る。形は yf.download と同じ（列 = (ティッカー, Close/Volume)）
     なので、heatmap_fetch.py の make_items・index_moves・n225_coef.apply はそのまま動き、
     heatmap.json のキー・列は変わらない。
  3. 守り
     - spark で取れなかった銘柄・前日終値がベースの最後の終値と 0.5% 超ずれた銘柄（分割など）は「取れなかった」に数える。
       取れなかった銘柄が全体の 10% を超えたら light をやめて、今までどおり yf.download で全部取る（呼ぶ側）。
       10% 以下なら、その銘柄は前の回の heatmap*.json の値を残す（0 や前日の値で黙って埋めない）。
     - ベースに無い銘柄（その日に構成が変わった等）は、その銘柄だけ yf.download で取る。
     - 今日まだ値が付いていない銘柄（寄り前・売買停止）は「取れなかった」ではない。ベースの最後の日のままになる
       （yf.download でも同じ結果になる）。

使い方: heatmap_fetch.py から使う（単体では動かさない）
"""
import gzip
import json
import math
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
SPARK = "https://query1.finance.yahoo.com/v7/finance/spark"
CHUNK = 20                 # spark の上限（21以上は 400「Number of symbols needs to be less than or equal to 20」）
UA = "Mozilla/5.0 (compatible; kaburadar-heatmap/1.0; +https://kaburadar.jp)"
PREV_TOL = 0.005           # 前日終値のずれの許容（0.5%）。超えたら分割などとみて使わない
MAX_MISS = 0.10            # 取れなかった銘柄がこれを超えたら light をやめる
KEEP_ROWS = 300            # ベースに残す足の数（make_items は最大 252 本を見る）
LIGHT_FROM, LIGHT_TO = (9, 0), (16, 0)   # この間（JST）だけ light。16:00 以降は確定値なので full


def jst_now():
    return datetime.now(JST)


# ─────────────────────────── ベース（今日より前の足）
def base_from_df(df, today):
    """yf.download の DataFrame → {ticker: [[日付, 終値, 出来高], ...]}（今日より前の足だけ）"""
    import pandas as pd
    out = {}
    if df is None or df.empty:
        return out
    names = df.columns.get_level_values(0).unique() if isinstance(df.columns, pd.MultiIndex) else []
    for t in names:
        try:
            sub = df[t].dropna(subset=["Close"])
        except Exception:
            continue
        rows = []
        for idx, r in sub.iterrows():
            d = idx.strftime("%Y-%m-%d")
            if d >= today:
                continue
            v = r.get("Volume")
            v = None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)
            rows.append([d, float(r["Close"]), v])
        if rows:
            out[t] = rows[-KEEP_ROWS:]
    return out


def save_base(path, tk, today, now=None, asked=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"for": today, "made": (now or jst_now()).isoformat(timespec="seconds"), "tk": tk}
    if asked:                     # full で取りに行った銘柄（取れなかった＝上場廃止などを light で取り直さないため）
        body["asked"] = sorted(asked)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False, separators=(",", ":"))
    return path


def load_base(path, today):
    """その日（today）のベースなら {ticker: rows}、無い・古い・壊れていれば None"""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            b = json.load(f)
    except Exception:
        return None
    if b.get("for") != today or not b.get("tk"):
        return None
    return b["tk"]


def load_asked(path):
    """full の回で取りに行った銘柄（ベースに無くても、取りに行って無かったものは light で取り直さない）"""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return set(json.load(f).get("asked") or [])
    except Exception:
        return set()


def light_window(now):
    hm = (now.hour, now.minute)
    return LIGHT_FROM <= hm < LIGHT_TO


# ─────────────────────────── spark（今の値だけ）
def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def parse_spark(js):
    """spark の応答 → {symbol: {"p", "pc", "v", "d"}}（d = 値の時刻の JST の日付）。取れない銘柄は入れない"""
    out = {}
    for r in ((js or {}).get("spark") or {}).get("result") or []:
        try:
            m = r["response"][0]["meta"]
            p = m.get("regularMarketPrice")
            t = m.get("regularMarketTime")
            pc = m.get("chartPreviousClose") if m.get("chartPreviousClose") is not None else m.get("previousClose")
            if p is None or t is None or not (p > 0):
                continue
            out[r["symbol"]] = {"p": float(p), "pc": float(pc) if pc else None,
                                "v": float(m.get("regularMarketVolume") or 0),
                                "d": datetime.fromtimestamp(int(t), JST).strftime("%Y-%m-%d")}
        except Exception:
            continue
    return out


def fetch_spark(tickers, get=_get, wait=0.3, log=print):
    """tickers を20銘柄ずつ取る。返す: ({symbol: quote}, 呼んだ本数)。失敗した塊は1回だけ取り直す"""
    got, calls, bad = {}, 0, []
    chunks = [tickers[i:i + CHUNK] for i in range(0, len(tickers), CHUNK)]
    for ch in chunks:
        url = f"{SPARK}?symbols={urllib.parse.quote(','.join(ch))}&range=1d&interval=1d"
        calls += 1
        try:
            got.update(parse_spark(get(url)))
        except Exception as e:
            log(f"spark の塊を取れない（{ch[0]} ほか {len(ch)}銘柄）: {str(e)[:120]}")
            bad.append(url)
        if wait:
            time.sleep(wait)
    for url in bad:                       # 取り直しは1回だけ（同じ所へ何度も行かない）
        calls += 1
        if wait:
            time.sleep(2)
        try:
            got.update(parse_spark(get(url)))
        except Exception as e:
            log(f"spark の取り直しも失敗: {str(e)[:120]}")
    return got, calls


# ─────────────────────────── ベース＋今日の1行 → DataFrame
def build_df(base, quotes, tickers, today=None):
    """返す: (DataFrame（yf.download と同じ形）, 取れなかった銘柄の set, ベースに無い銘柄の list)"""
    import pandas as pd
    frames, keys, missing, nobase = [], [], set(), []
    for t in tickers:
        rows = base.get(t)
        if not rows:
            nobase.append(t)
            continue
        rows = list(rows)
        q = quotes.get(t)
        last_d, last_c = rows[-1][0], rows[-1][1]
        if q is None:
            missing.add(t)
        elif q["d"] > last_d:
            if q["pc"] and last_c and abs(q["pc"] / last_c - 1) > PREV_TOL:
                missing.add(t)            # 分割・権利落ちの調整などでベースと合わない → 使わない
            else:
                rows.append([q["d"], q["p"], q["v"]])
        # q["d"] <= last_d: 今日まだ値が付いていない（寄り前・売買停止）。ベースのまま（取れなかったではない）
        idx = pd.to_datetime([r[0] for r in rows])
        frames.append(pd.DataFrame({"Close": [r[1] for r in rows],
                                    # 出来高の欠けは NaN のまま（yf.download と同じ。0 で埋めると出来高倍率の平均が変わる）
                                    "Volume": [math.nan if r[2] is None else r[2] for r in rows]}, index=idx))
        keys.append(t)
    if not frames:
        return pd.DataFrame(), missing, nobase
    df = pd.concat(frames, axis=1, keys=keys).sort_index()
    return df, missing, nobase


def carry_prev(items, dst, missing_codes, log=print):
    """取れなかった銘柄は、前の回のファイル（dst）の行をそのまま残す（寄与度 ct・wt は外す＝その回の検算に入らないため）。
    前の行も無ければ、ベースから出した行（前の営業日の値）のまま。返す: 残した数"""
    if not missing_codes:
        return 0
    try:
        prev = {i["t"]: i for i in json.loads(Path(dst).read_text(encoding="utf-8")).get("items") or []}
    except Exception:
        prev = {}
    n = 0
    by = {i["t"]: k for k, i in enumerate(items)}
    for c in sorted(missing_codes):
        p = prev.get(c)
        if not p:
            continue
        p = {k: v for k, v in p.items() if k not in ("ct", "wt")}
        if c in by:
            items[by[c]] = p
        else:
            items.append(p)
        n += 1
    if n:
        log(f"::warning::{Path(dst).name}: 今の値を取れなかった {len(missing_codes)}銘柄のうち {n}銘柄は前の回の値を残した"
            f"（{'・'.join(sorted(missing_codes)[:8])}）")
    return n
