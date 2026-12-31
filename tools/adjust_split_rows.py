# -*- coding: utf-8 -*-
"""株式分割（・併合）のあと、正本（daily_metrics）に残っている「分割前の値の行」を調整し直す道具。

■ なぜ要るか（2026-12-01）
  提供元（yfinance）は、分割があると過去の値を分割比で遡って作り直す。
  正本には分割前の値のまま行が入っているので、次の日次の前計算で
  「保存済みの値と今回取った値が大きく食い違う」と見張り（update_metrics.check_incoming）が止める。
  実例: 6861.T（キーエンス）1株→5株・権利落ち 2026-11-19。保存済み 73,610円 / 今回 14,722円（比 0.2000）。
  11/19 から毎日止まり、公開数字の asof が 11/18 で止まった。
  見張りは緩めない。正本の側を、人が確かめてから分割比で直す。

■ 何を直すか
  指定した銘柄の、**固定した検証期間の末（portfolio_run.END）より後、権利落ち日より前**の行だけ。
    open / high / low / close … ÷ 分割比（1株→k株なら ÷k。併合 5株→1株は --ratio 0.2 で ×5）
    それ以外の列 … 変えない。比率の列（乖離率・高値比・出来高倍率・ret_*・bb_pos など）と
      turnover_25（終値×出来高。出来高は ×k になる）は、分割比で値段を割っても同じ値になる。
      作り直す必要が無いことは precompute/tests/test_split_adjust.py が
      metrics.compute_stock_metrics で確かめている（新しい列が足されたら、そこで落ちる）。
      ★新しく取った値から作り直さないのは、その間の配当の調整（6861.T は 9/17 の配当で 0.07% 前後）
        まで混ざり、境目の判定が分割と関係なく動きうるから。
  END 以前（公開している10年の材料）には触らない。触ると株数の切り捨て（int）が変わり、
  判断は同じでも公開の損益（円）が動く（6861.T で実際に確かめた）。

■ 直す前に確かめること（1つでも外れたら何もしないで止まる）
  1. yfinance の splits に、--ex-date の近く（±4日）で同じ比の分割の記録がある
  2. 権利落ち日が END より後。対象の行はすべて END より後・権利落ち日より前（assert）
  3. 権利落ち日以後の行が正本にまだ無い
  4. 1行ずつ、今回取った値 / 保存済みの値 が 1/分割比 に合う（±3%。配当の調整ぶんは許す）。
     もう直してある行（比がほぼ 1）は飛ばす（途中で止まったあとの再実行で二重に割らない）。
     どちらでもない行があれば止める
  5. ★判断の一致★ 規定値ルールをこの銘柄で回したトレード（約定日・決済日・ルール・決済理由・値の比）が、
     直す前と後で完全に一致する。公開の期間（〜END）は株数・損益（円）まで完全に一致する。
     浮動小数の許容では見ない。

■ 使い方（手で直すとき。CI では precompute/split_sync.py が、公式の分割の一覧と合う銘柄だけに使う）
    python tools/adjust_split_rows.py --dry   --ticker 6861.T --ratio 5 --ex-date 2026-11-19 --env-file ../ruletrade-app/.env.local
        … 直す行の一覧（旧→新）と件数を出すだけ（読み取りのみ）
    python tools/adjust_split_rows.py --apply --expect N --ticker 6861.T --ratio 5 --ex-date 2026-11-19 --env-file ...
        … N は --dry が出した件数。食い違えば何もしないで止まる
          1) 控え（gz）を保存して読み戻す
          2) 1行ずつ PATCH。返り値と読み戻しで、値段の4列が新しい値・ほかの列が元のままを確かめる
          3) 最後にもう一度読んで、直すべき行が 0 行であることを確かめる
    python tools/adjust_split_rows.py --rollback 控え.json.gz --expect N --env-file ...
        … 控えから1行ずつ元の値に戻す（--preview で戻す行を出すだけ）
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import math
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "precompute"))

import pandas as pd  # noqa: E402

import supabase_io  # noqa: E402

TABLE = "daily_metrics"
#: 値段の列（分割比で割る）。DB の列でこれ以外は分割で値が変わらない（試験で確かめている）
PRICE_COLUMNS = ("open", "high", "low", "close")
#: yfinance の記録の日と --ex-date のずれの許容（fetching.SPLIT_DAY_TOLERANCE と同じ考え）
SPLIT_DAY_TOLERANCE = 4
#: 今回取った値 / 保存済み が 1/分割比 からどれだけずれてよいか（配当の調整ぶん）
RATIO_TOLERANCE = 0.03
#: 1回で直す行がこれ以上なら、何かがおかしいので止める（END から権利落ち日までの営業日）
MAX_ROWS = 400
DEFAULT_BACKUP_DIR = os.path.join(os.path.expanduser("~"), "stock-trading-db-backups")


def log(msg):
    print(msg, flush=True)


def fixed_end():
    from portfolio_run import END
    return pd.Timestamp(END)


# ──────────────────────────────────────────────────────────────
#  正本の読み書き（PostgREST）
# ──────────────────────────────────────────────────────────────

def _get(table, query):
    url, key = supabase_io.credentials()
    out, off = [], 0
    while True:   # PostgREST は黙って1000行で切るので、ページを辿る
        _, body = supabase_io._request("GET", "%s/rest/v1/%s?%s&limit=1000&offset=%d"
                                       % (url, table, query, off), key)
        rows = json.loads(body.decode("utf-8"))
        out += rows
        if len(rows) < 1000:
            return out
        off += 1000


def _key_query(ticker, date):
    return "ticker=eq.%s&date=eq.%s" % (urllib.parse.quote(ticker), date)


def read_rows(ticker, after=None, before=None, since=None):
    q = ["select=*", "ticker=eq.%s" % urllib.parse.quote(ticker), "order=date.asc"]
    if after is not None:
        q.append("date=gt.%s" % pd.Timestamp(after).date())
    if since is not None:
        q.append("date=gte.%s" % pd.Timestamp(since).date())
    if before is not None:
        q.append("date=lt.%s" % pd.Timestamp(before).date())
    return _get(TABLE, "&".join(q))


def patch_row(ticker, date, values):
    url, key = supabase_io.credentials()
    _, body = supabase_io._request("PATCH", "%s/rest/v1/%s?%s" % (url, TABLE, _key_query(ticker, date)),
                                   key, values, {"Prefer": "return=representation"})
    return json.loads(body.decode("utf-8") or "[]")


# ──────────────────────────────────────────────────────────────
#  確かめる部分（試験から呼べるように、正本にも yfinance にも触らない形にしてある）
# ──────────────────────────────────────────────────────────────

def new_prices(row, ratio):
    """分割比で調整した値段の4列"""
    return {c: (None if row.get(c) is None else float(row[c]) / ratio) for c in PRICE_COLUMNS}


def check_boundary(rows, ex_date, end):
    """★固定した検証期間（〜END）に触らない★ 対象の行がすべて END より後・権利落ち日より前か"""
    ex_date, end = pd.Timestamp(ex_date), pd.Timestamp(end)
    if ex_date <= end:
        raise SystemExit("★権利落ち日 %s が固定した検証期間（〜%s）の中です。この道具では扱いません。"
                         "Fable に相談してください。" % (ex_date.date(), end.date()))
    for r in rows:
        d = pd.Timestamp(r["date"])
        assert end < d < ex_date, "対象の行 %s が END（%s）より後・権利落ち日（%s）より前に入っていません" % (
            d.date(), end.date(), ex_date.date())


def find_split(splits, ex_date, ratio):
    """splits {日付: 比} に、ex_date の近くで同じ比の記録があればその日付。無ければ None"""
    ex_date = pd.Timestamp(ex_date)
    for d, k in sorted(splits.items()):
        if abs((pd.Timestamp(d) - ex_date).days) <= SPLIT_DAY_TOLERANCE and abs(float(k) - ratio) < 1e-9:
            return pd.Timestamp(d)
    return None


def classify(rows, fresh_close, ratio):
    """1行ずつ (直す行, もう直してある行, おかしい行) に分ける。
    fresh_close … {日付(Timestamp): 今回取った終値（調整済み）}"""
    todo, done, bad = [], [], []
    for r in rows:
        d = pd.Timestamp(r["date"])
        f, s = fresh_close.get(d), r.get("close")
        if f is None or s in (None, 0) or not math.isfinite(float(f)):
            bad.append((r, "今回の値が取れない" if f is None else "保存済みの終値が空"))
            continue
        q = float(f) / float(s)
        if abs(q * ratio - 1) <= RATIO_TOLERANCE:
            todo.append((r, q))
        elif abs(q - 1) <= RATIO_TOLERANCE:
            done.append((r, q))
        else:
            bad.append((r, "比 %.4f が 1/%g にも 1 にも合わない" % (q, ratio)))
    return todo, done, bad


def decision_key(trades, money=False):
    """判断の比べ方。浮動小数の許容ではなく、日付・ルール・理由の完全一致で見る。
    値の比は丸めた桁で比べる（分割比で割った値どうしの比は、割る前と同じ比になる）。
    money=True なら株数と損益（円）まで比べる（公開の期間用）。"""
    out = []
    for t in trades:
        k = (str(pd.Timestamp(t.entry_date).date()), str(pd.Timestamp(t.exit_date).date()),
             t.strategy, t.reason, round(float(t.exit_price) / float(t.entry_price), 9))
        if money:
            k += (int(t.shares), round(float(t.pnl), 6))
        out.append(k)
    return out


def simulate(ticker, rows, market):
    """規定値ルールを1銘柄で回す。(公開の期間〜END, 最新日まで) のトレードを返す。"""
    import config
    import portfolio_engine as pe
    import portfolio_run
    from preset_rules import PRESET_RULES
    from universe import JAPAN_STOCKS

    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date")
    dates = pd.DatetimeIndex(df["date"].to_numpy())
    cols = {}
    for c in portfolio_run.NEEDED_COLUMNS:
        v = df[c].to_numpy()
        cols[c] = v.astype(bool) if df[c].dtype == bool else v.astype("float64")
    mkt, _, _ = portfolio_run.build_market(market)
    sector = JAPAN_STOCKS.get(ticker, ("", ""))[1]

    def run(end):
        return pe.simulate_ticker(ticker, sector, cols, dates, PRESET_RULES, mkt,
                                  config.SECTOR_RISK_MULTIPLIER, start=portfolio_run.START, end=end)
    return run(portfolio_run.END), run(dates[-1])


def check_decisions(ticker, all_rows, todo_dates, ratio, market):
    """★直す前と後で、判断が完全に一致するか★ 一致しなければ止める。(公開の本数, 最新日までの本数)"""
    after = []
    for r in all_rows:
        r2 = dict(r)
        if pd.Timestamp(r["date"]) in todo_dates:
            r2.update(new_prices(r, ratio))
        after.append(r2)
    pub0, all0 = simulate(ticker, all_rows, market)
    pub1, all1 = simulate(ticker, after, market)
    if decision_key(pub0, money=True) != decision_key(pub1, money=True):
        raise SystemExit("★公開の期間（〜END）のトレードが、直す前と後で一致しません。何もしないで止めます。")
    if decision_key(all0) != decision_key(all1):
        lines = sorted(set(decision_key(all0)) ^ set(decision_key(all1)))
        raise SystemExit("★最新日まで回したトレードの判断が、直す前と後で一致しません（END の境目をまたぐ建玉など）。"
                         "何もしないで止めます。Fable に相談してください:\n    %s"
                         % "\n    ".join(str(x) for x in lines[:10]))
    return len(pub0), len(all0)


# ──────────────────────────────────────────────────────────────
#  外から取るもの
# ──────────────────────────────────────────────────────────────

def yf_splits(ticker):
    import yfinance as yf
    raw = yf.Ticker(ticker).splits
    return {pd.Timestamp(d).tz_localize(None).normalize(): float(k) for d, k in raw.items() if float(k) > 0}


def yf_closes(ticker, first, last, dividends=True):
    """今回取った終値 {日付: 値}。dividends=False なら分割だけ調整した値（配当の調整を含まない）"""
    import yfinance as yf
    raw = yf.download(ticker, start=(pd.Timestamp(first) - pd.Timedelta(days=7)).date().isoformat(),
                      end=(pd.Timestamp(last) + pd.Timedelta(days=2)).date().isoformat(),
                      auto_adjust=dividends, progress=False, threads=False)
    if raw is None or len(raw) == 0:
        raise SystemExit("★yfinance から %s の値を取れませんでした。時間をおいて再実行してください。" % ticker)
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    idx = pd.DatetimeIndex(raw.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    return {d: float(v) for d, v in zip(idx.normalize(), raw["Close"].to_numpy()) if v == v}


# ──────────────────────────────────────────────────────────────
#  本体
# ──────────────────────────────────────────────────────────────

def plan(ticker, ratio, ex_date):
    """確かめてから、直す行の一覧を返す。正本には書かない。"""
    ex_date = pd.Timestamp(ex_date)
    end = fixed_end()
    if not (ratio > 0 and ratio != 1):
        raise SystemExit("--ratio は 0 より大きく、1 以外にしてください（1株→5株なら 5、5株→1株なら 0.2）")

    log("銘柄 %s / 分割比 1株→%g株 / 権利落ち日 %s / 固定した検証期間の末 END %s"
        % (ticker, ratio, ex_date.date(), end.date()))
    # 1. 分割の記録
    sday = find_split(yf_splits(ticker), ex_date, ratio)
    if sday is None:
        raise SystemExit("★yfinance の splits に、%s の近く（±%d日）で 1:%g の分割の記録がありません。"
                         "何もしないで止めます。" % (ex_date.date(), SPLIT_DAY_TOLERANCE, ratio))
    log("  1. yfinance の分割の記録: %s 1:%g … あり" % (sday.date(), ratio))

    # 2・3. 範囲と境目
    rows = read_rows(ticker, after=end, before=ex_date)
    later = read_rows(ticker, since=ex_date)
    if later:
        raise SystemExit("★権利落ち日 %s 以後の行が正本に %d 行あります（%s〜）。想定と違うので止めます。"
                         % (ex_date.date(), len(later), later[0]["date"]))
    if len(rows) > MAX_ROWS:
        raise SystemExit("★対象の行が %d 行あります（上限 %d）。何もしないで止めます。" % (len(rows), MAX_ROWS))
    check_boundary(rows, ex_date, end)
    log("  2. 対象は END より後・権利落ち日より前の %d 行（%s 〜 %s）。END 以前には触りません"
        % (len(rows), rows[0]["date"] if rows else "-", rows[-1]["date"] if rows else "-"))
    log("  3. 権利落ち日以後の行: 0 行")
    if not rows:
        return [], [], rows

    # 4. 1行ずつ、今回取った値との比
    #    まず分割だけ調整した値と比べる。提供元の配当の調整が誤っていても比を取り違えない
    #    （2026-12-29 の 6856.T）。合わない行があれば、配当も調整した値で見る
    todo, done, bad = classify(rows, yf_closes(ticker, rows[0]["date"], rows[-1]["date"], dividends=False), ratio)
    if bad:
        todo, done, bad = classify(rows, yf_closes(ticker, rows[0]["date"], rows[-1]["date"]), ratio)
    if bad:
        raise SystemExit("★今回取った値との比が、分割にも調整済みにも合わない行が %d 行あります。止めます:\n    %s"
                         % (len(bad), "\n    ".join("%s %s" % (r["date"], why) for r, why in bad[:10])))
    if todo:
        qs = [q * ratio for _, q in todo]
        log("  4. 今回の値 / 保存済み × %g: %.5f 〜 %.5f（1 に近い＝分割前の値のまま）。直す %d 行"
            % (ratio, min(qs), max(qs), len(todo)))
    if done:
        log("     もう直してある行（比がほぼ 1）: %d 行 … 飛ばします" % len(done))

    # 5. 判断の一致
    if todo:
        all_rows = read_rows(ticker)
        market = pd.DataFrame(_get("market_condition",
                                   "select=date,regime,sp500_change_1d,sp500_change_3d,is_halt&order=date.asc"))
        n_pub, n_all = check_decisions(ticker, all_rows, {pd.Timestamp(r["date"]) for r, _ in todo},
                                       ratio, market)
        log("  5. 判断の一致: 公開の期間 %d 本（株数・損益まで一致）/ 最新日まで %d 本（約定日・決済日・"
            "ルール・理由・値の比が一致）" % (n_pub, n_all))
    return [r for r, _ in todo], [r for r, _ in done], rows


def show(todo, ratio):
    log("")
    log("直す行（値段の4列だけ。ほかの列は変えない）:")
    log("  %-10s %12s %12s   %12s %12s %12s %12s"
        % ("date", "close 旧", "close 新", "open 新", "high 新", "low 新", "比 新/旧"))
    for r in todo:
        n = new_prices(r, ratio)
        log("  %-10s %12.4f %12.4f   %12.4f %12.4f %12.4f %12.4f"
            % (r["date"], float(r["close"]), n["close"], n["open"], n["high"], n["low"], n["close"] / float(r["close"])))
    log("")
    log("件数: %d 行" % len(todo))


def _close(a, b):
    if a is None or b is None:
        return a is None and b is None
    return math.isclose(float(a), float(b), rel_tol=1e-12, abs_tol=1e-9)


def _rest_same(a, b):
    """値段の4列以外が同じか（real 列の丸めは相対 1e-6 まで許す）"""
    keys = (set(a) | set(b)) - set(PRICE_COLUMNS)
    for k in keys:
        x, y = a.get(k), b.get(k)
        if isinstance(x, (int, float)) and isinstance(y, (int, float)) \
                and not isinstance(x, bool) and not isinstance(y, bool):
            if not math.isclose(float(x), float(y), rel_tol=1e-6, abs_tol=1e-9):
                return False
        elif x != y:
            return False
    return True


def write_backup(ticker, ratio, ex_date, todo, backup_dir, prices_only=False):
    if prices_only:     # CI の控えは公開リポジトリの成果物になるので、変える列だけを残す
        todo = [{c: r.get(c) for c in ("ticker", "date") + PRICE_COLUMNS} for r in todo]
    os.makedirs(backup_dir, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(backup_dir, "daily_metrics_split_%s_%s.json.gz" % (ticker.replace(".", "_"), stamp))
    doc = {"created": dt.datetime.now().isoformat(timespec="seconds"), "table": TABLE,
           "ticker": ticker, "ratio": ratio, "ex_date": pd.Timestamp(ex_date).date().isoformat(),
           "end": fixed_end().date().isoformat(), "rows": todo}
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    with gzip.open(path, "rt", encoding="utf-8") as f:     # 読み戻して確かめる
        back = json.load(f)
    assert len(back["rows"]) == len(todo), "控えの行数が合いません"
    assert back["rows"] == doc["rows"], "控えの中身が書いたものと違います"
    return path


def _write_one(ticker, old, target, path):
    """1行を target の値段に PATCH し、返り値と読み戻しで確かめる"""
    got = patch_row(ticker, old["date"], target)
    if len(got) != 1:
        raise SystemExit("★%s %s を直したら %d 行が返りました（1行のはず）。ここで止めます。控え: %s"
                         % (ticker, old["date"], len(got), path))
    back = _get(TABLE, "select=*&" + _key_query(ticker, old["date"]))
    for row, what in ((got[0], "返り値"), (back[0] if len(back) == 1 else None, "読み戻し")):
        if row is None or not all(_close(row.get(c), target[c]) for c in PRICE_COLUMNS) \
                or not _rest_same(row, old):
            raise SystemExit("★%s %s の%sが想定と違います（値段の4列が新しい値・ほかの列は元のまま、のはず）。"
                             "ここで止めます。控え: %s" % (ticker, old["date"], what, path))


def apply(ticker, ratio, ex_date, todo, expect, backup_dir, prices_only=False):
    if expect is None or expect != len(todo):
        raise SystemExit("★直す行は %d 行です。--expect %s と合わないので、何もしないで止めます。"
                         "--dry で一覧を見てから --expect に件数を渡してください。" % (len(todo), expect))
    if not todo:
        log("直す行はありません。何もしません。")
        return 0
    path = write_backup(ticker, ratio, ex_date, todo, backup_dir, prices_only)
    log("控えを保存して読み戻しました: %s（%d 行）" % (path, len(todo)))
    for r in todo:
        _write_one(ticker, r, new_prices(r, ratio), path)
        log("  直した: %s %s close %.4f → %.4f" % (ticker, r["date"], float(r["close"]), float(r["close"]) / ratio))
    # 最後にもう一度確かめる: 直すべき行が残っていない
    left, _, _ = plan(ticker, ratio, ex_date)
    if left:
        raise SystemExit("★直したあとも、分割前の値のままの行が %d 行あります。控え: %s" % (len(left), path))
    log("完了: %d 行を直しました。分割前の値のままの行は 0 行です。控え: %s" % (len(todo), path))
    log("戻すとき: python tools/adjust_split_rows.py --rollback %s --expect %d --env-file ..." % (path, len(todo)))
    return 0


def rollback(path, expect, preview):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        doc = json.load(f)
    assert doc.get("table") == TABLE, "控えの表が %s ではありません" % TABLE
    ticker, ratio, rows = doc["ticker"], float(doc["ratio"]), doc.get("rows") or []
    log("控え %s: %s %d 行（作成 %s・1株→%g株）" % (path, ticker, len(rows), doc.get("created"), ratio))
    todo = []
    for r in rows:
        now = _get(TABLE, "select=*&" + _key_query(ticker, r["date"]))
        if len(now) != 1:
            raise SystemExit("★%s %s が正本にありません。止めます。" % (ticker, r["date"]))
        old = {c: r.get(c) for c in PRICE_COLUMNS}
        new = new_prices(r, ratio)
        if all(_close(now[0].get(c), old[c]) for c in PRICE_COLUMNS):
            log("  もう元の値なので飛ばす: %s" % r["date"])
            continue
        if not all(_close(now[0].get(c), new[c]) for c in PRICE_COLUMNS):
            raise SystemExit("★%s %s は、元の値でも直した値でもない値になっています。上書きしないで止めます。"
                             % (ticker, r["date"]))
        todo.append(dict(now[0], **old))     # ほかの列は今の値のまま（控えが値段の列だけでも戻せる）
    log("戻す行: %d" % len(todo))
    if preview:
        for r in todo:
            log("  %s close %.4f → %s" % (r["date"], float(r["close"]) / ratio, r["close"]))
        return 0
    if expect is None or expect != len(todo):
        raise SystemExit("★戻す行は %d 行です。--expect %s と合わないので、何もしないで止めます。" % (len(todo), expect))
    for r in todo:
        _write_one(ticker, r, {c: r.get(c) for c in PRICE_COLUMNS}, path)
        log("  戻した: %s %s" % (ticker, r["date"]))
    log("完了: %d 行を元の値に戻しました。" % len(todo))
    return 0


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="分割のあと、正本に残った分割前の値の行を分割比で調整する")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry", action="store_true", help="直す行の一覧と件数を出すだけ（読み取りのみ）")
    g.add_argument("--apply", action="store_true", help="控えを保存してから1行ずつ直す")
    g.add_argument("--rollback", metavar="BACKUP", help="控え（.json.gz）から1行ずつ元の値に戻す")
    p.add_argument("--ticker", help="銘柄（例 6861.T）")
    p.add_argument("--ratio", type=float, help="1株→k株の k（併合 5株→1株は 0.2）")
    p.add_argument("--ex-date", help="権利落ち日（yfinance の分割の記録の日。例 2026-11-19）")
    p.add_argument("--expect", type=int, help="--apply / --rollback で扱う行数（--dry の件数）")
    p.add_argument("--preview", action="store_true", help="--rollback で、戻す行を出すだけ")
    p.add_argument("--backup-dir", default=DEFAULT_BACKUP_DIR, help="控えの置き場所")
    p.add_argument("--env-file", default="")
    a = p.parse_args(argv)
    if not a.rollback and not (a.ticker and a.ratio and a.ex_date):
        p.error("--dry / --apply には --ticker・--ratio・--ex-date が要ります")
    return a


def main(argv=None):
    args = parse_args(argv)
    if args.env_file:
        supabase_io.load_env_file(args.env_file)
    if args.rollback:
        return rollback(args.rollback, args.expect, args.preview)
    todo, _, _ = plan(args.ticker, args.ratio, args.ex_date)
    show(todo, args.ratio)
    if args.dry:
        log("\n--dry のため何も書いていません。直すときは --apply --expect %d" % len(todo))
        return 0
    return apply(args.ticker, args.ratio, args.ex_date, todo, args.expect, args.backup_dir)


if __name__ == "__main__":
    sys.exit(main())
