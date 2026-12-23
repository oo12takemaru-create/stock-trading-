# -*- coding: utf-8 -*-
"""ザラ場メールの「点灯が続く間に1回だけ」と、記録の時刻(日本時間)のテスト。作り物のデータ・通信なし

なぜ要るか（2026-12-23）:
  KLab(3656) が 12/22 の夕方の回で初めて点いたのに、メールが一度も出なかった。
  朝昼夕の回は Issue しか出さないのに、翌朝のザラ場の回が「継続だから知らせない」としていたため。
  同じ日の昼の回が先に見つけた銘柄も「記録済み」とみなされ、メールが出なかった。
  あわせて朝昼夕の回の時刻が UTC で記録され、9時間・日付・朝昼夕がずれていた。
"""
import csv
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily_scanner_v2_8_0 as SCAN  # noqa: E402
import realtime_notifier as RT       # noqa: E402
import signal_logger as SL           # noqa: E402

NG = 0


def ok(cond, label):
    global NG
    if not cond:
        NG += 1
        print("  NG", label)


T = date.today()
D = [(T - timedelta(days=i)).isoformat() for i in range(5)]   # D[0]=今日, D[1]=前の営業日 …


def run(rows, times=1):
    """ログ rows の状態でザラ場の回を times 回まわし、[(件名, 本文)] と最後のログを返す"""
    fd, path = tempfile.mkstemp(suffix=".csv")
    os.close(fd)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SL.PUBLIC_FIELDS)
        w.writeheader()
        # どの日もスキャンはしている（シグナル無しの行が必ず残る）
        for d in D[1:]:
            w.writerow({"scan_date": d, "scan_slot": "夕", "strategy": "(no signal)",
                        "signal_id": d + "_SCAN_RECORD"})
        for d, slot in rows:
            w.writerow({"scan_date": d, "scan_slot": slot, "strategy": "BNF-LITE",
                        "ticker": "1111.T", "signal_id": f"{d}_1111.T_BNF-LITE_{slot}"})
    sent = []
    keep = SCAN.scan, RT.notify_all
    SCAN.scan = lambda **k: {
        "timestamp": D[0] + "T09:01:00", "regime": "NEUTRAL", "signals": [{
            "strategy": "BNF-LITE", "ticker": "1111.T", "name": "甲", "sector": "x",
            "entry_price": 100.0, "stop_price": 95.0, "target_price": 110.0, "shares": 100,
            "cost": 10000, "hold_days": 14, "info": "i"}]}
    RT.notify_all = lambda s, b: sent.append((s, b)) or True
    try:
        for _ in range(times):
            RT.run_once(1_000_000, 1.0, force=True, log_csv=path)
    finally:
        SCAN.scan, RT.notify_all = keep
    n = sum(1 for r in RT._signal_rows(path) if r["scan_date"] == D[0] and r["scan_slot"] == RT.ZARABA_SLOT)
    os.remove(path)
    return sent, n


sent, n = run([], times=3)
ok(len(sent) == 1 and n == 1, "今日初めて点いた: 1回だけ知らせて1行記録")
ok(sent and "メールは今回が初めて" not in sent[0][1], "今日初めて点いた: 注意書きは出さない")

sent, n = run([(D[1], "夕")], times=3)
ok(len(sent) == 1 and n == 1, "前日の夕の回で初めて点いた(KLab): 翌朝1回だけ知らせる")
ok(sent and "2日目" in sent[0][1] and "メールは今回が初めて" in sent[0][1], "前日の夕に点いた: 2日目と書く")

sent, _ = run([(D[1], "夕"), (D[0], "朝")])
ok(len(sent) == 1, "前日の夕＋今朝の回にもある: 知らせる")
sent, _ = run([(D[0], "朝")])
ok(len(sent) == 1, "今朝の回が先に見つけた: 知らせる")
sent, _ = run([(D[0], "昼")])
ok(len(sent) == 1, "昼の回が先に見つけた: 知らせる")

sent, n = run([(D[1], "ザラ場")])
ok(sent == [] and n == 1, "前日のザラ場で知らせ済み: 記録だけして知らせない")
sent, _ = run([(D[2], "ザラ場"), (D[1], "夕")])
ok(sent == [], "2日前のザラ場で知らせ済み・続いている: 知らせない")
sent, _ = run([(D[3], "ザラ場"), (D[1], "夕")])
ok(len(sent) == 1, "前に知らせたが途切れて点き直した: 知らせる")

# 時刻は、動かす場所の時計に関係なく日本時間
jst = datetime.now(timezone(timedelta(hours=9))).replace(tzinfo=None)
ok(abs((SCAN.jst_now() - jst).total_seconds()) < 5 and SCAN.jst_now().tzinfo is None, "jst_now が日本時間でない")
keep = SCAN.fetch_global_data, SCAN.jst_now
SCAN.fetch_global_data = lambda *a, **k: {}
SCAN.jst_now = lambda: datetime(2026, 12, 23, 8, 1, 36)
r = SCAN.scan()
SCAN.fetch_global_data, SCAN.jst_now = keep
ok(r["timestamp"] == "2026-12-23T08:01:36", "scan の時刻が jst_now でない")
for hhmm, want in (("08:01", "朝"), ("12:01", "昼"), ("18:01", "夕")):
    ok(SL.determine_slot(f"2026-12-23T{hhmm}:00") == want, f"{hhmm} の回が {want} でない")

print("メール1回・日本時間:", "全て一致" if NG == 0 else f"{NG}件ずれ")
sys.exit(1 if NG else 0)
