# -*- coding: utf-8 -*-
"""信用残・需給の検証（jukyu_events.py）の、足の異常の守りのテスト（2026-12-13）

1銘柄の終値が桁違い（yfinance の足の取り違え・分割の調整漏れ）でも、
全信用銘柄の平均・イベントの測定・区分の excess_univ_mean が壊れないこと。株価は作り物。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import jukyu_events as J   # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want}\n     実際={got}")


cal = [f"2026-01-{d:02d}" for d in range(1, 31)]
pub = cal[0]


def bars(open_, close_end, h=5):
    """起点（cal[1]）の始値 open_、h 日後（cal[1+h]）の終値 close_end、それ以外は 100"""
    b = {d: (100.0, 100.0, 1000.0) for d in cal}
    b[cal[1]] = (open_, 100.0, 1000.0)
    b[cal[1 + h]] = (100.0, close_end, 1000.0)
    return b


# 120銘柄: 119銘柄は +10%、1銘柄だけ終値が 1万倍（足の異常）
px = {f"{1000 + i}.T": bars(100.0, 110.0) for i in range(119)}
px["9999.T"] = bars(100.0, 1_000_000.0)
px[J.TOPIX_PROXY] = bars(100.0, 105.0)
codes = {t[:-2] for t in px if t != J.TOPIX_PROXY}

um = J.universe_mean_fn(px, cal, codes)
v = um(pub, 5)
eq(round(v, 6), 10.0, "異常な1銘柄を外すと、全銘柄の平均は +10%")
eq(list(um.dropped), [("9999.T", cal[1], cal[6])], "外した銘柄が記録される")

# 119銘柄では平均を出す（100件以上）。外した結果 100件未満なら None
small = {t: px[t] for t in list(px)[:99]} | {"9999.T": px["9999.T"], J.TOPIX_PROXY: px[J.TOPIX_PROXY]}
eq(J.universe_mean_fn(small, cal, {t[:-2] for t in small if t != J.TOPIX_PROXY})(pub, 5), None, "外して100件未満なら None")

# measure: 異常な足のイベントは落とし、drops に数える
drops = []
e_bad = {"q": "Q1", "g": "1倍未満", "c": "9999", "pub": pub}
eq(J.measure(e_bad, px, cal, {}, um, drops), None, "異常な足のイベントは None")
eq(len(drops), 1, "落とした件数が数えられる")
e_ok = {"q": "Q1", "g": "1倍未満", "c": "1000", "pub": pub}
m = J.measure(e_ok, px, cal, {}, um, drops)
eq((m["r5"], m["x5"], m["u5"]), (10.0, 5.0, 0.0), "まともなイベントは今までどおり")
eq(len(drops), 1, "まともなイベントは数えない")

# 境界: −95% ちょうど・+1000% ちょうどは残す。その外は外す。本物の急騰（+540%）は残す
eq((J.r_ok(-0.95), J.r_ok(10.0), J.r_ok(5.4), J.r_ok(-0.951), J.r_ok(10.01)), (True, True, True, False, False), "範囲の境界")

# guard_univ: 絶対値30pt超は None、それ以下は残す
st = {"questions": {"Q1": {"groups": {"a": {"all": {"h20": {"excess_univ_mean": -5168.6}, "h5": {"excess_univ_mean": 2.1}},
                                            "by_regime": {"X": {"h20": {"excess_univ_mean": 30.0}}}}}}}}
eq(J.guard_univ(st), 1, "壊れた値の個数")
g = st["questions"]["Q1"]["groups"]["a"]
eq((g["all"]["h20"]["excess_univ_mean"], g["all"]["h5"]["excess_univ_mean"],
    g["by_regime"]["X"]["h20"]["excess_univ_mean"]), (None, 2.1, 30.0), "壊れた値だけ None")

print("OK" if not NG else f"NG {NG}件")
sys.exit(1 if NG else 0)
