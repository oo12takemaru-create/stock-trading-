# -*- coding: utf-8 -*-
"""株式分割の銘柄を、正本（daily_metrics）に足す前にそろえる（2026-12-29）。

■ なぜ要るか
  分割があると提供元（yfinance）は過去の値を分割比で作り直す。正本には分割前の値が残っているので、
  見張り（update_metrics.check_incoming）が全銘柄ぶんの書き込みを止める。2026-11-19 の 6861.T と
  2026-12-29 の 6305.T・6856.T・9104.T で、1〜3銘柄のために公開数字がまるごと止まった。

■ 何をするか（対象は docs/splits.json＝TDnet・JPX に載っている分割で、権利落ち日を過ぎたものだけ）
  1. もうそろっている（権利落ち日以後の行が正本にあり、その前の行も調整済み）→ 何もしない
  2. 公式の比と yfinance の記録・値が合う → tools/adjust_split_rows.py の確認（公開の10年に触らない・
     1行ずつの比・判断の一致）をすべて通したときだけ、値段の4列を直す。先に控えを残す
  3. 1つでも合わない → その銘柄だけ今回は書かない（hold）。残りは進め、本人に知らせる。
     合うようになった回に 2 を通り、抜けた日も rows_to_write がまとめて埋める

  ★公式の一覧に無い食い違いは、ここでは扱わない★ 今までどおり check_incoming が全体を止める。
  ルールの条件・しきい値・公開の10年（〜END）には触らない。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import adjust_split_rows as asr  # noqa: E402

SPLITS_JSON = os.path.join(ROOT, "docs", "splits.json")
#: 権利落ち日の前の値が、配当の調整でこれ以上下がっていたら信じない。
#: 6856.T（2026-12-29）は期末配当640円（分割前の1株あたり）が、5分割した後の株価から
#: そのまま引かれ、過去の値が約16%低くなっていた（正しくは 640÷5=128円ぶん・約3%）
MAX_DIVIDEND_CUT = 0.05


def jst_today():
    return pd.Timestamp(dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date())


def official_splits(tickers, end, today, path=SPLITS_JSON):
    """{ticker: (比, 権利落ち日)}。END より後・今日までに権利落ちした分割のうち、銘柄ごとに最後の1件"""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    entries = [(str(r.get("code") or ""), r) for r in (doc.get("upcoming") or []) + (doc.get("recent") or [])]
    entries += [(code, r) for code, rs in (doc.get("by_code") or {}).items() for r in rs]
    out = {}
    want = set(tickers)
    for code, r in entries:
        t, ex, k = code + ".T", r.get("ex") or r.get("ex_est"), r.get("ratio")
        if t not in want or not ex or not k or float(k) == 1:
            continue
        ex = pd.Timestamp(ex)
        if pd.Timestamp(end) < ex <= pd.Timestamp(today) and (t not in out or ex > out[t][1]):
            out[t] = (float(k), ex)
    return out


def yf_bars(ticker, first, last):
    """{日付: (分割だけ調整した終値, 配当も調整した終値)}"""
    import yfinance as yf
    raw = yf.download(ticker, start=pd.Timestamp(first).date().isoformat(),
                      end=(pd.Timestamp(last) + pd.Timedelta(days=1)).date().isoformat(),
                      auto_adjust=False, progress=False, threads=False)
    if raw is None or len(raw) == 0:
        return {}
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    raw = raw.dropna(subset=["Close", "Adj Close"])
    idx = pd.DatetimeIndex(raw.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    return {d: (float(c), float(a)) for d, c, a in zip(idx.normalize(), raw["Close"], raw["Adj Close"])}


def dividend_cut(bars, ex_date):
    """権利落ち日をまたぐ配当の調整が、前日の値を何割下げているか"""
    before = [d for d in sorted(bars) if d < ex_date]
    after = [d for d in sorted(bars) if d >= ex_date]
    if not before or not after:
        return None
    b, a = bars[before[-1]], bars[after[0]]
    return 1 - (b[1] / b[0]) / (a[1] / a[0])


def _one(ticker, ratio, ex_date, today, backup_dir, write, log):
    """1銘柄。(状態, 説明) … 状態は ok（済み）/ adjusted（直した）/ hold（今回は書かない）"""
    rows = asr.read_rows(ticker, after=asr.fixed_end(), before=ex_date)
    if not rows:
        return "ok", "権利落ち日より前の行が正本に無い"
    later = asr.read_rows(ticker, since=ex_date)
    bars = yf_bars(ticker, rows[-1]["date"], today)
    if later:
        # 済んだ分割。提供元の一時的な不調で値が取れないだけの日に、外してしまわない
        todo, _, _ = asr.classify(rows[-1:], {d: v[0] for d, v in bars.items()}, ratio)
        if todo:
            return "hold", "権利落ち日以後の行があるのに、その前の行が調整されていません"
        return "ok", "調整済み"
    cut = dividend_cut(bars, ex_date)
    if cut is None:
        return "hold", "権利落ち日の前後の値を、提供元からまだ取れません"
    if cut >= MAX_DIVIDEND_CUT:
        return "hold", ("提供元が配当の調整で過去の値を %.1f%% 下げています"
                        "（分割前の1株あたりの配当を、分割後の株価から引いている疑い）" % (cut * 100))
    todo, _, _ = asr.plan(ticker, ratio, ex_date)
    if not todo:
        return "ok", "調整済み"
    if not write:
        return "hold", "直せます（%d 行）。--dry-run のため書いていません" % len(todo)
    asr.apply(ticker, ratio, ex_date, todo, len(todo), backup_dir, prices_only=True)
    return "adjusted", "権利落ち日より前の %d 行の値段を 1/%g にしました" % (len(todo), ratio)


def sync(tickers, today=None, write=True, backup_dir=None, path=SPLITS_JSON, log=print):
    """[{ticker, ratio, ex_date, state, why}, ...] を返す（何もしなくてよい銘柄は入れない）"""
    today = pd.Timestamp(today) if today is not None else jst_today()
    backup_dir = backup_dir or os.environ.get("SPLIT_BACKUP_DIR") or asr.DEFAULT_BACKUP_DIR
    out = []
    for t, (k, ex) in sorted(official_splits(tickers, asr.fixed_end(), today, path).items()):
        try:
            state, why = _one(t, k, ex, today, backup_dir, write, log)
        except (SystemExit, Exception) as e:  # 確認で止まった銘柄だけ外す（次の回にもう一度確かめる）
            state, why = "hold", str(e) or type(e).__name__
        log("  分割 %s（1株→%g株・権利落ち %s）: %s … %s" % (t, k, ex.date(), state, why))
        if state != "ok":
            out.append({"ticker": t, "ratio": k, "ex_date": ex, "state": state, "why": why})
    return out


def report(results, missed_of, log=print):
    """要約に毎回出し、知らせのメールは「直した回」と「外して1〜2営業日目・以後5営業日ごと」に出す"""
    if not results:
        return []
    lines, mail = [], []
    for r in results:
        head = "%s（1株→%g株・権利落ち %s）" % (r["ticker"], r["ratio"], r["ex_date"].date())
        if r["state"] == "adjusted":
            line = "%s: %s。公式の比・提供元の記録・値の3つが一致" % (head, r["why"])
            mail.append(line)
        else:
            n = missed_of(r["ticker"])
            line = "%s: この銘柄だけ新しい日を書いていません（%d 営業日）。理由: %s" % (head, n, r["why"])
            if n <= 2 or n % 5 == 0:
                mail.append(line)
        lines.append(line)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## 株式分割の銘柄\n\n" + "".join("- %s\n" % x for x in lines) + "\n")
    path = os.environ.get("SKIP_ALERT_FILE")
    if mail and path:
        first = not os.path.exists(path)
        with open(path, "a", encoding="utf-8") as f:
            if first:
                f.write("[ルールトレード] 前計算：株式分割の銘柄の知らせ\n")
            f.write("\n株式分割の銘柄（ほかの銘柄は通常どおり更新。公開の10年の数字には影響しません）:\n\n"
                    + "".join("  ・%s\n" % x for x in mail)
                    + "\n外した銘柄は毎回確かめ直し、値が合った回に抜けた日もまとめて書きます。\n")
    return mail
