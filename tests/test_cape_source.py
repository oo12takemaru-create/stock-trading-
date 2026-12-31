# -*- coding: utf-8 -*-
"""傾斜計 CAPE の取得先の切り替えと、点検（healthcheck_content）の扱いのテスト（ネットにはつながない）

- 第1候補が落ちたら第2候補へ。全部落ちたら理由（HTTPの状態・例外の種類）を全部つなげる
- 値がありえない／件数が足りない候補は使わない
- 前回値で代用してよいのは「何月の値か」から45日まで（月次の値なので取得日ではなく asof で測る）
- 点検: CAPE の前回値の代用は45日までは ⚠️（2営業日続いても要対応にしない）、超えたら ❌ の候補。
  未判定は ❌ の候補。ほかの傾斜計の前回値の代用は今までどおり
"""
import sys
import urllib.error
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pandas as pd            # noqa: E402
import gauge_fetch as G        # noqa: E402
import healthcheck_content as H  # noqa: E402

NG = 0


def ok(cond, label):
    global NG
    if not cond:
        NG += 1
        print(f"  NG {label}")
    else:
        print(f"  ok {label}")


def series(last, n=24, end="2026-11-01"):
    idx = pd.date_range(end=end, periods=n, freq="MS")
    return pd.Series([30.0] * (n - 1) + [last], index=idx)


def boom(exc):
    def f():
        raise exc
    return f


ORIG = list(G.CAPE_SOURCES)

# ---- 1. 第1候補が落ちたら第2候補へ
G.CAPE_SOURCES[:] = [("A（第1）", boom(urllib.error.HTTPError("u", 503, "Service Unavailable", None, None))),
                     ("B（第2）", lambda: series(38.4))]
s, src, errs = G.cape_history()
ok(src == "B（第2）" and float(s.iloc[-1]) == 38.4, f"第2候補で取れる（{src}）")
ok(errs == ["A: HTTP 503 Service Unavailable"], f"第1候補の理由に HTTP の状態が入る {errs}")

# ---- 2. 全部落ちたら理由を全部つなげる・gauge_cape は未判定
G.CAPE_SOURCES[:] = [("A（第1）", boom(urllib.error.URLError(ConnectionRefusedError("refused")))),
                     ("B（第2）", boom(ValueError("ページ構造")))]
r = G.gauge_cape()
ok(r["on"] is None and "URLError（ConnectionRefusedError" in r["detail"] and "ValueError: ページ構造" in r["detail"],
   f"全部だめなら未判定・理由が両方入る: {r['detail']}")

# ---- 3. ありえない値・件数不足の候補は使わない
G.CAPE_SOURCES[:] = [("A（第1）", lambda: series(0.5)), ("B（第2）", lambda: series(40.0, n=5)),
                     ("C（第3）", lambda: series(37.0))]
s, src, errs = G.cape_history()
ok(src == "C（第3）" and len(errs) == 2, f"範囲外・件数不足を飛ばす {errs}")

# ---- 4. asof は「何月の値か」・detail に月が入る
G.CAPE_SOURCES[:] = [("A（第1）", lambda: series(38.3, end="2026-11-01"))]
r = G.gauge_cape()
ok(r["asof"] == "2026-11" and r["detail"].startswith("2026年11月の月次値") and r["on"] is True,
   f"asof={r['asof']} / {r['detail'][:20]}")
G.CAPE_SOURCES[:] = ORIG

# ---- 5. 前回値で代用（with_fallback）: CAPE は asof から45日まで
today = datetime.now(G.JST).date()
fail = G.fail("cape", 2, "割高（CAPE）", "25超", "", "テストの失敗")


def prev_cape(asof, fetched):
    G.PREV.clear()
    G.PREV["cape"] = {"key": "cape", "no": 2, "label": "割高（CAPE）", "on": True, "value": "38.3倍",
                      "asof": asof, "fetched_at": fetched, "detail": "x"}


m_recent = (today.replace(day=1) - timedelta(days=1)).replace(day=1)        # 先月の1日
prev_cape(m_recent.strftime("%Y-%m"), (today - timedelta(days=40)).isoformat())
out = G.with_fallback(dict(fail))
age = (today - m_recent).days
ok((out.get("stale") is True) == (age <= 45),
   f"先月の値（{age}日前）・取得は40日前 → 代用{'する' if age <= 45 else 'しない'}（取得日の30日では切らない）")
old_m = (today - timedelta(days=50)).replace(day=1)
prev_cape(old_m.strftime("%Y-%m"), (today - timedelta(days=3)).isoformat())
out = G.with_fallback(dict(fail))
ok(out.get("on") is None, f"{old_m:%Y-%m} の値（{(today - old_m).days}日前）は代用しない＝未判定")
prev_cape("2026-11-24", "2026-11-24")    # 旧形式（multpl の日付）も読める
ok(G.asof_date("2026-11-24") == date(2026, 11, 24) and G.asof_date("2026-12") == date(2026, 12, 1), "asof の2形式")
G.PREV.clear()


# ---- 6. 点検: CAPE の扱い
class C:
    def __init__(self, ref):
        self.ref = ref


def gz(cape, others_stale=False):
    gs = [dict(key="yield", label="逆イールド", on=False, stale=others_stale), cape]
    return {"gauges": gs, "unknown": sum(1 for x in gs if x.get("on") is None)}


ref = date(2026, 12, 8)
w = H.ck_gauge_cape(gz(dict(key="cape", on=True, stale=True, asof="2026-11-24")), C(ref))
ok(isinstance(w, H.Warn), f"今の状態（11/24 の値・14日前）は ⚠️ にとどめる: {w}")
w = H.ck_gauge_cape(gz(dict(key="cape", on=True, stale=True, asof="2026-11")), C(date(2026, 12, 16)))
ok(isinstance(w, H.Warn), f"2026-11 の値を 12/16（11/1 から45日）まで ⚠️: {w}")
f = H.ck_gauge_cape(gz(dict(key="cape", on=True, stale=True, asof="2026-11")), C(date(2026, 12, 17)))
ok(f is not None and not isinstance(f, H.Warn), f"46日で ❌ の候補: {f}")
f = H.ck_gauge_cape(gz(dict(key="cape", on=None, detail="取れない")), C(ref))
ok(f is not None and not isinstance(f, H.Warn), f"未判定は ❌ の候補: {f}")
ok(H.ck_gauge_cape(gz(dict(key="cape", on=True, asof="2026-12")), C(ref)) is None, "取れていれば何も言わない")
ok(H.ck_gauge_stale(gz(dict(key="cape", on=True, stale=True, asof="2026-11")), C(ref)) is None,
   "「前回値で代用」の点検は CAPE を数えない")
ok(H.ck_gauge_stale(gz(dict(key="cape", on=True), others_stale=True), C(ref)) is not None,
   "ほかの傾斜計の前回値の代用は今までどおり知らせる")

print("NG", NG)
sys.exit(1 if NG else 0)
