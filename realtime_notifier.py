# -*- coding: utf-8 -*-
"""
realtime_notifier.py ― ザラ場中シグナル即時通知(メール + Discord・完全無料)

既存 daily_scanner_v2_8_0.py の scan() をそのまま流用し、
ザラ場中(平日9:00〜15:30)に一定間隔で再スキャン → 新規買いシグナルが
成立した瞬間に メール(Gmail SMTP)と Discord に同時通知する。

【無料で動く仕組み】
  データ : yfinance(日本株は約15〜20分遅延。スイング用途なら実用上問題なし)
  通知   : Gmail SMTP / Discord Webhook(いずれも無料)
  実行   : このPCのタスクスケジューラ、または GitHub Actions(PC不要・無料)

【重複排除(ゴミを溜めない設計)】
  ・ローカル既定 : notifier_seen.json(日付で自動リセット / .gitignore済)
  ・--log-csv 指定: signals_log.csv を参照し「同日・同銘柄・同戦略」は再通知しない。
                    新規シグナルだけを signals_log.csv に追記(公開列だけ)。
  ・--full-log-csv 指定: 全列(買値・損切り等)の記録を非公開側に追記(=ダッシュボードに反映)。
                    公開側には価格・閾値の列を書かない(signal_logger.append_split)。
                    ★毎回の空レコードは書かないので、コミットは新規発生時のみ。

────────────────────────────────────────────────────────────
■ 事前準備(初回のみ・ローカル運用時)
  1) Gmail 2段階認証 → アプリパスワード発行: https://myaccount.google.com/apppasswords
  2) Discord: サーバー設定 → 連携サービス → ウェブフック → URLをコピー
  3) 環境変数(PowerShellで一度だけ。値は自分のものに):
       setx GMAIL_USER "oo12takemaru@gmail.com"
       setx GMAIL_APP_PASSWORD "xxxxxxxxxxxxxxxx"
       setx NOTIFY_TO "oo12takemaru@gmail.com"
       setx DISCORD_WEBHOOK_URL "https://discord.com/api/webhooks/...."
     ※設定後、新しいターミナルを開き直すこと
  4) 通知テスト(両チャネルにテスト送信):
       python realtime_notifier.py --test

■ 使い方
  ローカル単発(タスクスケジューラ向け):
       python realtime_notifier.py --once
  ローカル常駐(15分間隔):
       python realtime_notifier.py
  GitHub Actions / CSV重複排除あり:
       python realtime_notifier.py --once --log-csv signals_log.csv
  送信せず判定だけ:
       python realtime_notifier.py --once --force --dry-run
────────────────────────────────────────────────────────────
"""
import os
import sys
import csv
import json
import time
import ssl
import smtplib
import argparse
from datetime import datetime, timedelta, date
from email.mime.text import MIMEText
from email.header import Header

import pandas as pd
import requests

# ── 既存スキャナー / ロガーをモジュールとして読み込む(main()は走らない) ──
import daily_scanner_v2_8_0 as ds
import signal_logger as sl  # append_log / LOG_FIELDS を再利用
from jp_bizday import is_bizday  # 東証の営業日(朝ダイジェストの安全網 schedule 回の判定)

SEEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notifier_seen.json")
STRAT_EMOJI = {"BNF-LITE": "🔄", "MOMENTUM": "🚀", "MINERVINI": "🌱"}

# ── 戦略ごとの新規エントリー注文種別(SBIにそのまま入れる形) ──
#   ブレイクアウト系(MOMENTUM/MINERVINI)= 逆指値買い(指定値以上で自動約定)
#   逆張り系(BNF-LITE)               = 指値買い(押し目=指定値以下で約定)
#   ※日中張り付けないため「寄り前に仕込む」運用。損切りは常に逆指値(売り)。
ENTRY_ORDER = {
    "MOMENTUM": "逆指値買い",
    "MINERVINI": "逆指値買い",
    "BNF-LITE": "指値買い",
}


# ============================================================================
# ① ザラ場中の「当日足」を取り込むための fetch 差し替え(monkeypatch)
# ============================================================================
def _fetch_stock_intraday(ticker, days_back=400):
    end = datetime.now() + timedelta(days=1)  # ← 翌日まで取り、当日の形成中足を含める
    start = end - timedelta(days=days_back)
    try:
        df = ds.yf.download(ticker, start=start, end=end, progress=False, auto_adjust=False)
        if df is None or len(df) == 0:
            return None
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        return df
    except Exception:
        return None


def _fetch_global_intraday(days_back=400):
    end = datetime.now() + timedelta(days=1)
    start = end - timedelta(days=days_back)
    result = {}
    for ticker in ds.GLOBAL_TICKERS:
        try:
            df = ds.yf.download(ticker, start=start, end=end, progress=False, auto_adjust=False)
            if df is not None and len(df) > 0:
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)
                result[ticker] = df
        except Exception:
            pass
    return result


def enable_intraday_fetch():
    ds.fetch_stock_data = _fetch_stock_intraday
    ds.fetch_global_data = _fetch_global_intraday


# ============================================================================
# ② 重複排除 ― ローカル(JSON) / CSV(signals_log.csv)の2方式
# ============================================================================
def load_seen_json():
    today = date.today().isoformat()
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("date") == today:
                return set(data.get("keys", []))
        except Exception:
            pass
    return set()


def save_seen_json(keys):
    try:
        with open(SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump({"date": date.today().isoformat(), "keys": sorted(keys)},
                      f, ensure_ascii=False, indent=2)
    except Exception as e:
        log(f"⚠ seen保存失敗: {e}")


ZARABA_SLOT = "ザラ場"   # この通知が signals_log.csv に書く scan_slot


def _signal_rows(csv_path):
    """signals_log.csv の銘柄がある行と日付だけの行。無い・読めなければ空（通知を止める側に倒さない）"""
    if not csv_path or not os.path.exists(csv_path):
        return []
    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
            return [{k: (r.get(k) or "").strip()
                     for k in ("scan_date", "scan_slot", "ticker", "strategy")}
                    for r in csv.DictReader(f)]
    except Exception as e:
        log(f"⚠ CSV読込失敗: {e}")
        return []


def load_zaraba_seen(csv_path, today):
    """今日のザラ場の回がもう記録したもの {日付_銘柄_戦略}。

    ★2026-12-23★ 以前は朝昼夕の回の行も「通知済み」に数えていた。朝昼夕の回は Issue しか出さず
    メールは送らないので、そちらが先に見つけた銘柄は**メールが一度も出なかった**。
    数えるのはザラ場の行だけにする。
    """
    return {f"{today}_{r['ticker']}_{r['strategy']}" for r in _signal_rows(csv_path)
            if r["scan_date"] == today and r["scan_slot"] == ZARABA_SLOT}


def split_by_mail(new_signals, csv_path, today):
    """(メールで知らせるもの, 継続として添えるだけのもの) に分ける。

    決まり: 点灯が続いている間に、メールは1回だけ。
      ・今日初めて点いた                          → 知らせる
      ・前から続いているが、まだ一度もメールしていない → 知らせる（late_mail=True）
      ・前から続いていて、ザラ場の回が記録済み         → 知らせない
    ザラ場の回が初めて記録したときに必ずメールするので、「続いている間にザラ場の行があるか」で分かる。
    continuing / run_day は daily_scanner.annotate_continuation が付けたもの（継続の定義は変えない）。
    """
    rows = _signal_rows(csv_path)
    dates = sorted({r["scan_date"] for r in rows if r["scan_date"] and r["scan_date"] < today})
    zaraba = {(r["scan_date"], r["ticker"], r["strategy"]) for r in rows
              if r["scan_slot"] == ZARABA_SLOT}
    fresh, continuing = [], []
    for s in new_signals:
        if not s.get("continuing"):
            fresh.append(s)
            continue
        run = dates[-(s["run_day"] - 1):]
        if any((d, s["ticker"], s["strategy"]) in zaraba for d in run):
            continuing.append(s)
        else:
            s["late_mail"] = True
            fresh.append(s)
    return fresh, continuing


def append_signals_csv(csv_path, new_signals, result, full_csv_path=None):
    """新規シグナルだけを signals_log.csv に追記(空レコードは書かない=ゴミ抑制)

    公開側(csv_path)には公開列だけ、非公開側(full_csv_path)には全列を書く。
    full_csv_path が無い・置き場が無いときは公開側だけ(全列は公開側に書かない)。"""
    ts = result.get("timestamp", datetime.now().isoformat())
    scan_date = ts[:10]
    rows = []
    for s in new_signals:
        rows.append({
            "scan_timestamp": ts,
            "scan_date": scan_date,
            "scan_slot": ZARABA_SLOT,
            "regime": result.get("regime", ""),
            "is_halt": "Y" if result.get("is_halt") else "N",
            "halt_reason": result.get("halt_reason", "") or "",
            "vix": result.get("vix", ""),
            "n225": result.get("n225", ""),
            "strategy": s["strategy"],
            "ticker": s["ticker"],
            "name": s["name"],
            "sector": s["sector"],
            "entry_price": s["entry_price"],
            "stop_price": s["stop_price"],
            "target_price": s["target_price"],
            "shares": s["shares"],
            "cost": s["cost"],
            "hold_days": s["hold_days"],
            "info": s["info"],
            "signal_id": f"{scan_date}_{s['ticker']}_{s['strategy']}_{ZARABA_SLOT}",
        })
    if rows:
        sl.append_split(csv_path, full_csv_path, rows)
        log(f"📝 signals_log.csv に {len(rows)}件追記")


# ============================================================================
# ③ 通知 ― メール(Gmail SMTP) + Discord(Webhook)
# ============================================================================
def get_mail_config():
    user = os.environ.get("GMAIL_USER")
    pw = os.environ.get("GMAIL_APP_PASSWORD")
    to = os.environ.get("NOTIFY_TO") or user
    return user, pw, to


def get_discord_url():
    return os.environ.get("DISCORD_WEBHOOK_URL")


def send_email(subject, body):
    user, pw, to = get_mail_config()
    if not user or not pw:
        return None  # 未設定(スキップ)
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = user
    msg["To"] = to
    try:
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ctx, timeout=30) as smtp:
            smtp.login(user, pw)
            smtp.sendmail(user, [to], msg.as_string())
        log(f"✉ メール送信成功 → {to}")
        return True
    except Exception as e:
        log(f"⚠ メール送信失敗: {e}")
        return False


def send_ntfy(title, body):
    """ntfy.sh プッシュ通知(スマホアプリでトピック購読するだけ・登録不要)
       日本語/絵文字対応のため JSON publish API を使用"""
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        return None  # 未設定(スキップ)
    try:
        res = requests.post(
            "https://ntfy.sh",
            json={
                "topic": topic,
                "title": title,
                "message": body[:3800],  # 無料枠の上限(4KB)対策
                "priority": 4,           # high: 通知音あり
                "tags": ["chart_with_upwards_trend"],
            },
            timeout=15,
        )
        if res.status_code == 200:
            log("📲 ntfy送信成功")
            return True
        log(f"⚠ ntfy送信失敗: HTTP {res.status_code} {res.text[:120]}")
        return False
    except Exception as e:
        log(f"⚠ ntfy送信失敗: {e}")
        return False


def send_discord(text):
    url = get_discord_url()
    if not url:
        return None  # 未設定(スキップ)
    try:
        # Discordは1メッセージ2000文字まで。コードブロックで等幅表示。
        content = "```\n" + text[:1900] + "\n```"
        res = requests.post(url, json={"content": content}, timeout=15)
        if res.status_code in (200, 204):
            log("💬 Discord送信成功")
            return True
        log(f"⚠ Discord送信失敗: HTTP {res.status_code} {res.text[:120]}")
        return False
    except Exception as e:
        log(f"⚠ Discord送信失敗: {e}")
        return False


def notify_all(subject, body):
    """設定済みの全チャネル(メール/Discord/ntfy)に送信。1つでも成功すれば True。"""
    results = []
    r_mail = send_email(subject, body)
    r_disc = send_discord(f"{subject}\n\n{body}")
    r_ntfy = send_ntfy(subject, body)
    for r in (r_mail, r_disc, r_ntfy):
        if r is not None:
            results.append(r)
    if not results:
        log("⚠ 通知先が未設定です(GMAIL_* / DISCORD_WEBHOOK_URL / NTFY_TOPIC のいずれも無し)")
        return False
    return any(results)


def format_body(new_signals, result, continuing=None):
    now = datetime.now()
    lines = []
    lines.append(f"🎯 新規買いシグナル {len(new_signals)}件  ({now.strftime('%m/%d %H:%M')})")
    lines.append(f"地合い: {result.get('regime', '?')}"
                 + ("  🔴HALT中" if result.get("is_halt") else ""))
    if result.get("vix"):
        lines.append(f"VIX: {result['vix']:.1f}")
    lines.append("=" * 36)
    lines.append("【SBIにこのまま発注】①買い+②損切りはIFDOCOで一括が安全")
    for s in new_signals:
        em = STRAT_EMOJI.get(s["strategy"], "・")
        order = ENTRY_ORDER.get(s["strategy"], "買い")
        lines.append("")
        lines.append(f"{em} {s['name']} ({s['ticker']}) [{s['strategy']}]")
        if s.get("late_mail"):
            lines.append(f"  ※{s['run_day']}日目(前の営業日までに点灯・メールは今回が初めて)。"
                         "すでに持っているなら何もしない")
        lines.append(f"  ① {order}   : ¥{s['entry_price']:,.1f}")
        lines.append(f"  ② 損切り(逆指値): ¥{s['stop_price']:,.1f}")
        if s["strategy"] == "MOMENTUM":
            # ★trail本番採用: +10%固定利確をやめ高値-10%トレールで伸ばす(検証済みPF 2.03)
            lines.append(f"  出口   : 高値-10%トレール(逆指値は朝ダイジェストで毎日更新)")
        else:
            lines.append(f"  目標   : ¥{s['target_price']:,.1f}")
        lines.append(f"  株数   : {s['shares']:,}株 (¥{s['cost']:,.0f})")
        lines.append(f"  根拠   : {s['info']}")
    # ★2026-09-30: 前営業日から続いているものは、発注指示と混ぜずに最後にまとめる
    if continuing:
        lines.append("")
        lines.append("=" * 36)
        lines.append(f"🔁 継続中 {len(continuing)}件(新しい買い指示ではありません)")
        lines.append("  持っているなら何もしない / 未約定なら同じ指示がまだ有効")
        for s in sorted(continuing, key=lambda x: -x.get("run_day", 1)):
            lines.append(f"  ・{s['name']} ({s['ticker']}) [{s['strategy']}] "
                         f"{s.get('run_day', 2)}日目 ¥{s['entry_price']:,.1f}")
    lines.append("")
    lines.append("=" * 36)
    lines.append("①逆指値買い=指定値以上で自動約定 / 指値買い=指定値以下で約定")
    lines.append("※yfinance遅延(約15-20分)。発注前にSBIの板で現在値を確認。")
    return "\n".join(lines)


# ============================================================================
# ④ 市場時間ゲート / ログ
# ============================================================================
def log(msg):
    """標準出力へ1行。**絵文字で落とさない。**

    CI（Ubuntu）は UTF-8 なのでそのまま出るが、Windows の既定コンソールは
    cp932 で「⚠」「💰」などを出せず UnicodeEncodeError で**処理ごと止まる**。
    ログのために本処理が死ぬのは本末転倒なので、出せない文字は落として続ける。
    """
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        enc = (getattr(sys.stdout, "encoding", None) or "utf-8")
        print(line.encode(enc, "replace").decode(enc, "replace"), flush=True)


def market_open_now(force=False):
    if force:
        return True
    now = datetime.now()
    if now.weekday() >= 5:
        return False
    t = now.hour * 60 + now.minute
    return (9 * 60) <= t <= (15 * 60 + 30)  # 9:00〜15:30(東証・昼休み含め通し)


# ============================================================================
# ④-2 trades.json(クラウド同期されたトレード記録)の読み込み
# ============================================================================
TRAIL_PCT = 10.0  # MOMENTUMトレール幅%(バックテスト検証済み: 8〜15%全幅でfixedに優位、10%採用)


def load_trades_json(path="trades.json"):
    """trades.json から (保有中, クローズ済み, 読めたか) を返す。

    ★第3の戻り値 balance_linked が False のときは「縮退している」★
    非公開リポジトリの checkout は continue-on-error で続行するので、
    失敗しても処理は止まらない。**止まらないから気づけない**のが厄介で、
    実際 2026-09 に GH_PAT が失効したまま初期資金で計算し続けていた。
    以前はファイルが無いとログすら出さずに空を返していた（§23-11）。

    残高はシグナルの足切り（shares >= 100）に効くので、
    縮退したまま黙って動かさない。必ず印字し、出力にも残す。
    """
    if not path:
        return [], [], False
    if not os.path.exists(path):
        log(f"⚠ 残高連動なし: {path} がありません（初期資金のまま計算します）")
        return [], [], False
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        trades = data.get("trades", data if isinstance(data, list) else [])
        opens = [t for t in trades if t.get("status") == "OPEN"]
        closed = [t for t in trades if t.get("status") == "CLOSED"]
        return opens, closed, True
    except Exception as e:
        log(f"⚠ 残高連動なし: trades.json 読込失敗: {e}（初期資金のまま計算します）")
        return [], [], False


def capital_from_trades(base_capital, path="trades.json"):
    """残高連動資金 = 初期資金 + 確定損益合計(1%リスクを実残高に追随させる)

    戻り値: (資金, balance_linked)
    """
    _, closed, linked = load_trades_json(path)
    realized = sum(float(t.get("pnl") or 0) for t in closed)
    return base_capital + realized, linked


# ============================================================================
# ④-3 朝のダイジェスト(保有のトレール逆指値を計算 → メール + stops.json)
# ============================================================================
def calc_today_stop(trade, hist_df):
    """保有1件の「今日の逆指値」を返す (eff_stop, peak)。
       MOMENTUM: max(初期ストップ, エントリー以降の高値×(1-10%)) … 切上げのみ。
       その他戦略: 登録済みストップのまま(トレール検証はMOMENTUMのみ)。"""
    entry = float(trade.get("entry_price") or 0)
    stop0 = float(trade.get("stop_price") or 0)
    strategy = (trade.get("strategy") or "").upper()
    peak = entry
    if hist_df is not None and len(hist_df):
        try:
            h = hist_df
            ed = trade.get("entry_date") or ""
            if ed:
                h = hist_df[hist_df.index >= pd.Timestamp(ed)]
            if len(h):
                peak = max(peak, float(h["High"].max()))
        except Exception:
            pass
    if strategy == "MOMENTUM" and entry > 0:
        eff = max(stop0, peak * (1 - TRAIL_PCT / 100.0))
    else:
        eff = stop0
    return round(eff, 1), round(peak, 1)


def build_breakout_watchlist(max_gap_pct=4.0, top_n=12,
                             capital=1_000_000, risk_pct=1.0, regime="BULLISH",
                             sp500_change_1d=0.0, sp500_change_3d=0.0):
    """寄り前(8:05)に分かる MOMENTUM ブレイク候補リストを作る。
       MOMENTUMと同じ上昇トレンド条件(終値>MA50 かつ 終値>MA200)で、
       20日高値(pivot)の直下にいる=「今日ブレイクしたら買い」の銘柄を抽出する。
         逆指値買い = pivot(20日高値) / 損切り = pivot×0.95(-5%)
       ★本番scan()と同じ建玉サイズ判定(calc_shares)を通し、リスク%で100株買えない
         銘柄(高額株/除外セクター等)は除外=実際に発注できる候補だけ残す。
       戻り値: (dictのリスト(gap昇順), 騰落レシオ等のbreadth辞書orNone)。"""
    out = []
    br_up, br_dn = {}, {}   # 📡 騰落レシオ用: 日付→値上がり/値下がり銘柄数(直近25営業日)
    # ★相場フィルタ(2026-09-12)用: 今日の売りシグナル(20日安値ブレイク)本数。
    #   まだ判定には使わない=数えて表示するだけ。フォワード1四半期の観察用。
    #   詳細: 相場フィルタ検証/判定_相場フィルタ_2026-09-12.md
    short_sig_count = 0
    short_sig_names = []
    items = list(ds.STOCKS.items())
    total = len(items)
    for i, (ticker, meta) in enumerate(items):
        if isinstance(meta, (tuple, list)):
            name = meta[0]
            sector = meta[1] if len(meta) > 1 else ""
        else:
            name, sector = str(meta), ""
        if i and i % 50 == 0:
            log(f"  監視リスト走査 …{i}/{total}")
        try:
            df = ds.fetch_stock_data(ticker)
            if df is None or len(df) < 200:
                continue
            # 📡 騰落レシオの集計(トレンド条件で弾かれる前に・全銘柄対象)
            try:
                rets_b = df["Close"].dropna().tail(26).pct_change().dropna().tail(25)
                for dt_b, r_b in rets_b.items():
                    k_b = str(dt_b.date())
                    if r_b > 0:
                        br_up[k_b] = br_up.get(k_b, 0) + 1
                    elif r_b < 0:
                        br_dn[k_b] = br_dn.get(k_b, 0) + 1
            except Exception:
                pass
            df = ds.prepare_indicators(df)

            # ★売りシグナル本数のカウント(トレンド条件で弾かれる前に・全銘柄対象)
            #   買い候補の抽出とは無関係。数えるだけで採否には影響しない。
            try:
                if ds.is_short_signal(df, sp500_change_1d, sp500_change_3d):
                    short_sig_count += 1
                    if len(short_sig_names) < 8:
                        short_sig_names.append(f"{name}({ticker.replace('.T', '')})")
            except Exception:
                pass

            idx = len(df) - 1
            close = float(df["Close"].iloc[idx])
            ma50 = df["MA50"].iloc[idx]
            ma200 = df["MA200"].iloc[idx]
            if pd.isna(ma50) or pd.isna(ma200):
                continue
            if close < ma200 or close < ma50:
                continue  # MOMENTUMと同じ上昇トレンド条件
            pivot = df["High"].iloc[max(0, idx - 20):idx].max()
            if pd.isna(pivot) or pivot <= 0:
                continue
            pivot = float(pivot)
            gap = (pivot - close) / close * 100.0
            # gap<=0 は既にブレイク済み(=ザラ場通知で拾う)。ここは未到達の近接候補に絞る。
            if gap <= 0 or gap > max_gap_pct:
                continue
            # ★v2.8.1: 新高値型フィルタ(本番scan()のMOMENTUM判定と同一基準)
            #   ブレイク時の約定価格≒pivotが52週高値の95%未満の候補は、
            #   ブレイクしてもスキャナーがシグナルを出さないため監視リストにも載せない
            high_52w = df["High"].iloc[max(0, idx - 252):idx + 1].max()
            if pd.isna(high_52w) or high_52w <= 0 or pivot < float(high_52w) * 0.95:
                continue
            stop = pivot * 0.95
            # 本番scan()と同じ建玉サイズ判定。100株未満(=高額株/除外セクター)は表示しない。
            shares, cost = ds.calc_shares(capital, risk_pct, pivot, stop,
                                          "MOMENTUM", regime, sector=sector)
            if shares < 100:
                continue
            out.append({
                "ticker": ticker, "name": name, "sector": sector,
                "close": round(close, 1), "pivot": round(pivot, 1),
                "stop": round(stop, 1), "gap": round(gap, 2),
                "shares": int(shares), "cost": int(round(cost)),
            })
        except Exception:
            continue
    breadth = None
    try:
        days = sorted(set(br_up) | set(br_dn))[-25:]
        if len(days) >= 20:
            tot_up = sum(br_up.get(d, 0) for d in days)
            tot_dn = sum(br_dn.get(d, 0) for d in days)
            last = days[-1]
            breadth = {
                "adv_dec_ratio25": round(tot_up / tot_dn * 100) if tot_dn else None,
                "today_adv": br_up.get(last, 0),
                "today_dn": br_dn.get(last, 0),
                "breadth_date": last,
            }
    except Exception:
        breadth = None
    # ★売りシグナル本数は騰落レシオの成否に関係なく必ず載せる
    #   (breadth は直近25営業日が揃わないと None になるため、別に組み立てる)
    if breadth is None:
        breadth = {}
    breadth["short_signals"] = short_sig_count
    breadth["short_signal_names"] = short_sig_names
    out.sort(key=lambda x: x["gap"])
    return out[:top_n], breadth


# 安全網の schedule 回は、この時刻(JST)より前なら送らない。
#   本筋は Worker の 07:15 dispatch。GitHub の schedule は前日の回が翌朝 03:03 や
#   07:01 に動くことがあり、dispatch より先に送って二重送信になっていた(12/03・12/04)。
#   07:40 は「07:15 の dispatch が終わって stops.json を書き戻した後」の目安。
DIGEST_SCHEDULE_NOT_BEFORE = (7, 40)


def digest_sent_today(stops_path, today):
    """stops.json の updated が today(date)なら「本日分は送信済み」。読めなければ False"""
    if not os.path.exists(stops_path):
        return False
    try:
        with open(stops_path, encoding="utf-8") as f:
            prev_updated = json.load(f).get("updated", "") or ""
        return prev_updated[:10] == today.strftime("%Y-%m-%d")
    except Exception:
        return False


def digest_gate(now, sent_today, force=False, dry_run=False, schedule_gate=False):
    """朝ダイジェストを送るか。(送る, 理由) を返す。now は JST の datetime。

    ・schedule_gate(安全網の schedule 回): 休場日・07:40 より前・本日送信済み なら送らない。
      force / dry_run が付いていても同日ガードは外さない(schedule 回は再送の意図がない)。
    ・それ以外(dispatch は --force 付き・手元の手動実行): 従来どおり。
      force か dry_run なら送る。どちらも無ければ同日ガードだけ見る。
    """
    if schedule_gate:
        if not is_bizday(now.date()):
            return False, f"{now:%Y-%m-%d} は東証の休場日"
        if (now.hour, now.minute) < DIGEST_SCHEDULE_NOT_BEFORE:
            h, m = DIGEST_SCHEDULE_NOT_BEFORE
            return False, f"安全網の schedule 回で {now:%H:%M} は {h:02d}:{m:02d} より前(本筋の dispatch を待つ)"
        if sent_today:
            return False, "本日分のダイジェストは送信済み(安全網の schedule 回)"
        return True, "安全網の schedule 回: 本日未送信なので送る"
    if force or dry_run:
        return True, "--force / --dry-run のため同日ガードを外して実行"
    if sent_today:
        return False, "本日分のダイジェストは送信済み(--force で再送可)"
    return True, "本日未送信"


def run_digest(trades_path="trades.json", stops_path="stops.json",
               base_capital=1_000_000, dry_run=False, force=False,
               watchlist=True, watch_gap=4.0, watch_top=12,
               watchlist_path="watchlist.json", schedule_gate=False, gate_now=None):
    """朝ダイジェスト: 保有の現在値/含み損益/今日の逆指値を1通のメールに。
       同時に stops.json を書き出してダッシュボードにも反映する。
       gate_now は送信判定だけに使う時刻の差し込み(テスト用。既定は現在時刻。Actions は TZ=Asia/Tokyo)。
       逆指値の計算・書き出しの日時は従来どおり後段の datetime.now() を使う。"""
    # 送るかの判定(同日二重送信ガード+安全網 schedule 回の時刻・営業日ガード)
    gate_now = gate_now or datetime.now()
    send, reason = digest_gate(gate_now, digest_sent_today(stops_path, gate_now.date()),
                               force=force, dry_run=dry_run, schedule_gate=schedule_gate)
    if not send:
        log(f"{reason} → スキップ")
        return
    log(f"送信判定: {reason}")

    opens, closed, balance_linked = load_trades_json(trades_path)
    realized = sum(float(t.get("pnl") or 0) for t in closed)
    capital = base_capital + realized
    if not balance_linked:
        # ★縮退を必ず印字する★（§23-11）。保有ポジションも読めていないので、
        # 逆指値の一覧が空になる。「今日は保有なし」と区別がつかないため明示する。
        log("⚠ 縮退: 残高・保有に連動できていません。初期資金で計算します")

    # 地合い(前日終値ベース)。gdは後段のPHYSICS計器盤でも使う
    regime, vix_now = "UNKNOWN", None
    gd = None
    try:
        gd = ds.fetch_global_data()
        regime, _ = ds.detect_market_regime(gd, datetime.now().date())
        vix = gd.get("^VIX")
        if vix is not None and len(vix):
            v = float(vix["Close"].iloc[-1])
            vix_now = v if v == v else None
    except Exception as e:
        log(f"⚠ 地合い取得失敗: {e}")

    # 前回の逆指値(切上げ表示用)
    prev = {}
    if os.path.exists(stops_path):
        try:
            with open(stops_path, encoding="utf-8") as f:
                prev = json.load(f).get("stops", {})
        except Exception:
            pass

    stops = {}
    hist_map = {}   # 保有銘柄の価格履歴(PHYSICS共振モニターで再利用)
    pos_lines = []
    raised = 0
    alerts = []
    for t in opens:
        ticker = t.get("ticker") or ""
        name = t.get("name") or ticker
        shares = int(t.get("shares") or 0)
        entry = float(t.get("entry_price") or 0)
        strategy = (t.get("strategy") or "?")
        em = STRAT_EMOJI.get(strategy, "・")

        hist = None
        cur = None
        try:
            hist = ds.yf.download(ticker, period="6mo", interval="1d",
                                  progress=False, auto_adjust=False)
            if hist is not None and len(hist):
                if isinstance(hist.columns, pd.MultiIndex):
                    hist.columns = hist.columns.get_level_values(0)
                cur = float(hist["Close"].dropna().iloc[-1])
        except Exception:
            pass

        hist_map[ticker] = hist
        eff_stop, peak = calc_today_stop(t, hist)
        tid = str(t.get("id") or ticker)
        prev_stop = None
        try:
            prev_stop = float(prev.get(tid, {}).get("stop") or 0) or None
        except Exception:
            pass

        stops[tid] = {"ticker": ticker, "name": name, "strategy": strategy,
                      "stop": eff_stop, "peak": peak,
                      "cur": round(cur, 1) if cur else None}

        pos_lines.append("")
        pos_lines.append(f"{em} {name} ({ticker.replace('.T','')}) [{strategy}] {shares}株")
        if cur and entry > 0:
            upnl = (cur - entry) * shares
            upct = (cur - entry) / entry * 100
            sign = "+" if upnl >= 0 else ""
            pos_lines.append(f"  現在値 ¥{cur:,.1f}  含み {sign}¥{upnl:,.0f} ({sign}{upct:.1f}%)")
        if eff_stop > 0:
            mark = ""
            if prev_stop and eff_stop > prev_stop:
                mark = f" ⬆ 切上げ(昨日 ¥{prev_stop:,.1f})"
                raised += 1
            pos_lines.append(f"  📌 今日の逆指値: ¥{eff_stop:,.1f}{mark}")
            if cur and cur <= eff_stop:
                alerts.append(f"🚨 {name}: 現在値が逆指値以下。寄りでの決済を検討")
        else:
            pos_lines.append("  (ストップ未設定 → ダッシュボードで設定推奨)")

    # 本文組み立て
    now = datetime.now()
    wd = ["月", "火", "水", "木", "金", "土", "日"][now.weekday()]
    lines = [f"☀️ 朝のダイジェスト {now.strftime('%m/%d')}({wd})"]
    lines.append(f"地合い: {regime}" + (f" / VIX {vix_now:.1f}" if vix_now else ""))
    if regime in ("BEARISH", "PANIC"):
        lines.append(f"⚠️ 地合い悪化中。新規は慎重に、保有は撤退も検討。")
    lines.append(f"推定残高: ¥{capital:,.0f}(確定損益 {'+' if realized>=0 else ''}¥{realized:,.0f})")
    lines.append("=" * 36)
    if opens:
        lines.append(f"━━ 保有 {len(opens)}件(SBIで逆指値を確認/訂正)━━")
        lines.extend(pos_lines)
        if alerts:
            lines.append("")
            lines.extend(alerts)
    else:
        lines.append("保有ポジションなし(trades.json 未同期の場合はダッシュボードで同期)")

    # ── 🧭 PHYSICS計器盤(2026-07-12移植・表示のみ=シグナル不変) ──
    #   移植元: 物理システム/physics_scanner_v0_6.py の L3共振/L2C暴落プロトコル/L2D暴落ハンター。
    #   10年BT検証でシグナルへの組み込み(弾性限界)は却下、警報表示のみ採用(CHANGELOG 2026-07-12)。
    physics = {}
    ph_lines = []
    # ① 共振モニター: 保有の8割以上が同時に下げた「全赤日」を直近10日で数える(3銘柄以上で有効)
    rets = {}
    for tk, h in hist_map.items():
        try:
            if h is not None and len(h) > 12:
                rets[tk] = h["Close"].pct_change()
        except Exception:
            pass
    if len(rets) >= 3:
        try:
            R = pd.DataFrame(rets).dropna(how="all").iloc[-10:]
            down_ratio = (R < 0).sum(axis=1) / R.notna().sum(axis=1)
            all_red = down_ratio >= 0.8
            red_count = int(all_red.sum())
            red_dates = [d.strftime("%m/%d") for d in all_red.index[all_red]][-3:]
            res_alert = red_count >= 2
            physics["resonance"] = {"alert": res_alert, "red_count": red_count,
                                    "red_dates": red_dates, "n": len(rets)}
            if res_alert:
                ph_lines.append(f"🔴 共振警報: 直近10日に全赤{red_count}回({', '.join(red_dates)})")
                ph_lines.append("   → 保有が1つの塊として動いています。新規は控えめに(建玉半分目安)")
            else:
                ph_lines.append(f"🟢 共振: 直近10日の全赤{red_count}回 → 分散は生きている")
        except Exception as e:
            log(f"⚠ 共振モニター計算失敗: {e}")
    # ②③ 日経の計器: 暴落ハンター(-15%発報/-10%監視) + 暴落プロトコル(前日-4% or 2日-6%)
    try:
        n225 = gd.get("^N225") if gd else None
        if n225 is not None and len(n225) > 130:
            c = n225["Close"]
            close = float(c.iloc[-1])
            ma25 = float(c.rolling(25).mean().iloc[-1])
            dev = (close - ma25) / ma25 * 100
            r = c.pct_change() * 100
            d1 = float(r.iloc[-1])
            d2 = float(r.iloc[-2:].sum())
            status = "fire" if dev <= -15 else ("watch" if dev <= -10 else "calm")
            physics["hunter"] = {"dev": round(dev, 1), "status": status,
                                 "ma25": round(ma25), "stop": round(close * 0.88)}
            if status == "fire":
                ph_lines.append(f"🎯 暴落ハンター発報: 日経の25日線乖離 {dev:+.1f}%(発報ライン-15%)")
                ph_lines.append(f"   92年で14回・勝率93%・平均+6.4%の系統バネ領域。翌営業日寄りで指数ETF、")
                ph_lines.append(f"   出口=25日線タッチ({ma25:,.0f})or30営業日、災害損切り-12%({close*0.88:,.0f})")
            elif status == "watch":
                ph_lines.append(f"⚠ 暴落ハンター接近中: 日経の25日線乖離 {dev:+.1f}%(発報-15%)。待機現金の準備を")
            else:
                ph_lines.append(f"🟢 暴落ハンター: 日経の25日線乖離 {dev:+.1f}%(発報-15%/監視-10%) → 平常")
            crash_active = (d1 <= -4.0) or (d2 <= -6.0)
            if crash_active:
                rv = c.pct_change().rolling(20).std()
                pre = rv.rank(pct=True).iloc[-120:-60]
                pre_pct = float(pre.median() * 100) if len(pre) else 50.0
                calm_born = pre_pct < 25
                physics["crash"] = {"active": True, "d1": round(d1, 1), "d2": round(d2, 1),
                                    "calm_pctile": round(pre_pct),
                                    "type_hint": "一撃型候補" if calm_born else "余震型候補"}
                ph_lines.append(f"🚨 暴落プロトコル起動(前日{d1:+.1f}% / 2日{d2:+.1f}%)")
                ph_lines.append("   [鉄則] 今日は投げ売りも新規も禁止(Day0-1は何もしない)")
                ph_lines.append(f"   [型判定] 直前60-120日の静けさ: {pre_pct:.0f}%ile → "
                                + ("静けさ由来=一撃型候補" if calm_born else "緊張由来=余震型候補"))
                ph_lines.append("   一撃型→VIX急速沈静+半値戻しで再開 / 余震型→VIX高値切り下げ2回まで新規凍結")
    except Exception as e:
        log(f"⚠ PHYSICS計器盤の計算失敗: {e}")

    if ph_lines:
        lines.append("")
        lines.append("=" * 36)
        lines.append("━━ 🧭 相場計器盤(PHYSICS・表示のみ)━━")
        lines.extend(ph_lines)

    # ── 今日のブレイク監視リスト(寄り前に逆指値買いを仕込む用) ──
    watch = []
    breadth = None
    market = {}
    if watchlist:
        log("📈 ブレイク監視リストを作成中 …(全銘柄スキャン)")
        try:
            # 売りシグナル本数のカウントに使う(買い側の米国フィルタと同じ値)
            sp1d, sp3d = ds.sp500_changes(gd)
            watch, breadth = build_breakout_watchlist(max_gap_pct=watch_gap, top_n=watch_top,
                                                      capital=capital, regime=regime,
                                                      sp500_change_1d=sp1d,
                                                      sp500_change_3d=sp3d)
        except Exception as e:
            log(f"⚠ 監視リスト作成失敗: {e}")
        # 📡 相場状況(ダッシュボードの相場パネル用・指数と騰落レシオのみ=個人情報なし・公開可)
        try:
            n225_m = gd.get("^N225") if gd else None
            if n225_m is not None and len(n225_m) > 210:
                c_m = n225_m["Close"]
                close_m = float(c_m.iloc[-1])
                ma25_m = float(c_m.rolling(25).mean().iloc[-1])
                ma75_m = float(c_m.rolling(75).mean().iloc[-1])
                ma200_m = float(c_m.rolling(200).mean().iloc[-1])
                chg1m_m = (close_m / float(c_m.iloc[-22]) - 1) * 100
                rv_m = c_m.pct_change().rolling(20).std()
                calm_m = float(rv_m.rank(pct=True).iloc[-1] * 100)
                market = {"nikkei": round(close_m),
                          "dev25": round((close_m - ma25_m) / ma25_m * 100, 1),
                          "dev75": round((close_m - ma75_m) / ma75_m * 100, 1),
                          "dev200": round((close_m - ma200_m) / ma200_m * 100, 1),
                          "chg_1m": round(chg1m_m, 1),
                          "vix": round(vix_now, 1) if vix_now else None,
                          "calm_pctile": round(calm_m),
                          "regime": regime}
        except Exception as e:
            log(f"⚠ 相場状況の計算失敗: {e}")
        # 騰落レシオと売りシグナル本数は、日経の計算が失敗しても必ず残す。
        # (元は上の try の中で merge していたため、日経が取れないと本数ごと消えていた。
        #  本数はフォワード観察の本体データなので落とさない)
        if breadth:
            market.update(breadth)
        lines.append("")
        lines.append("=" * 36)
        lines.append(f"━━ 今日のブレイク監視 {len(watch)}件(20日高値の直下=逆指値買い候補)━━")
        # 日経の計算が失敗しても本数行だけは出せるよう、キーの有無で判定する
        if market.get("nikkei"):
            adr = market.get("adv_dec_ratio25")
            lines.append(f"相場: 日経{market['nikkei']:,}(25MA{market['dev25']:+.1f}%)"
                         + (f" / 騰落レシオ25日 {adr}" if adr else "")
                         + f" / 静けさ{market['calm_pctile']}%ile")
        # ★売りシグナル本数(2026-12-12〜 相場フィルタとして本番ON。判定は ds.apply_market_filter)
        ss = market.get("short_signals")
        if ss is not None:
            note = "" if regime in ("BEARISH", "PANIC") else "(強気・中立では判定に使いません)"
            lines.append(f"売りシグナル(20日安値ブレイク): {ss}件 {note}")
            if ss and regime in ("BEARISH", "PANIC"):
                if ds.market_filter_enabled():
                    lines.append("  ※相場フィルタの対象です。弱気・暴落でこれが1件以上出ている回は、")
                    lines.append("    新規買いシグナルを出しません(検証では最大DDが半減)。")
                else:
                    lines.append("  ※相場フィルタは停止中(MARKET_FILTER=off)です。")
            names = market.get("short_signal_names") or []
            if names:
                lines.append("  内訳: " + "、".join(names[:6])
                             + ("…" if ss > len(names[:6]) else ""))
        if regime != "BULLISH":
            lines.append(f"※地合いは{regime}。BULLISH以外だと当日MOMENTUMは原則発動しません(参考表示)。")
        if watch:
            for w in watch:
                lines.append("")
                lines.append(f"🚀 {w['name']} ({w['ticker'].replace('.T','')}) "
                             f"あと{w['gap']:.1f}%でブレイク")
                lines.append(f"  ① 逆指値買い : ¥{w['pivot']:,.1f}(現値¥{w['close']:,.1f})")
                lines.append(f"  ② 損切り(逆指値): ¥{w['stop']:,.1f}")
                lines.append(f"  株数   : {w['shares']:,}株 (¥{w['cost']:,.0f})")
            lines.append("")
            lines.append("→ 寄り前にSBIで①逆指値買い+②損切りをIFDOCOで仕込むと張り付き不要。")
        else:
            lines.append("(20日高値の直下にいる銘柄なし。今日は様子見)")

    lines.append("")
    lines.append("=" * 36)
    lines.append("※MOMENTUMは高値-10%トレール。逆指値は切上げのみ(下げない)。")
    lines.append("※価格は前日終値ベース。発注前にSBIの板で確認。")
    body = "\n".join(lines)

    ph_mark = ""
    if physics.get("crash", {}).get("active"):
        ph_mark += "🚨暴落P"
    if physics.get("hunter", {}).get("status") == "fire":
        ph_mark += "🎯ハンター"
    if physics.get("resonance", {}).get("alert"):
        ph_mark += "🔴共振"
    subject = (f"☀️ 朝ダイジェスト 保有{len(opens)}件"
               + (f"・逆指値切上げ{raised}件" if raised else "")
               + (f"・監視{len(watch)}件" if watch else "")
               + f" ({regime})"
               + (f" {ph_mark}" if ph_mark else ""))

    # stops.json 書き出し(ダッシュボードの「今日の逆指値」表示用)
    if not dry_run:
        try:
            with open(stops_path, "w", encoding="utf-8") as f:
                json.dump({"updated": now.isoformat(timespec="seconds"),
                           "regime": regime, "stops": stops,
                           "physics": physics}, f, ensure_ascii=False)
            log(f"📌 stops.json 書き出し: {len(stops)}件 + PHYSICS計器盤")
        except Exception as e:
            log(f"⚠ stops.json 保存失敗: {e}")

    # ダッシュボードの「狙い」タブ用に監視リストを公開JSONへ書き出す
    #   個人情報を含まない市場データなので dry-run でも書き出す(手元での確認用)。
    if watchlist:
        try:
            with open(watchlist_path, "w", encoding="utf-8") as f:
                json.dump({"updated": now.isoformat(timespec="seconds"),
                           "regime": regime, "capital": capital,
                           "balance_linked": bool(balance_linked),
                           "gap_max": watch_gap, "items": watch,
                           "market": market},
                          f, ensure_ascii=False)
            log(f"🎯 watchlist.json 書き出し: {len(watch)}件 + 相場状況")
        except Exception as e:
            log(f"⚠ watchlist.json 保存失敗: {e}")

    if dry_run:
        print("\n" + "-" * 50)
        print(f"Subject: {subject}")
        print(body)
        print("-" * 50 + "\n")
        return

    notify_all(subject, body)


# ============================================================================
# ⑤ 現在値の書き出し(ダッシュボードの prices.json 用)
# ============================================================================
def dump_prices(path, balance_linked=True):
    """全銘柄の最新値を一括取得して prices.json に書き出す(ダッシュボードの現在値表示用)"""
    tickers = list(ds.STOCKS.keys())
    prices = {}
    try:
        data = ds.yf.download(tickers, period="2d", interval="1d",
                              auto_adjust=False, progress=False,
                              group_by="ticker", threads=True)
    except Exception as e:
        log(f"⚠ prices一括取得失敗: {e}")
        return
    multi = isinstance(getattr(data, "columns", None), pd.MultiIndex)
    for tk in tickers:
        try:
            sub = data[tk] if multi else data
            close = sub["Close"].dropna()
            if len(close):
                prices[tk] = round(float(close.iloc[-1]), 1)
        except Exception:
            pass
    payload = {
        "updated": datetime.now().isoformat(timespec="seconds"),
        "count": len(prices),
        # False なら「残高に連動できていない＝初期資金で計算した回」。
        # free_scanner.json の stale と同じ扱いで、読む側が縮退に気づけるようにする
        "balance_linked": bool(balance_linked),
        "prices": prices,
    }
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        log(f"💹 prices.json 書き出し: {len(prices)}銘柄")
    except Exception as e:
        log(f"⚠ prices.json 保存失敗: {e}")


# ============================================================================
# ⑥ 1サイクル(スキャン → 新規シグナルだけ通知)
# ============================================================================
def run_once(capital, risk_pct, dry_run=False, force=False, log_csv=None, prices_json=None,
             balance_linked=True, full_log_csv=None):
    if not market_open_now(force=force):
        log("市場時間外のためスキップ(--force で強制実行可)")
        return

    if prices_json and not dry_run:
        dump_prices(prices_json, balance_linked=balance_linked)

    use_csv = bool(log_csv)
    seen = (load_zaraba_seen(log_csv, date.today().isoformat())
            if use_csv else load_seen_json())
    log(f"スキャン開始 …(重複排除: {'CSV ' + log_csv if use_csv else 'JSON'} / 既通知{len(seen)}件)")

    def progress(n, total, name):
        if n % 50 == 0 and n > 0:
            log(f"  …{n}/{total}")

    # 縮退しているときは単元の足切りを外す（欠落ではなく過剰の方向へ・§23 相談⑬）
    result = ds.scan(capital=capital, risk_pct=risk_pct, progress_callback=progress,
                     balance_linked=balance_linked)
    if "error" in result:
        log(f"⚠ スキャン失敗: {result['error']}")
        return

    scan_date = result.get("timestamp", datetime.now().isoformat())[:10]
    signals = result.get("signals", [])

    def is_new(s):
        if use_csv:
            return f"{scan_date}_{s['ticker']}_{s['strategy']}" not in seen
        return f"{s['ticker']}_{s['strategy']}" not in seen

    # new_signals = 今日まだ記録していないもの(同じ日の重複はここで消える)
    new_signals = [s for s in signals if is_new(s)]

    # ★2026-09-30: その中で、前営業日から続いているものを「継続」に分ける。
    #   継続は記録はするが、それ単独では通知しない(新規の顔で毎日届くのを止める)。
    #   判定は daily_scanner と共通の関数(ログ自体から計算・ログに列は足さない)。
    # ★2026-12-23: 継続でも、まだ一度もメールしていないものは1回だけ知らせる
    #   (引け後の夕の回で初めて点いた銘柄は、翌朝もう「継続」なので、メールが一度も出なかった)。
    if use_csv:
        ds.annotate_continuation(new_signals, log_csv, scan_date)
        fresh, continuing = split_by_mail(new_signals, log_csv, scan_date)
    else:
        fresh, continuing = list(new_signals), []
    log(f"スキャン完了: 地合い={result.get('regime')} "
        f"全{len(signals)}件 / 未記録{len(new_signals)}件"
        f"(知らせる{len(fresh)}・継続{len(continuing)})")

    if not new_signals:
        return

    for s in fresh:
        # Actions のログは公開。価格は出さない(銘柄と戦略だけ)
        log(f"  ★新規: {s['name']} ({s['ticker']}) [{s['strategy']}]")
    for s in continuing:
        log(f"  🔁継続: {s['name']} ({s['ticker']}) [{s['strategy']}] {s.get('run_day')}日目")

    subject = f"🎯 新規買いシグナル {len(fresh)}件 ({result.get('regime')})"
    body = format_body(fresh, result, continuing=continuing)

    if dry_run:
        log("--dry-run: 通知も記録もせず本文表示")
        if fresh:
            print("\n" + "-" * 50)
            print(f"Subject: {subject}")
            print(body)
            print("-" * 50 + "\n")
        else:
            log("  (新規が0件なので、本番ならこの回は通知しません)")
        return

    # ★2026-09-30: 記録と通知を切り離す。記録は**通知の成否に関係なく必ず全件**。
    #   以前は通知に成功したときだけ記録していたため、
    #   ・通知が全チャネル失敗した回のシグナルがログから消えていた(欠落に気づけない型の穴)
    #   ・継続を通知しないようにすると、継続ぶんの行までログから消えてしまう
    #   という2つの問題があった。ログは遵守率レポート・サイト履歴・相場フィルタ検証が読む。
    if use_csv:
        append_signals_csv(log_csv, new_signals, result, full_csv_path=full_log_csv)

    if fresh:
        if not notify_all(subject, body):
            log("⚠ 通知が全チャネルで失敗しました(シグナルは signals_log.csv に記録済み)")
    else:
        log("新規なし(継続のみ)のため通知しません")

    if not use_csv:
        for s in new_signals:
            seen.add(f"{s['ticker']}_{s['strategy']}")
        save_seen_json(seen)


# ============================================================================
# ⑥ 常駐ループ
# ============================================================================
def run_loop(capital, risk_pct, interval_min, dry_run=False, force=False, log_csv=None, prices_json=None,
             full_log_csv=None):
    log(f"常駐監視を開始(間隔{interval_min}分 / 平日9:00〜15:30)。Ctrl+Cで停止。")
    while True:
        try:
            run_once(capital, risk_pct, dry_run=dry_run, force=force,
                     log_csv=log_csv, prices_json=prices_json, full_log_csv=full_log_csv)
        except KeyboardInterrupt:
            log("停止しました。")
            break
        except Exception as e:
            log(f"⚠ サイクル例外: {e}")
        time.sleep(interval_min * 60)


# ============================================================================
def parse_args():
    p = argparse.ArgumentParser(description="ザラ場シグナル即時通知(メール+Discord)")
    p.add_argument("--once", action="store_true", help="1回だけ実行して終了")
    p.add_argument("--interval", type=int, default=15, help="ループ間隔(分・デフォルト15)")
    p.add_argument("--capital", type=float, default=1_000_000, help="運用資金(円)")
    p.add_argument("--risk", type=float, default=1.0, help="1トレードリスク(%)")
    p.add_argument("--log-csv", default=None,
                   help="signals_log.csv で重複排除&追記(GitHub Actions向け・公開列だけ)")
    p.add_argument("--full-log-csv", default=None,
                   help="全列の記録の追記先(非公開リポジトリの signals_log.csv)")
    p.add_argument("--prices-json", default=None,
                   help="全銘柄の最新値を prices.json に書き出す(ダッシュボードの現在値表示用)")
    p.add_argument("--digest", action="store_true",
                   help="朝ダイジェスト: 保有の逆指値(トレール)を計算してメール+stops.json")
    p.add_argument("--trades-json", default="trades.json",
                   help="トレード記録(クラウド同期)ファイル")
    p.add_argument("--stops-json", default="stops.json",
                   help="今日の逆指値の書き出し先")
    p.add_argument("--no-watchlist", action="store_true",
                   help="朝ダイジェストのブレイク監視リストを無効化(全銘柄スキャンを省く)")
    p.add_argument("--watch-gap", type=float, default=4.0,
                   help="監視リストの採用閾値: 20日高値まで何%以内か(デフォルト4.0)")
    p.add_argument("--watch-top", type=int, default=12,
                   help="監視リストの最大表示件数(デフォルト12)")
    p.add_argument("--watchlist-json", default="watchlist.json",
                   help="ブレイク監視リストの書き出し先(ダッシュボードの「狙い」タブ用・公開repo)")
    p.add_argument("--capital-from-trades", action="store_true",
                   help="資金を 初期資金+確定損益 に自動連動(推奨株数の計算が実残高に追随)")
    p.add_argument("--dry-run", action="store_true", help="通知せず判定のみ表示")
    p.add_argument("--force", action="store_true", help="市場時間ゲートを無視")
    p.add_argument("--schedule-gate", action="store_true",
                   help="朝ダイジェストの安全網(schedule)回: 休場日・JST 07:40 より前・本日送信済みなら送らない")
    p.add_argument("--test", action="store_true", help="全チャネルにテスト通知")
    return p.parse_args()


def main():
    args = parse_args()

    if args.test:
        ok = notify_all("✅ テスト通知 (realtime_notifier)",
                        "これは realtime_notifier.py の接続テストです。\n"
                        "メール / Discord のうち設定済みチャネルに届きます。")
        sys.exit(0 if ok else 1)

    if args.digest:
        # 朝ダイジェストは前日終値ベース(intraday差し替え不要)
        run_digest(trades_path=args.trades_json, stops_path=args.stops_json,
                   base_capital=args.capital, dry_run=args.dry_run, force=args.force,
                   watchlist=not args.no_watchlist,
                   watch_gap=args.watch_gap, watch_top=args.watch_top,
                   watchlist_path=args.watchlist_json,
                   schedule_gate=args.schedule_gate)
        return

    enable_intraday_fetch()

    capital = args.capital
    balance_linked = True
    if args.capital_from_trades:
        capital, balance_linked = capital_from_trades(args.capital, args.trades_json)
        if balance_linked:
            log("💰 残高連動資金で計算します(初期資金+確定損益・金額はログに出さない)")
        else:
            # ★縮退を必ず印字する★（free_scanner.json の stale と同じ扱い）
            log(f"⚠ 縮退: 残高に連動できていません。初期資金で計算します。"
                f"シグナルの足切り(shares>=100)がこの資金で決まるため、"
                f"本来より少なく出ている可能性があります")

    if args.once:
        run_once(capital, args.risk, dry_run=args.dry_run,
                 force=args.force, log_csv=args.log_csv, prices_json=args.prices_json,
                 balance_linked=balance_linked, full_log_csv=args.full_log_csv)
    else:
        run_loop(capital, args.risk, args.interval,
                 dry_run=args.dry_run, force=args.force,
                 log_csv=args.log_csv, prices_json=args.prices_json,
                 full_log_csv=args.full_log_csv)


if __name__ == "__main__":
    main()
