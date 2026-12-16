# -*- coding: utf-8 -*-
"""相場フィルタのテスト。数字は作り物（実データ・通信は使わない）

なぜ要るか（2026-12-12）:
  「地合いが BEARISH/PANIC で、売りシグナル(20日安値ブレイク)が1本以上出ている回は
   新規買いを見送る」を本番でONにした。10年検証で最大DDが -37.7% → -18.7%。
  このフィルタは**買いシグナルを消す**ので、条件を取り違えると
  「出るはずのシグナルが黙って消える」か「止めるはずの日に出る」のどちらかになる。

  1. BEARISH/PANIC で本数1以上 → 全部見送り、見送った分は filtered に残る
  2. BEARISH/PANIC で本数0 → そのまま出す
  3. BULLISH/NEUTRAL は本数が何本でもそのまま出す
  4. 本数が取れない(None)・環境変数 MARKET_FILTER=off → そのまま出す
  5. scan() を通しても同じ（本数は買いの判定より前に全銘柄で数える）
  6. 報告文に、発動と見送った銘柄が出る
"""
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily_scanner_v2_8_0 as SCAN  # noqa: E402

NG = 0


def ok(cond, label):
    global NG
    if not cond:
        NG += 1
        print("  NG", label)


sig = [{"strategy": "BNF-LITE", "ticker": "1111.T", "name": "甲"},
       {"strategy": "BNF-LITE", "ticker": "2222.T", "name": "乙"}]

# 1〜4. 判定そのもの
for regime in ("BEARISH", "PANIC"):
    kept, skipped, active = SCAN.apply_market_filter(sig, regime, 1)
    ok(kept == [] and skipped == sig and active, f"{regime} 本数1: 見送りにならない")
    kept, skipped, active = SCAN.apply_market_filter(sig, regime, 37)
    ok(kept == [] and len(skipped) == 2 and active, f"{regime} 本数37: 見送りにならない")
    kept, skipped, active = SCAN.apply_market_filter(sig, regime, 0)
    ok(kept == sig and skipped == [] and not active, f"{regime} 本数0: 消えた")
    kept, skipped, active = SCAN.apply_market_filter(sig, regime, None)
    ok(kept == sig and not active, f"{regime} 本数なし(None): 消えた")
    kept, skipped, active = SCAN.apply_market_filter(sig, regime, 5, enabled=False)
    ok(kept == sig and not active, f"{regime} 停止中: 消えた")
    kept, skipped, active = SCAN.apply_market_filter([], regime, 3)
    ok(kept == [] and skipped == [] and active, f"{regime} 候補0件でも発動の印は立つ")
for regime in ("BULLISH", "NEUTRAL"):
    kept, skipped, active = SCAN.apply_market_filter(sig, regime, 50)
    ok(kept == sig and skipped == [] and not active, f"{regime} 本数50: 消えた")

# 環境変数の切り替え
for val, want in (("on", True), ("", True), ("off", False), ("OFF", False), ("0", False), ("false", False)):
    os.environ["MARKET_FILTER"] = val
    ok(SCAN.market_filter_enabled() is want, f"MARKET_FILTER={val!r}")
os.environ.pop("MARKET_FILTER", None)
ok(SCAN.market_filter_enabled() is True, "環境変数なしは ON")


# 5. scan() を通す（取得・判定は差し替え。数えるのは全銘柄、買い候補は一部）
def run_scan(regime, short_tickers, bnf_tickers, env=None):
    idx = pd.bdate_range("2024-01-01", periods=260)
    frame = pd.DataFrame({"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0,
                          "Volume": 1_000_000.0}, index=idx)
    saved = {k: getattr(SCAN, k) for k in
             ("STOCKS", "fetch_global_data", "detect_market_regime", "check_halt_conditions",
              "fetch_stock_data", "check_bnf_signal", "is_short_signal", "load_delisted_last_days",
              "check_momentum_signal", "check_minervini_signal")}
    cur = {"t": None}
    SCAN.STOCKS = {f"{n}.T": (f"銘柄{n}", "電機") for n in (1001, 1002, 1003, 1004, 1005)}
    SCAN.fetch_global_data = lambda *a, **k: {"^N225": frame, "^GSPC": frame, "^VIX": frame}
    SCAN.detect_market_regime = lambda g, d: (regime, "テスト")
    SCAN.check_halt_conditions = lambda g, d, **k: (False, "")
    SCAN.load_delisted_last_days = lambda: ({}, None)

    def fetch(t, *a, **k):
        cur["t"] = t
        return frame.copy()
    SCAN.fetch_stock_data = fetch
    SCAN.is_short_signal = lambda df, a=0.0, b=0.0: cur["t"] in short_tickers
    SCAN.check_bnf_signal = lambda df, sector, rg: (
        (True, {"entry": 1000.0, "stop": 950.0, "target": 1100.0, "hold_days": 10,
                "deviation": -12.0, "threshold": -10.0}) if cur["t"] in bnf_tickers else (False, {}))
    SCAN.check_momentum_signal = lambda df, **k: (False, {})
    SCAN.check_minervini_signal = lambda df: (False, {})
    if env is not None:
        os.environ["MARKET_FILTER"] = env
    try:
        return SCAN.scan(capital=1_000_000, risk_pct=1.0)
    finally:
        os.environ.pop("MARKET_FILTER", None)
        for k, v in saved.items():
            setattr(SCAN, k, v)


# 買い候補になった銘柄そのものが売りシグナルでも数える(買いの判定で continue する前に数える)
r = run_scan("BEARISH", {"1001.T"}, {"1001.T", "1003.T"})
ok(r["short_signals"] == 1, f"本数 {r['short_signals']} (期待1)")
ok(r["signals"] == [] and len(r["filtered_signals"]) == 2 and r["market_filter_active"],
   f"BEARISH 本数1: signals={len(r['signals'])} filtered={len(r['filtered_signals'])}")
ok({s["ticker"] for s in r["filtered_signals"]} == {"1001.T", "1003.T"}, "見送った銘柄が違う")

r = run_scan("BEARISH", set(), {"1001.T", "1003.T"})
ok(len(r["signals"]) == 2 and r["filtered_signals"] == [] and not r["market_filter_active"],
   "BEARISH 本数0: シグナルが消えた")

r = run_scan("PANIC", {"1004.T", "1005.T"}, {"1002.T"})
ok(r["short_signals"] == 2 and r["signals"] == [] and len(r["filtered_signals"]) == 1, "PANIC 本数2")

r = run_scan("NEUTRAL", {"1004.T", "1005.T"}, {"1002.T"})
ok(len(r["signals"]) == 1 and not r["market_filter_active"], "NEUTRAL: 本数があっても出す")

r = run_scan("BEARISH", {"1004.T"}, {"1002.T"}, env="off")
ok(len(r["signals"]) == 1 and not r["market_filter_active"] and r["market_filter_enabled"] is False,
   "MARKET_FILTER=off: 止まっていない")

# 6. 報告文
r = run_scan("BEARISH", {"1001.T"}, {"1001.T", "1003.T"})
md = SCAN.generate_markdown_report(r)
ok("相場フィルタ: **発動" in md and "銘柄1003(1003)" in md and "見送りました" in md, "報告文に発動と見送りが出ていない")
ok("買い指値" not in md, "見送った候補に発注の値が出ている")
r = run_scan("BEARISH", set(), {"1001.T"})
md = SCAN.generate_markdown_report(r)
ok("相場フィルタ: 発動なし" in md and "買い指値" in md, "発動なしの報告文")

print("NG" if NG else "OK", f"(不一致 {NG})")
sys.exit(1 if NG else 0)
