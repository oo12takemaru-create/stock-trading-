# -*- coding: utf-8 -*-
"""AI朝刊の新しい形（試し・2026-12-01〜）で使う「過去の記録の表」を作る（手元で1回だけ走らせる）。

検証（kaburadar/_検証_AI朝刊/ の a3・a7・b3・d1）のキャッシュから、毎朝の文に要る割合だけを
data/asakan_next/tables.json に書き出す。毎朝の prep（morning_stats.py）は、この表と朝の値だけを使う。
数え方は検証のスクリプトと同じ（下の各所に元の行を書いた）。表は年に1回だけ作り直し、作った日を残す
（あとから合わせ込まないため）。

使い方: python asakan_next_tables.py <検証のcacheフォルダ>
"""
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "asakan_next" / "tables.json"

# 夜の動き（b3_overnight.py の V から、朝6時に確定していないドル円・ビットコインを除いたもの）
NIGHT = [  # (名前, yfinance, 変化の取り方, 表示の単位)
    ("米10年金利", "^TNX", "diff", "pt"), ("S&P500", "^GSPC", "pct", "%"), ("ナスダック", "^IXIC", "pct", "%"),
    ("ダウ", "^DJI", "pct", "%"), ("SOX", "^SOX", "pct", "%"), ("VIX", "^VIX", "pct", "%"),
    ("原油WTI", "CL=F", "pct", "%"), ("金", "GC=F", "pct", "%"), ("銅", "HG=F", "pct", "%"),
    ("米金融XLF", "XLF", "pct", "%"), ("米地銀KRE", "KRE", "pct", "%"), ("米エネルギーXLE", "XLE", "pct", "%"),
    ("米ヘルスケアXLV", "XLV", "pct", "%"), ("米ハイテクXLK", "XLK", "pct", "%"), ("米公益XLU", "XLU", "pct", "%"),
    ("米資本財XLI", "XLI", "pct", "%"), ("米素材XLB", "XLB", "pct", "%"), ("米生活必需XLP", "XLP", "pct", "%"),
    ("米一般消費XLY", "XLY", "pct", "%"), ("米不動産XLRE", "XLRE", "pct", "%"), ("米航空JETS", "JETS", "pct", "%"),
    ("香港ハンセン(前日)", "^HSI", "pct", "%"), ("上海総合(前日)", "000001.SS", "pct", "%"),
]


def main(cache):
    C = Path(cache)
    d = pd.read_csv(C / "days.csv")
    d = d[d.bad == 0].reset_index(drop=True)
    pf = d.dropna(subset=["fgap", "foc"])
    out = {"made": date.today().isoformat(), "source": "kaburadar/_検証_AI朝刊（a3・a7・b3・d1 のキャッシュ）",
           "period": f"{pf.d.iloc[0]}〜{pf.d.iloc[-1]}"}

    # ── 段1: 先物の差の大きさ → 終値（前日終値比）も同じ向きだった割合（a7_recent.py の (1) と同じ段）
    gap = []
    for lo, hi in ((0, 0.3), (0.3, 1), (1, 99)):
        s = pf[(pf.fgap.abs() >= lo) & (pf.fgap.abs() < hi)]
        same = int((np.sign(s.fgap) == np.sign(s.cc)).sum())
        gap.append({"lo": lo, "hi": hi, "n": int(len(s)), "same": same})
    out["gap"] = gap

    # ── 段3: 米国3段 × 先物4段の箱（a7_recent.py の (2) と同じ）。朝の先物の水準→引け と 1306 寄り→引け
    us_e = [-99, -1, 1, 99]
    fg_e = [-99, -1, 0, 1, 99]
    us_c = pd.cut(pf.spx, us_e, labels=False)
    fg_c = pd.cut(pf.fgap, fg_e, labels=False)
    box = []
    for a in range(3):
        for b in range(4):
            z = pf[(us_c == a) & (fg_c == b)]
            ze = z.dropna(subset=["eoc"])
            box.append({"us": a, "fg": b, "n": int(len(z)), "up": int((z.foc > 0).sum()),
                        "med": round(float(z.foc.median()), 2) if len(z) else None,
                        "n_e": int(len(ze)), "up_e": int((ze.eoc > 0).sum())})
    out["box"] = {"us_edges": us_e, "fg_edges": fg_e, "cells": box}

    # ── 段4: 2週間の見立て（d1_horizon.py）
    R = pd.read_pickle(C / "horizon_knn.pkl")
    H = pd.read_pickle(C / "horizon.pkl")
    f = H.dropna(subset=["fut", "r10"]).reset_index(drop=True)
    hz = {"band": {}, "deep": {}}
    for h in (5, 10):
        k = {q: round(float((R[f"s{q}_{h}"] / R[f"sig_{h}"]).iloc[0]), 4) for q in (10, 25, 75, 90)}
        hz["band"][str(h)] = k     # 終値の帯 = 起点 ×（1 + 前20日の値幅 × √h × k / 100）。k は 2008〜2015 で決めた倍率
    q = [round(float(x), 4) for x in f.prng20.quantile([.2, .4, .6, .8]).to_numpy()]
    hz["prng20_cuts"] = q
    hz["vix_cuts"] = [15, 20, 30]
    for h in (5, 10):
        rows = {"prng20": [], "vix": []}
        cut = pd.cut(f.prng20, [-1, *q, 99], labels=False)
        for i in range(5):
            z = f[cut == i]
            rows["prng20"].append({"n": int(len(z)), "deep3": int((z[f"lo{h}"] <= -3).sum())})
        vb = pd.cut(f.vix, [-1, 15, 20, 30, 999], right=False, labels=False)
        for i in range(4):
            z = f[vb == i]
            rows["vix"].append({"n": int(len(z)), "deep3": int((z[f"lo{h}"] <= -3).sum())})
        rows["all"] = {"n": int(len(f)), "deep3": int((f[f"lo{h}"] <= -3).sum())}
        hz["deep"][str(h)] = rows
    hz["period"] = f"{f.d.iloc[0]}〜{f.d.iloc[-1]}"
    hz["checked"] = "2016年からの知らなかった期間で、8割の帯に5営業日81%・10営業日82%が収まった（d1）"
    out["horizon"] = hz

    # ── 段1・2: 夜の動き（ふだんの2倍以上）→ 寄り付きまでに市場平均より高く／安く始まった業種（b3_overnight.py の全組み合わせ）
    A = pd.read_csv(C / "scan_overnight.csv")
    names = [n for n, *_ in NIGHT]
    A = A[(A.k == "g") & A["var"].isin(names) & (A.n >= 30)]
    sig = A[(A.p < 0.05) & (((A.up > 50) & (A.a > 50) & (A.b > 50)) | ((A.up < 50) & (A.a < 50) & (A.b < 50)))]
    rec = {}
    for (v, dr), z in sig.groupby(["var", "dr"]):
        z = z.sort_values("p").head(2)        # 1つの動きにつき、記録の強い順に2業種まで
        rec[f"{v}|{int(dr)}"] = [{"sector": r.s, "n": int(r.n), "hit": int(round(r.up / 100 * r.n)) if r.up > 50 else int(round((100 - r.up) / 100 * r.n)),
                                  "dir": 1 if r.up > 50 else -1, "med": round(float(r.med), 2)} for r in z.itertuples()]
    out["night"] = [{"name": n, "ticker": t, "chg": c, "unit": u} for n, t, c, u in NIGHT]
    out["sector"] = rec
    out["sector_note"] = "2021-11〜2026-11 の日足・33業種（時価総額の重み付き）・市場平均との差・寄り付きまで（前日終値→始値）。p<0.05 で前半・後半とも同じ向きのものだけ"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"書いた: {OUT}  夜の動きの記録 {len(rec)} 組・業種 {sum(len(v) for v in rec.values())} 行")


if __name__ == "__main__":
    main(sys.argv[1])
