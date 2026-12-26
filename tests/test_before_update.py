# -*- coding: utf-8 -*-
"""18:00 のパイプラインの点検が「今日の更新前」を止まったと数えない（2026-12-25）

python -X utf8 tests/test_before_update.py
"""
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data_targets import JST, TARGETS, UPDATE_BY, before_update  # noqa: E402

P, T = "docs/prices.json", "docs/treasure.json"


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=JST)


def test_all():
    ok = lambda p, upd, now: before_update(p, date.fromisoformat(upd), at(now))  # noqa: E731
    # 12/25（金）18:19 の回: 前営業日（12/24）の分があれば合格
    assert ok(P, "2026-12-24", "2026-12-25 18:19")
    # 前営業日の分も無い＝本当に止まっている
    assert not ok(P, "2026-12-23", "2026-12-25 18:19")
    # 更新時刻を過ぎたら（21:00 の回・23:30 の回・日付をまたいだ深夜）猶予なし
    assert ok(P, "2026-12-24", "2026-12-25 19:09") and not ok(P, "2026-12-24", "2026-12-25 19:10")
    assert ok(T, "2026-12-24", "2026-12-25 19:14") and not ok(T, "2026-12-24", "2026-12-25 19:15")
    assert not ok(P, "2026-12-24", "2026-12-25 21:19")
    assert not ok(P, "2026-12-24", "2026-12-25 23:30")
    assert not ok(P, "2026-12-24", "2026-12-26 00:30")
    # 月曜は金曜の分、土曜は金曜の分が要る
    assert ok(P, "2026-12-18", "2026-12-21 18:19") and not ok(P, "2026-12-17", "2026-12-21 18:19")
    assert not ok(P, "2026-12-24", "2026-12-26 18:19")
    # 休場明け（年末年始をはさむ 1/4）は 12/30 の分で合格・12/29 は不合格
    assert ok(P, "2026-12-30", "2027-01-04 18:19") and not ok(P, "2026-12-29", "2027-01-04 18:19")
    # 一覧に無いものには猶予を付けない
    assert not ok("docs/radar.json", "2026-12-24", "2026-12-25 18:19")
    # 書き間違い（存在しないファイル名）を防ぐ
    assert set(UPDATE_BY) <= {p for p, _l, _t in TARGETS}


if __name__ == "__main__":
    test_all()
    print("OK")
