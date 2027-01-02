# -*- coding: utf-8 -*-
"""大引け前の「今日の足」を終値として使わない（jp_close.py・2026-12-26）のテスト

python -X utf8 tests/test_jp_close.py
（通信しない。本番の場所には何も書かない。値は合成）
"""
import json
import re
import sys
import tempfile
import types
from datetime import date, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import jp_close as J                 # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want}\n     実際={got}")


def at(s):
    return datetime.fromisoformat(s + ":00+09:00")


DAYS = ["2026-12-14", "2026-12-15", "2026-12-16"]
DF = pd.DataFrame({"Open": [100.0, 101.0, 102.0], "Close": [101.0, 102.0, 999.0], "Volume": [1, 1, 1]},
                  index=pd.to_datetime(DAYS))
last = lambda x: x.index[-1].date().isoformat()      # noqa: E731

# 1) 境目
eq(last(J.cut(DF, at("2026-12-16T13:43"))), "2026-12-15", "場中 → 今日を落とす")
eq(last(J.cut(DF, at("2026-12-16T15:44"))), "2026-12-15", "15:44 → 落とす")
eq(last(J.cut(DF, at("2026-12-16T15:45"))), "2026-12-16", "15:45 → 使う")
eq(last(J.cut(DF, at("2026-12-17T02:00"))), "2026-12-16", "夜中 → 前の日は使う")
eq(last(J.cut(DF, at("2026-12-20T12:00"))), "2026-12-16", "日曜 → 何もしない")
eq(last(J.cut(DF["Close"], at("2026-12-16T13:43"))), "2026-12-15", "Series でも同じ")
eq(last(J.cut(DF.tz_localize("Asia/Tokyo"), at("2026-12-16T13:43"))), "2026-12-15", "時差つきの日付でも同じ")
eq(J.cut(None, at("2026-12-16T13:43")), None, "None はそのまま")
eq(len(J.cut(DF.iloc[:0], at("2026-12-16T13:43"))), 0, "空はそのまま")

# 2) 境は台帳・日足の側と同じ
import daily_bars                    # noqa: E402
import ledger2_detect as L           # noqa: E402
eq(J.CLOSE.strftime("%H:%M"), L.CLOSE_HM, "台帳 v2 と同じ境")
eq(J.CLOSE, daily_bars.CLOSE_JST, "daily_bars と同じ境")


# 3) 台帳の採点: 場中に走っても、今日を終点にする窓を埋めない。引け後は埋まる
class Clock(datetime):
    NOW = None

    @classmethod
    def now(cls, tz=None):
        return cls.NOW.astimezone(tz) if tz else cls.NOW


def with_yf(df, now, fn):
    old, oldc = sys.modules.get("yfinance"), J.datetime
    sys.modules["yfinance"] = types.SimpleNamespace(download=lambda *a, **k: df)
    Clock.NOW = at(now)
    J.datetime = Clock
    try:
        return fn()
    finally:
        J.datetime = oldc
        if old is None:
            sys.modules.pop("yfinance")
        else:
            sys.modules["yfinance"] = old


import ledger_score as S             # noqa: E402
import kessan_react_hist as K        # noqa: E402
for m in (S, K):
    m.time = types.SimpleNamespace(sleep=lambda *_: None)
bd = pd.to_datetime(["2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16"])
BARS = pd.DataFrame({"Open": [100.0] * 7, "Close": [100.0] * 6 + [90.0], "Volume": [1000] * 7}, index=bd)


def score(now):
    r = {"code": "7203", "date": "2026-12-08", "r5": None, "r20": None, "r60": None, "final": False}
    S.score_row(r, with_yf(BARS, now, lambda: S.fetch({"7203"}, "2026-12-01")), date(2026, 12, 16))
    return r["r5"]


eq(score("2026-12-16T13:43"), None, "台帳の採点: 場中は5日後を埋めない")
eq(score("2026-12-16T19:41"), -10.0, "台帳の採点: 引け後は埋まる")


def react(now):
    e = {"date": "2026-12-15", "timing": "引け後", "chg": None, "r5": None, "r20": None}
    K.fill(e, with_yf(BARS, now, lambda: K.fetch({"7203"}, "2026-12-01"))["7203.T"], date(2026, 12, 16))
    return e.get("chg")


eq(react("2026-12-16T10:00"), None, "決算反応: 場中は翌日の反応を埋めない")
eq(react("2026-12-16T19:00"), -10.0, "決算反応: 引け後は埋まる")

# 4) 宝探し: 大引け前の prices.json では、その日を確定しない
import treasure_daily as T           # noqa: E402
with tempfile.TemporaryDirectory() as tmp:
    T.DOCS = Path(tmp)
    T.HIST, T.OUT = T.DOCS / "treasure_hist", T.DOCS / "treasure.json"
    T.build = lambda td: {"date": td, "counts": {"quiet": 1, "contra": 1, "overlap": 0}, "card": None}
    T.track = lambda hist: {}
    argv, sys.argv = sys.argv, ["treasure_daily.py"]
    for up, want in (("2026-12-16T13:20:00+09:00", False), ("2026-12-16T18:35:00+09:00", True)):
        (T.DOCS / "prices.json").write_text(json.dumps(
            {"trade_date": "2026-12-16", "updated": up, "items": {"7203": {"p": 1}}}), encoding="utf-8")
        eq(T.main(), 0, f"宝探し {up} は失敗にしない")
        eq((T.HIST / "2026-12-16.json").exists(), want, f"宝探し {up}")
    sys.argv = argv

# 5) 日足を取る場所に抜けが無い（新しく足したときに気づけるように）
# 別の守りを持つもの・途中の値でよいもの・検証用の一度きりのもの
OWN_GUARD = {"jp_close.py", "board_score.py", "wave.py", "n225_coef.py", "zairyo_build.py", "ledger2_score.py", "world_fetch.py",
             "market_board.py", "market_board_1d.py", "ai_today_result.py", "daily_bars.py", "hm_light.py",
             "asa_market.py"}
LIVE_OK = {"heatmap_fetch.py", "heatmap_us.py", "yf_latest.py", "world_stats.py", "realtime_notifier.py", "pxm_hist.py",
           "ai_analysis.py", "ai_morning_extra.py"}      # 朝刊の材料（朝に作る・今日より前だけを使う／先物は今の値）
ONCE = {"ledger2_backfill.py", "bars_backfill.py", "yochou_px5y.py", "cot_score.py", "tenbagger_rank.py",
        "tenbagger_universe_refresh.py", "thermo_inputs_check.py", "energy_backtest.py", "shares_now.py",
        "asakan_next_tables.py", "ticker_verifier_ai.py", "kessan_ato_seed.py", "quiz_pool.py"}
for f in sorted(ROOT.glob("*.py")):
    if f.name in OWN_GUARD | LIVE_OK | ONCE or re.match(r"(daily_scanner|integrated_backtest)_v", f.name):
        continue
    src = f.read_text(encoding="utf-8")
    if re.search(r"^[^#\n]*yf\.(download\(|Ticker\([^)]*\)\.history)", src, re.M) and "from jp_close import cut" not in src:
        eq(f.name, "cut() を通す", "日足をそのまま使っている")

print("OK" if not NG else f"NG {NG}件")
sys.exit(1 if NG else 0)
