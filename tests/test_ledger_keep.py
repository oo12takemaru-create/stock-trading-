# -*- coding: utf-8 -*-
"""出した判定の控え（ai_days.py・crash_published.py）が、既にある日を上書きしないことのテスト（2026-12-07）。ネットにつながない
python -X utf8 tests/test_ledger_keep.py

  1. ai_days: 新しい日は書く・同じ日の2回目（号の出し直し）は書かない・公開前の日付や構えの無い号は書かない
  2. crash_published: 新しい取引日は足す・同じ取引日の2回目は最初の値のまま・段の日本語名は残さない
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai_days  # noqa: E402
import crash_published  # noqa: E402

NG = 0


def ok(cond, label):
    global NG
    if not cond:
        NG += 1
        print("  NG", label)


with tempfile.TemporaryDirectory() as td:
    d = Path(td) / "ai_days"
    e1 = {"date": "2026-12-08", "stance": "defense", "headline": "一つ目"}
    e2 = {"date": "2026-12-08", "stance": "attack", "headline": "出し直し"}
    ok(ai_days.write_day(e1, "ingest", days_dir=d) is True, "新しい日は書く")
    ok(ai_days.write_day(e2, "ingest", days_dir=d) is False, "同じ日の2回目は書かない")
    doc = json.loads((d / "2026-12-08.json").read_text(encoding="utf-8"))
    ok(doc["entry"]["headline"] == "一つ目", "最初の号が残る")
    ok(ai_days.write_day({"date": "2026-07-31", "stance": "attack"}, "ingest", days_dir=d) is False, "公開前の日は書かない")
    ok(ai_days.write_day({"date": "2026-12-09"}, "ingest", days_dir=d) is False, "構えの無い号は書かない")
    idx = ai_days.write_index(days_dir=d)
    ok(idx["n"] == 1 and idx["items"][0]["d"] == "2026-12-08", "index は残っている日だけ")

with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "crash_published.json"
    base = {"trade_date": "2026-12-08", "score": 5, "flag_total": 7, "stage": "段の名前", "stage_key": "warn",
            "prob": 16.0, "ratio": 1.9, "updated": "2026-12-08T16:00:00+09:00",
            "flags": [{"key": "a", "on": True}, {"key": "b", "on": False}]}
    ok(crash_published.append(base, p) is True, "新しい取引日は足す")
    ok(crash_published.append({**base, "score": 3, "stage_key": "calm"}, p) is False, "同じ取引日の2回目は足さない")
    ok(crash_published.append({**base, "trade_date": "2026-12-09", "score": 4, "stage_key": "calm"}, p) is True, "次の取引日は足す")
    doc = json.loads(p.read_text(encoding="utf-8"))
    it = doc["items"]
    ok([x["d"] for x in it] == ["2026-12-08", "2026-12-09"], "1取引日1行・日付順")
    ok(it[0]["s"] == 5 and it[0]["k"] == "warn" and it[0]["on"] == ["a"], "最初に出した値が残る")
    ok("段の名前" not in p.read_text(encoding="utf-8"), "段の日本語名は残さない")

print("OK (不一致 0)" if NG == 0 else f"NG {NG}件")
sys.exit(1 if NG else 0)
