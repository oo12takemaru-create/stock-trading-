# -*- coding: utf-8 -*-
"""朝の一面の一報の基準「でたらめに選んだ場合」→ data/ichimen/base5.json（2027-01-03・手で回す。毎日は回さない）

yochou/stats.json の「全銘柄の平均を上回った回数」（vs_all_up ÷ vs_all_n）と同じ起点の日・同じ5営業日・同じ物差しで、
その日の全銘柄から1社をでたらめに選んだら、平均を上回る割合がいくつになるかを数える。
  起点の日ごとに「平均を上回った銘柄の割合」を出し、出来事の回数で重みを付けて平均する（＝同じ日に同じ回数だけ引いた場合）。
半分（50%）にならないのは、少数の大きく上がる会社が平均を引き上げるため。

全銘柄の平均は、集計に使っている data/ledger2/backfill/baseline.json.gz をそのまま使う。株価を取り直した日が違うので、
こちらで計算した平均と大きくずれる日が無いかも確かめて書く（check）。

使い方:
  python yochou_px5y.py --period 6y --out <置き場>   # 全銘柄の日足（約15分。集計の始まり 2021-11-22 を含むよう6年）
  python ichimen_base.py --px5y <置き場>
yochou-backfill.yml で過去の出来事を作り直したら、これも作り直す（回数がずれると ichimen.py が一報を出さない）。
"""
import argparse
import json
import warnings
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

import ichimen as I
import ledger2_backfill as B
import ledger2_panel as P
import yochou as Y


def day_shares(pn, base, h):
    """{起点の日: (全銘柄の平均を上回った割合, こちらで計算した平均)}。銘柄の選び方と飛びの扱いは write_baseline と同じ"""
    j, out = pn.cpos[B.TOPIX], {}
    for i, b in enumerate(pn.dates):
        if b not in base:
            continue
        e = pn.pos.get(B.bizdays_from(b)[h])
        if e is None or not np.isfinite(pn.O[i, j]) or not np.isfinite(pn.C[e, j]):
            continue
        t = (pn.C[e, j] / pn.O[i, j] - 1) * 100
        c = pn.C[i:e + 1]
        with np.errstate(invalid="ignore", divide="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            r = (pn.C[e] / pn.O[i] - 1) * 100
            jump = np.nanmax(np.abs(np.log(c[1:] / c[:-1])), axis=0)
        x = (r - t)[np.isfinite(r) & ~(jump > np.log(B.JUMP_HI))]
        if len(x) >= 500:
            out[b] = (float((x > base[b][0]).mean()), float(x.mean()))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--px5y", required=True)
    ap.add_argument("--out", default=str(I.DATA / "base5.json"))
    a = ap.parse_args()
    h = I.WINDOW
    base = Y.load_baseline()[h]
    share = day_shares(P.build(I.HERE, px5y=a.px5y), base, h)
    events, scores = Y.load_all()
    ev2, sc2 = Y.derived_events(events, scores)
    events.update(ev2)
    scores.update(sc2)
    obs = defaultdict(list)                     # 種類 → [(起点の日, 平均を上回ったか)]。数え方は yochou.build_stats・vs_all と同じ
    for (eid, hh), s in scores.items():
        e = events.get(eid)
        if hh != h or not e or e["event_type"] not in I.KINDS or s.get("status") == "invalid":
            continue
        v = Y.metric_of(e, s)
        if v is not None and e.get("base_date") in base:
            obs[e["event_type"]].append((e["base_date"], v - base[e["base_date"]][0] > 0))
    types = {}
    for k, xs in sorted(obs.items()):
        got = [share[b][0] for b, _ in xs if b in share]
        if len(got) < len(xs) * 0.99:
            print(f"{k}: 株価の無い日が多いので入れない（{len(got)}/{len(xs)}）")
            continue
        ds = sorted(b for b, _ in xs)
        types[k] = {"n": len(xs), "k": sum(u for _, u in xs), "days": len(set(ds)),
                    "rand_pct": round(sum(got) / len(got) * 100, 1), "from": ds[0], "to": ds[-1]}
        print(k, types[k], f"{types[k]['k'] / len(xs) * 100:.1f}%")
    diff = np.array([abs(share[b][1] - base[b][0]) for b in share])
    doc = {"window": h, "updated": datetime.now(I.JST).isoformat(timespec="seconds"),
           "what": "rand_pct＝同じ起点の日に全銘柄からでたらめに1社選んだとき、5営業日後に全銘柄の平均を上回る割合（%）",
           "check": {"days": len(share), "mean_diff_median": round(float(np.median(diff)), 3),
                     "mean_diff_p99": round(float(np.percentile(diff, 99)), 3)},
           "types": types}
    print(doc["check"])
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
