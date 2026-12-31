# -*- coding: utf-8 -*-
"""株式分割の銘柄をそろえる（split_sync.py・2026-12-29）の試験。本番・外部には触れない。

    python precompute/tests/test_split_sync.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import split_sync as ss  # noqa: E402
import supabase_io  # noqa: E402
from test_split_adjust import FakeStore  # noqa: E402

asr = ss.asr
asr.log = lambda m: None
PASS = FAIL = 0
EX, TODAY = pd.Timestamp("2026-12-29"), "2026-12-29"
D1, D2 = "2026-12-25", "2026-12-28"


def check(ok, name):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(ok), FAIL + (not ok)
    print(("OK   " if ok else "NG   ") + name)


def row(t, d, c):
    return {"ticker": t, "date": d, "open": c, "high": c, "low": c, "close": c, "dev_25": 1.5}


def run(entry, rows, bars, yf_split, write=True, bdir=None, decisions=None):
    """1銘柄ぶんを偽の正本・偽の提供元で回す。bars … {日付: (分割だけ調整, 配当も調整)}"""
    store = FakeStore(rows)
    path = os.path.join(tempfile.mkdtemp(), "splits.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"upcoming": [entry] if entry else [], "recent": [], "by_code": {}}, f)
    bars = {pd.Timestamp(d): v for d, v in bars.items()}
    asr.yf_splits = lambda t: yf_split
    asr.yf_closes = lambda t, a, b, dividends=True: {d: v[1 if dividends else 0] for d, v in bars.items()}
    asr.check_decisions = decisions or (lambda *a, **k: (0, 0))
    ss.yf_bars = lambda t, a, b: bars
    supabase_io._request = store.request
    supabase_io.credentials = lambda: ("http://x", "k")
    res = ss.sync(["6305.T", "6856.T"], today=TODAY, write=write, path=path,
                  backup_dir=bdir or tempfile.mkdtemp(), log=lambda m: None)
    return res, store


def main():
    e3 = {"code": "6305", "ratio": 3, "ex": "2026-12-29"}
    rows3 = [row("6305.T", D1, 5265.0), row("6305.T", D2, 5259.0)]
    ok3 = {D1: (1755.0, 1755.0), D2: (1753.0, 1753.0), TODAY: (1773.5, 1773.5)}

    bdir = tempfile.mkdtemp()
    res, st = run(e3, rows3, ok3, {EX: 3.0}, bdir=bdir)
    check([r["state"] for r in res] == ["adjusted"], "公式の比と合えば直す")
    check(st.rows[("6305.T", D2)]["close"] == 1753.0 and st.rows[("6305.T", D2)]["dev_25"] == 1.5,
          "変えるのは値段の列だけ")
    path = os.path.join(bdir, os.listdir(bdir)[0])
    asr.rollback(path, 2, False)
    check(st.rows[("6305.T", D1)]["close"] == 5265.0 and st.rows[("6305.T", D1)]["dev_25"] == 1.5,
          "値段だけの控えから元に戻せる")

    res, st = run(e3, rows3, ok3, {EX: 3.0}, write=False)
    check(res[0]["state"] == "hold" and st.patches == 0, "--dry-run では書かない")
    res, st = run(e3, rows3, ok3, {EX: 2.0})
    check(res[0]["state"] == "hold" and st.patches == 0, "提供元の記録の比が公式と違えば、書かずに外す")
    res, st = run(e3, rows3, ok3, {})
    check(res[0]["state"] == "hold" and st.patches == 0, "提供元に記録が無ければ、書かずに外す")
    res, st = run(e3, rows3, {D1: ok3[D1], D2: ok3[D2]}, {EX: 3.0})
    check(res[0]["state"] == "hold" and st.patches == 0, "権利落ち日の値がまだ無ければ、書かずに外す")

    def changed(*a, **k):
        raise SystemExit("判断が一致しません")
    res, st = run(e3, rows3, ok3, {EX: 3.0}, decisions=changed)
    check(res[0]["state"] == "hold" and st.patches == 0, "判断が変わるなら、書かずに外す")

    done = [row("6305.T", D1, 1755.0), row("6305.T", D2, 1753.0), row("6305.T", TODAY, 1773.5)]
    res, st = run(e3, done, ok3, {EX: 3.0})
    check(res == [] and st.patches == 0, "翌日以降（調整済み）は何もしない")
    res, st = run(e3, done, {}, {EX: 3.0})
    check(res == [], "調整済みの銘柄は、提供元の値が一時的に取れなくても外さない")
    res, st = run(None, rows3, ok3, {EX: 3.0})
    check(res == [] and st.patches == 0, "公式の一覧に無ければ何もしない（見張りに任せる）")
    res, st = run(dict(e3, ex="2026-12-30"), rows3, ok3, {EX: 3.0})
    check(res == [], "権利落ち日の前は何もしない")

    # 6856.T の形: 配当が分割前の1株あたりのまま引かれている → 外す。直ったら（約3%）通る
    e5 = {"code": "6856", "ratio": 5, "ex": "2026-12-29"}
    rows5 = [row("6856.T", D1, 20550.0), row("6856.T", D2, 20425.0)]
    f = 1 - 640 / 4085
    bad5 = {D1: (4110.0, 4110 * f), D2: (4085.0, 4085 * f), TODAY: (4038.0, 4038.0)}
    res, st = run(e5, rows5, bad5, {EX: 5.0})
    check(res[0]["state"] == "hold" and "配当" in res[0]["why"] and st.patches == 0,
          "配当の調整がおかしければ、書かずに外す")
    f = 1 - 128 / 4085
    good5 = {D1: (4110.0, 4110 * f), D2: (4085.0, 4085 * f), TODAY: (4038.0, 4038.0)}
    res, st = run(e5, rows5, good5, {EX: 5.0})
    check(res[0]["state"] == "adjusted" and st.rows[("6856.T", D2)]["close"] == 4085.0,
          "提供元が直れば（配当ぶん約3%）自動で直す")

    # 知らせ
    p = os.path.join(tempfile.mkdtemp(), "a.txt")
    os.environ["SKIP_ALERT_FILE"] = p
    os.environ.pop("GITHUB_STEP_SUMMARY", None)
    held = [{"ticker": "6856.T", "ratio": 5.0, "ex_date": EX, "state": "hold", "why": "x"}]
    check(ss.report(held, lambda t: 3) == [] and not os.path.exists(p), "3営業日目はメールを出さない")
    ss.report(held, lambda t: 1)
    with open(p, encoding="utf-8") as fh:
        check("6856.T" in fh.read(), "1営業日目は知らせる")

    print("\n===== 成功 %d / 失敗 %d =====" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
