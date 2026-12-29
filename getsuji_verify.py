# -*- coding: utf-8 -*-
"""月次売上 × 株価の検証 → docs/getsuji_stats.json（2026-12-17）

定義は数える前に文書（kaburadar/_検証_月次売上と株価_2026-12-17.md の0章）に固定したもの。ここでは線を動かさない。

■ 材料
  data/getsuji/records.json（getsuji_fetch.py が読んだ月次）
  日足: yochou_px5y.py の出力（--px <dir>、chunk_*.csv.gz。列 date,code,open,high,low,close,adj_close,volume）。
        リポジトリには入れない（重いので手元か actions/cache）。無ければ何もしない。
■ 数え方
  起点＝開示日の翌営業日の始値、終点＝h 営業日後の終値（h = 5・20・60・120）。
  差＝その銘柄 − 同じ起点・終点の全銘柄平均（等ウエイト・ETF の帯を外す・1日2.5倍超の飛びがある銘柄は外す）。
  1回あたりの平均と中央値（日付ごとの平均は出さない）。上回った割合と、同じ日の「でたらめに選んだ場合」の割合。
  同じ会社で h 営業日以内に続いた出来事は「重ならない回数」から外す。重ならない回数 30 未満は「まだ判断できない」。

使い方:
  python -X utf8 getsuji_verify.py --px .cache/px5y
"""
import argparse
import gzip
import json
import statistics as st
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
RECORDS = ROOT / "data" / "getsuji" / "records.json"
OUT = ROOT / "docs" / "getsuji_stats.json"
HS = (5, 20, 60, 120)
MIN_N = 30
ETF = "1306"


def is_stock(code):
    c = str(code)
    if not c[:4].isdigit():
        return True
    n = int(c[:2])
    return not (13 <= n <= 16 or n == 25)


def load_px(d):
    frames = []
    for p in sorted(Path(d).glob("chunk_*.csv.gz")):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            frames.append(pd.read_csv(f, usecols=["date", "code", "open", "close"], dtype={"code": str}))
    df = pd.concat(frames, ignore_index=True)
    df = df.drop_duplicates(["date", "code"], keep="last")
    op = df.pivot(index="date", columns="code", values="open").sort_index()
    cl = df.pivot(index="date", columns="code", values="close").sort_index()
    op.index = pd.to_datetime(op.index)
    cl.index = pd.to_datetime(cl.index)
    return op, cl


def events(records):
    """会社ごとに月の並びを作り、A〜D と「全部」の出来事を作る"""
    by = {}
    for pid, r in records.items():
        if r.get("status") != "ok" or "month" not in r:
            continue
        k = (r["code"], r["month"])
        if k not in by or r["disclosed"] > by[k]["disclosed"]:      # 同じ月が2本あれば新しい方
            by[k] = {**r, "id": pid}
    per = {}
    for (c, m), r in by.items():
        per.setdefault(c, {})[m] = r

    def prev(m, k=1):
        y, mo = int(m[:4]), int(m[5:])
        for _ in range(k):
            y, mo = (y - 1, 12) if mo == 1 else (y, mo - 1)
        return f"{y:04d}-{mo:02d}"

    out = []
    for c, ms in per.items():
        for m, r in ms.items():
            v = r["vals"]["kizon_sales"]
            p1, p2 = ms.get(prev(m)), ms.get(prev(m, 2))
            e = {"code": c, "month": m, "disclosed": r["disclosed"], "kizon": v, "url": r["url"], "kinds": ["all"]}
            if p1 and p2:
                three = [v, p1["vals"]["kizon_sales"], p2["vals"]["kizon_sales"]]
                e["three"] = three
                if all(x > 100 for x in three):
                    e["streak3"] = True
            if p1 and v - p1["vals"]["kizon_sales"] >= 5:
                e["kinds"].append("B")
            if v >= 110:
                e["kinds"].append("C")
            out.append(e)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--px", default=str(ROOT / ".cache" / "px5y"))
    a = ap.parse_args()
    if not Path(a.px).exists() or not any(Path(a.px).glob("chunk_*.csv.gz")):
        print(f"日足が無い（{a.px}）。何もしない")
        return 0
    records = json.loads(RECORDS.read_text(encoding="utf-8"))
    ev = events(records)
    op, cl = load_px(a.px)
    # 物差しの ETF 1306 は Yahoo の値に1日だけ桁の違う日がある（2026-03-30 に約10分の1）。前後の中央値の半分未満・2倍超は外す
    for df in (op, cl):
        if ETF in df.columns:
            s = df[ETF]
            med = s.rolling(5, center=True, min_periods=1).median()
            df.loc[~(s / med).between(0.5, 2), ETF] = np.nan
    days = cl.index
    stocks = [c for c in cl.columns if is_stock(c)]
    opS, clS = op[stocks], cl[stocks]
    # 1日で2.5倍を超える飛び（または 1/2.5 未満）がある日の印
    r1 = clS / clS.shift(1)
    jump = ((r1 > 2.5) | (r1 < 0.4)).fillna(False)
    jump_cum = jump.cumsum()

    def window(i0, h):
        """起点の行 i0（その日の始値）→ i0+h-1 の終値。全銘柄の騰落（飛びのある銘柄は NaN）"""
        i1 = i0 + h - 1
        if i1 >= len(days):
            return None
        o = opS.iloc[i0]
        c = clS.iloc[i1]
        ret = c / o - 1
        bad = (jump_cum.iloc[i1] - jump_cum.iloc[i0]) > 0
        ret[bad] = np.nan
        ret[(o <= 0) | o.isna() | c.isna()] = np.nan
        return ret

    cache = {}
    rows = []
    for e in ev:
        d = pd.Timestamp(e["disclosed"])
        i0 = days.searchsorted(d, side="right")           # 開示日の翌営業日
        if i0 >= len(days) or e["code"] not in cl.columns:
            continue
        # 開示日の終値までの63営業日の騰落（銘柄と 1306）
        iD = i0 - 1
        rel63 = None
        if iD - 63 >= 0 and ETF in cl.columns:
            s0, s1 = cl[e["code"]].iloc[iD - 63], cl[e["code"]].iloc[iD]
            t0, t1 = cl[ETF].iloc[iD - 63], cl[ETF].iloc[iD]
            if all(pd.notna(x) and x > 0 for x in (s0, s1, t0, t1)):
                rel63 = (s1 / s0) - (t1 / t0)
        kinds = list(e["kinds"])
        if e.get("streak3") and rel63 is not None and rel63 < 0:
            kinds.append("A")
            if sum(e["three"]) / 3 >= 105:
                kinds.append("D")
        rec = {"code": e["code"], "month": e["month"], "disclosed": e["disclosed"], "start": str(days[i0].date()),
               "i0": int(i0), "kizon": e["kizon"], "rel63": None if rel63 is None else round(rel63 * 100, 2), "kinds": kinds}
        for h in HS:
            k = (i0, h)
            if k not in cache:
                w = window(i0, h)
                if w is None:
                    cache[k] = None
                else:
                    m = float(w.mean())
                    beat = float((w > m).sum() / w.notna().sum())
                    etf = None
                    if ETF in cl.columns:
                        o, c = op[ETF].iloc[i0], cl[ETF].iloc[i0 + h - 1]
                        etf = float(c / o - 1) if pd.notna(o) and pd.notna(c) and o > 0 else None
                    beat_etf = None if etf is None else float((w > etf).sum() / w.notna().sum())
                    cache[k] = (m, beat, etf, w, beat_etf)
            if cache[k] is None:
                continue
            m, beat, etf, w, beat_etf = cache[k]
            x = w.get(e["code"])
            if x is None or pd.isna(x):
                continue
            rec[f"r{h}"] = float(x)
            rec[f"ex{h}"] = float(x - m)
            rec[f"rnd{h}"] = beat
            if etf is not None:
                rec[f"etf{h}"] = float(x - etf)
                rec[f"rndetf{h}"] = beat_etf
        rows.append(rec)

    def summarize(sel, h):
        xs = [r for r in sel if f"ex{h}" in r]
        xs.sort(key=lambda r: (r["code"], r["i0"]))
        # 重ならない分: 同じ会社で前に残した出来事の起点から h 営業日以内は外す
        keep, last = [], {}
        for r in xs:
            if r["code"] in last and r["i0"] - last[r["code"]] < h:
                continue
            keep.append(r)
            last[r["code"]] = r["i0"]

        def part(z):
            if not z:
                return {"n": 0}
            ex = [r[f"ex{h}"] * 100 for r in z]
            et = [r[f"etf{h}"] * 100 for r in z if f"etf{h}" in r]
            out = {"n": len(z), "beat_pct": round(100 * sum(1 for v in ex if v > 0) / len(z), 1),
                   "rand_pct": round(100 * st.mean(r[f"rnd{h}"] for r in z), 1),
                   "mean_ex": round(st.mean(ex), 2), "median_ex": round(st.median(ex), 2),
                   "companies": len({r["code"] for r in z})}
            if et:
                ze = [r for r in z if f"etf{h}" in r]
                we = min(ze, key=lambda r: r[f"etf{h}"])
                out.update(beat_etf_pct=round(100 * sum(1 for v in et if v > 0) / len(et), 1),
                           rand_etf_pct=round(100 * st.mean(r[f"rndetf{h}"] for r in ze), 1),
                           mean_etf=round(st.mean(et), 2), median_etf=round(st.median(et), 2),
                           worst_etf={"code": we["code"], "month": we["month"], "start": we["start"], "etf": round(we[f"etf{h}"] * 100, 1)},
                           best_etf={"code": max(ze, key=lambda r: r[f"etf{h}"])["code"], "etf": round(max(et), 1)})
            worst = min(z, key=lambda r: r[f"ex{h}"])
            out["worst"] = {"code": worst["code"], "month": worst["month"], "ex": round(worst[f"ex{h}"] * 100, 1)}
            return out

        res = {"all": part(xs), "no_overlap": part(keep)}
        n = res["no_overlap"].get("n", 0)
        if n < MIN_N:
            res["verdict"] = f"まだ判断できない（重ならない回数 {n} 回・{MIN_N} 回未満）"
        else:
            d = res["no_overlap"]["beat_pct"] - res["no_overlap"]["rand_pct"]
            res["verdict"] = ("差は小さい" if abs(d) <= 5 else ("でたらめより上回る回が多い" if d > 0 else "でたらめより上回る回が少ない")) + \
                f"（上回った {res['no_overlap']['beat_pct']}% 対 でたらめ {res['no_overlap']['rand_pct']}%・{n} 回）"
        # 前半・後半
        if xs:
            mid = sorted(r["i0"] for r in xs)[len(xs) // 2]
            res["halves"] = {"前半": part([r for r in keep if r["i0"] < mid]), "後半": part([r for r in keep if r["i0"] >= mid])}
            for k in res["halves"]:
                res["halves"][k].pop("worst", None)
        return res

    kinds = {
        "all": "読めた月次の開示すべて（比べる土台）",
        "A": "既存店前年比が3か月続けて100%超、かつ開示日までの63営業日の騰落が ETF 1306 より下（ギャップ）",
        "D": "A のうち、3か月の既存店前年比の平均が105%以上",
        "B": "既存店前年比が前の月より5ポイント以上高い",
        "C": "既存店前年比が110%以上",
    }
    stats = {}
    for k in kinds:
        sel = [r for r in rows if k in r["kinds"]]
        stats[k] = {"what": kinds[k], "by_h": {str(h): summarize(sel, h) for h in HS}}
    starts = sorted(r["start"] for r in rows)
    out = {
        "v": 1,
        "updated": datetime.now(JST).isoformat(timespec="seconds"),
        "what": "月次売上（既存店の前年比）の開示のあと、株価が同じ日の全銘柄の平均より上だったか（30社）",
        "how": "起点＝開示日の翌営業日の始値、終点＝5・20・60・120営業日後の終値。差＝銘柄の騰落−同じ起点・終点の全銘柄の平均（等ウエイト・ETF の帯を外した普通株・1日2.5倍超の飛びがある銘柄は外す）。1回あたりの平均と中央値。"
               "でたらめ＝同じ起点の日に全銘柄のうち平均を上回った銘柄の割合（出来事の日ごとに出して平均）。重ならない＝同じ会社で h 営業日以内に続いた出来事を外した回数。重ならない回数30未満は「まだ判断できない」。"
               "etf＝TOPIX の代わりの ETF 1306 との差。",
        "fixed_before": "定義は数える前に文書（_検証_月次売上と株価_2026-12-17.md の0章）に書いて固定した。結果を見て線は動かしていない",
        "period": [starts[0], starts[-1]] if starts else None,
        "events_total": len(rows),
        "companies": len({r["code"] for r in rows}),
        "price_source": "yfinance の日足（実行日時点の分割調整済み・配当は未調整）。上場廃止の会社は入らない",
        "limits": "30社は今も上場している会社から選んだ（生き残りの偏り）。月次は会社ごとに既存店の定義が違う。期間は約3年で、相場の局面が限られる",
        "kinds": stats,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    # 1回ごとの表は手元だけ（検証の確かめ用）
    (ROOT / ".cache").mkdir(exist_ok=True)
    (ROOT / ".cache" / "getsuji_events.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    print(f"出来事 {len(rows)} 回・{out['companies']} 社 → {OUT}")
    for k in kinds:
        for h in HS:
            s = stats[k]["by_h"][str(h)]
            print(k, h, s["no_overlap"].get("n"), s["no_overlap"].get("beat_pct"), s["no_overlap"].get("rand_pct"),
                  s["no_overlap"].get("mean_ex"), s["no_overlap"].get("median_ex"), "|", s["verdict"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
