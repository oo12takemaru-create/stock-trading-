"""
================================================================================
 シグナルロガー v1.1
 daily_scanner が出力した signal.json を signals_log.csv に追記
================================================================================

GitHub Actions の workflow から呼ばれて、シグナル履歴を自動蓄積する。

実行:
  python signal_logger.py signal.json signals_log.csv [--full private/signals_log.csv]

出力:
  signals_log.csv に1行ずつ追記(ヘッダー無ければ自動作成)
  既に同じシグナルがあればスキップ(重複防止)

★公開と非公開の書き分け(2026-12-05 本人指示「シグナルの実際の数値はどこにも出さない」)★
  signals_log.csv は公開リポジトリにあり、raw から誰でも読める。
  ここには **PUBLIC_FIELDS(日付・銘柄・戦略・地合いの区分など)だけ** を書く。
  買値・損切り・利確・株数・金額・保有期限・info(乖離率と閾値など)・HALT の理由・
  VIX・日経の値は、閾値や資金管理の値が逆算できるので公開側に書かない。
  全列そろった記録は --full で渡す非公開リポジトリ(stock-trading-private)の
  signals_log.csv に書く(個人ダッシュボードはそちらを読む)。
  --full の置き場(private/ ディレクトリ)が無いときは公開側だけ書き、警告を出す。
  全列の行を公開側に書く経路は無い。

  公開側が旧形式(全列)のまま残っていたら、非公開側があるときに限り
  全行を非公開側へ移してから公開側を公開列だけに書き直す(migrate_public)。
  非公開側が無いときは書き直さない(全列の記録を失わないため)。
================================================================================
"""

from __future__ import annotations
import sys
import os
import csv
import json
from datetime import datetime

# 公開リポジトリの signals_log.csv に書く列(閾値・価格の水準が逆算できないものだけ)
#   regime / is_halt は radar.json・サイトで毎日公開している区分なので新しい漏れにならない。
#   読み手: daily_scanner の継続判定(scan_date/ticker/strategy)・realtime_notifier の
#   再通知防止(同)・scanner_free・ledger・check_freshness(scan_date)・
#   ruletrade.jp の rireki.html / assets/heatmap.js。
PUBLIC_FIELDS = [
    "scan_timestamp",
    "scan_date",
    "scan_slot",
    "regime",
    "is_halt",
    "strategy",
    "ticker",
    "name",
    "sector",
    "signal_id",
]

# 非公開リポジトリの全列ログ(従来の signals_log.csv と同じ列・同じ順)
LOG_FIELDS = [
    "scan_timestamp",   # スキャン実行時刻 (ISO8601)
    "scan_date",        # スキャン日 (YYYY-MM-DD)
    "scan_slot",        # 朝/昼/夕
    "regime",           # マーケット環境 (BULLISH/NEUTRAL/BEARISH/PANIC)
    "is_halt",          # サーキットブレーカー HALT 中か
    "halt_reason",      # HALT 理由
    "vix",              # VIX
    "n225",             # 日経平均
    "strategy",         # 戦略 (BNF-LITE/MOMENTUM/MINERVINI)
    "ticker",           # 銘柄コード
    "name",             # 銘柄名
    "sector",           # セクター
    "entry_price",      # シグナル時の指値
    "stop_price",       # 損切り価格
    "target_price",     # 利確目標
    "shares",           # 推奨株数
    "cost",             # 必要資金
    "hold_days",        # 保有期限
    "info",             # 補足情報
    "signal_id",        # ユニークID(scan_date + ticker + strategy)
]

assert set(PUBLIC_FIELDS) <= set(LOG_FIELDS)


def determine_slot(timestamp_str):
    """ISO8601 の時刻から 朝/昼/夕 を判定"""
    try:
        dt = datetime.fromisoformat(timestamp_str)
    except Exception:
        dt = datetime.now()
    h = dt.hour
    if h < 10:
        return "朝"
    elif h < 15:
        return "昼"
    else:
        return "夕"


def read_header(csv_path):
    """CSV の見出し行(列名のリスト)。ファイルが無い・空なら None"""
    if not csv_path or not os.path.exists(csv_path):
        return None
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        try:
            return next(csv.reader(f))
        except StopIteration:
            return None


def usable_full_path(full_path):
    """全列ログの置き場が使えるならそのパス、使えなければ None(警告を出す)"""
    if not full_path:
        return None
    d = os.path.dirname(os.path.abspath(full_path))
    if os.path.isdir(d):
        return full_path
    print(f"::warning::非公開の置き場 {os.path.dirname(full_path) or '.'} が無いため、"
          f"全列の記録は書きません(公開側には公開列だけを書きます)")
    return None


def load_existing_log(csv_path):
    """既存ログから signal_id を集合として返す(重複検知用)"""
    if not csv_path or not os.path.exists(csv_path):
        return set()
    existing = set()
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            sid = row.get("signal_id", "")
            if sid:
                existing.add(sid)
    return existing


def _write_rows(csv_path, fieldnames, rows):
    """rows を fieldnames の列で追記。ファイル無ければヘッダー付きで作成。
    fieldnames に無い列は捨てる(公開側に全列が混ざらないように)。"""
    file_exists = os.path.exists(csv_path) and read_header(csv_path) is not None
    with open(csv_path, "a", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore",
                                lineterminator="\n")
        if not file_exists:
            writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def _public_header_for(public_path):
    """公開側へ追記するときの列。
    既存ファイルが旧形式(全列)のまま=まだ移していないなら、その見出しに合わせて
    公開列だけを埋める(非公開の列は空欄)。それ以外は PUBLIC_FIELDS。"""
    header = read_header(public_path)
    if header and header != PUBLIC_FIELDS:
        return header
    return PUBLIC_FIELDS


def migrate_public(public_path, full_path):
    """公開側が旧形式(全列)なら、全行を非公開側へ移し、公開側を公開列だけに書き直す。

    full_path が使えないときは何もしない(全列の記録を失わないため)。
    何度呼んでも同じ結果になる(公開側が PUBLIC_FIELDS なら何もしない)。
    戻り値: 書き直したら True。
    """
    header = read_header(public_path)
    if header is None or header == PUBLIC_FIELDS:
        return False
    full_path = usable_full_path(full_path)
    if not full_path:
        print("::warning::公開の signals_log.csv が旧形式(全列)のままです。"
              "非公開の置き場が無いので、今回は書き直しません")
        return False

    with open(public_path, "r", encoding="utf-8-sig", newline="") as f:
        old_rows = list(csv.DictReader(f))

    # 非公開側に無い行だけ足す(同じ行は全列の値の組で見分ける)
    def key(r):
        return tuple((r.get(k) or "") for k in LOG_FIELDS)

    have = set()
    if os.path.exists(full_path):
        with open(full_path, "r", encoding="utf-8-sig", newline="") as f:
            have = {key(r) for r in csv.DictReader(f)}
    missing = [r for r in old_rows if key(r) not in have]
    if missing:
        _write_rows(full_path, LOG_FIELDS, missing)

    # 公開側を公開列だけに書き直す
    tmp = public_path + ".tmp"
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PUBLIC_FIELDS, extrasaction="ignore",
                                lineterminator="\n")
        writer.writeheader()
        for r in old_rows:
            writer.writerow({k: r.get(k, "") or "" for k in PUBLIC_FIELDS})
    os.replace(tmp, public_path)
    print(f"✓ 公開の {public_path} を公開列だけに書き直しました"
          f"(全列の {len(missing)} 行を {full_path} へ移動・{len(old_rows)} 行)")
    return True


def append_split(public_path, full_path, rows):
    """rows(全列の dict)を、公開側には公開列だけ、非公開側には全列で追記する。"""
    full_path = usable_full_path(full_path)
    if full_path:
        migrate_public(public_path, full_path)
        _write_rows(full_path, LOG_FIELDS, rows)
    _write_rows(public_path, _public_header_for(public_path), [
        {k: r.get(k, "") for k in PUBLIC_FIELDS} for r in rows
    ])


def append_log(csv_path, rows):
    """互換用: 公開側だけに公開列で追記する(全列は書かない)。"""
    append_split(csv_path, None, rows)


def parse_cli(argv):
    """python signal_logger.py <signal.json> [signals_log.csv] [--full <path>]"""
    full = None
    pos = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--full":
            if i + 1 >= len(argv):
                print("エラー: --full の後にパスが必要です")
                sys.exit(1)
            full = argv[i + 1]
            i += 2
            continue
        pos.append(a)
        i += 1
    return pos, full


def main():
    pos, full_path = parse_cli(sys.argv[1:])
    if len(pos) < 1:
        print("Usage: python signal_logger.py <signal.json> [signals_log.csv] [--full <非公開の全列ログ>]")
        sys.exit(1)

    signal_path = pos[0]
    log_path = pos[1] if len(pos) >= 2 else "signals_log.csv"

    if not os.path.exists(signal_path):
        print(f"エラー: {signal_path} が見つかりません")
        sys.exit(1)

    with open(signal_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    timestamp = data.get("timestamp", datetime.now().isoformat())
    scan_date = timestamp[:10]
    slot = determine_slot(timestamp)
    regime = data.get("regime", "UNKNOWN")
    is_halt = data.get("is_halt", False)
    halt_reason = data.get("halt_reason", "") or ""
    vix = data.get("vix", "")
    n225 = data.get("n225", "")
    signals = data.get("signals", [])

    # 既存ログから重複チェック用 ID を取得(公開側・非公開側の両方)
    existing_ids = load_existing_log(log_path) | load_existing_log(full_path)

    # 新規シグナル行を生成
    new_rows = []
    for s in signals:
        ticker = s.get("ticker", "")
        strategy = s.get("strategy", "")
        # ユニークID: 日付 + ティッカー + 戦略 + スロット
        sid = f"{scan_date}_{ticker}_{strategy}_{slot}"
        if sid in existing_ids:
            continue  # 同じシグナル(同日同ティッカー同戦略同スロット)はスキップ

        new_rows.append({
            "scan_timestamp": timestamp,
            "scan_date": scan_date,
            "scan_slot": slot,
            "regime": regime,
            "is_halt": "Y" if is_halt else "N",
            "halt_reason": halt_reason,
            "vix": vix,
            "n225": n225,
            "strategy": strategy,
            "ticker": ticker,
            "name": s.get("name", ""),
            "sector": s.get("sector", ""),
            "entry_price": s.get("entry_price", ""),
            "stop_price": s.get("stop_price", ""),
            "target_price": s.get("target_price", ""),
            "shares": s.get("shares", ""),
            "cost": s.get("cost", ""),
            "hold_days": s.get("hold_days", ""),
            "info": s.get("info", ""),
            "signal_id": sid,
        })

    # ★修正: スキャン1回ごとに必ず1行記録(手動再実行も毎回カウント)
    # シグナル0件のスキャンも、シグナルが全て重複だった場合も、必ず記録
    if not new_rows:
        # タイムスタンプベースのユニーク ID(毎回必ず新規)
        sid = f"{timestamp}_SCAN_RECORD"
        if sid not in existing_ids:
            scan_strategy = "(no signal)" if not signals else "(all duplicate)"
            scan_info = "シグナルなし" if not signals else f"既存シグナル {len(signals)} 件"
            new_rows.append({
                "scan_timestamp": timestamp,
                "scan_date": scan_date,
                "scan_slot": slot,
                "regime": regime,
                "is_halt": "Y" if is_halt else "N",
                "halt_reason": halt_reason,
                "vix": vix,
                "n225": n225,
                "strategy": scan_strategy,
                "ticker": "",
                "name": "",
                "sector": "",
                "entry_price": "",
                "stop_price": "",
                "target_price": "",
                "shares": "",
                "cost": "",
                "hold_days": "",
                "info": scan_info,
                "signal_id": sid,
            })

    if new_rows:
        append_split(log_path, full_path, new_rows)
        print(f"✓ {len(new_rows)}件のシグナルを {log_path} に追記しました")
        # ★Actions のログは公開。価格は出さない(銘柄と戦略だけ)
        for r in new_rows:
            if r["ticker"]:
                print(f"  [{r['strategy']}] {r['name']} ({r['ticker']})")
            else:
                print(f"  [スキャン記録] {r['scan_date']} {r['scan_slot']} {r['regime']} - シグナルなし")
    else:
        print("(新規追加なし - 全て既存シグナル)")


if __name__ == "__main__":
    main()
