# -*- coding: utf-8 -*-
"""今後の日程（event_score.py の build_schedule）の答え合わせ

公式の日程（BLS・Fed・日銀・JPX）と、日本時間への直し方（米国の夏時間・FOMCの翌日）を
実物の日付で確かめる。日程の正は event_dates.json の1か所（積上⑥ 2026-10-08）。
使い方: python -X utf8 tests/test_event_schedule.py
"""
import json
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import event_score as E  # noqa: E402

tbl = json.loads((HERE / "event_dates.json").read_text(encoding="utf-8"))
sc = E.build_schedule(tbl, date(2026, 10, 8))
by = {(e["d"], e["k"]): e for e in sc}

CASES = [
    # (JSTの日付, 種別, 時刻の表示, タイトルに含む)
    ("2026-10-14", "cpi", "21:30", "9月分"),          # BLS cpi.htm Oct. 14, 2026（夏時間）
    ("2026-11-06", "payroll", "22:30", "10月分"),     # BLS empsit.htm Nov. 06, 2026（冬時間に切り替わった後）
    ("2026-10-29", "fomc", "午前3:00", "10/27-28"),   # Fed 10/27-28 → 日本時間 10/29 3:00
    ("2026-12-10", "fomc", "午前4:00", "12/8-9"),     # 冬時間は 4:00
    ("2026-10-30", "boj", "昼ごろ", "10/29-30"),      # 日銀 index.htm
    ("2027-01-22", "boj", "昼ごろ", "1/21-22"),
    ("2026-10-09", "sq_minor", "寄付", "10月限"),     # 第2金曜
    ("2026-12-11", "sq", "寄付", "12月限"),
    ("2027-03-29", "kenri", "大引け", "3月末"),       # 3/31(水)の2営業日前（3/22 は春分の振替休日）
    ("2027-03-30", "kenri_ex", "寄付", "3月末"),
    ("2026-10-30", "topix", "大引け", "100%"),
]

ng = 0
for d, k, tm, frag in CASES:
    e = by.get((d, k))
    ok = bool(e) and e["time"] == tm and frag in e["t"]
    ng += not ok
    print(("OK " if ok else "NG ") + f"{d} {k}: {e and (e['t'], e['time'])}")

# 権利日は 3・6・9・12月末（2026-12-13 に 6月末・12月末を足した）。サイト側 gen_events.py（gen_haito.kenri_last）と
# 同じ日付であることを 2026-12〜2027-12 で確かめた値。年末は 12/31 が休場＝大納会 12/30 が最終営業日
sc2 = E.build_schedule(tbl, date(2026, 12, 13))
by2 = {(e["d"], e["k"]): e for e in sc2}
KENRI = [
    # (権利付き最終日, 権利落ち日, 月)
    ("2026-12-28", "2026-12-29", 12),   # 12/30(水)大納会の2営業日前。12/31 は休場
    ("2027-03-29", "2027-03-30", 3),    # 3/31(水)の2営業日前（既存の3月末は変わらない）
    ("2027-06-28", "2027-06-29", 6),    # 6/30(水)の2営業日前
    ("2027-09-28", "2027-09-29", 9),    # 9/30(木)の2営業日前（既存の9月末は変わらない）
    ("2027-12-28", "2027-12-29", 12),   # 12/30(木)大納会の2営業日前
    ("2025-12-26", "2025-12-29", 12),   # 12/30(火)大納会の2営業日前は金曜、落ち日は週明けの月曜
]
for k, ex, m in KENRI:
    a, b = by2.get((k, "kenri")), by2.get((ex, "kenri_ex"))
    ok = (bool(a) and a["t"] == f"権利付き最終日（{m}月末）" and a["time"] == "大引け" and a["iso"] == f"{k}T15:30:00+09:00"
          and bool(b) and b["t"] == f"権利落ち日（{m}月末）" and b["time"] == "寄付" and b["iso"] == f"{ex}T09:00:00+09:00")
    ng += not ok
    print(("OK " if ok else "NG ") + f"権利日 {m}月末: {k} / {ex}")
# 毎月の権利日（1・2・4・5・7・8・10・11月）は予定表に載せない。1年に権利付き最終日・権利落ち日が4回ずつ
for y in ("2026", "2027"):
    ks = [e["t"] for e in sc2 if e["k"] == "kenri" and e["d"][:4] == y]
    xs = [e["t"] for e in sc2 if e["k"] == "kenri_ex" and e["d"][:4] == y]
    ok = (sorted(ks) == sorted(f"権利付き最終日（{m}月末）" for m in (3, 6, 9, 12))
          and sorted(xs) == sorted(f"権利落ち日（{m}月末）" for m in (3, 6, 9, 12)))
    ng += not ok
    print(("OK " if ok else "NG ") + f"権利日の回数 {y}年: {len(ks)} / {len(xs)}")

# --schedule-only: 予定表だけを作り直し、ほかの項目（events・updated など）は触らない。2回目は書かない
import tempfile  # noqa: E402
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "event_score.json"
    old = [e for e in sc2 if not (e["k"] in ("kenri", "kenri_ex") and ("6月末" in e["t"] or "12月末" in e["t"]))]
    base = {"updated": "2026-12-02T15:53:34+00:00", "events": {"kenri": {"n_used": 1}}, "schedule": old,
            "horizon": E.build_horizon(tbl)}
    p.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    w1 = E.schedule_only(date(2026, 12, 13), p)
    got = json.loads(p.read_text(encoding="utf-8"))
    w2 = E.schedule_only(date(2026, 12, 13), p)
    ok = (w1 and not w2 and got["updated"] == base["updated"] and got["events"] == base["events"]
          and got["schedule"] == sc2 and all(e in got["schedule"] for e in old))
    ng += not ok
    print(("OK " if ok else "NG ") + f"--schedule-only: 足した {len(got['schedule']) - len(old)} 件・ほかの項目はそのまま")

hz = E.build_horizon(tbl)
print("horizon:", hz)
ng += not all(k in hz for k in ("boj", "fomc", "cpi", "payroll"))
sys.exit(1 if ng else 0)
