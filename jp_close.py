# -*- coding: utf-8 -*-
"""大引け前の「今日の足」を、終値として使わない（2026-12-26）

■ 何が起きていたか
  取引時間中に yfinance の日足を取ると、最後の行は「今日」で、終値の欄には途中の株価が入っている。
  GitHub の定時は数時間〜半日遅れることがあり、夕方のはずの処理が翌日の取引時間中に走って、
  途中の株価を「その日の終値」として記録していた（2026-12-10・11・15・16）。
  一度書いたら直さない記録（台帳の採点など）では、誤った値がそのまま残る。

■ 使い方
  df = cut(yf.download(...))      # 今日の足が途中なら、その行だけ落とす
  - 日本の営業日の 15:45 より前だけ、今日（日本の日付）以降の行を落とす。それ以外は何もしない
  - 米国の指数は、日本の昼にはまだ「今日」の行が無いので影響しない
  - 落とした分は、次に大引け後に走ったときに入る（欠けるだけで、誤った値は残らない）
  日足（1日1行）だけに使う。5分足・月足には使わない。
"""
import sys
from datetime import datetime, time, timedelta, timezone

from jp_bizday import is_bizday

JST = timezone(timedelta(hours=9))
CLOSE = time(15, 45)            # 大引け 15:30 ＋余裕。ledger2_detect.CLOSE_HM・daily_bars.CLOSE_JST と同じ


def in_progress(now=None):
    """今日の足がまだ途中か（営業日の 0:00〜15:45）"""
    now = (now or datetime.now(JST)).astimezone(JST)
    return is_bizday(now.date()) and now.time() < CLOSE


def cut(df, now=None):
    """日足の DataFrame / Series から、途中の「今日」の行を落として返す"""
    now = (now or datetime.now(JST)).astimezone(JST)
    if df is None or not len(df) or not in_progress(now):
        return df
    keep = [x.date() < now.date() for x in df.index]
    if all(keep):
        return df
    print(f"  大引け前なので {now.date()} の途中の足を使わない", file=sys.stderr)
    return df[keep]
