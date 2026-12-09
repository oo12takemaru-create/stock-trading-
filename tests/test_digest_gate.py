# -*- coding: utf-8 -*-
"""朝の逆指値ダイジェスト(morning-digest.yml)の「送る/送らない」の表

起動は2経路:
  ・本筋: Worker の 07:15 workflow_dispatch → --force
  ・安全網: GitHub の schedule → --schedule-gate
GitHub の schedule は前日の回が翌朝 03:03 / 07:01 に動き、dispatch より先に送って
二重送信になっていた(2026-12-03・12-04 JST)。安全網の回は
「休場日・07:40 より前・本日送信済み」なら送らないことを、時刻を差し込んで確かめる。

前半は判定関数(digest_gate)の表、後半は run_digest に時刻と stops.json を差し込み、
送らない回は保有の読み込み(=計算・送信)の手前で止まり、送る回はそこまで進むことを確かめる。
メールは送らない(送る回は load_trades_json の差し替えで止める)。
"""
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import realtime_notifier as rn   # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want}\n     実際={got}")
    else:
        print(f"  ok {label} → {'送る' if got else '送らない'}")


# 2026-12-07(月)は営業日、2026-12-05(土)は休場
MON = datetime(2026, 12, 7, 0, 0)
SAT = datetime(2026, 12, 5, 0, 0)


def at(base, hh, mm):
    return base.replace(hour=hh, minute=mm)


# (ラベル, 時刻, 本日送信済みか, 起動方法) → 送るか
#   起動方法: dispatch = workflow の --force / schedule = --schedule-gate
CASES = [
    ("07:15 dispatch(Worker・本日未送信)",       at(MON, 7, 15), False, "dispatch", True),
    ("03:00 schedule(前日の回が遅れて動いた)",   at(MON, 3, 0),  False, "schedule", False),
    ("07:50 schedule(本日未送信=dispatch 来ず)", at(MON, 7, 50), False, "schedule", True),
    ("07:50 schedule(本日送信済み)",             at(MON, 7, 50), True,  "schedule", False),
    ("土曜 07:50 schedule(休場日)",              at(SAT, 7, 50), False, "schedule", False),
]

print("■ digest_gate の表")
for label, now, sent, how, want in CASES:
    send, reason = rn.digest_gate(now, sent, force=(how == "dispatch"),
                                  schedule_gate=(how == "schedule"))
    eq(send, want, f"{label}  [{reason}]")

# 境界と、今までどおりの経路
print("■ 境界・従来の経路")
eq(rn.digest_gate(at(MON, 7, 39), False, schedule_gate=True)[0], False, "07:39 schedule は送らない")
eq(rn.digest_gate(at(MON, 7, 40), False, schedule_gate=True)[0], True, "07:40 schedule(未送信)は送る")
eq(rn.digest_gate(at(MON, 7, 1), False, schedule_gate=True)[0], False, "07:01 schedule(12/04 の実例)は送らない")
eq(rn.digest_gate(at(MON, 7, 15), True, force=True)[0], True, "dispatch は送信済みでも送る(--force は従来どおり)")
eq(rn.digest_gate(at(MON, 7, 50), True, force=True, schedule_gate=True)[0], False,
   "schedule 回は --force が混ざっても同日ガードを外さない")
eq(rn.digest_gate(at(MON, 9, 0), True)[0], False, "手元の手動実行(フラグなし)は従来どおり同日ガード")
eq(rn.digest_gate(at(MON, 9, 0), False)[0], True, "手元の手動実行(未送信)は送る")
eq(rn.digest_gate(datetime(2026, 12, 31, 8, 0), False, schedule_gate=True)[0], False,
   "大晦日(休場)の schedule は送らない")


# ── run_digest に差し込んで、計算・送信の手前で止まるかを見る ──
class Proceeded(Exception):
    """判定を通って保有の読み込みに進んだ印(ここで止めるので計算も送信もしない)"""


def _stop(*a, **k):
    raise Proceeded()


rn.load_trades_json = _stop
rn.notify_all = lambda *a, **k: (_ for _ in ()).throw(AssertionError("送信してはいけない"))

print("■ run_digest に時刻と stops.json を差し込む")
with tempfile.TemporaryDirectory() as td:
    for label, now, sent, how, want in CASES:
        stops = os.path.join(td, "stops.json")
        if os.path.exists(stops):
            os.remove(stops)
        if sent:
            with open(stops, "w", encoding="utf-8") as f:
                json.dump({"updated": now.replace(hour=7, minute=17).isoformat(timespec="seconds"),
                           "stops": {}}, f)
        else:
            # 前日の stops.json(送信済み扱いにならない)
            with open(stops, "w", encoding="utf-8") as f:
                json.dump({"updated": "2026-12-04T07:17:00", "stops": {}}, f)
        try:
            rn.run_digest(trades_path=os.path.join(td, "trades.json"), stops_path=stops,
                          force=(how == "dispatch"), schedule_gate=(how == "schedule"),
                          watchlist=False, gate_now=now)
            went = False
        except Proceeded:
            went = True
        eq(went, want, f"run_digest {label}")

print(f"{'NG ' + str(NG) + '件' if NG else '全て一致 ✓'}")
sys.exit(1 if NG else 0)
