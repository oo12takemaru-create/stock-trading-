# -*- coding: utf-8 -*-
"""株レーダー 保有銘柄の「朝の1通」（希望者だけ・平日の朝 7:30 ごろ）

起動文: kaburadar\\起動文_実務_保有銘柄の朝の1通_2026-11-10.md

■ 流れ
  1. Supabase の kr_notify（確認済み・今日まだ送っていない人）を読む。申込み・確認・停止は kaburadar の api/board.js
  2. このリポジトリの docs/ の公開 JSON（前の晩までに出来ている分）から、銘柄ごとの「前営業日の出来事」を作る
  3. Resend で1通送り、last_sent を書く
     銘柄を登録していない人（codes が空＝「地合いと AI朝刊の結論だけ」で申し込んだ人・2026-11-13）には、
     温度計の判定と今朝の AI朝刊の結論（見立てと1行）を毎営業日1通（compose_market）。どちらも無い日は送らない
     銘柄を登録した人（2026-11-15 本人決定で「1通型」）にも毎営業日1通。上に地合い（compose_market と同じ中身）、
     その下に「あなたの銘柄」の節。出来事の無い日は「今日は登録銘柄に予定・大きな動きはありません」の1行。
     件名は出来事がある日だけ銘柄に触れる。地合いも AI朝刊も出来事も無い日は送らない
     切り替えの案内: 1通型の最初の1通（last_sent が無いか ONE_MAIL_SINCE より前）だけ、冒頭に一言とすぐ止められるリンク
  4. 確認されないまま7日たった申込みを消す（順番待ちの行は除く）

■ 出来事（1銘柄1〜2行。3つ目からは「ほか n 件」）
  P1 = 前営業日、P2 = その前の営業日、P3 = さらに前の営業日（東証の営業日・jp_bizday.py）
  - ストップ高/安（stophigh.json の recent[P1]）
  - 決算の発表（kessan_flash.json の (P2, P1] の日。疑わしい行＝suspect は出さない）。数字1行
  - ±5%以上の値動き（prices.json・trade_date が P1 のときだけ）。ストップ高/安の日は重ねない
  - 株式分割の発表（splits.json の recent・発表日が (P2, P1]・中止は除く）
  - 配当予想の修正（dividend_hist の決算短信で「修正の有無：有」・開示日が (P2, P1]）
  - 大量保有の報告（edinet_latest.json・提出日が (P3, P2]）。前回の割合がある報告は「保有割合 5.06% → 6.21%（増えた）」、新規は「新規 5.09%」
      EDINET の取り込み（edinet-daily）は朝 7:30 の後に前日ぶんを入れるので、7:30 の時点で揃っているのは
      P2 まで。1日遅れになるが、毎日同じ幅で数えるので取りこぼしも二重もない（提出日を書く）
  - 空売り残高の報告の新規・増加（karauri.json・report_date が P1 のとき）。JPX 由来の数値は出さず「報告がありました」だけ
  - 決算の予定（kessan.json）: 今日・明日（＝次の営業日）は毎日、今週のほかの日は週の最初の営業日だけ
  銘柄は出来事の重い順（決算の発表 → ストップ高/安・±5% → 空売り/大量保有/分割/配当 → 決算の予定）
  増収増益などの札は売上と営業利益の前年同期比（営業利益が無い会社は経常利益→純利益）。判定できなければ付けない
  地合いの段の最後に、今日・次の営業日の相場の予定（event_score.json の schedule・予定のある日だけ・yotei_line・2026-12-13）
  上に地合い（温度計・AI朝刊）、「あなたの銘柄」の節の頭にマイボードへのボタン。末尾にマイボード（AIに聞く・通知の銘柄を変える）・今日の発見のリンク、停止のリンク

■ 守り
  - prices.json の trade_date が前営業日でなければ**誰にも送らない**（古いデータで届けない・exit 1 で気づく）
  - 同じ日に二重に送らない（last_sent が今日の人は飛ばす）
  - 1日の上限 DAILY_CAP 通（上の「送信の設定」。今は60＝Resend の無料枠 100通/日をルールトレードの通知・ログインメールと共用）。
    WARN_AT（DAILY_CAP−10）を超えた日は警告、超える分は送らない
    1通型（2026-11-15）で確認済みの人は全員が毎営業日1通＝1日の通数は確認済みの人数（受付の上限＝api/board.js の NOTIFY.max）
  - 送り方（2026-11-29）: Resend のまとめ送り（/emails/batch・1回100通・1通ごとに List-Unsubscribe）。送れた組はすぐ last_sent を書く。
    Idempotency-Key（今日＋宛先の行の番号）で、やり直し・走り直しでも同じ組は二重に届かない。確認済みの読み込みは1,000行ずつ分けて全員
  - 順番待ち（api/board.js が上限を超えた申込みを未確認のまま last_sent=1970-01-01 で残す）は消さない（WAIT_DAYS 日で消す）
  - 表（kr_notify）が無い・RESEND_API_KEY が無いときは、何もせずに理由を出して終わる（exit 0）
  - 文面は事実だけ（推奨の言葉なし・「リアルタイム」なし）。BANNED に当たる行は落とす
  - 一斉配信（2026-12-12・notify_broadcast.py）: リポジトリ変数 MAIL_BROADCAST が on なら併用＝銘柄に出来事のある人は今までどおり
    通常メール（DAILY_CAP まで）、ほかの人とあふれた人は Resend の Broadcasts（通常メールの枠を使わない）。all は全員を一斉配信。
    dry-run / me は今までどおり送ったうえでの下見・試し。詳しくは notify_broadcast.py

■ 使い方
  python notify_morning.py                     # 送る（平日の朝・cron-worker から notify-morning.yml）
  python notify_morning.py --dry-run           # 誰に何を送るかを表示するだけ（送らない・書かない）
  python notify_morning.py --only me           # 本人（Secrets の NOTIFY_TO）の1通だけ送る（試し。確認済みの登録が要る）
  python notify_morning.py --preview 7203,6315 # Supabase を使わずに、その銘柄の文面を表示するだけ（--preview market で銘柄なしの文面）
  --today YYYY-MM-DD で「今日」を変えられる（試し用）。--preview に --html out.html を足すと HTML も書く
  --preview に --notice を足すと、切り替えの案内つき（1通型の最初の1通）の文面
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

from jp_bizday import is_bizday, next_bizday

HERE = Path(__file__).resolve().parent
DOCS = HERE / "docs"
SITE = "https://kaburadar.jp"
JST = timezone(timedelta(hours=9))
# ■ 送信の設定（2026-11-29・上限を外す準備）。Resend を Pro に上げた日に変えるのはここだけ
#   DAILY_CAP: 1日に送る上限。今は 60（Resend 無料枠 100通/日はルールトレードの通知・掲示板のログインメールと共用。統括 11/10）
#              Pro（1日の上限なし・月5万通）に上げた日に 2200（api/board.js の NOTIFY.max=2000 に余裕を足した数）にする
#   FROM:      送信元。kaburadar.jp を Resend で Verified にした日に "株レーダー <noreply@kaburadar.jp>" にする（api/board.js の MAIL_FROM も同じ日に）
#   SENDER_URL: 送信者の住所を載せたページ（about.html#sender）。住所を公開するまでは空＝メールにリンクを出さない
DAILY_CAP = 60
FROM = "株レーダー <noreply@ruletrade.jp>"
SENDER_URL = ""
WARN_AT = DAILY_CAP - 10  # これを超えた日は Actions に警告（メール・銘柄は出さない）
SENDER_NAME = "株レーダー（kaburadar.jp）運営 らいでぃん"
CONTACT_URL = f"{SITE}/contact.html"
BATCH = 100              # Resend のまとめ送り（/emails/batch）の1回の上限（公式: 1回100通まで）
BATCH_GAP = 0.3          # まとめ送りの間の待ち（秒）。Resend は1チーム10リクエスト/秒（ルールトレードと共用なので余裕を残す）
PAGE = 1000              # kr_notify を読む1回の行数（Supabase の上限に合わせて分けて読む）
# 順番待ち（api/board.js・2026-11-29）: 未確認の行で last_sent が 1970-01-01（WAIT_MARK）＝確認メールをまだ送っていない人。
#   順番が来て確認メールを送った行は last_sent＝送った日時（未確認のまま）。確認したら api/board.js が last_sent を空に戻す
WAIT_MARK = "1970-01-02T00:00:00Z"   # これより前の last_sent は「順番待ち」の印
WAIT_DAYS = 90           # 順番待ちのまま、この日数たった申込みは消す
MOVE_PCT = 5.0           # 値動きの閾値（前日比の絶対値）
MAX_LINES = 2            # 1銘柄の行数
UNCONFIRMED_DAYS = 7
ONE_DAYS = 7             # アーサーのひとことを出す日数（これより古い文は出さない）
UTM = "utm_source=notify&utm_medium=email"
HOLD_URL = f"{SITE}/hold.html?{UTM}"   # 「あなたの銘柄」の節のボタン（毎日サイトを開く入口）
# 1通型（銘柄を登録した人にも毎朝の地合い＋登録銘柄の出来事・2026-11-15 本人決定）に切り替えた日（JST）。
# 銘柄ありの人で last_sent が無いかこの日より前なら、その1通の冒頭に切り替えの案内を1回だけ出す（送ったら last_sent が進むので次からは出ない）。
# 表（kr_notify）に列を足さずに「初回だけ」を判定するため。マージが遅れて旧方式の1通がこの日以降に届いた人には案内が出ない
ONE_MAIL_SINCE = date(2026, 11, 16)
NO_EVENT_LINE = "今日は登録銘柄に予定・大きな動きはありません"
# 件名の「登録銘柄に決算1件」の数え方（出来事の順位 → 呼び名。数は銘柄の数）
EV_LABEL = {0: "決算", 1: "大きな値動き", 2: "大きな値動き", 3: "空売り残高の報告", 4: "大量保有の報告",
            5: "株式分割", 6: "配当予想の修正", 7: "決算の予定"}
WD = "月火水木金土日"
Q_JP = {"1Q": "第1四半期", "2Q": "第2四半期", "3Q": "第3四半期", "本決算": "本決算"}
STOP_JP = {"close_high": "終値ストップ高", "touch_high": "一時ストップ高",
           "close_low": "終値ストップ安", "touch_low": "一時ストップ安"}
REGIME_JP = {"BULLISH": "強気", "NEUTRAL": "中立", "BEARISH": "弱気", "PANIC": "パニック"}
AI_JP = {"attack": "攻め", "lean_attack": "やや攻め", "neutral": "中立", "lean_defense": "やや守り", "defense": "守り"}
# 文面に入れない言葉（推奨・断定・リアルタイム）。当たった行は落とす
BANNED = re.compile(r"買い時|売り時|買うべき|売るべき|おすすめ|オススメ|推奨|狙い目|チャンス|必ず|確実|絶対|急騰確定|リアルタイム")
# 件名に AI朝刊の見出しを入れるときの、より厳しい言葉の網（2026-12-12）。当たったら見出しは件名に入れない（本文の扱いは今までどおり）
SUBJECT_NG = re.compile(r"買い|売り|推奨|おすすめ|オススメ|必ず|リアルタイム|予想|狙い目|有望|チャンス|面白い|過熱|底|天井|警戒|要注意|儲か|資金流入|候補|割安|割高")
SUBJECT_HOOK_MAX = 30    # 件名に入れる見出しの長さの上限（スマホの受信一覧で見える長さ）
NAME_MAX = 12            # 件名に入れる社名の長さの上限
# 決算の予定の「あと◯営業日」（2026-12-12・決算シーズンに向けて）。今日・明日は今までどおり毎日、この営業日数の前にも1行
COUNTDOWN = (5, 3)
# 相場の予定の行（2026-12-13）: event_score.json の schedule（相場の暦・event-score.yml が毎月2日に作り直す）から
#   今日と次の営業日の予定を地合いの段に1行。対象は schedule にある種類だけ（大納会は schedule に無い。
#   権利付き最終日・権利落ち日は 3・6・9・12月末の分が入っている＝2026-12-13 に 6月末・12月末を足した）
YOTEI_KINDS = ("fomc", "boj", "sq", "sq_minor", "cpi", "payroll", "kenri", "kenri_ex", "topix")
YOTEI_STALE_DAYS = 45    # 月1回の更新が1回落ちたら（updated が45日より前）止まったとみなして行を出さない
YOTEI_MAX = 4            # 1行に載せる予定の数の上限（超えた分は「ほか n 件」）
YOTEI_SEND = (7, 30)     # 朝の1通の時刻。今日の予定でこれより前の時刻（FOMC の午前4:00 など）は「発表済み」
YOTEI_URL = f"{SITE}/calendar.html?{UTM}"


# ─────────────────────────────── 日付
def prev_biz(d):
    for _ in range(30):
        d -= timedelta(days=1)
        if is_bizday(d):
            return d
    raise ValueError(f"{d} の前の営業日が見つからない")


def md(iso):
    d = date.fromisoformat(iso[:10])
    return f"{d.month}/{d.day}"


def mdw(iso):
    d = date.fromisoformat(iso[:10])
    return f"{d.month}/{d.day}（{WD[d.weekday()]}）"


# ─────────────────────────────── 公開 JSON（docs/）
def load(name):
    p = DOCS / name
    if not p.exists():
        print(f"  {name}: 無い（この出来事は出さない）", file=sys.stderr)
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # 壊れた1本で全員の配信を止めない
        print(f"  {name}: 読めない {e}（この出来事は出さない）", file=sys.stderr)
        return None


def load_jsonl(name):
    p = DOCS / name
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


def oku(v):
    """決算短信の金額（百万円）を読める単位に（gen_stocks.py の _oku と同じ）"""
    if v is None:
        return "—"
    if abs(v) >= 1000000:
        return f"{v / 1000000:,.2f}兆円"
    if abs(v) >= 100:
        return f"{v / 100:,.1f}億円"
    return f"{v:,.0f}百万円"


def flash_verdict(it):
    """増収増益などの札。kessan_flash.py の verdict（売上と営業利益の前年同期比の符号）を使い、
    営業利益が無い会社（IFRS 等）は記録にある利益（経常利益→純利益）の前年同期比で判定する。判定できなければ None（付けない）"""
    if it.get("verdict"):
        return it["verdict"]
    s = it.get("sales_yoy")
    pr = next((it[k] for k in ("op_yoy", "ord_yoy", "np_yoy") if it.get(k) is not None), None)
    if s is None or pr is None:
        return None
    return ("増収" if s >= 0 else "減収") + ("増益" if pr >= 0 else "減益")


def holding_txt(e):
    """大量保有の1件の保有割合（先頭に空白）。2026-12-02: 前回の割合（edinet_latest.json の ratio_prev）があれば並べる。
      新規（大量保有報告書）     → 「 新規 5.09%」
      変更・訂正で前回の割合あり → 「 保有割合 5.06% → 6.21%（増えた）」（減った・変わらず）
      前回の割合が無い           → 「 6.21%」（今までどおり）。割合が無ければ空
    「買い増し」「売却」などの言葉は使わない（増えた・減った だけ）"""
    r, rp = e.get("ratio"), e.get("ratio_prev")
    if r is None:
        return ""
    if e.get("type") == "大量保有":
        return f" 新規 {r:.2f}%"
    if rp is None:
        return f" {r:.2f}%"
    a, b = round(rp, 2), round(r, 2)
    how = "増えた" if b > a else "減った" if b < a else "変わらず"
    return f" 保有割合 {rp:.2f}% → {r:.2f}%（{how}）"


# 出来事の順位（小さいほど重い。1銘柄の中の行の順）
#   0 決算の発表 / 1 ストップ高・安 / 2 ±5% / 3 空売り / 4 大量保有 / 5 分割 / 6 配当 / 7 決算の予定
# 銘柄の並びの段: 決算の発表 → ストップ高/安・±5% → 空売り/大量保有/分割/配当 → 決算の予定
TIER = {0: 0, 1: 1, 2: 1, 3: 2, 4: 2, 5: 2, 6: 2, 7: 3}


class Facts:
    """銘柄ごとの出来事。ev[code] = [(順位, 文), ...]（順位の小さいものから出す）"""

    def __init__(self, today):
        self.today = today
        self.p1 = prev_biz(today)
        self.p2 = prev_biz(self.p1)
        self.p3 = prev_biz(self.p2)
        self.ev = {}
        self.names = {}
        self.price_date = None
        self.regime = None
        self.one = {}          # code → (アーサーのひとこと, 日付)
        self.hakken = None     # 今日の発見の日付（前営業日のものがあるときだけ）
        self.ai = None         # 今朝の AI朝刊の結論 (見立て, 1行, 生成時刻)。今日の号があるときだけ（2026-11-13）
        self.call = None       # アーサーの今日の予想の1行（today_call から機械で組む・AI の文は入れない・2026-12-09）
        self.prev_call = None  # 前の営業日の今日の予想の答え合わせ1行（ai_record.json の call.rows・2026-12-20）
        self.scheduled = set() # 今日以降の決算の予定が kessan.json にある銘柄（2026-12-12）
        self.yotei = None      # 今日・次の営業日の相場の予定の1行（event_score.json の schedule・2026-12-13）
        self._ato = {}         # 決算またぎ帳（docs/kessan_ato/コード.json）を銘柄ごとに1回だけ読む
        self._done = set()     # ensure 済みの銘柄

    def add(self, code, rank, text):
        if BANNED.search(text):
            print(f"  {code}: 使わない言葉が入るので落とした: {text}", file=sys.stderr)
            return
        self.ev.setdefault(code, []).append((rank, text))

    def build(self):
        p1, p2, p3 = self.p1.isoformat(), self.p2.isoformat(), self.p3.isoformat()
        in12 = lambda d: p2 < (d or "")[:10] <= p1        # (P2, P1]
        in23 = lambda d: p3 < (d or "")[:10] <= p2        # (P3, P2]

        d = load("jpx_listed_codes.json") or {}
        nm = d.get("names")
        if isinstance(nm, dict):
            self.names.update(nm)
        elif isinstance(nm, list) and isinstance(d.get("codes"), list):
            self.names.update(dict(zip(d["codes"], nm)))

        # 株価（鮮度の関門。呼び出し側が price_date を見る）
        pr = load("prices.json") or {}
        self.price_date = pr.get("trade_date")
        stop_codes = set()
        sh = load("stophigh.json") or {}
        for it in (sh.get("recent") or {}).get(p1, []) if isinstance(sh.get("recent"), dict) else []:
            c, k = it.get("c"), it.get("k")
            if c and k in STOP_JP:
                stop_codes.add(c)
                chg = it.get("chg")
                self.add(c, 1, f"{STOP_JP[k]}（{md(p1)}" + (f"・前日比 {chg:+.1f}%" if chg is not None else "") + "）")
        if self.price_date == p1:
            for c, v in (pr.get("items") or {}).items():
                ch = v.get("c")
                if ch is None or v.get("stale") or c in stop_codes or abs(ch) < MOVE_PCT:
                    continue
                p = v.get("p")
                self.add(c, 2, f"{md(p1)}の値動き 前日比 {ch:+.1f}%" + (f"（終値 {p:,.0f}円）" if p else ""))

        # 決算の発表（数字1行）
        fl = load("kessan_flash.json") or {}
        for day in fl.get("days") or []:
            if not in12(day.get("d")):
                continue
            for it in day.get("items") or []:
                c = it.get("c")
                if not c or it.get("suspect"):
                    continue
                parts = [f"{a} {oku(it.get(k))}" + (f"（前年同期比 {it[k + '_yoy']:+.1f}%）" if it.get(k + "_yoy") is not None else "")
                         for a, k in (("売上高", "sales"), ("営業利益", "op"), ("純利益", "np")) if it.get(k) is not None]
                q = Q_JP.get(it.get("q"), it.get("q") or "")
                t = f"決算の発表（{q + '・' if q else ''}{md(day['d'])}）"
                if parts:
                    t += "：" + "・".join(parts)
                v = flash_verdict(it)
                if v:
                    t += f"（{v}）"
                self.add(c, 0, t)

        # 株式分割の発表
        sp = load("splits.json") or {}
        for e in sp.get("recent") or []:
            if e.get("code") and e.get("status") != "中止" and in12(e.get("ann")):
                r = e.get("ratio")
                self.add(e["code"], 5, f"株式分割の発表（{md(e['ann'])}" + (f"・1株→{format(r, 'g')}株" if r else "") + "）")

        # 配当予想の修正（決算短信の「直近に公表されている配当予想からの修正の有無：有」）
        idx = load("dividend_hist/index.json") or {}
        months = sorted({p1[:7], p2[:7]} & set(idx.get("months") or [p1[:7], p2[:7]]))
        seen = set()
        for m in months:
            for row in load_jsonl(f"dividend_hist/{m}.jsonl"):
                c = row.get("c")
                if not c or row.get("rev") != "有" or not in12(row.get("d")) or c in seen:
                    continue
                seen.add(c)
                fc = row.get("dps_fc")
                self.add(c, 6, f"配当予想の修正（{md(row['d'])}の決算短信" + (f"・年間 {fc:g}円の予想" if fc is not None else "") + "）")

        # 大量保有の報告（提出日が (P3, P2]・1日遅れ）
        ed = load("edinet_latest.json") or {}
        for c, docs in (ed.get("by_issuer") or {}).items():
            for e in docs or []:
                if not in23(e.get("d")):
                    continue
                who = (e.get("filer") or "").replace("株式会社", "").strip()
                typ = {"大量保有": "新規"}.get(e.get("type"), e.get("type") or "報告")
                self.add(c, 4, f"大量保有の報告（{typ}・{md(e['d'])}提出）"
                         + (f"：{who}" if who else "") + holding_txt(e))

        # 空売り残高の報告（新規・増加）。JPX 由来の数値・機関名は出さない
        ka = load("karauri.json") or {}
        if ka.get("report_date") == p1:
            # moves は動きの大きい100件だけなので、増加は銘柄ごとの合計の動き（stocks の d1＝その日の報告の差の合計）で見る
            kinds = {}
            for m in ka.get("moves") or []:
                if m.get("kind") == "new" and m.get("c"):
                    kinds.setdefault(m["c"], set()).add("new")
            for st in ka.get("stocks") or []:
                if st.get("c") and (st.get("d1") or 0) > 0:
                    kinds.setdefault(st["c"], set()).add("up")
            for c, ks in kinds.items():
                w = "・".join(x for x, k in (("新規の報告あり", "new"), ("合計が増加", "up")) if k in ks)
                self.add(c, 3, f"大口の空売り残高の新しい報告がありました（{w}・{md(p1)}公表）")

        # 決算の予定（今日・明日は毎日。今週のほかの日は週の最初の営業日だけ）
        ks = load("kessan.json") or {}
        t0 = self.today.isoformat()
        t1 = next_bizday(self.today).isoformat()
        first_of_week = self.p1.isocalendar()[:2] != self.today.isocalendar()[:2]
        fri = (self.today + timedelta(days=4 - self.today.weekday())).isoformat()
        # あと◯営業日（2026-12-12）: 今日から数えて COUNTDOWN 営業日後の日
        ahead, d_ = {}, self.today
        for k in range(1, max(COUNTDOWN) + 1):
            d_ = next_bizday(d_)
            if k in COUNTDOWN:
                ahead[d_.isoformat()] = k
        for day in ks.get("days") or []:
            dd = day.get("d") or ""
            if dd >= t0:
                self.scheduled.update(it["c"] for it in day.get("items") or [] if it.get("c"))
            if dd == t0:
                w = "今日"
            elif dd == t1:
                w = "明日" if (date.fromisoformat(t1) - self.today).days == 1 else f"次の営業日 {mdw(t1)}"
            elif first_of_week and t1 < dd <= fri:
                w = f"今週 {mdw(dd)}"
            elif dd in ahead:
                w = f"あと{ahead[dd]}営業日 {mdw(dd)}"
            else:
                continue
            for it in day.get("items") or []:
                if it.get("c"):
                    if it.get("n"):
                        self.names[it["c"]] = it["n"]
                    q = it.get("q") or ""
                    self.add(it["c"], 7, f"{w} 決算発表の予定" + (f"（{q}）" if q else ""))

        rd = load("radar.json") or {}
        if rd.get("regime"):
            self.regime = (rd["regime"], (rd.get("scanner_timestamp") or rd.get("updated") or "")[:16])

        # アーサーのひとこと（2026-11-11）。収集側の karte_ai_ingest.py が検査した文（JPX の数値は入っていない）。
        # 7日より古い文は出さない。各銘柄の最後の行に出す（出来事のある銘柄だけ＝メールに載る銘柄だけ）
        one = load("karte_ai/one.json") or {}
        cut = (self.today - timedelta(days=ONE_DAYS)).isoformat()
        for c, v in (one.get("items") or {}).items():
            o = (v.get("o") or "").strip()
            if o and (v.get("d") or "") >= cut and not BANNED.search(o):
                self.one[c] = (o, v["d"])
        # 今日の発見（前営業日の夜に選んだ3銘柄）。末尾に1行のリンク
        hk = load("hakken/latest.json") or {}
        if hk.get("date") == p1 and hk.get("picks"):
            self.hakken = hk["date"]
        # 今朝の AI朝刊（6:15 ごろの定期実行が書く ai_analysis.json）。今日の号だけ。1行（headline）は使わない言葉に当たれば出さない
        L = (load("ai_analysis.json") or {}).get("latest") or {}
        if L.get("stance") in AI_JP and (L.get("date") or (L.get("updated") or "")[:10]) == self.today.isoformat():
            hd = (L.get("headline") or "").strip()
            self.ai = (L["stance"], "" if (not hd or BANNED.search(hd) or len(hd) > 80) else hd, (L.get("updated") or "")[:16])
            self.call = call_line(L.get("today_call"), self.today)
        # 前の営業日の今日の予想の答え合わせ（2026-12-20）。ai_record.json の call.rows が正本。無い日は行を出さない
        try:
            self.prev_call = prev_call_line(load("ai_record.json"), self.today)
        except Exception as e:  # 答え合わせの1行で全員の配信を止めない
            print(f"  ai_record.json: 答え合わせの行を作れない {e}（この行は出さない）", file=sys.stderr)
            self.prev_call = None
        # 相場の予定（2026-12-13）。読めない・古い・形が違うときは行を出さないだけ（朝の1通は今までどおり）
        try:
            self.yotei = yotei_line(load("event_score.json"), self.today)
        except Exception as e:  # 予定の1行で全員の配信を止めない
            print(f"  event_score.json: 予定の行を作れない {e}（この行は出さない）", file=sys.stderr)
            self.yotei = None

    def weight(self, code):
        """銘柄の並び順に使う段（いちばん重い出来事の段）"""
        return min((TIER.get(r, 9) for r, _ in self.ev.get(code) or []), default=9)

    def ato(self, code):
        """決算またぎ帳（kessan_ato.py が書く docs/kessan_ato/コード.json）。無い・読めないときは None"""
        if code not in self._ato:
            d = load(f"kessan_ato/{code}.json") if (DOCS / "kessan_ato" / f"{code}.json").exists() else None
            self._ato[code] = d if isinstance(d, dict) and isinstance(d.get("rows"), list) and isinstance(d.get("cols"), list) else None
        return self._ato[code]

    def ensure(self, code):
        """登録銘柄の決算の行を足す（2026-12-12・compose が銘柄ごとに呼ぶ。同じ銘柄は1回だけ）
          - 決算の予定の行があれば、前回の発表のときの「発表前の終値→翌営業日の終値」を同じ行に（決算またぎ帳）
          - 予定がまだ kessan.json に無い銘柄は、前年の同じ時期（今日の翌日〜14日後に当たる日）に発表していれば、
            週の最初の営業日にだけ「前年は ◯/◯ に発表・今年の日付はまだ」の1行"""
        if code in self._done:
            return
        self._done.add(code)
        a = self.ato(code)
        if not a:
            return
        cols, t0 = a["cols"], self.today.isoformat()
        try:
            i_d, i_q, i_c1 = cols.index("発表日"), cols.index("四半期"), cols.index("前の終値→翌営業日の終値")
        except ValueError:
            return
        past = sorted((r for r in a["rows"] if isinstance(r, list) and len(r) > i_c1 and str(r[i_d]) < t0), key=lambda r: str(r[i_d]), reverse=True)
        ev = self.ev.get(code) or []
        for k, (rank, text) in enumerate(ev):
            if rank == 7 and past and isinstance(past[0][i_c1], (int, float)):
                ev[k] = (rank, text + f"・前回（{md(past[0][i_d])}）は発表前の終値→翌営業日の終値 {past[0][i_c1]:+.1f}%")
        if code in self.scheduled or self.p1.isocalendar()[:2] == self.today.isocalendar()[:2]:
            return
        for r in past:
            try:
                d0 = date.fromisoformat(str(r[i_d])[:10])
                same = d0.replace(year=d0.year + 1)
            except ValueError:
                continue
            if 1 <= (same - self.today).days <= 14:
                q = Q_JP.get(r[i_q], r[i_q] or "")
                self.add(code, 7, f"決算の時期：前年は {mdw(d0.isoformat())}に{q or '決算'}を発表（今年の日付はまだ発表されていません）")
                break

    def lines(self, code):
        ev = sorted(self.ev.get(code) or [], key=lambda x: x[0])
        out = [t for _, t in ev[:MAX_LINES]]
        if len(ev) > MAX_LINES:
            out[-1] += f"（ほか{len(ev) - MAX_LINES}件はカルテで）"
        return out


def call_line(tc, today):
    """アーサーの今日の予想の1行（例「上（12/8 の終値59,623円より上で引ける）」）。サイト・X と同じ向き・同じ線。
    today_call から機械で組む（AI の文はそのまま入れない）。無い・形が違う日は None"""
    if not isinstance(tc, dict) or tc.get("side") not in ("up", "down"):
        return None
    try:
        line = float(tc.get("line"))
    except (TypeError, ValueError):
        return None
    w = "上" if tc["side"] == "up" else "下"
    return f"{w}（{md(prev_biz(today).isoformat())} の終値{int(line):,}円より{w}で引ける）"


def prev_call_line(rec, today):
    """前の営業日の「アーサーの今日の予想」の答え合わせ1行（2026-12-20・毎日の問い→採点→記録をつなぐ）。
    正本は ai_record.json の call.rows（19:00 の正式採点。7:30 には前の営業日の分が入っている）。
    例「12/18（金）の問い: 日経平均は前日の終値より上で引ける → ○ 当たり（日経平均 +1.20%・通算 7勝1敗）」
    採点は ai_record.call_hit と同じ（上＝前日の終値より上で当たり・同じ値は外れ）。外れも同じ形で出す。
    通算は call.arthur（公開を始めた日からの全部）。表のいちばん新しい行が前の営業日のときだけ付ける。
    前の営業日の行が無い・騰落が無い・形が違う日は None（行を出さない）"""
    c = (rec or {}).get("call") if isinstance(rec, dict) else None
    rows = (c or {}).get("rows") if isinstance(c, dict) else None
    if not isinstance(rows, list):
        return None
    p = prev_biz(today).isoformat()
    r = next((x for x in rows if isinstance(x, dict) and x.get("d") == p), None)
    if not r or r.get("a") not in ("up", "down"):
        return None
    try:
        ret = float(r.get("ret"))
    except (TypeError, ValueError):
        return None
    w = "上" if r["a"] == "up" else "下"
    hit = ret > 0 if r["a"] == "up" else ret < 0
    tot = ""
    a = c.get("arthur") if isinstance(c.get("arthur"), dict) else {}
    last = max((str(x.get("d") or "") for x in rows if isinstance(x, dict)), default="")
    if last == p and isinstance(a.get("win"), int) and isinstance(a.get("lose"), int):
        tot = f"・通算 {a['win']}勝{a['lose']}敗"
    return (f"{mdw(p)}の問い: 日経平均は前日の終値より{w}で引ける → {'○ 当たり' if hit else '× 外れ'}"
            f"（日経平均 {'+' if ret > 0 else ('−' if ret < 0 else '±')}{abs(ret):.2f}%{tot}）")


def _jst_dt(iso):
    """schedule の iso（例 2027-01-28T04:00:00+09:00）を日本時間の datetime に。時差の無い形は日本時間とみなす"""
    t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    return (t if t.tzinfo else t.replace(tzinfo=JST)).astimezone(JST)


def yotei_line(es, today):
    """今日・次の営業日の相場の予定の1行（2026-12-13）。例
      「今日 昼ごろ: 日銀会合 結果発表（12/17-18開催）」
      「次の営業日 1/28（木） 午前4:00: FOMC結果発表（1/26-27開催）」（1/27 の朝）
      「今日 午前4:00（発表済み）: FOMC結果発表（1/26-27開催）」（1/28 の朝）
    日付はどれも日本時間。米国の発表は schedule の日本の日付で数える（FOMC は日本時間の午前4:00 の日）。
    次の営業日の前に東証の休場日があれば、その日の予定（米国の指標など）も日付と「東証は休場」をつけて載せる。
    予定の日付が今日か次の営業日までのものだけを拾うので、予定表が古くても過ぎた予定を「今日」とは書かない。
    予定表が無い・壊れている・YOTEI_STALE_DAYS より古い・予定が無い日は None（行を出さない）"""
    if not isinstance(es, dict) or not isinstance(es.get("schedule"), list):
        return None
    try:
        upd = _jst_dt(es.get("updated") or "").date()
    except (TypeError, ValueError):
        print("  event_score.json: updated が読めない（予定の行は出さない）", file=sys.stderr)
        return None
    if (today - upd).days > YOTEI_STALE_DAYS:
        print(f"::warning::event_score.json の更新が {upd} で止まっている（{YOTEI_STALE_DAYS}日より前）。相場の予定の行は出さない")
        return None
    t0, t1 = today.isoformat(), next_bizday(today).isoformat()
    cut = datetime(today.year, today.month, today.day, *YOTEI_SEND, tzinfo=JST)
    items, seen = [], set()
    for x in es["schedule"]:
        if not isinstance(x, dict) or x.get("k") not in YOTEI_KINDS:
            continue
        d, t, tm = str(x.get("d") or "")[:10], str(x.get("t") or "").strip(), str(x.get("time") or "").strip()
        if not (t0 <= d <= t1) or not t or len(t) > 40 or (d, t) in seen:
            continue
        if BANNED.search(t + tm) or SUBJECT_NG.search(t + tm) or len(tm) > 8:
            print(f"  event_score.json: 使わない言葉・形の違う予定は落とした: {d} {x.get('k')}", file=sys.stderr)
            continue
        try:
            date.fromisoformat(d)
            at = _jst_dt(x["iso"]) if x.get("iso") else None
        except (TypeError, ValueError):
            continue
        if at is not None and at.date().isoformat() != d:
            continue                                    # 日付と時刻が食い違う行は出さない
        seen.add((d, t))
        done = d == t0 and at is not None and at < cut
        items.append((d, at.isoformat() if at else d, tm, t, done))
    if not items:
        return None
    items.sort(key=lambda it: (it[0], it[1]))
    more = len(items) - YOTEI_MAX
    items = items[:YOTEI_MAX]
    out, cur = [], None
    for d, _, tm, t, done in items:
        s = (f"{tm}（発表済み）: {t}" if done else f"{tm}: {t}") if tm else t
        if d != cur:
            cur = d
            lab = "今日" if d == t0 else f"次の営業日 {mdw(d)}" if d == t1 else f"{md(d)}（{WD[date.fromisoformat(d).weekday()]}・東証休場）"
            out.append([lab, s])
        else:
            out[-1].append(s)
    line = "／".join(g[0] + ("" if g[0].endswith("）") else " ") + "、".join(g[1:]) for g in out)
    return line + (f"（ほか{more}件は相場の暦で）" if more > 0 else "")


# ─────────────────────────────── 文面
def karte(code):
    return f"{SITE}/stocks/{code}.html?{UTM}"


A = 'style="color:#0b6b3a"'
BOX = 'margin:14px 0;padding:10px 12px;border:1px solid #dde3ea;border-radius:8px'


def market_rows(F):
    """地合いの行（温度計の判定・今朝の AI朝刊の結論）。銘柄なしの1通と1通型の上の段で同じ中身"""
    radar, ai = f"{SITE}/radar.html?{UTM}", f"{SITE}/ai.html?{UTM}"
    rows = []
    if F.regime:
        reg, upd = F.regime
        rows.append(("今日の地合い（相場の温度計）", f"{REGIME_JP.get(reg, reg)}（{reg}）" + (f"・{md(upd)} {upd[11:16]}の判定" if len(upd) >= 16 else ""), radar,
                     "日経平均・S&P500・VIX から機械が判定。上げ下げの見立てではなく、戦略を選ぶための判定です"))
    if F.ai:
        st, hd, upd = F.ai
        rows.append((f"AI朝刊（{md(upd) + ' ' + upd[11:16] if len(upd) >= 16 else '今朝'}）", f"見立て「{AI_JP[st]}」" + (f"：{hd}" if hd else ""), ai,
                     "AI による一般的な市況の要約です"))
    # 前の営業日の答え合わせ（2026-12-20）: 今日の予想の直前に1行。地合いも AI朝刊も無い日は足さない（送る・送らないの判断を変えない）
    if rows and getattr(F, "prev_call", None):
        lab = "昨日の答え合わせ" if (F.today - prev_biz(F.today)).days == 1 else "前の営業日の答え合わせ"
        rows.append((lab, F.prev_call, f"{SITE}/record-ai.html?{UTM}#call",
                     "アーサーの今日の予想を、引けのあと機械が採点した結果です（採点に AI は関わりません）。外れも同じ形で残します"))
    if F.ai and getattr(F, "call", None):
        rows.append(("アーサーの今日の予想", F.call, ai,
                     "相場全体の向きの予想で、売買のすすめではありません。夕方に機械が当たり外れを採点し、外れも残します"))
    # 相場の予定（2026-12-13）: 全員に同じ1行。予定のある日だけ。地合いも AI朝刊も無い日は足さない（送る・送らないの判断を変えない）
    if rows and getattr(F, "yotei", None):
        rows.append(("今日・次の営業日の相場の予定", F.yotei, YOTEI_URL,
                     "株レーダーの相場の暦（FOMC・日銀会合・SQ・米CPI・米雇用統計など）から。時刻は日本時間です"))
    return rows


def market_parts(F):
    """件名に使う地合いの短い形（「地合い 中立」「AI朝刊 やや守り」）"""
    parts = []
    if F.regime:
        parts.append(f"地合い {REGIME_JP.get(F.regime[0], F.regime[0])}")
    if F.ai:
        parts.append(f"AI朝刊 {AI_JP[F.ai[0]]}")
    return parts


def rows_text(rows):
    out = []
    for a, b, u, n in rows:
        out += [f"■ {a}", f"・{b}", f"  {n}", f"  {u}", ""]
    return out


def rows_html(rows):
    # 2026-12-12: 行ごとの「開く →」をやめ、見出しを控えめなリンクに（サイトへ戻る大きなボタンは1通に1つ＝button_html）
    return [f'<div style="{BOX}">'
            f'<div style="font-size:16px;font-weight:bold"><a href="{u}" style="color:#1f2933;text-decoration:none">{escape(a)}</a></div>'
            f'<div style="margin-top:4px">{escape(b)}</div>'
            f'<div style="margin-top:4px;color:#4a5560;font-size:14px">{escape(n)}</div></div>' for a, b, u, n in rows]


def button_html(label, url):
    """サイトへ戻る大きなボタン（1通に1つ）。スマホの指で押せる高さ"""
    return (f'<p style="margin:14px 0"><a href="{url}" style="display:inline-block;padding:12px 20px;background:#0b6b3a;'
            f'color:#ffffff;text-decoration:none;border-radius:8px;font-weight:bold">{escape(label)}</a></p>')


def subject_hook(F):
    """件名の前に置く、その日だけの1行（AI朝刊の見出し）。長い・言葉の網に当たる日は None（2026-12-12）"""
    if not F.ai:
        return None
    hd = (F.ai[1] or "").strip()
    if not hd or len(hd) > SUBJECT_HOOK_MAX or SUBJECT_NG.search(hd):
        return None
    return hd


def subject_label(F, code):
    """件名に入れる、その銘柄のいちばん重い出来事の呼び名（2026-12-12）"""
    r, t = min(F.ev.get(code) or [(9, "")], key=lambda x: x[0])
    if r == 0:
        return "決算の発表"
    if r == 1:
        return "ストップ安" if "ストップ安" in t else "ストップ高"
    if r == 7:
        m = re.match(r"(今日|明日|次の営業日|今週|あと(\d)営業日)", t)
        if m and m.group(2):
            return f"あと{m.group(2)}営業日で決算"
        if m and m.group(1) in ("今日", "明日"):
            return f"{m.group(1)}決算の予定"
        return "決算の予定" if m else "決算の時期"
    return EV_LABEL.get(r, "出来事")


def short_name(n):
    return n if len(n) <= NAME_MAX else n[:NAME_MAX - 1] + "…"


def sender_text():
    """末尾の送信者の表示（特定電子メール法: 送信者の名称・問合せ先。住所は SENDER_URL のページに載せたらリンクを出す）"""
    out = [f"送信者：{SENDER_NAME}", f"お問い合わせ：{CONTACT_URL}"]
    if SENDER_URL:
        out.append(f"送信者の情報（住所）：{SENDER_URL}")
    return out


def sender_html():
    s = (f'<p style="color:#666;font-size:13px">送信者：{escape(SENDER_NAME)} https://kaburadar.jp<br>'
         f'<a href="{CONTACT_URL}" style="color:#666">お問い合わせ</a>')
    if SENDER_URL:
        s += f'／<a href="{SENDER_URL}" style="color:#666">送信者の情報（住所）→</a>'
    return s + '</p>'


def compose_market(F, token):
    """銘柄を登録していない人の1通（2026-11-13）: 温度計の判定と今朝の AI朝刊の結論だけ。どちらも無い日は None"""
    if not F.regime and not F.ai:
        return None
    stop = f"{SITE}/api/board?a=nstop&t={token}"
    head = f"{mdw(F.today.isoformat())} の朝の、今日の地合いと AI朝刊の結論です。"
    rows = market_rows(F)
    tail = []
    if F.hakken:
        tail.append(("今日の発見", f"アーサーが気になった3銘柄（{md(F.hakken)}）", f"{SITE}/hakken/{F.hakken}.html?{UTM}"))
    tail.append(("マイボード", "銘柄を入れて「通知の銘柄を更新」を押すと、その銘柄の出来事もこの1通に入ります", HOLD_URL))
    note = "事実と AI による一般的な市況の要約で、売買の推奨ではありません。"
    text = [head, ""] + rows_text(rows)
    text.append("―――")
    text += [f"{a}：{b}  {u}" for a, b, u in tail]
    text += ["", note, "このメールは株レーダーの「朝の1通」（地合いと AI朝刊の結論だけ）を申し込んだ方に送っています。",
             f"配信を止める（押すとすぐ止まり、メールアドレスを消します）：{stop}"] + sender_text()
    h = ['<div style="max-width:600px;margin:0 auto;padding:0 16px;font-size:15px;line-height:1.7;color:#1f2933">',
         f'<p style="margin:16px 0 10px">{escape(head)}</p>']
    h += rows_html(rows)
    # サイトへ戻る大きなボタンは1つ（2026-12-12）: 今朝の号があれば AI朝刊、無ければ温度計
    h.append(button_html("今朝の AI朝刊を読む →", f"{SITE}/ai.html?{UTM}") if F.ai else button_html("相場の温度計を見る →", f"{SITE}/radar.html?{UTM}"))
    h.append('<hr style="border:none;border-top:1px solid #dde3ea;margin:16px 0">')
    h += [f'<div style="margin:4px 0;font-size:14px">{escape(a)}：{escape(b)} <a href="{u}" {A}>開く</a></div>' for a, b, u in tail]
    h.append(f'<p style="color:#666;font-size:13px;margin-top:16px">{escape(note)}<br>このメールは株レーダーの「朝の1通」（地合いと AI朝刊の結論だけ）を申し込んだ方に送っています。<br>'
             f'<a href="{stop}" style="color:#666">配信を止める</a>（押すとすぐ止まり、メールアドレスを消します）</p>'
             + sender_html() + '</div>')
    # 件名（2026-12-12）: その日の AI朝刊の見出しを前に（毎朝同じ形の件名は開かれにくい）。見出しを使えない日は今までの形
    hook = subject_hook(F)
    subject = (f"【株レーダー】{hook}｜{md(F.today.isoformat())} 朝の1通" if hook
               else f"株レーダー 朝の1通（{md(F.today.isoformat())}）" + "・".join(market_parts(F)))
    return {"subject": subject, "text": "\n".join(text), "html": "\n".join(h), "n": 0, "stop": stop}


# ─────────────────────────────── 届くメールの実例（2026-12-22）
# 株レーダーの登録の枠（kaburadar の mailbox.js）の「📩 届くメールの実例を見る」が読むファイル。本番の送信の回だけ書く。
#   docs/mail_sample/latest.html …… その朝の「地合いだけ」の1通（compose_market）の本文。停止のリンク（token）を外し、宛先・銘柄は元から入らない
#   docs/mail_sample/YYYY-MM-DD.html …… 同じものの日付つきの版（SAMPLE_KEEP 日ぶんだけ残す）
#   docs/mail_sample/index.json …… {"d": 日付, "s": 件名}（サイトは枠が見えたときにこれだけ読み、本文は開いたときに読む）
# 書けなくても送信は止めない（呼び出し側で例外を握る）
SAMPLE_DIR = "mail_sample"
SAMPLE_KEEP = 14
_STOP_A = re.compile(r'<a href="[^"]*[?&]a=nstop[^"]*"[^>]*>(.*?)</a>', re.S)


def sample_doc(F):
    """実例の (件名, HTML 文書)。送らない日（地合いも AI朝刊も無い日）は None"""
    m = compose_market(F, "0" * 64)
    if not m:
        return None
    body = _STOP_A.sub(r"\1", m["html"])
    if "nstop" in body or "0" * 64 in body or "@" in body:
        raise ValueError("実例に停止のリンク・メールアドレスらしきものが残っている")
    doc = ('<!doctype html><html lang="ja"><head><meta charset="utf-8">'
           '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
           f'<title>{escape(m["subject"])}</title></head><body style="margin:0;background:#fff">' + body + "</body></html>")
    return m["subject"], doc


def write_sample(F, docs=None):
    """実例を docs/mail_sample/ に書く。書いたファイルの数（送らない日は 0）"""
    r = sample_doc(F)
    if not r:
        return 0
    subject, doc = r
    d = Path(docs or DOCS) / SAMPLE_DIR
    d.mkdir(parents=True, exist_ok=True)
    day = F.today.isoformat()
    (d / f"{day}.html").write_text(doc, encoding="utf-8")
    (d / "latest.html").write_text(doc, encoding="utf-8")
    (d / "index.json").write_text(json.dumps({"d": day, "s": subject}, ensure_ascii=False), encoding="utf-8")
    olds = sorted(p for p in d.glob("????-??-??.html"))
    for p in olds[:-SAMPLE_KEEP]:
        p.unlink()
    return 3


def _jst_date(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(JST).date()


def needs_notice(r):
    """1通型の切り替えの案内を出すか（銘柄ありの人の、1通型の最初の1通だけ）。
    last_sent が無い（まだ1通も届いていない）か ONE_MAIL_SINCE より前（旧方式の「出来事の日だけ」で受け取っていた）なら出す。
    "old"＝ONE_MAIL_SINCE より前に確認した人（「出来事の日だけ」と案内されていた）／"new"＝その後に始めた人／None＝出さない"""
    if not r.get("codes"):
        return None
    ls = r.get("last_sent")
    if ls and _jst_date(ls) >= ONE_MAIL_SINCE:
        return None
    ca = r.get("confirmed_at")
    return "old" if (not ca or _jst_date(ca) < ONE_MAIL_SINCE) else "new"


def compose(F, codes, token, notice=None):
    """1通型（2026-11-15）: 上に地合い（compose_market と同じ中身）、下に「あなたの銘柄」の節。
    codes が空（地合いだけの申込み）は compose_market。地合いも AI朝刊も出来事も無い日は None。
    notice: None＝案内なし／"old"＝旧方式（出来事の日だけ）から切り替わった人／"new"＝1通型で始めた人（最初の1通）"""
    if not codes:
        return compose_market(F, token)
    for c in codes:
        F.ensure(c)                              # 決算の予定に前回の値動き・前年の決算の時期（2026-12-12）
    blocks = [(c, F.names.get(c) or c, F.lines(c)) for c in codes]
    blocks = [b for b in blocks if b[2]]
    blocks.sort(key=lambda b: F.weight(b[0]))   # 重い出来事の銘柄から（同じ段はボードの順）
    rows = market_rows(F)
    if not blocks and not rows:
        return None
    stop = f"{SITE}/api/board?a=nstop&t={token}"
    today = F.today.isoformat()
    head = f"{mdw(today)} の朝の、今日の地合いと AI朝刊の結論、登録銘柄の出来事です。"
    sec = (f"あなたの銘柄（前営業日 {mdw(F.p1.isoformat())} までの出来事・{len(blocks)}銘柄）" if blocks
           else f"あなたの銘柄（登録 {len(codes)}銘柄）")
    tail = [] if F.ai else [("AI朝刊", "今朝の相場の読み", f"{SITE}/ai.html?{UTM}")]   # 今朝の号がまだ無い日も入口は置く
    tail.append(("AIに聞く", "マイボードから、数字つきで自分の AI に", HOLD_URL))
    if F.hakken:
        tail.append(("今日の発見", f"アーサーが気になった3銘柄（{md(F.hakken)}）", f"{SITE}/hakken/{F.hakken}.html?{UTM}"))
    note = "事実の一覧と AI による一般的な市況の要約で、売買の推奨ではありません。株価は前営業日の終値です。大量保有の報告は1営業日遅れで載ります。"
    one = {c: F.one[c] for c, _, _ in blocks if c in F.one}
    if one:
        note += "「アーサー」の行は株レーダー専属AIエコノミスト（AI）の文です。"
    if notice == "old":
        nt = (f"お知らせ：これまでは登録銘柄に出来事がある日だけお送りしていましたが、{md(ONE_MAIL_SINCE.isoformat())}から、"
              "毎朝（平日 7:30 ごろ）の地合いの下に登録銘柄の出来事を載せた1通に変わりました。出来事の無い日も届きます。"
              "毎朝は要らない場合は、下のリンクからすぐに止められます。")
    elif notice == "new":
        nt = ("お知らせ：この1通は毎朝（平日 7:30 ごろ）、今日の地合いの下に登録銘柄の出来事を載せて届きます。出来事の無い日も届きます。"
              "要らなくなったら、下のリンクからすぐに止められます。")
    else:
        nt = ""
    stop_label = "配信を止める（押すとすぐ止まり、メールアドレスと銘柄コードを消します）"

    # 並び（2026-12-12）: 登録銘柄に出来事がある日は「あなたの銘柄」を地合いより上に（決算が近い・大きく動いた、を一番上に）。
    #   出来事の無い日は今までどおり地合いが上・銘柄の1行が下
    mine_first = bool(blocks)
    t_mine = [f"■■ {sec}", f"マイボードで損益を見る → {HOLD_URL}", ""]
    if blocks:
        for c, n, ls in blocks:
            t_mine.append(f"■ {n}（{c}）")
            t_mine += [f"・{x}" for x in ls]
            if c in one:
                t_mine.append(f"・アーサー（{md(one[c][1])}）：{one[c][0]}")
            t_mine.append(f"  {karte(c)}")
            t_mine.append("")
    else:
        t_mine += [f"・{NO_EVENT_LINE}", ""]
    text = [head, ""]
    if nt:
        text += [nt, f"{stop_label}：{stop}", ""]
    text += (t_mine + rows_text(rows)) if mine_first else (rows_text(rows) + t_mine)
    text.append("―――")
    text += [f"{a}：{b}  {u}" for a, b, u in tail]
    text += ["", note, "このメールは株レーダーのマイボードで「朝の1通」を申し込んだ方に送っています。",
             f"通知の銘柄を変える（マイボードで「通知の銘柄を更新」）：{HOLD_URL}",
             f"{stop_label}：{stop}"] + sender_text()

    # スマホの Gmail で読みやすく: 本文 15px・行間 1.7・最大 600px・左右の余白 16px・銘柄名 16px 太字
    # サイトへ戻る大きなボタンは「マイボードで損益を見る →」の1つだけ（2026-12-12）。銘柄名はカルテへの控えめなリンク
    h = ['<div style="max-width:600px;margin:0 auto;padding:0 16px;font-size:15px;line-height:1.7;color:#1f2933">',
         f'<p style="margin:16px 0 10px">{escape(head)}</p>']
    if nt:
        h.append(f'<div style="margin:10px 0 14px;padding:10px 12px;background:#f3f7f5;border-radius:8px;font-size:14px">{escape(nt)}<br>'
                 f'<a href="{stop}" style="color:#0b6b3a">配信を止める</a>（押すとすぐ止まり、メールアドレスと銘柄コードを消します）</div>')
    h_mine = [f'<div style="margin:{"8px" if mine_first else "22px"} 0 8px;font-size:17px;font-weight:bold">{escape(sec)}</div>']
    if blocks:
        for c, n, ls in blocks:
            h_mine.append(f'<div style="{BOX}">'
                          f'<div style="font-size:16px;font-weight:bold"><a href="{karte(c)}" style="color:#0b6b3a;text-decoration:none">{escape(n)}（{c}）</a></div>'
                          + "".join(f'<div style="margin-top:4px">・{escape(x)}</div>' for x in ls)
                          + (f'<div style="margin-top:6px;color:#4a5560;font-size:14px">アーサー（{md(one[c][1])}）：{escape(one[c][0])}</div>'
                             if c in one else "")
                          + '</div>')
    else:
        h_mine.append(f'<div style="{BOX};color:#4a5560">{escape(NO_EVENT_LINE)}</div>')
    h_mine.append(button_html("マイボードで損益を見る →", HOLD_URL))
    if mine_first:
        h += h_mine + ['<div style="margin:22px 0 4px;font-size:15px;font-weight:bold;color:#4a5560">今日の地合い</div>'] + rows_html(rows)
    else:
        h += rows_html(rows) + h_mine
    h.append('<hr style="border:none;border-top:1px solid #dde3ea;margin:16px 0">')
    h += [f'<div style="margin:4px 0;font-size:14px">{escape(a)}：{escape(b)} <a href="{u}" {A}>開く</a></div>' for a, b, u in tail]
    h.append(f'<p style="color:#666;font-size:13px;margin-top:16px">{escape(note)}<br>このメールは株レーダーのマイボードで「朝の1通」を申し込んだ方に送っています。<br>'
             f'<a href="{HOLD_URL}" style="color:#666">通知の銘柄を変える</a>（マイボードで「通知の銘柄を更新」）<br>'
             f'<a href="{stop}" style="color:#666">配信を止める</a>（押すとすぐ止まり、メールアドレスと銘柄コードを消します）</p>'
             + sender_html() + '</div>')
    # 件名（2026-12-12）: 出来事のある日は、いちばん重い出来事の銘柄名を前に（「トヨタ自動車：決算の発表ほか2銘柄｜12/12 朝の1通」）。
    #   出来事の無い日は、その日の AI朝刊の見出し（使えない日は今までの形）
    if blocks:
        c0, n0, _ = blocks[0]
        lab = subject_label(F, c0)
        subject = f"【株レーダー】{short_name(n0)}：{lab}" + (f"ほか{len(blocks) - 1}銘柄" if len(blocks) > 1 else "") + f"｜{md(today)} 朝の1通"
    else:
        hook = subject_hook(F)
        parts = ([REGIME_JP.get(F.regime[0], F.regime[0])] if F.regime else []) + ([f"AI朝刊 {AI_JP[F.ai[0]]}"] if F.ai else [])
        subject = (f"【株レーダー】{hook}｜{md(today)} 朝の1通" if hook
                   else f"【株レーダー】{md(today)} の地合い｜" + "・".join(parts))   # 出来事の無い日は銘柄に触れない
    return {"subject": subject, "text": "\n".join(text), "html": "\n".join(h), "n": len(blocks), "stop": stop}


# ─────────────────────────────── Supabase・Resend
def sb_env():
    base = (os.environ.get("SUPABASE_URL") or "").strip()
    m = re.search(r"https://[a-z0-9-]+\.supabase\.co", base)
    base = m.group(0) if m else base.rstrip("/")
    raw = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    m = re.search(r"sb_secret_[A-Za-z0-9_-]+|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", raw)
    key = m.group(0) if m else raw
    if not base or not key:
        raise SystemExit("::error::SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY が無い")
    return base, key


class NoTable(Exception):
    pass


def sb(path, method="GET", body=None, prefer=None):
    base, key = sb_env()
    h = {"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json"}
    if prefer:
        h["Prefer"] = prefer
    req = urllib.request.Request(f"{base}/rest/v1/{path}", method=method, headers=h,
                                 data=json.dumps(body).encode("utf-8") if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            t = r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8")[:300]
        if e.code == 404 or "PGRST205" in msg or "42P01" in msg:
            raise NoTable(msg)
        raise SystemExit(f"::error::supabase {method} {path.split('?')[0]} {e.code}: {msg}")
    return json.loads(t) if t.strip() else None


def mail_body(to, m):
    """1通分の中身。まとめ送り（/emails/batch）でも1通ずつでも同じ形（公式: batch でも headers を1通ごとに付けられる）"""
    return {"from": FROM, "to": [to], "subject": m["subject"], "text": m["text"], "html": m["html"],
            "headers": {"List-Unsubscribe": f"<{m['stop']}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}}


def resend_post(api_key, path, body, idem=None):
    """Resend へ POST。戻り値 (HTTP の番号, 本文の先頭, 待つ秒)。0＝通信できなかった。秘密の値はログに出さない"""
    h = {"Authorization": "Bearer " + api_key, "Content-Type": "application/json", "User-Agent": "kaburadar-notify"}
    if idem:
        h["Idempotency-Key"] = idem   # 同じ鍵の再送は24時間 Resend が1回として扱う（やり直しで二重に届かない）
    req = urllib.request.Request("https://api.resend.com" + path, method="POST", headers=h,
                                 data=json.dumps(body, ensure_ascii=False).encode("utf-8"))
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode("utf-8")[:300], 0
    except urllib.error.HTTPError as e:
        ra = e.headers.get("retry-after") if e.headers else None
        try:
            wait = float(ra) if ra else 0
        except ValueError:
            wait = 0
        return e.code, e.read().decode("utf-8")[:300], wait
    except Exception as e:
        return 0, str(e)[:200], 0


def send_mail(api_key, to, m):
    st, msg, _ = resend_post(api_key, "/emails", mail_body(to, m))
    return 200 <= st < 300, ("" if 200 <= st < 300 else f"{st} {msg}")


def idem_key(tstr, ids):
    """まとめ送りの Idempotency-Key（今日の日付＋宛先の行の番号）。途中で止まって走り直しても同じ組なら二重に届かない"""
    return f"kr-morning-{tstr}-" + hashlib.sha256(",".join(str(i) for i in ids).encode()).hexdigest()[:40]


def send_all(api_key, todo, tstr, post=None, mark=None, sleep=time.sleep):
    """まとめ送り（1回 BATCH 通）。送れた組はすぐ last_sent を書く（途中で止まっても、走り直しは残りの人からになる）。
    429・5xx・通信の失敗は同じ鍵で3回までやり直す。1日の枠を使い切った（daily_quota_exceeded・monthly_quota_exceeded）ら止める。
    組の中に1通でも受け付けられない宛先があると組ごと断られる（422 など）ので、その組だけ1通ずつに分けて送る。
    post / mark / sleep はテストで偽物に差し替える。戻り値 (送った数, 失敗の数)"""
    post = post or resend_post
    mark = mark or (lambda ids: sb(f"kr_notify?id=in.({','.join(str(i) for i in ids)})", "PATCH",
                                   {"last_sent": datetime.now(timezone.utc).isoformat()}, "return=minimal"))
    sent = failed = 0
    for k in range(0, len(todo), BATCH):
        part = todo[k:k + BATCH]
        ids = [r["id"] for r, _, _ in part]
        body = [mail_body(r["email"], m) for r, m, _ in part]
        st = msg = None
        for tr in range(4):
            st, msg, wait = post(api_key, "/emails/batch", body, idem_key(tstr, ids))
            if 200 <= st < 300 or "quota" in (msg or "") or (400 <= st < 500 and st != 429):
                break
            sleep(max(wait, 1.0 * (tr + 1)))
        if 200 <= st < 300:
            mark(ids)
            sent += len(part)
        elif "quota" in (msg or ""):
            failed += len(todo) - k
            print(f"::error::Resend の送信の枠を使い切った（{st}）。残り {len(todo) - k} 通は送らない")
            break
        elif 400 <= st < 500 and st != 429:
            print(f"::warning::まとめ送りを断られた（{st}）。この組 {len(part)} 通を1通ずつ送る")
            for (r, m, _), i in zip(part, ids):
                s1, m1, _ = post(api_key, "/emails", mail_body(r["email"], m), idem_key(tstr, [i]))
                if 200 <= s1 < 300:
                    mark([i])
                    sent += 1
                else:
                    failed += 1
                    print(f"::warning::送れなかった {who(r)}: {s1} {m1[:120]}")
                sleep(0.15)
        else:
            failed += len(part)
            print(f"::warning::まとめ送りに失敗（{st}）。{who(part[0][0])} から {len(part)} 通。次に走らせたときに送り直す")
        sleep(BATCH_GAP)
    return sent, failed


def mark_sent(ids):
    """last_sent を今の時刻に（送れた人）"""
    sb(f"kr_notify?id=in.({','.join(str(i) for i in ids)})", "PATCH",
       {"last_sent": datetime.now(timezone.utc).isoformat()}, "return=minimal")


def drop_row(r):
    """kr_notify の行を消す（Resend の解除リンクを押した人。サイトの「配信を止める」＝api/board.js の notifyStop と同じ扱い）"""
    sb(f"kr_notify?id=eq.{int(r['id'])}&confirmed=eq.true", "DELETE", prefer="return=minimal")


def run_live(bmode, F, rows, todo, tstr, api_key, api=None, post=None, mark=None, drop=None, sleep=time.sleep, bkey=None):
    """一斉配信の本番（MAIL_BROADCAST が on・all）。戻り値は一斉配信の state（notify_broadcast.run）
    on（併用・統括 2026-12-12）: 銘柄に出来事がある人は先に通常メール（中身の濃い1通・DAILY_CAP まで・あふれる人は rot_key の順）。
      送れた人は今日の区分から外し、残り（銘柄なし・出来事なし・あふれた人・送れなかった人）は一斉配信
    all: 全員を一斉配信
    一斉配信を作る前に止まったら（fallback）、まだ送っていない人を通常メールで DAILY_CAP の残りまで（出来事のある人から）。
      2026-12-17 そこで残りの全員に送れたら "fallback_sent"（届いている＝ワークフローは失敗にしない・警告だけ）。
      上限で送らなかった人・送れなかった人がいれば "fallback"（失敗の表示）
    api_key＝通常メールの鍵（RESEND_API_KEY）。bkey＝一斉配信の鍵（RESEND_FULL_KEY・無ければ api_key）
    api / post / mark / drop / sleep はテストで偽物に差し替える"""
    import notify_broadcast as NB
    mark = mark or mark_sent
    drop = drop or drop_row
    api = api or NB.Api(bkey or api_key)
    sent_ids, sent = [], 0

    def mk(ids):
        mark(ids)
        sent_ids.extend(ids)

    if bmode == "on":
        rich, _ = NB.split_rich(todo, tstr, DAILY_CAP)
        if rich:
            sent, failed = send_all(api_key, rich, tstr, post=post, mark=mk, sleep=sleep)
            print(f"通常メール（銘柄に出来事のある人）: 送った {sent} 通・失敗 {failed} 通・一斉配信に回す {len(todo) - sent} 人")
    res = NB.run(bmode, F, rows, api, tstr, mark=mark, drop=drop, sent_ids=set(sent_ids))
    if res["state"] == "fallback":
        print("一斉配信を作る前に止まったので、まだ送っていない人を通常メール（DAILY_CAP の残り）で送る")
        rest = [x for x in todo if x[0]["id"] not in set(sent_ids)]
        first, other = NB.split_rich(rest, tstr, len(rest))
        left = max(DAILY_CAP - sent, 0)
        over = max(len(first + other) - left, 0)
        rest = (first + other)[:left]
        s2, f2 = send_all(api_key, rest, tstr, post=post, mark=mk, sleep=sleep)
        print(f"通常メール（落とした分）: 送った {s2} 通・失敗 {f2} 通・上限で送らない {over} 人")
        if not f2 and not over:
            return "fallback_sent"
    return res["state"]


def read_confirmed():
    """確認済みの人を全員読む（1回 PAGE 行ずつ・id の順）。1,000人を超えても切れない"""
    out = []
    for off in range(0, 1_000_000, PAGE):
        r = sb(f"kr_notify?select=id,email,codes,token,last_sent,confirmed_at&confirmed=eq.true&order=id.asc&limit={PAGE}&offset={off}")
        out += r or []
        if not r or len(r) < PAGE:
            break
    return out


def cleanup(now=None, run=None):
    """確認されない申込みを消す。順番待ち（api/board.js）の行は消さない。戻り値は流した DELETE の条件（テスト用）
      - 普通の申込み（last_sent が空）: 申込みから7日
      - 順番が来て確認メールを送った行（last_sent＝送った日時）: 送ってから7日
      - 順番待ち（last_sent が WAIT_MARK より前）: 申込みから WAIT_DAYS 日"""
    now = now or datetime.now(timezone.utc)
    run = run or (lambda q: sb(q, "DELETE", prefer="return=minimal"))
    q7 = urllib.parse.quote((now - timedelta(days=UNCONFIRMED_DAYS)).isoformat())
    qw = urllib.parse.quote((now - timedelta(days=WAIT_DAYS)).isoformat())
    mk = urllib.parse.quote(WAIT_MARK)
    qs = [f"kr_notify?confirmed=eq.false&last_sent=is.null&created_at=lt.{q7}",
          f"kr_notify?confirmed=eq.false&last_sent=gt.{mk}&last_sent=lt.{q7}",
          f"kr_notify?confirmed=eq.false&last_sent=lt.{mk}&created_at=lt.{qw}"]
    for q in qs:
        run(q)
    return qs


def who(r):
    """ログに出す名前（公開リポジトリの Actions のログは誰でも見られるので、メールは出さず行の番号だけ）"""
    return f"#{r['id']}"


# ─────────────────────────────── 本体
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--preview", default="")
    ap.add_argument("--today", default="")
    ap.add_argument("--html", default="", help="--preview の HTML をこのファイルに書く（手元の見た目の確認用）")
    ap.add_argument("--notice", default="", choices=["", "old", "new"], help="--preview に切り替えの案内を付ける（old＝旧方式から／new＝新しく始めた人）")
    a = ap.parse_args()

    today = date.fromisoformat(a.today) if a.today else datetime.now(JST).date()
    if not is_bizday(today):
        print(f"{today} は東証の休場日なので送らない")
        return 0
    F = Facts(today)
    F.build()
    print(f"今日 {today}・前営業日 {F.p1}（その前 {F.p2}・{F.p3}）・株価の日付 {F.price_date}・出来事のある銘柄 {len(F.ev)}")

    if a.preview:
        codes = [] if a.preview.strip().lower() == "market" else [c.strip().upper() for c in a.preview.split(",") if c.strip()]
        m = compose(F, codes, "0" * 64, a.notice or None)
        print(m["subject"] + "\n\n" + m["text"] if m else "（地合いも AI朝刊も出来事も無いので送らない日）")
        if m and a.html:
            Path(a.html).write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                                    f'<title>{escape(m["subject"])}</title><body style="margin:0;background:#fff">' + m["html"],
                                    encoding="utf-8")
        return 0

    if F.price_date != F.p1.isoformat():
        # 古いデータで届けない（前営業日の株価が出来ていない＝夕方の収集が遅れた・落ちた）
        print(f"::error::prices.json の日付が {F.price_date}（前営業日 {F.p1} ではない）。今日は誰にも送らない")
        return 1

    # 届くメールの実例（2026-12-22）: 本番の送信の回だけ（試し・下見では書かない）。失敗しても送信は止めない
    if not a.dry_run and not a.only:
        try:
            print(f"届くメールの実例: {write_sample(F)} ファイル（docs/{SAMPLE_DIR}/）")
        except Exception as e:
            print(f"::warning::届くメールの実例を書けなかった（{type(e).__name__}）。送信は続ける")

    try:
        rows = read_confirmed()
    except NoTable:
        print("kr_notify がまだ無い（SQL を流す前）。何もしない")
        return 0
    if a.only:
        # "me" は GitHub の Secrets の NOTIFY_TO（本人のアドレス）。入力欄にメールを書くと実行の記録に残るので me を使う
        only = (os.environ.get("NOTIFY_TO") or "").strip() if a.only == "me" else a.only
        rows = [r for r in rows if r["email"] == only.strip().lower()]
        if not rows:
            print("::warning::--only のメールは確認済みの登録に無い")
            return 0
    tstr = today.isoformat()
    todo = []
    for r in rows:
        if r.get("last_sent") and datetime.fromisoformat(r["last_sent"].replace("Z", "+00:00")).astimezone(JST).date().isoformat() == tstr:
            continue                                   # 今日はもう送った（二重に送らない）
        nt = needs_notice(r)                           # 1通型の最初の1通だけ、冒頭に切り替えの案内
        m = compose(F, r.get("codes") or [], r["token"], nt)
        if m:
            todo.append((r, m, nt))
    print(f"確認済み {len(rows)} 人（うち地合いだけ {sum(1 for r in rows if not r.get('codes'))} 人）・今日送る {len(todo)} 人（1通型: 銘柄ありの人も毎朝。うち切り替えの案内つき {sum(1 for _, _, nt in todo if nt)} 人）")
    # 一斉配信（2026-12-12・notify_broadcast.py）。リポジトリ変数 MAIL_BROADCAST: 空＝今までどおり / dry-run / me / on。--only の試しには使わない
    import notify_broadcast as NB
    bmode = "" if a.only else NB.mode_of(os.environ.get("MAIL_BROADCAST"))
    api_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    bkey, bkey_name = NB.broadcast_key()             # 一斉配信は RESEND_FULL_KEY（無ければ RESEND_API_KEY）。値は出さない
    if bmode in ("me",) + NB.LIVE and not a.dry_run:
        print(f"一斉配信の鍵: {bkey_name}（{NB.key_line()}）")
    if bmode in NB.LIVE and not a.dry_run and api_key:
        state = run_live(bmode, F, rows, todo, tstr, api_key, bkey=bkey)
        cleanup()
        if state == "fallback_sent":
            # 2026-12-17 一斉配信には入れなかったが、通常メールで今日の全員に届いた → 失敗の表示にしない（警告と1行）
            print("::warning::一斉配信には入れなかった（理由は上の行）。通常メールで今日の全員に送れたので、ワークフローは失敗にしない")
            print("朝の1通: 通常メールで全員に送った（一斉配信は使えなかった）")
            return 0
        if state == "fallback":
            print("::error::一斉配信に入れず、通常メールでも送れなかった人・上限で送らなかった人がいる")
        return 1 if state in ("unknown", "fallback") else 0

    if len(todo) > WARN_AT:
        print(f"::warning::今日送るのは {len(todo)} 通（{WARN_AT} 通超え）。上限 {DAILY_CAP} 通（notify_morning.py の DAILY_CAP）・Resend の枠はルールトレードの通知・ログインメールと共用")
    if len(todo) > DAILY_CAP:
        print(f"::warning::今日送る {len(todo)} 人のうち {len(todo) - DAILY_CAP} 人は上限で送らない")
        todo = todo[:DAILY_CAP]

    if a.dry_run or bmode == "dry-run":
        NB.run("dry-run", F, rows, None, tstr)          # Resend の API は呼ばない。件名と差し込みの1行の種類ごとの人数だけ
    if a.dry_run:
        # 文面（保有の銘柄）と停止のリンクの token はログに出さない。--only のときだけ本人の文面を token を伏せて出す
        for r, m, nt in todo:
            print(f"{who(r)}: " + ((f"地合い＋{m['n']}銘柄に出来事" if m["n"] else "地合い＋登録銘柄（出来事なし）") if r.get("codes")
                                   else "地合いと AI朝刊の結論だけ") + ("・切り替えの案内つき" if nt else ""))
            if a.only:
                print(m["subject"] + "\n" + m["text"].replace(r["token"], "<token>"))
        return 0

    api_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    if not api_key:
        print("::warning::RESEND_API_KEY が無い（GitHub の Secrets に未登録）。送らずに終わる")
        return 0
    # 2026-11-29: 1通ずつ 0.6 秒待つ形（2,000人で約20分＝時間切れ15分を超える）から、まとめ送り（1回100通）に
    t0 = time.time()
    sent, failed = send_all(api_key, todo, tstr)
    print(f"送った {sent} 通・失敗 {failed} 通（{time.time() - t0:.1f} 秒）")
    if bmode == "me":
        # 試しの段: 本人だけを入れた区分（kr-morning-test）に一斉配信を1通。kr_notify は書かない
        res = NB.run("me", F, rows, NB.Api(bkey or api_key), tstr, notify_to=os.environ.get("NOTIFY_TO") or "")
        if res["state"] in ("fallback", "unknown"):
            # 2026-12-17 試しの一斉配信の失敗は、全員に通常メールが届いたあとなので警告だけ（失敗の表示は本当に送れなかったときだけ）
            print(f"::warning::一斉配信の試し（me）は {res['state']}（理由は上の行）。通常メールは全員に送った")

    # 確認されない申込みを消す（順番待ちの行は残す）
    if not a.only:
        cleanup()
    return 1 if (failed and not sent) else 0


if __name__ == "__main__":
    sys.exit(main())
