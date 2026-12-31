# -*- coding: utf-8 -*-
"""3軸スコアの大型イベントの表（ネットにはつながない・2026-12-29）

  python -X utf8 tests/test_score3_events.py

相場の暦（docs/event_score.json）から作った一覧が、それまでの手書きの表（2026-09〜12月）と
日付も名前も同じ＝採点の条件が変わっていないことを確かめる。
"""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import score3 as S   # noqa: E402

NG = 0


def ok(cond, label):
    global NG
    NG += not cond
    print(("  ok " if cond else "  NG ") + label)


new = S.schedule_events()
lo, hi = S.EVENTS[0][0], "2026-12-31"
ok(sorted(e for e in new if lo <= e[0] <= hi) == sorted(S.EVENTS), "2026年9〜12月は手書きの表と同じ")
d, diff = date(2026, 9, 1), []
while d <= date(2026, 12, 18):
    if sorted(S.upcoming(new, today=d)) != sorted(S.upcoming(S.EVENTS, today=d)):
        diff.append(d.isoformat())
    d += timedelta(days=1)
ok(not diff, f"2026-09-01〜12-18 のどの日も「5営業日以内」が同じ {diff[:3]}")
ok(S.upcoming(S.EVENTS, today=date(2027, 1, 4)) == [], "手書きの表だと 2027-01-04 は0件（直す前）")
ok(S.upcoming(new, today=date(2027, 1, 4)) == ["01/08 米雇用統計(12月分)"], "2027-01-04 は雇用統計が入る")
ok(S.schedule_events("no_such.json") is S.EVENTS, "読めなければ手書きの表")
print("すべて合格" if not NG else f"{NG} 件不合格")
sys.exit(1 if NG else 0)
