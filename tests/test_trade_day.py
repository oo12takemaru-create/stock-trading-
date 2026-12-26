# -*- coding: utf-8 -*-
"""予兆レーダーの「その日」＝データのある最後の取引日（ledger2_detect.last_trade_day・2026-12-26）のテスト

python -X utf8 tests/test_trade_day.py
（本番の場所には何も書かない。合成の値は一時フォルダの中だけ）
"""
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ledger                       # noqa: E402
import ledger2                      # noqa: E402
import ledger2_detect as L          # noqa: E402
import pre_earnings as P            # noqa: E402
import yochou_events as E           # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want}\n     実際={got}")


def dump(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def world(tmp, prices, bars, ran, gauge=None):
    """prices=(取引日, 作った時刻)・bars=日足のある日・ran=台帳の記録が走った時刻"""
    tmp = Path(tempfile.mkdtemp(dir=tmp))
    dump(tmp / "docs" / "prices.json", {"trade_date": prices[0], "updated": prices[1], "items": {}})
    dump(tmp / "docs" / "gauge.json", {"total": 5, "history": gauge or []})
    for d in bars:
        f = tmp / "data" / "bars" / d[:4] / f"{d}.csv.gz"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"")
    dump(tmp / "led" / "types.json", {"updated": ran})
    return L.Sources(root=tmp), tmp / "led"


def day(w, now):
    return L.last_trade_day(w[0], w[1], datetime.fromisoformat(now + ":00+09:00"))


with tempfile.TemporaryDirectory() as T:
    fri = world(T, ("2026-12-25", "2026-12-25T18:35:08+09:00"), ["2026-12-24", "2026-12-25"], "2026-12-26T02:02:39+09:00")
    eq(day(fri, "2026-12-26T02:03"), "2026-12-25", "土曜の夜中")
    eq(day(fri, "2026-12-27T12:00"), "2026-12-25", "日曜")
    eq(day(fri, "2026-12-28T07:30"), "2026-12-25", "月曜の朝")
    eq(day(fri, "2026-12-28T19:40"), "2026-12-25", "月曜の引け後・月曜の株価がまだ無い → 前のまま")
    thu = world(T, ("2026-12-24", "2026-12-24T18:35:03+09:00"), ["2026-12-24"], "2026-12-24T19:41:00+09:00")
    eq(day(thu, "2026-12-25T02:02"), "2026-12-24", "平日の夜中")
    eq(day(thu, "2026-12-24T19:42"), "2026-12-24", "引け後")
    noon = world(T, ("2026-12-16", "2026-12-16T13:20:00+09:00"), ["2026-12-15"], "2026-12-16T13:43:00+09:00")
    eq(day(noon, "2026-12-16T13:44"), "2026-12-15", "場中（途中の株価がある）")
    eq(day(noon, "2026-12-16T19:42"), "2026-12-15", "引け後でも、株価が場中の版のまま → 前のまま")
    hol = world(T, ("2026-11-20", "2026-11-20T18:35:00+09:00"), ["2026-11-20"], "2026-11-23T12:00:00+09:00")
    eq(day(hol, "2026-11-23T20:00"), "2026-11-20", "祝日")
    norec = world(T, ("2026-12-25", "2026-12-25T18:35:08+09:00"), ["2026-12-24", "2026-12-25"], "2026-12-25T02:01:00+09:00")
    eq(day(norec, "2026-12-25T19:42"), "2026-12-24", "株価はあるが、台帳の記録がその日の引け後に走っていない → 0件と出さない")
    eq(day(world(T, ("", None), [], "2026-12-25T19:41:00+09:00"), "2026-12-25T19:42"), None, "データが無い")

    # ── 傾斜計: 営業日どうしで比べ、土曜の上昇は次の営業日に1回だけ
    g = [{"d": d, "lit": n, "judged": 5} for d, n in
         (("2026-12-25", 3), ("2026-12-26", 4), ("2026-12-28", 4), ("2026-12-29", 4))]
    s, _ = world(T, ("", None), [], "", g)
    eq([len(L.detect_gauge(d, s)) for d in ("2026-12-26", "2026-12-28", "2026-12-29")], [0, 1, 0], "傾斜計")
    r = {"event_type": "gauge_stage_up", "code": "MKT", "date": "2026-12-28"}
    eq(ledger2.recorded_on_holiday(r, {"20261226_MKT_gauge_stage_up"}), True, "土曜の行がもうある → 二重にしない")
    eq(ledger2.recorded_on_holiday(r, {"20261225_MKT_gauge_stage_up"}), False, "前の営業日の行は別の出来事")
    eq(L.detect_pre_earnings("2026-12-26", s), [], "決算の前は休業日に作らない")

    # ── 決算の前の件数: 休業日の行（前の営業日と同じ中身）は数えない
    led = Path(tempfile.mkdtemp(dir=T))
    (led / "events").mkdir()
    (led / "events" / "2026-12.jsonl").write_text("".join(json.dumps(
        {"event_id": f"{d}_1418", "date": d, "event_type": "pre_earnings_up_10", "origin": "live"}) + "\n"
        for d in ("2026-12-25", "2026-12-26")), encoding="utf-8")
    eq(P.record_summary(led)["windows"]["10"]["recorded"], 1, "決算の前の件数")


# ── events_today: 休業日の行・出来事の無い取引日
def ev(d, code, t):
    return {"date": d, "code": code, "event_type": t, "event_params": {}, "origin": "live"}


rows = [ev("2026-12-24", "7203", "volume_surge"), ev("2026-12-25", "7203", "volume_surge"),
        ev("2026-12-26", "MKT", "gauge_stage_up"), ev("2026-12-26", "1418", "pre_earnings_up_10")]
o = E.build(rows, "2026-12-25")
eq((o["prev"], o["date"], list(o["items"]), len(o["market"])), ("2026-12-24", "2026-12-25", ["7203"], 0), "金曜の分")
o = E.build(rows, "2026-12-28")
eq((o["prev"], o["date"], list(o["items"]), [x["d"] for x in o["market"]]),
   ("2026-12-25", "2026-12-28", ["7203"], ["2026-12-28"]), "月曜: 土曜の傾斜計は月曜の分・決算の前は出さない")
o = E.build(rows[:1], "2026-12-25")
eq((o["prev"], o["date"], o["items"]["7203"][0]["d"]), ("2026-12-24", "2026-12-25", "2026-12-24"), "出来事の無い取引日")

eq(ledger._after_close("2026-12-16T13:20:00+09:00", "2026-12-16"), False, "場中の値動き")
eq(ledger._after_close("2026-12-17T01:00:00+09:00", "2026-12-16"), True, "翌日の夜中に作った前日の値動き")

print("NG " + str(NG) if NG else "OK")
sys.exit(1 if NG else 0)
