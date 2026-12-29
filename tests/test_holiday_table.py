# -*- coding: utf-8 -*-
"""休場日の表の試験（ネットにはつながない・2026-12-29）

  python -X utf8 tests/test_holiday_table.py

- cron-worker/src/holidays.js の年ごとの日付が、祝日法どおりの計算（jp_bizday）と一致する
- 2027年は JPX の公式の一覧（下の JPX_2027）とも一致する
- 翌年分が無いと11月から知らせる（healthcheck_content.ck_holiday_table）。10月までは黙る
"""
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import check_freshness as F         # noqa: E402
import healthcheck_content as H     # noqa: E402
import us_bizday                    # noqa: E402
from jp_bizday import holidays      # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want}\n     実際={got}")
    else:
        print(f"  ok {label}")


# https://www.jpx.co.jp/corporate/about-jpx/calendar/index.html （2026-12-29 に確認。土日も載っている）
JPX_2027 = ["2027-01-01", "2027-01-02", "2027-01-03", "2027-01-11", "2027-02-11", "2027-02-23",
            "2027-03-21", "2027-03-22", "2027-04-29", "2027-05-03", "2027-05-04", "2027-05-05",
            "2027-07-19", "2027-08-11", "2027-09-20", "2027-09-23", "2027-10-11", "2027-11-03",
            "2027-11-23", "2027-12-31"]
weekdays = lambda ds: sorted(d for d in ds if date.fromisoformat(d).weekday() < 5)   # noqa: E731

days, years = F._load_holidays()
eq(sorted(d.isoformat() for d in holidays(2027)), JPX_2027, "jp_bizday の2027年 = JPX の一覧")
eq(sorted(d for d in days if d.startswith("2027-")), weekdays(JPX_2027), "holidays.js の2027年 = JPX の一覧（平日だけ）")
for y in sorted(years):
    eq(sorted(d for d in days if d.startswith(f"{y}-")),
       weekdays(d.isoformat() for d in holidays(y)), f"holidays.js の{y}年 = 計算")

# ---- 足し忘れの知らせ（表が 2026・2027 の2年だけの状態にして確かめる）
ORIG = F._load_holidays, us_bizday.KNOWN_YEARS
two = {d for d in days if d[:4] in ("2026", "2027")}
F._load_holidays = lambda: (two, {2026, 2027})
us_bizday.KNOWN_YEARS = (2026, 2027)
os.environ.pop("HEALTHCHECK_MODE", None)
ck = lambda y, m, d: H.ck_holiday_table({}, H.Ctx(date(y, m, d)))   # noqa: E731
eq(ck(2026, 12, 29), None, "2026-12-29（火）: 2027年分があるので黙る")
eq(ck(2027, 10, 26), None, "2027-10-26（火）: 10月までは黙る")
msg = ck(2027, 11, 2)
eq("東証の2028年分が無い" in (msg or "") and "米国の2028年分が無い" in msg, True, "2027-11-02（火）: 知らせる")
eq(isinstance(msg, H.Warn), False, "夜の単独の点検では要対応")
eq(ck(2027, 11, 1) is not None and ck(2027, 11, 3) is None, True, "月・火だけ（知らせは週1回）")
eq("東証の2028年分が無い" in (ck(2028, 1, 4) or ""), True, "年が明けても無ければ続ける")
os.environ["HEALTHCHECK_MODE"] = "check"
eq(isinstance(ck(2027, 11, 2), H.Warn), True, "パイプラインの中では ⚠️ まで（失敗にしない）")
os.environ.pop("HEALTHCHECK_MODE")
F._load_holidays = lambda: (two - {"2027-01-11"}, {2026, 2027})
eq("2027-01-11" in (ck(2027, 6, 1) or ""), True, "書き漏れを見つける")
F._load_holidays, us_bizday.KNOWN_YEARS = ORIG

print("すべて合格" if not NG else f"{NG} 件不合格")
sys.exit(1 if NG else 0)
