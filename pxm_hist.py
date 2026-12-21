# -*- coding: utf-8 -*-
"""銘柄ごとの「月末の終値」約10年（2026-12-12・株レーダー 有料級4機能の2と3）

■ 何のため
  kaburadar.jp の銘柄ページで
  - PER と配当利回りの「過去10年の推移」の線（月末の終値 ÷ そのとき公表済みだった通期の EPS・1株配当）
  - 出来事つきチャートの 3年・5年・10年（月末の終値の線）
  を、GitHub Pages の静的ファイルだけで描くため（Vercel の関数は使わない）。PER・利回りの計算は画面の側でする。

■ 取得
  yfinance の月足（interval=1mo・auto_adjust=False の Close＝その月の最後の取引日の終値・取得した日の時点で分割調整済み）。
  edinet_eps.py の期末の終値と同じ取り方（7203・6758 の5期で値が一致することを確かめた）。
  40銘柄ずつ・約3,700銘柄で数分。月に数回走らせ、中身が同じファイルは書かない。

■ 出力（docs/ の下 → GitHub Pages）
  docs/pxm/{コード}.json  {"code","m0" 先頭の月 YYYY-MM,"c" 月末の終値（m0 から1か月ずつ・無い月は null）,"to" 最後の月}
      終わった月だけ（走らせた月＝途中の月は入れない。画面は px1y の日足で今月をつなぐ）。
  docs/pxm/_state.json    {"updated","to","count","skipped","codes" ファイルのあるコード}
      株レーダーの Site Rebuild が codes を読み、ファイルのある銘柄のページにだけ「読みに行く」印を焼く（無い銘柄で 404 を出さない）。
  1ファイル約0.6KB。月が変わる回と分割の調整が入った銘柄だけ書き換わる（履歴が膨らみにくい）。

■ 守ること
  - 0以下・1億円超の値、前の月の10倍以上か1/10以下の段差がある並びは、取り込みの誤り（併合を分割として取り込んだ等）とみなし
    その銘柄は書かない（前に書いたファイルも消す）。画面はその銘柄の長い期間を出さない。
  - 取れた銘柄が前回の半分未満なら障害とみなして何も書かない。

使い方:
  python -X utf8 pxm_hist.py                       # ジョブの中
  python -X utf8 pxm_hist.py --codes 7203,6758 --out <dir>   # 試験用
"""
import argparse
import json
import math
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs" / "pxm"
PRICES = ROOT / "docs" / "prices.json"
START = "2016-01-01"     # y10（有報の最大10期）の最も古い期が公表された頃より前から
CHUNK = 40
JUMP = 10                # 月と月の終値がこの倍以上・1/この以下に動いた並びは書かない


def log(*a):
    print(*a, flush=True)


def rnd(v):
    v = round(float(v), 1)
    return int(v) if v == int(v) else v


def ym_add(ym, n):
    y, m = int(ym[:4]), int(ym[5:7]) - 1 + n
    return f"{y + m // 12:04d}-{m % 12 + 1:02d}"


def series(s, last_ym):
    """pandas の Series（月初の日付→終値）→ (m0, [値 or None], to)。終わった月（last_ym まで）だけ"""
    pts = {}
    for ix, v in s.items():
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if not (f > 0) or math.isinf(f) or math.isnan(f):
            continue
        ym = ix.strftime("%Y-%m")
        if ym <= last_ym:
            pts[ym] = rnd(f)
    if len(pts) < 2:
        return None
    ks = sorted(pts)
    m0, to = ks[0], ks[-1]
    out, ym = [], m0
    while ym <= to:
        out.append(pts.get(ym))
        ym = ym_add(ym, 1)
    return m0, out, to


def odd(cs):
    prev = None
    for v in cs:
        if v is None:
            continue
        if v <= 0 or v > 1e8:
            return True
        if prev and (v / prev >= JUMP or v / prev <= 1 / JUMP):
            return True
        prev = v
    return False


def fetch(codes, last_ym):
    import pandas as pd
    import yfinance as yf
    got = {}
    for i in range(0, len(codes), CHUNK):
        chunk = codes[i:i + CHUNK]
        tick = [f"{c}.T" for c in chunk]
        try:
            df = yf.download(tick, start=START, interval="1mo", progress=False, auto_adjust=False,
                             group_by="ticker", threads=True)
        except Exception as e:      # noqa: BLE001
            log(f"  取得に失敗（{chunk[0]}〜）: {e}")
            continue
        for c in chunk:
            try:
                s = df[f"{c}.T"]["Close"].dropna() if len(tick) > 1 else df["Close"].dropna()
            except Exception:       # noqa: BLE001
                continue
            if isinstance(s, pd.DataFrame):
                s = s.iloc[:, 0]
            r = series(s, last_ym)
            if r:
                got[c] = r
        time.sleep(1)
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", help="試験用: カンマ区切りのコード")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    out = Path(a.out)
    now = datetime.now(JST)
    last_ym = ym_add(now.strftime("%Y-%m"), -1)      # 終わった月まで
    if a.codes:
        codes = [x.strip() for x in a.codes.split(",") if x.strip()]
    else:
        try:
            codes = sorted(json.loads(PRICES.read_text(encoding="utf-8"))["items"])
        except Exception as e:      # noqa: BLE001
            log(f"prices.json が読めない: {e}")
            sys.exit(1)
    log(f"月末の終値: {len(codes)}銘柄・{START[:7]}〜{last_ym}")
    got = fetch(codes, last_ym)
    st_p = out / "_state.json"
    try:
        prev = json.loads(st_p.read_text(encoding="utf-8"))
    except Exception:               # noqa: BLE001
        prev = {}
    prev_n = prev.get("count") or 0
    if not a.codes and len(got) < prev_n * 0.5:
        log(f"取れた銘柄が前回の半分未満（{len(got)} / {prev_n}）。障害とみなして書かない")
        sys.exit(1)
    out.mkdir(parents=True, exist_ok=True)
    wrote = same = gone = 0
    skipped = []
    for c in codes:
        p = out / f"{c}.json"
        r = got.get(c)
        if not r:
            continue
        m0, cs, to = r
        if odd(cs):
            skipped.append(c)
            if p.exists():
                p.unlink()
                gone += 1
            continue
        body = json.dumps({"code": c, "m0": m0, "c": cs, "to": to}, ensure_ascii=False, separators=(",", ":"))
        if p.exists() and p.read_text(encoding="utf-8") == body:
            same += 1
            continue
        p.write_text(body, encoding="utf-8")
        wrote += 1
    have = sorted(f.stem for f in out.glob("[0-9]*.json"))
    n = len(have)
    if not (wrote or gone) and prev.get("to") == last_ym and prev.get("codes") == have:
        log(f"変更なし（同じ {same}・全部で {n}）")
        return
    st_p.write_text(json.dumps({"updated": now.isoformat(timespec="seconds"), "to": last_ym, "count": n,
                                "skipped": skipped[:200], "codes": have}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"書いた {wrote}・同じ {same}・書かない（段差） {len(skipped)}・全部で {n}")


if __name__ == "__main__":
    main()
