# -*- coding: utf-8 -*-
"""相場の風予報の係数の表 data/kaze/tables.json を、検証（kaburadar/_検証_週間予報）の結果から作る。年1回だけ作り直す。

  python kaze_tables.py "C:/Users/.../kaburadar/_検証_週間予報"

■ そのまま写すもの（検証で決めたまま・後から変えない）
  t4: 日ごとの「値幅がふだんの1.5倍以上」の確率（ロジスティック）と値幅の見込み（OLS）。1990〜2015 で決めた（models.json）
  t1_bands: 温度の段階ごとの、h 営業日後の温度の変化の 10%・50%・90% 点（models.json）
  week 0_5・5_5・0_4・4_5: 週の「大きく動く日がある」確率（models_rel.json・T11）
■ 足すもの（同じ作り方・同じ特徴・同じ 1990〜2015 で決め、2016〜 の知らなかった期間で確かめる）
  week 0_1〜0_3・1_5〜3_5: 曜日で「今週の残り」の日数と「来週」の始まりが変わるため（月曜=0_5/5_5・火曜=0_4/4_5・…・金曜=0_1/1_5）
■ さかのぼって数えた成績（backfill）: 2016-01〜（作りを決めたあとの期間）。公開してからの実際の記録とは分けて出す
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "kaze" / "tables.json"
CUTS = [0.8, 1.2, 1.6]


def fit_logit(X, y, l2=1e-3, iters=50):
    X = np.column_stack([np.ones(len(X)), X])
    w = np.zeros(X.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-X @ w))
        W = p * (1 - p)
        H = X.T @ (X * W[:, None]) + l2 * np.eye(X.shape[1])
        g = X.T @ (y - p) - l2 * w
        step = np.linalg.solve(H, g)
        w += step
        if np.abs(step).max() < 1e-8:
            break
    return w


def pred(w, X):
    return 1 / (1 + np.exp(-(np.column_stack([np.ones(len(X)), X]) @ np.asarray(w))))


def auc(p, y):
    from scipy.stats import rankdata
    r = rankdata(p)
    n1 = y.sum(); n0 = len(y) - n1
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def main(src):
    src = Path(src)
    M = json.loads((src / "models.json").read_text(encoding="utf-8"))
    R = json.loads((src / "models_rel.json").read_text(encoding="utf-8"))
    d = pd.read_pickle(src / "days_w3.pkl").reset_index(drop=True)
    FEAT = R["feat"]
    assert FEAT == M["feat4"]
    N = len(d)
    rng, nrm = d.rng.to_numpy(), d.norm.to_numpy()
    yr = d.d.str[:4].astype(int).to_numpy()
    X = d[FEAT].to_numpy()
    fok = d[FEAT].notna().all(1).to_numpy()

    def ev(a, L):
        y = np.full(N, np.nan)
        for i in range(N - a - L + 1):
            if np.isfinite(nrm[i]):
                y[i] = float((rng[i + a:i + a + L] >= 1.5 * nrm[i]).any())
        return y

    copied = {"0_5": "T11 この先5営業日に、値幅がふだんの1.5倍以上の日が1日以上", "5_5": "T11（次の5営業日＝5〜9営業日先）",
              "0_4": "T11（今週の残り4営業日）", "4_5": "T11（4〜8営業日先）"}
    week, checks = {}, {}
    for key in ["0_1", "0_2", "0_3", "0_4", "0_5", "1_5", "2_5", "3_5", "4_5", "5_5"]:
        a, L = map(int, key.split("_"))
        y = ev(a, L)
        m = np.isfinite(y) & fok
        tr, te = m & (yr < 2016), m & (yr >= 2016)
        w = fit_logit(X[tr], y[tr])
        if key in copied:
            w0 = np.array(R["models"][copied[key]]["w"])
            assert np.abs(w - w0).max() < 1e-6, (key, w, w0)     # 検証と同じ作りで同じ係数になること
            w = w0
        p = pred(w, X[te])
        clim = y[tr].mean()
        bs, bc = np.mean((p - y[te]) ** 2), np.mean((clim - y[te]) ** 2)
        bx = []
        for b0 in np.arange(0, 1, .1):
            mm = (p >= b0) & (p < b0 + .1)
            if mm.sum():
                bx.append([round(float(b0), 1), int(mm.sum()), round(float(p[mm].mean() * 100), 1), round(float(y[te][mm].mean() * 100), 1)])
        big_off = [r for r in bx if r[1] >= 150 and abs(r[3] - r[2]) > 5]
        week[key] = {"w": [float(v) for v in w], "usual": round(float(np.nanmean(y[m])) * 100), "source": "検証のまま" if key in copied else "同じ作りで足した"}
        checks[key] = {"auc": round(auc(p, y[te]), 3), "brier_impr": round(float(1 - bs / bc) * 100, 1), "boxes_back": bx,
                       "boxes_off5_n150": len(big_off)}

    # ── さかのぼった成績（2016-01〜・知らなかった期間）
    back = (yr >= 2016) & fok & np.isfinite(nrm)
    iso = pd.to_datetime(d.d).dt.isocalendar()
    wkid = (iso.year.astype(int) * 100 + iso.week.astype(int)).to_numpy()
    lr = np.zeros(N, dtype=int)
    for i in range(N):
        j = i
        while j < N and wkid[j] == wkid[i]:
            j += 1
        lr[i] = j - i
    pw, yw, tw = [], [], []
    for i in np.where(back)[0]:
        a = int(lr[i])
        if a > 5 or i + a + 5 > N:
            continue
        key = f"{a}_5"
        pw.append(float(pred(week[key]["w"], X[i:i + 1])[0]))
        yw.append(bool((rng[i + a:i + a + 5] >= 1.5 * nrm[i]).any()))
        tw.append(int(wkid[i + a]))
    pw, yw, tw = np.array(pw), np.array(yw), np.array(tw)

    def bxs(p, y, t=None):
        out = []
        for b0 in np.arange(0, 1, .1):
            mm = (p >= b0) & (p < b0 + .1)
            if not mm.sum():
                continue
            r = {"lo": round(float(b0), 1), "hi": round(float(b0) + .1, 1), "n": int(mm.sum()), "said": round(float(p[mm].mean() * 100), 1),
                 "actual": round(float(y[mm].mean() * 100), 1)}
            if t is not None:
                r["weeks"] = int(len(set(t[mm])))
            out.append(r)
        return out

    def summ(p, y, t=None):
        hi, lo = p >= 0.6, p < 0.4
        return {"n": int(len(p)), "boxes": bxs(p, y, t), "auc": round(auc(p, y.astype(float)), 3),
                "hi60": {"n": int(hi.sum()), "yes": int(y[hi].sum()), "pct": round(float(y[hi].mean() * 100))},
                "lo40": {"n": int(lo.sum()), "no": int((~y[lo]).sum()), "pct": round(float((~y[lo]).mean() * 100))},
                "base": round(float(y.mean() * 100), 1)}
    rec_week = summ(pw, yw, tw)
    rec_week["weeks"] = int(len(set(tw)))
    # 日（当日）: 検証の T4（k=0）のまま
    m0 = back & d.p4_0.notna().to_numpy() & d.y4_0.notna().to_numpy()
    rec_day = summ(d.p4_0.to_numpy()[m0], d.y4_0.to_numpy()[m0].astype(bool))
    # 段（今日から5営業日）と温度の幅
    st_hit = st_base = st_n = 0
    t_in = t_n = 0
    t5_in = t5_n = 0
    tc = d.tc.to_numpy(); treg = d.treg.to_numpy(); thd = d.th_d.to_numpy(); dd = d.d.to_numpy()
    tr_mask = (yr < 2016) & fok & np.isfinite(nrm)
    # 「いつも一番多い段を言う」の段は、作りを決めた期間（1990〜2015）で一番多かった段
    s_tr = []
    for i in np.where(tr_mask)[0][:-5]:
        s_tr.append(int(np.digitize(rng[i] / nrm[i], CUTS)))
    base_stage = int(np.bincount(s_tr).argmax())
    for i in np.where(back)[0]:
        if i + 6 >= N:
            continue
        for k in range(5):
            wo = np.array(M["t4"][str(k)]["wo"])
            ratio = float(np.exp(np.r_[1.0, X[i]] @ wo))
            sp = int(np.digitize(ratio, CUTS)); sa = int(np.digitize(rng[i + k] / nrm[i], CUTS))
            st_n += 1; st_hit += sp == sa; st_base += sa == base_stage
            if treg[i] in ("PANIC", "BEARISH", "NEUTRAL", "BULLISH") and np.isfinite(tc[i]) and thd[i + k + 1] == dd[i + k]:
                b = M["t1_bands"][str(k + 1)][treg[i]]
                ta = tc[i + k + 1]
                ok = tc[i] + b[0] <= ta <= tc[i] + b[2]
                t_n += 1; t_in += ok
                if k == 4:
                    t5_n += 1; t5_in += ok
    T = {
        "made": pd.Timestamp.now(tz="Asia/Tokyo").strftime("%Y-%m-%d"),
        "source": "kaburadar/_検証_週間予報（models.json・models_rel.json・days_w3.pkl）。2026-12-01 の検証",
        "train": M["train"], "feat": FEAT, "big_mult": 1.5, "stage_cuts": CUTS,
        "t4": {k: {"w": v["w"], "wo": v["wo"]} for k, v in M["t4"].items()},
        "t1_bands": M["t1_bands"],
        "week": week, "week_checks": checks,
        "events": {"sq": "メジャーSQ 1.30倍", "fomc": "FOMC の翌日 1.16倍", "boj": "日銀の会合の日 1.13倍", "m_first": "月初 1.08倍",
                   "payroll": "米雇用統計の翌日 ふだん並み（1.04倍・差なし）", "cpi": "米CPI の翌日 ふだん並み（1.08倍・差なし）",
                   "m_last": "月末 ふだん並み（1.03倍）", "sq_week": "SQ の週（SQ の日以外）ふだん並み（1.00倍）"},
        "backfill": {
            "label": "さかのぼって数えた分",
            "period": f"{d.d[back].iloc[0][:7]}〜{d.d[back].iloc[-1][:7]}",
            "note": "作り（係数）を 1990〜2015 年で決め、そのあとの知らなかった期間に、毎朝の値だけで当てはめて数えたもの。実際に毎朝公開した記録ではありません。温度は今の決まりで過去にさかのぼって計算した値です。",
            "week_next": rec_week, "day0": rec_day,
            "stage": {"n": st_n, "hit": int(st_hit), "pct": round(st_hit / st_n * 100), "base_pct": round(st_base / st_n * 100),
                      "base_stage_i": base_stage},
            "temp": {"n": t_n, "in": int(t_in), "pct": round(t_in / t_n * 100), "n5": t5_n, "pct5": round(t5_in / t5_n * 100)},
        },
        "weakness": ["荒れ始めの局面では、風の段が小さめに出ることがあります。2024年8月2日（金）の朝は「やや大きい」と出しましたが、実際は5日とも「大きい」（値幅4〜12%）でした（大きく動く日がある確率83%は当たり）。",
                     "−3%以上の下げ・向き・米雇用統計の日の荒れ方は、検証で読めなかったので出していません。"],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(T, ensure_ascii=False, indent=1), encoding="utf-8")
    print("week checks（2016〜）:")
    for k, v in checks.items():
        print(f"  {k}: AUC {v['auc']}・Brier 改善 {v['brier_impr']}%・150回以上で±5を超えた箱 {v['boxes_off5_n150']}  {week[k]['source']}・ふだん {week[k]['usual']}%")
    b = T["backfill"]
    print("来週:", {k: b["week_next"][k] for k in ("n", "weeks", "auc", "hi60", "lo40", "base")})
    for r in b["week_next"]["boxes"]:
        print("   ", r)
    print("当日:", {k: b["day0"][k] for k in ("n", "auc", "hi60", "lo40", "base")})
    print("段:", b["stage"], "温度:", b["temp"])


if __name__ == "__main__":
    main(sys.argv[1])
