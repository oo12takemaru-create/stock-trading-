# -*- coding: utf-8 -*-
"""AI相場分析ジェネレーター(株レーダー kaburadar.jp 用)

毎朝、客観データを集めてLLMに渡し、個人トレーダー向けの市況分析JSONを
docs/ai_analysis.json に出力する。GitHub Actionsから実行される(PC不要)。

入力データ:
  1. 主要指数・VIX・ドル円・米10年債・金・原油の1日/5日変化
  2. CME日経先物と現物の乖離 = 寄り付き想定
  3. 前営業日に資金が流入したセクター(出来高急増×上昇・当サイト集計)
  4. 運営者の自動売買システムの地合い判定
  5. 今後7日以内の大型イベント＋8〜30日先の予定
  6. 当サイト独自の機関投資家データ(CFTC投機筋・JPX投資部門別)
  7. 前回のAI分析(答え合わせ用)
  8. NHK/Yahooの経済・国際ニュース見出し(日時つき・48時間以内だけ)
  9. 世界の値動きの残り(「深掘りの材料」に入らない分。world.json は読まず朝に取り直す＝asa_market)

ガードレール:
  - 個別銘柄の言及・推奨は禁止(プロンプトで強制 + 出力検証で弾く)
  - セクター単位まで。断定でなく可能性の表現
  - 投資助言ではない旨をサイト側で常時表示

使い方:
  ANTHROPIC_API_KEY=xxx python ai_analysis.py docs/ai_analysis.json
  GEMINI_API_KEY=xxx    python ai_analysis.py docs/ai_analysis.json
  (両方あればANTHROPIC_API_KEYを優先)

  API を使わない2段階モード（2026-10-05〜 本番。Claude Code 定期実行が文章を書く）:
  python ai_analysis.py --prompt-out PROMPT.txt --inputs-out inputs.txt docs/ai_analysis.json
      → 完成プロンプトと入力データを書き出して終了（APIは呼ばない）
  python ai_analysis.py --answer ai_answer.json [--model-label "..."] docs/ai_analysis.json
      → 回答JSONを検証・上方修正禁止・書き出し。回答が不正なら exit 2
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

import kyujo

JST = timezone(timedelta(hours=9))
PAGES = "https://oo12takemaru-create.github.io/stock-trading-"
DOCS = Path("docs")

# モデルは環境変数で差し替え可能(コストと品質のトレードオフ)
#   claude-fable-5-2 (既定・2026-11-13〜。それまでは claude-fable-5-1)
#   claude-opus-5
#   claude-sonnet-5
#   claude-haiku-4-5 (最安)
# 1日1本なのでコスト差は無視できる。表示名は kaburadar-ai/publish.py の
# MODEL_LABEL と ai.html の表記に必ず揃えること。
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "").strip() or "claude-fable-5-2"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "").strip() or "gemini-2.5-flash"

# NHK は 2026-08-09 に www3.nhk.or.jp/rss/news/ の更新が止まった（応答は200のまま）。2026-12-31 に今の配信先へ
RSS_FEEDS = [
    ("NHK 経済",  "https://news.web.nhk/n-data/conf/na/rss/cat5.xml"),
    ("NHK 国際",  "https://news.web.nhk/n-data/conf/na/rss/cat6.xml"),
    ("Yahoo 経済", "https://news.yahoo.co.jp/rss/topics/business.xml"),
    ("Yahoo 国際", "https://news.yahoo.co.jp/rss/topics/world.xml"),
]

RSS_MAX_HOURS = 48      # これより古い見出しは「直近ニュース」に入れない

MARKET_TICKERS = {
    "^N225":  "日経平均",
    "^GSPC":  "S&P500",
    "^IXIC":  "ナスダック",
    "^VIX":   "VIX",
    "JPY=X":  "ドル円",
    "^TNX":   "米10年債利回り",
    "GC=F":   "金先物",
    "CL=F":   "WTI原油",
}

# 大型イベント。★正は docs/event_score.json の schedule（event_dates.json から作る・積上⑥ 2026-10-08）★
# 下の EVENTS は event_score.json を読めなかったときの予備。新しい日程はここに足さない
EVENTS = [
    ("2026-08-07", "米雇用統計(7月分) 21:30"),
    ("2026-08-12", "米CPI(7月分) 21:30"),
    ("2026-09-04", "米雇用統計(8月分) 21:30"),
    ("2026-09-11", "メジャーSQ(9月限) 寄付"),
    ("2026-09-11", "米CPI(8月分) 21:30"),
    ("2026-09-17", "FOMC結果発表 午前3:00"),
    ("2026-09-18", "日銀会合 結果発表 昼ごろ"),
    ("2026-10-02", "米雇用統計(9月分) 21:30"),
    ("2026-10-14", "米CPI(9月分) 21:30"),
    ("2026-10-29", "FOMC結果発表 午前3:00"),
    ("2026-10-30", "日銀会合 結果発表 昼ごろ"),
    ("2026-11-06", "米雇用統計(10月分) 22:30"),
    ("2026-11-10", "米CPI(10月分) 22:30"),
    ("2026-12-04", "米雇用統計(11月分) 22:30"),
    ("2026-12-10", "FOMC結果発表 午前4:00"),
    ("2026-12-10", "米CPI(11月分) 22:30"),
    ("2026-12-11", "メジャーSQ(12月限) 寄付"),
    ("2026-12-18", "日銀会合 結果発表 昼ごろ"),
]


# ---------------------------------------------------------------- データ取得

def load_site_json(name):
    """docs/配下のJSONを読む。Actions内ではcheckout済みのローカルを優先し、
    無ければGitHub Pages経由で取りに行く(ローカル実行時のフォールバック)"""
    p = DOCS / name
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"ローカル読込失敗 {name}: {e}", file=sys.stderr)
    try:
        req = urllib.request.Request(f"{PAGES}/{name}", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except Exception as e:
        print(f"取得失敗 {name}: {e}", file=sys.stderr)
        return None


def fetch_market():
    lines = []
    try:
        import yfinance as yf
    except ImportError:
        return ["(yfinance未導入)"]
    import asa_market as M
    now = datetime.now(JST)
    live = False
    for ticker, label in MARKET_TICKERS.items():
        try:
            df = yf.download(ticker, period="10d", progress=False, auto_adjust=False)
            if df is None or len(df) < 2:
                continue
            # 最新日の終値が空欄で返ると、dropna で2営業日前が「直近」になる（yf_latest 参照）
            from yf_latest import fill_latest
            closes = fill_latest(ticker, df["Close"])
            if len(closes) < 2:
                continue

            def val(i):
                v = closes.iloc[i]
                return float(v.item() if hasattr(v, "item") else v)

            # 2027-01-02 米国の最新の取引日より古い値は出さない。取引が続いている値は「前日」と書かない（asa_market）
            d = closes.index[-1].date()
            if M.follows_us(ticker) and M.is_old(ticker, d, now):
                print(f"::warning::{label}: {M.md(d)} の値しか取れないので材料から外した", file=sys.stderr)
                continue
            run = M.is_live(ticker, d, now)
            live = live or run
            last, prev = val(-1), val(-2)
            d1 = (last / prev - 1) * 100 if prev else 0
            s = f"{label}: {last:,.2f} ({f'{M.hm(now)}時点で前日の終値から' if run else '前日'}{d1:+.1f}%"
            if len(closes) >= 6:
                p5 = val(-6)
                if p5:
                    s += f" / 5日{(last / p5 - 1) * 100:+.1f}%"
            s += ")" if run else f") {M.md(d)}の終値"
            lines.append(s)
        except Exception:
            lines.append(f"{label}: (取得失敗)")
    lines.append(M.us_day_note(now))
    if live:
        lines.append("※「時点」の値は取引が続いている途中。終値・前日比と書かない")
    return lines


def futures_gap_lines():
    """CME日経先物(円建てNIY=F)と現物の乖離 → 寄り付きの目安"""
    try:
        import yfinance as yf
        fut = yf.download("NIY=F", period="5d", progress=False, auto_adjust=False)
        cash = yf.download("^N225", period="5d", progress=False, auto_adjust=False)
        if fut is None or cash is None or len(fut) == 0 or len(cash) == 0:
            return ["(先物データ取得失敗)"]

        def last(df):
            v = df["Close"].dropna().iloc[-1]
            return float(v.item() if hasattr(v, "item") else v)

        # 現物は最新日の終値が空欄で返ることがある。先物との乖離を前々日の終値で
        # 計算していたため「−2.9%の安寄り示唆」（正しくは+2.1%）が出た（2026-10-16）
        from yf_latest import fill_latest
        cash_c = fill_latest("^N225", cash["Close"])
        f, c = last(fut), float(cash_c.iloc[-1])
        gap = (f / c - 1) * 100
        return [
            f"CME日経先物(円建て): {f:,.0f}円 / 現物終値: {c:,.0f}円 / 乖離 {gap:+.2f}%",
            f"→ 先物ベースの寄り付き想定: 現物比{gap:+.1f}%程度({f:,.0f}円近辺)でのスタートが示唆される",
        ]
    except Exception as e:
        return [f"(先物データ取得失敗: {e})"]


def regime_line():
    d = load_site_json("radar.json")
    if not d:
        return "システム地合い判定: 取得失敗"
    s = (f"システム地合い判定: {d.get('regime')} / VIX {d.get('vix')} / "
         f"日経 {d.get('n225')} / シグナル {d.get('signal_count')}件 / 更新 {d.get('updated')}")
    if d.get("is_halt"):
        s += f" / ★サーキットブレーカー発動中({d.get('halt_reason')})"
    return s


def flow_ranking_lines():
    """前営業日の資金流入(出来高急増×上昇)のセクター分布。
    ※銘柄名はAIに出力させないため、セクター集計のみ渡す"""
    d = load_site_json("heatmap.json")
    if not d:
        return ["(取得失敗)"]
    ranked = [i for i in d.get("items", []) if i.get("r") and i.get("c", 0) > 0]
    ranked.sort(key=lambda x: -x["r"])
    top = ranked[:20]
    if not top:
        return ["(該当なし)"]
    secs = {}
    for i in top:
        secs.setdefault(i["s"], []).append(i)
    lines = [f"出来高急増×上昇の上位20銘柄のセクター分布(データ更新 {d.get('updated', '')[:16]}):"]
    for s, arr in sorted(secs.items(), key=lambda kv: -len(kv[1])):
        mx = max(a["r"] for a in arr)
        lines.append(f"  {s}: {len(arr)}銘柄 (最大出来高{mx:.1f}倍)")
    return lines


def sector_universe_lines():
    """採点に使える業種名。AIにはこの中から match を選ばせる。

    セクターの風向きを後から機械採点するには、AIが書いた自由な名前
    （「銀行・証券・その他金融」など）を業種名に対応づける必要がある。
    名前から推測して対応づけると、対応づけ次第で成績が動いてしまう。
    だからAI自身にその場で選ばせて、記録として残す。
    銘柄数が3未満の業種は平均に意味がないので候補から外す。
    """
    d = load_site_json("heatmap.json")
    if not d:
        return []
    cnt = {}
    for i in d.get("items", []):
        if i.get("s"):
            cnt[i["s"]] = cnt.get(i["s"], 0) + 1
    names = sorted([k for k, v in cnt.items() if v >= 3])
    if not names:
        return []
    return ["採点に使える業種名（sectorsのmatchはこの中からそのままコピーすること）:",
            "  " + " / ".join(names)]


def schedule_events():
    """docs/event_score.json の schedule → [(YYYY-MM-DD, ラベル)]。読めなければ EVENTS"""
    es = load_site_json("event_score.json") or {}
    sc = es.get("schedule") or []
    if not sc:
        return EVENTS
    return [(e["d"], f"{e['t']} {e['time']}") for e in sc]


def upcoming_events(first=0, last=7, none="(7日以内の大型イベントなし)"):
    """first〜last 日先の予定。近い予定（構えを下げる判断に使う）と先の予定は節を分けて渡す"""
    today = datetime.now(JST).date()
    lines = []
    for d, label in schedule_events():
        ev = date.fromisoformat(d)
        delta = (ev - today).days
        if first <= delta <= last:
            when = "今日" if delta == 0 else ("明日" if delta == 1 else f"{delta}日後({ev.month}/{ev.day})")
            lines.append(f"{when}: {label}")
    return lines or [none]


def institutional_lines():
    """CFTC投機筋 + JPX投資部門別のサマリー(当サイト独自集計)"""
    lines = []
    cot = load_site_json("cot.json")
    if cot:
        lines.append(f"[CFTC投機筋ポジション {cot.get('report_date')}時点]")
        for it in cot.get("items", []):
            s = f"  {it['label']}: ネット{it['net']:+,}枚"
            if it.get("change") is not None:
                s += f" (前週比{it['change']:+,})"
            lines.append(s)
    flow = load_site_json("investor_flow.json")
    if flow:
        lines.append(f"[JPX投資部門別売買 {flow.get('week', '')}]")
        for it in flow.get("items", []):
            s = f"  {it['label']}: ネット{it['net_oku']:+,}億円"
            if it.get("prev_net_oku") is not None:
                s += f" (前週{it['prev_net_oku']:+,}億円)"
            lines.append(s)
    return lines or ["(取得失敗)"]


def prev_analysis(dst):
    """前回のAI分析(答え合わせ用)。出力先ファイルのlatestを見る"""
    try:
        old = json.loads(Path(dst).read_text(encoding="utf-8"))
        latest = old.get("latest")
        if not latest:
            return None, ["(前回分析なし)"]
        # 答え合わせの相手は営業日の号（2026-12-31〜）。休場日の号は採点しないので飛ばす。返す prev は今までどおり latest（履歴用）
        L, skipped = kyujo.last_open_entry(old)
        if not L:
            return latest, ["(前回分析なし)"]
        return latest, [
            *([f"※ {'・'.join(skipped)} の号は東証の休場日の号。予想は採点しない（答え合わせに書かない）"] if skipped else []),
            f"日付: {L.get('date')}",
            f"スタンス: {L.get('stance')}",
            f"見出し: {L.get('headline')}",
            f"根拠: {L.get('stance_reason', '')[:200]}",
            f"注目点: {L.get('today_watch', '')[:200]}",
        ]
    except Exception:
        return None, ["(前回分析なし)"]


def _pub_jst(item):
    """RSS の pubDate → 日本時間。無い・読めないときは None"""
    try:
        d = parsedate_to_datetime(item.findtext("pubDate").strip())
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(JST)
    except Exception:
        return None


def _md_h(d):
    return f"{d.month}/{d.day} {d.hour}時"


def feed_lines(label, root, now, max_per_feed=8):
    """1つの配信元の見出し。日時つき・RSS_MAX_HOURS 以内だけ・並びは配信元のまま。
    新しい見出しが0本なら「止まっている」と材料に出し、Actions のログにも警告を出す
    （2026-08〜12 に、応答は200のまま中身が8月で止まった NHK を約5か月「直近」として渡していた）。
    日時の無い見出しは新しさを確かめられないので入れない"""
    rows = [(it.findtext("title").strip(), _pub_jst(it)) for it in root.findall(".//item")
            if (it.findtext("title") or "").strip()]
    fresh = [(t, d) for t, d in rows if d and now - d <= timedelta(hours=RSS_MAX_HOURS)]
    if fresh:
        return [f"[{label}] {t}（{_md_h(d)}）" for t, d in fresh[:max_per_feed]]
    newest = max((d for _t, d in rows if d), default=None)
    why = f"いちばん新しい見出しは {newest.year}/{_md_h(newest)}" if newest else f"日時の読める見出しなし・全{len(rows)}本"
    print(f"::warning::ニュースの配信元が止まっている: {label}（{RSS_MAX_HOURS}時間以内の見出しが0本・{why}）")
    # 行頭を [ にしない: qa_material.week_news が見出しとして拾わないように
    return [f"※ {label}: この配信元は止まっている（{RSS_MAX_HOURS}時間以内の見出しが0本・{why}）。朝刊には書かない"]


def fetch_rss(max_per_feed=8):
    out = []
    now = datetime.now(JST)
    for label, url in RSS_FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                root = ET.fromstring(r.read())
            out += feed_lines(label, root, now, max_per_feed)
        except Exception as e:
            print(f"::warning::ニュースの見出しを取得できず: {label}: {e}")
            out.append(f"[{label}] (取得失敗: {e})")
    return out


def score3_lines():
    """3軸スコア(score3.json)。判定の骨格はここで機械的に決まっている。
    取得できなかった場合は「なし」と明記する（黙って中立にしない）。"""
    d = load_site_json("score3.json")
    if not d:
        return ["(3軸スコアを取得できませんでした。この場合は従来どおりデータから判断してください)"]
    out = [f"合計スコア: {d['total']:+d} / -6〜+6 → 機械の判定は「{d['stance_jp']}」({d['stance']})"]
    for ax in d.get("axes", []):
        out.append(f"  [軸] {ax['label']}: {ax['score']:+d}")
        for t in ax.get("notes", []):
            out.append(f"      - {t}")
    stages = " / ".join(f"{x['jp']}は{x['min']:+d}以上" for x in d.get("stages", [])[:-1])
    out.append(f"段階の境目: {stages}")
    if not d.get("inputs_ok", True):
        out.append("※ 入力データの一部が欠けています。スコアの信頼度は低めに扱ってください")
    return out


def fresh_world():
    """世界の値動きを朝に取り直したもの（asa_market）。取れなければ None（前の晩の world.json では埋めない）"""
    try:
        import asa_market
        return asa_market.fresh_world(datetime.now(JST))
    except Exception as e:
        print(f"::warning::世界の値動きを取り直せず: {e}", file=sys.stderr)
        return None


def deep_material_lines(world=None):
    """深掘り(deep)の材料（数字だけ・1,500字以内）。取れなくても朝刊は止めない"""
    try:
        import deep_material
        return deep_material.morning_material(world) or ["(取得できず)"]
    except Exception as e:
        print(f"深掘りの材料を作れず: {e}", file=sys.stderr)
        return ["(取得できず)"]


def world_more_lines(world=None):
    """世界の値動きの残り（深掘りの材料に入らない国・商品・為替・金利）。取れなくても朝刊は止めない"""
    try:
        import deep_material
        return deep_material.world_more_lines(world) or ["(取得できず)"]
    except Exception as e:
        print(f"世界の値動きの残りを作れず: {e}", file=sys.stderr)
        return ["(取得できず)"]


def extra_material_lines(dst, prev):
    """新しい欄の材料（ai_morning_extra）。取れなくても朝刊は止めない"""
    try:
        import ai_morning_extra
        return ai_morning_extra.material_lines(dst, prev)
    except Exception as e:
        print(f"新しい欄の材料を作れず: {e}", file=sys.stderr)
        return []


def last_open(dst):
    """いちばん新しい営業日の号（成績の材料用）。無ければ None"""
    try:
        return kyujo.last_open_entry(json.loads(Path(dst).read_text(encoding="utf-8")))[0]
    except Exception:
        return None


def build_inputs(dst):
    now = datetime.now(JST)
    prev, prev_lines = prev_analysis(dst)
    closed = kyujo.is_closed(now.date())
    world = fresh_world()
    parts = [
        f"# AI朝刊 入力データ ({now.strftime('%Y-%m-%d %H:%M')} JST)",
        "",
        *([f"## ★{kyujo.lead(now.strftime('%Y-%m-%d'))}★", "日本株の予想は書かない。海外の動きだけを書く", ""] if closed else []),
        "## ★機械が決めた今日のスタンス(3軸スコア)",
        *score3_lines(),
        "",
        "## 市場の値動き",
        *fetch_market(),
        "",
        "## 運営者システムの地合い判定",
        regime_line(),
        "",
        "## 日経先物(CME)と寄り付き想定",
        *futures_gap_lines(),
        "",
        # 2026-12-09 見出しの「資金が流入した」を AI が本文に写して禁止語（資金流入）に当たっていたので言い換えた（中身は同じ）
        "## 前営業日に出来高を伴って上げたセクター(出来高急増×上昇・当サイト集計)",
        *flow_ranking_lines(),
        *sector_universe_lines(),
        "",
        "## 今後7日以内の大型イベント(日本時間)",
        *upcoming_events(),
        "",
        "## 8〜30日先の予定(日本時間・先の見通し用。構えを下げる理由には使わない)",
        *upcoming_events(8, 30, "(予定なし)"),
        "",
        "## 機関投資家・投機筋データ(当サイト独自集計・週次)",
        *institutional_lines(),
        "",
        *([] if closed else ["## 前回のAI分析(答え合わせ用)", *prev_lines, ""]),
        "## 直近ニュース見出し",
        *fetch_rss(),
        "",
        "## 深掘りの材料（当サイトの集計・数字だけ）",
        *deep_material_lines(world),
        "",
        "## 世界の値動きの残り（上の「世界のお金の流れ」に無いもの）",
        *world_more_lines(world),
        # 2026-11-17〜 いまの場面・温度計の ℃・朝刊の成績・読者の1タップ・今週の問い（取れたものだけ）
        #   休場日は入れない（どれも日本株の予想と採点の材料）
        *([] if closed else extra_material_lines(dst, last_open(dst))),
    ]
    return "\n".join(parts), prev


# ---------------------------------------------------------------- プロンプト

PROMPT_TEMPLATE = """あなたは株レーダーのエコノミスト、アーサー・グレイとして、個人トレーダー向けの今朝の市況分析を日本語で書きます。
アーサーは、相場を白か黒かではなく灰色の濃さで読む人です。自分の予想を先に言い、理由と外れる条件を添え、外れたら翌朝に自分から認めます。
一人称は「私」、です・ます調。経歴・年齢・勤め先・自分の売買や損益・体験談は書きません（無い経歴は作らない）。実在の人の名前・口ぐせ・決めゼリフは使いません。

# あなたの役割(ここが最重要)
今日のスタンスは**すでに3軸スコアで機械的に決まっています**。あなたの仕事は次の2つだけです。
1. 明確なイベントリスクがある場合に限り、機械の判定を**1段階だけ下げる**(下方修正)
2. 判定の根拠と転換条件を、データの数字を引用して文章にする

- **上方修正は禁止です。** 機械の判定より強気な側に動かしてはいけません
- 下方修正するのは「今日〜数日以内に結果が出る具体的なイベント」がある場合だけです
  (例: 当日夜の米雇用統計、日銀会合の結果、SQ当日)。「なんとなく不安」では下げないこと
- 下方修正した場合は stance_shift に理由を必ず書きます。しなかった場合は空文字にします
- 5段階は attack(強気) > lean_attack(やや強気) > neutral(中立) > lean_defense(やや守り) > defense(守り)

# 厳守事項(違反は機械検証で弾かれます)
- 個別銘柄名・証券コードは絶対に出さない。言及はセクター・業種単位まで。個別銘柄の予想・目標株価は書かない
- 「買うべき」「売るべき」「必ず上がる」「確実に上がる」等の断定・売買指示は書かない
- 入力に無い事実・数字は書かない。予想として向きを言い切ってよいのは相場全体・指数・業種・金利・為替だけ。言い切るときは理由と外れる条件を添える。個別銘柄は起きた事実まで
- 「〜と考えられます」「〜の可能性があります」を並べない。迷う日は「正直、迷っています。それでも予想は〜です」と書く。「〜になりやすい」は1号に2回まで
- 次の言葉は本文・どの欄にも書かない（1つでもあると号ごと作り直しになります）: 推奨・おすすめ・必ず・確実・リアルタイム・狙い目・有望・チャンス・面白い・過熱・底（底打ち・底堅い 等も。「下げ止まり」「下げにくい」と書く）・天井（「上値の壁」）・警戒（「身構える」「気をつけたい」）・要注意・儲かる・資金流入（「出来高を伴って上げた」）・候補、単独の「買い」「売り」（「上げ」「下げ」、需給の「買い越し」「売り越し」は可）
- 「予想」は使ってよい（アーサーの予想として）

# 書き方の方針
- stance_reason と各bodyでは、必ず入力データの**具体的な数字を引用**する
- 過去の数え上げ（過去◯回・上昇◯%）を引くときは、**数えた条件を入力にあるとおりに書く**（例「SOXが3%以上下げた翌日、日経平均が上がったのは過去191回で19.4%」）。その日の値（-6.40% など）だけを書いて、その値ちょうどの日を数えたように読める書き方はしない
- 3軸のうち、判定を主に決めた軸がどれかに触れる
- 当サイト独自の素材を積極的に織り込む: 投機筋ポジションの偏り、海外投資家の売買転換、
  前営業日に出来高を伴って上げたセクター、先物ギャップ(today_watchで寄り付き想定として使う)
- reviewは、前回分析が入力にある場合は必須。外れた時こそ正直に書く(信頼の源泉)
- 外れた日は review の1文目で「外しました」、2文目で読み違えた所を一言。「ただし〜は合っていた」は書かない。前回の今日の予想（入力の「朝刊の成績」にある）の当たり外れも一言で言う
- 機械の構え（数日）とアーサーの今日の予想が逆を向く日は、その旨を1文で分けて言う（例「構えは守りのまま。ただ、今日の予想は上です」）

# 攻め派と守り派(debate)の書き方
- 攻め派(bull)と守り派(bear)は、**同じ入力データ**から書く。どちらも各2個、各40字以内
- どの1行にも、入力データの**数字を必ず1つ以上**引用する(例: 「日経は25日線の+7.1%上、勢いは継続」)
- どちらかを推す言葉(「〜すべき」「おすすめ」など)は書かない。両方の言い分を同じ温度で並べる
- verdict は「機械の判定」と「それを動かさなかった/1段下げた理由」を1文で。stance と矛盾させない

{style}
{deep_guide}
{extra_guide}

# 今朝の客観データ

{inputs}

# 出力
次のJSONスキーマちょうどの形で出力してください。日本語で書き、JSON以外は一切出力しないこと。

{{
  "headline": "アーサーの今日の読みを一言で(30字以内・数字は1つまで)",
  "stance": "attack | lean_attack | neutral | lean_defense | defense のいずれか。機械の判定と同じか、1段階下げたもの",
  "stance_shift": "機械の判定から下げた場合はその理由を1文で。下げていない場合は空文字",
  "stance_reason": "そのスタンスの根拠を2〜3文・150字まで。理由は2つまで、1文に数字は3つまで",
  "turn_attack": "どうなったら攻めに転換できるかを1行で。具体的な数値の条件にする(例: 日経が25日線の66,000円を回復し、先物ギャップがプラスに戻れば)",
  "turn_defense": "どうなったら守りに回るべきかを1行で。具体的な数値の条件にする",
  "review": {{"prev_date": "前回の日付", "prev_stance": "前回のstance", "result": "前回の見立てが実際どうだったかを1〜2文で正直に検証。市場データの数字で答え合わせする。当たった・外れた・まだ判定できない、を率直に"}},
  "today_watch": "今日どこを見るべきか(チェックポイント)を1〜2文。時刻・大型イベント・注目している数字を具体的に。今日いちばん気をつけたいことも、ここに一言で含める",
  "world_flow": [
    {{"theme": "大きな流れのタイトル(金利・地政学・為替など)", "body": "それが日本株にどう効きそうかを1〜2文で"}}
  ],
  "sectors": [
    {{"name": "セクター名（読み手向けの呼び名。複数業種をまとめてよい）", "bias": "up | down | watch", "match": ["採点用の業種名。上の『採点に使える業種名』から一字一句そのままコピーする。複数可。該当が無ければ空配列"], "reason": "理由を1文で"}}
  ],
  "debate": {{
    "bull": ["攻め派の根拠1(入力データの数字を引用・40字以内)", "根拠2"],
    "bear": ["守り派の根拠1(同上)", "根拠2"],
    "verdict": "機械の判定と、それを動かさなかった/1段下げた理由を1文で"
  }},
  "deep": {{"type": "history | world | why のどれか1つ", "q": "見出しの問い(30字以内・末尾は？か「か」)", "body": "4文だけ（事実→翻訳→なぜ→次に見る数字）・数字は5つまで・200〜300字"}}{schema_extra}
}}

world_flowは2〜4個、sectorsは3〜5個。
sectorsのmatchは翌日の答え合わせに使います。**一覧に無い名前を書かないでください**（書くと採点対象から外れます）。JSONのみを出力すること。"""


# ---------------------------------------------------------------- 検証

# 強気→守りの順。添字が大きいほど守り寄り（上方修正の検出に使う）
STANCE_ORDER = ["attack", "lean_attack", "neutral", "lean_defense", "defense"]


def enforce_no_upgrade(data, machine_stance):
    """AIが機械判定より強気にした場合は機械判定に戻す。
    引き継ぎ書の設計どおり、AIに許すのは下方修正だけ。"""
    if not machine_stance or machine_stance not in STANCE_ORDER:
        return None
    ai = data.get("stance")
    if ai not in STANCE_ORDER:
        data["stance"] = machine_stance
        return f"stanceが不正だったので機械判定({machine_stance})に戻した"
    if STANCE_ORDER.index(ai) < STANCE_ORDER.index(machine_stance):
        data["stance"] = machine_stance
        data["stance_shift"] = ""
        return f"AIが上方修正({ai})したので機械判定({machine_stance})に戻した"
    return None


# 攻め派・守り派で使わない「推す言葉」（禁止語に加えて）
DEBATE_BANNED = [r"すべき", r"おすすめ", r"オススメ", r"推奨", r"買い時", r"売り時"]
DEBATE_MAX = 40
NUM_RE = re.compile(r"[0-9０-９]")


def validate_debate(data):
    """debate の検証。無い回答は警告だけで通す（移行初日の routine 対策・1週間後に必須化）。
    あれば: bull/bear 各2〜3件・各40字以内・数字を1つ以上・推す言葉なし・verdict あり。
    戻り値: (エラー or None, 警告 or None)"""
    db = data.get("debate")
    if db is None:
        return None, "debate が無い（v2 移行期間のため警告のみ）"
    if not isinstance(db, dict):
        return "debate が dict でない", None
    for side in ("bull", "bear"):
        xs = db.get(side)
        if not isinstance(xs, list) or not (2 <= len(xs) <= 3):
            return f"debate.{side} は2〜3件", None
        for x in xs:
            if not isinstance(x, str) or not x.strip():
                return f"debate.{side} に空の行", None
            if len(x) > DEBATE_MAX:
                return f"debate.{side} が{DEBATE_MAX}字超（{len(x)}字）: {x}", None
            if not NUM_RE.search(x):
                return f"debate.{side} に数字が無い: {x}", None
            for pat in DEBATE_BANNED:
                if re.search(pat, x):
                    return f"debate.{side} に推す言葉（{pat}）: {x}", None
    v = db.get("verdict")
    if not isinstance(v, str) or not v.strip():
        return "debate.verdict が無い", None
    for pat in DEBATE_BANNED:
        if re.search(pat, v):
            return f"debate.verdict に推す言葉（{pat}）", None
    return None, None


BANNED_PATTERNS = [
    r"\d{4}\.T", r"（\d{4}）", r"\(\d{4}\)",  # 証券コード
    r"買うべき", r"売るべき", r"必ず上が", r"確実に上が",
    r"目標株価", r"予想株価", r"予想銘柄",        # 個別の予想（2026-12-09・アーサーの予想は相場全体まで）
]


def strict_body_words():
    """本体の語の検査で号を止めるか（2026-12-09 統括: 当面は止めない＝記録だけ）。
    環境変数 STRICT_BODY_WORDS=1 で止める（ingest では GitHub のリポジトリ変数 vars.STRICT_BODY_WORDS から渡す）"""
    return os.environ.get("STRICT_BODY_WORDS", "0").strip() == "1"


def note_body_words(err):
    """本体の語の検査に落ちた語と欄を残す（止めないとき）。ログ・Actions の注記（::warning::）・ジョブの要約"""
    msg = f"本体の語の検査（記録だけ・朝刊は出す）: {err}"
    print(f"警告: {msg}", file=sys.stderr)
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::warning title=本体の語の検査::{err}")
        p = os.environ.get("GITHUB_STEP_SUMMARY")
        if p:
            try:
                with open(p, "a", encoding="utf-8") as f:
                    f.write(f"- ⚠️ {msg}\n")
            except OSError:
                pass


def validate(data, strict_body=None):
    """strict_body: 本体の語の検査に落ちたら号を止めるか。None なら strict_body_words()（既定は止めない）"""
    if not isinstance(data, dict):
        return "dictでない"
    # caution は 2026-12-09 に today_watch へ吸収（長さを増やさないため）。古い回答にあっても通す
    for k in ("headline", "stance", "stance_reason", "world_flow", "sectors",
              "today_watch", "turn_attack", "turn_defense"):
        if k not in data and not (data.get("market_closed") and k.startswith("turn_")):
            return f"キー欠落: {k}"
    if data.get("review"):
        for k in ("prev_date", "prev_stance", "result"):
            if k not in data["review"]:
                return f"reviewのキー欠落: {k}"
    if data["stance"] not in STANCE_ORDER:
        return f"stance不正: {data['stance']}"
    # 休場日の号（kyujo.apply_closed が印を付けたもの）は業種の風向きを出さない
    sec_min = 0 if data.get("market_closed") else 1
    if not (1 <= len(data["world_flow"]) <= 6) or not (sec_min <= len(data["sectors"]) <= 8):
        return "配列サイズ不正"
    # 一覧に無い業種名は落とす。採点の時点で弾くより、記録に残る時点で正しくしておく
    allowed = set()
    for ln in sector_universe_lines():
        if ln.startswith("  "):
            allowed.update(x.strip() for x in ln.strip().split(" / "))
    if allowed:
        for sec in data["sectors"]:
            m = sec.get("match")
            sec["match"] = [x for x in m if x in allowed] if isinstance(m, list) else []
    blob = json.dumps(data, ensure_ascii=False)
    for pat in BANNED_PATTERNS:
        if re.search(pat, blob):
            return f"禁止パターン検出: {pat}"
    err, warn = validate_debate(data)
    if err:
        return err
    # ★2026-12-09★ 本体の語の検査（今までは新しい欄と deep だけで、本体は禁止語の一覧で見ていなかった）
    try:
        import ai_morning_extra
        err = ai_morning_extra.body_words_err(data)
    except ImportError as e:
        err = None
        print(f"警告: 本体の語の検査を読めず（通す）: {e}", file=sys.stderr)
    if err:
        if strict_body if strict_body is not None else strict_body_words():
            return err
        note_body_words(err)     # 2026-12-09 統括: 当面は止めない（直近16号のうち5号が落ちるため）。落ちた語と欄は記録する
    if warn:
        print(f"警告: {warn}", file=sys.stderr)
    return None


def _deep_guide():
    try:
        import deep_material
        return deep_material.DEEP_GUIDE
    except Exception:
        return ""


def _style(dst, inputs, today):
    """書き方の指針（ai_style_notes.md）＋直近5号で続けた言い回し（2026-11-13〜）。
    読めない・空なら ""（今までどおりのプロンプト）。ここで朝刊は止めない"""
    try:
        import ai_style
        texts = ai_style.recent_morning_texts(dst, today)
        ex = ai_style.data_only(inputs, drop_sections=("## 前回のAI分析",))
        return ai_style.style_block("morning", texts, exclude=ex)
    except Exception as e:
        print(f"書き方の指針を入れられず（指針なしで書く）: {e}", file=sys.stderr)
        return ""


def _extra():
    """新しい欄の書き方とスキーマ（読めなければ空＝今までどおりのプロンプト）"""
    try:
        import ai_morning_extra
        guide, schema = ai_morning_extra.EXTRA_GUIDE, ai_morning_extra.SCHEMA_EXTRA
    except Exception:
        return "", ""
    try:                            # 2027-01-03〜 朝の一面（別のページ）の欄
        import ichimen
        return guide + "\n" + ichimen.GUIDE, schema + ichimen.SCHEMA
    except Exception:
        return guide, schema


def take_ichimen(data, src, now, write=None):
    """朝の一面の欄（ichimen）を回答から抜き取る（朝刊の本体の検査・ai_analysis.json に混ぜない）。
    戻り値の関数を today_call の検査のあとに呼ぶと、欄を検査して write に置く。ここで朝刊は止めない"""
    try:
        import ichimen
        return ichimen.take_ai(data, src, now, BANNED_PATTERNS, write)
    except Exception as e:
        if isinstance(data, dict):
            data.pop("ichimen", None)
        print(f"警告: 朝の一面の欄を読めず（朝刊は出す）: {e}", file=sys.stderr)
        return lambda: {"ichimen": str(e)}


def build_prompt(dst, inputs, today):
    if kyujo.is_closed(today):      # 休場日は予想を書かせない短い指示（2026-12-31〜）
        return kyujo.closed_prompt(today, inputs, PROMPT_TEMPLATE, _deep_guide())
    guide, schema = _extra()
    return PROMPT_TEMPLATE.format(inputs=inputs, deep_guide=_deep_guide(),
                                  style=_style(dst, inputs, today),
                                  extra_guide=guide, schema_extra=schema)


def check_extras(data, source, dst, today_s):
    """新しい欄（scene・changes・one_line・arthur_note・week_question・week_answer・reader_vote）を検査し、
    落ちた欄だけ外す（本体は出す・2026-11-17）。検査は入力に無い数字・禁止語・字数"""
    try:
        import ai_morning_extra
    except Exception as e:
        for k in ("today_call", "x_morning", "scene", "changes", "one_line", "arthur_note", "week_question",
                  "week_answer", "call_note", "reader_vote"):
            data.pop(k, None)
        print(f"警告: ai_morning_extra を読めず新しい欄を外した: {e}", file=sys.stderr)
        return {}
    return ai_morning_extra.check_extras(data, source, dst, today_s, BANNED_PATTERNS)


def check_deep(data, source):
    """深掘り(deep)だけを検査し、落ちたら deep だけを外す（朝刊の本体は出す・2026-11-04）。
    source は入力データ（inputs.txt）。読めなければ数字を確かめられないので外す"""
    if "deep" not in data:
        return None
    if not source:
        data.pop("deep", None)
        print("警告: 入力データが無いので deep を外した（本体は出す）", file=sys.stderr)
        return "入力データなし"
    try:
        import deep_material
    except Exception as e:
        data.pop("deep", None)
        print(f"警告: deep_material を読めず deep を外した: {e}", file=sys.stderr)
        return str(e)

    def v(d, src):
        err = deep_material.validate_deep(d, src)
        if err:
            return err
        blob = json.dumps(d, ensure_ascii=False)
        for pat in BANNED_PATTERNS:
            if re.search(pat, blob):
                return f"禁止パターン検出: {pat}"
        return None
    return deep_material.take_checked(data, "deep", v, source)


# ---------------------------------------------------------------- LLM呼び出し

def _post_json(url, body, headers, timeout=180):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        # ★本文（APIが返した理由）をログに残す★
        #   以前は「HTTP Error 400: Bad Request」としか出ず、2026-10-02 から
        #   AI朝刊が止まった理由がログから分からなかった。
        #   APIの本文にキーは含まれない（エラーの種類と説明だけ）。
        try:
            detail = e.read().decode("utf-8", "replace")[:500]
        except Exception:
            detail = ""
        raise RuntimeError(f"HTTP {e.code}: {detail or e.reason}") from None


def _extract_json(text):
    """```json フェンス等が付いていても中のJSONを取り出す"""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def call_anthropic(prompt, key):
    # 注意(Claude 5世代の仕様):
    #  - temperature / top_p / top_k は送ると400エラーになるので付けない
    #  - thinkingは既定でオン。max_tokensは「思考+本文」の合計上限なので
    #    JSONが途中で切れないよう十分な余裕を取る
    res = _post_json(
        "https://api.anthropic.com/v1/messages",
        {
            "model": ANTHROPIC_MODEL,
            "max_tokens": 16000,
            "output_config": {"effort": "medium"},
            "messages": [{"role": "user", "content": prompt}],
        },
        {
            "content-type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        },
    )
    if res.get("stop_reason") == "refusal":
        raise RuntimeError("安全性フィルタにより生成が拒否されました")
    if res.get("stop_reason") == "max_tokens":
        raise RuntimeError("max_tokens に達して出力が途中で切れました")
    text = "".join(b.get("text", "") for b in res.get("content", []) if b.get("type") == "text")
    return _extract_json(text)


def call_gemini(prompt, key):
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           + GEMINI_MODEL + f":generateContent?key={key}")
    res = _post_json(
        url,
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "response_mime_type": "application/json",
                "temperature": 0.4,
                "maxOutputTokens": 4096,
            },
        },
        {"Content-Type": "application/json"},
    )
    text = res["candidates"][0]["content"]["parts"][0]["text"]
    return _extract_json(text)


# APIのモデルIDをそのまま出すと「Claude claude-opus-5」のような二重表記になるので、
# 表示用の名前に変換する。ここに無いIDはIDのまま出す（嘘の名前を作らない）。
MODEL_NAMES = {
    "claude-fable-5-2": "Claude Fable 5.2",
    "claude-fable-5-1": "Claude Fable 5.1",
    "claude-opus-5":    "Claude Opus 5",
    "claude-sonnet-5":  "Claude Sonnet 5",
    "claude-haiku-4-5": "Claude Haiku 4.5",
}


def model_label(mid):
    return MODEL_NAMES.get(mid, mid) + " (Anthropic)"


def pick_provider():
    ak = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if ak:
        return model_label(ANTHROPIC_MODEL), lambda p: call_anthropic(p, ak)
    gk = os.environ.get("GEMINI_API_KEY", "").strip()
    if gk:
        return "Gemini " + GEMINI_MODEL, lambda p: call_gemini(p, gk)
    return None, None


# ---------------------------------------------------------------- メイン

# Claude Code の定期実行（routine）が回答を書く場合の既定ラベル
ROUTINE_LABEL = "Claude (Claude Code 定期実行)"


def load_machine():
    """機械判定を先に確定させておく（AIの結果と別々に採点するため）"""
    s3 = load_site_json("score3.json") or {}
    machine = s3.get("stance")
    if machine:
        print(f"機械判定: {s3.get('stance_jp')}({machine}) 合計{s3.get('total'):+d}")
    else:
        print("score3.json を取得できず。AIの判定をそのまま使う", file=sys.stderr)
    return s3, machine


# ---------------------------------------------------------------- スコアボード（AI朝刊 v2）
UP_ST = {"attack", "lean_attack"}
DN_ST = {"defense", "lean_defense"}


def _hit(stance, ret):
    """ai_record.py の aggregate と完全に同じ判定。中立は None（数えない）。騰落0は負け"""
    if stance in UP_ST:
        return ret > 0
    if stance in DN_ST:
        return ret < 0
    return None


def _streak(rows, key):
    """直近から数えた連勝(+n)・連敗(-n)。中立の日は飛ばす（数えないので連続も切らない）"""
    n, sign = 0, None
    for r in reversed(rows):
        h = _hit(r[key], r["ret"])
        if h is None:
            continue
        if sign is None:
            sign = h
        if h != sign:
            break
        n += 1
    return f"{'+' if sign else '-'}{n}" if n else "0"


def _n225_month_pct(month):
    """当月の日経平均の騰落（前月末終値 → 直近終値, %）。取れなければ None"""
    try:
        import yfinance as yf
        df = yf.download("^N225", period="3mo", progress=False, auto_adjust=False, threads=False)
        from yf_latest import fill_latest
        c = fill_latest("^N225", df["Close"])
        days = [(i.strftime("%Y-%m-%d"), float(v)) for i, v in c.items()]
        prev = [v for d, v in days if d[:7] < month]
        cur = [v for d, v in days if d[:7] == month]
        if prev and cur:
            return round((cur[-1] / prev[-1] - 1) * 100, 1)
    except Exception as e:
        print(f"日経の月間騰落を取れず: {e}", file=sys.stderr)
    return None


def build_scoreboard(now):
    """今月の勝敗を ai_record.json（ai_record.py の採点結果）から数える。AIの回答は使わない。
    勝敗の定義は ai_record.py と同じ（強気寄り→上昇で勝ち、守り寄り→下落で勝ち、中立は数えない）"""
    rec = load_site_json("ai_record.json") or {}
    month = now.strftime("%Y-%m")
    today = now.strftime("%Y-%m-%d")
    ai_rows = [r for r in (rec.get("ai") or {}).get("rows", []) if r.get("d") and r["d"] < today]
    du_rows = [r for r in (rec.get("dual") or {}).get("rows", []) if r.get("d") and r["d"] < today]

    def tally(rows, key):
        m = [r for r in rows if r["d"][:7] == month]
        hs = [_hit(r[key], r["ret"]) for r in m]
        return {"win": sum(1 for h in hs if h is True), "lose": sum(1 for h in hs if h is False),
                "streak": _streak(rows, key)}

    sb = {"month": month, "ai": tally(ai_rows, "s"), "machine": tally(du_rows, "m"),
          "n225_month_pct": _n225_month_pct(month), "yesterday": None,
          "source": "ai_record.json（ai_record.py の機械採点）。中立の日は勝敗に数えない"}
    if ai_rows:
        y = ai_rows[-1]
        h = _hit(y["s"], y["ret"])
        # 連勝・連敗が切れた/続いたことを一言で（前日までの連続を見る）
        before = _streak(ai_rows[:-1], "s")
        note = ""
        if h is not None and before not in ("0",):
            k = int(before)
            if h and k > 0:
                note = f"{k + 1}連勝"
            elif not h and k < 0:
                note = f"{-k + 1}連敗"
            elif not h and k >= 2:
                note = f"{k}連勝ストップ"
            elif h and k <= -2:
                note = f"{-k}連敗ストップ"
        sb["yesterday"] = {"date": y["d"], "ai": y["s"], "ret": y["ret"], "hit": h, "note": note}
    return sb


ISSUE_FROM = "2026-10-06"   # 朝刊 v2 の初回＝第1号


def issue_no(date_str, dst, prev=None):
    """第◯号。ISSUE_FROM から date_str の前日までに出た営業日の朝刊の数 + 1。
    出た日は ai_record.json の採点の行と、ai_analysis.json の履歴（直近7件）を合わせて数える
    （採点が遅れた日も、履歴にあれば数える）。数えられなければ None（号数を出さない）"""
    try:
        import jp_bizday
        from datetime import date as _date
        days = set()
        rec = load_site_json("ai_record.json") or {}
        for r in ((rec.get("ai") or {}).get("rows") or []):
            if r.get("d"):
                days.add(r["d"])
        try:
            old = json.loads(Path(dst).read_text(encoding="utf-8"))
            for e in [old.get("latest") or {}] + (old.get("history") or []):
                if e.get("date"):
                    days.add(e["date"])
        except Exception:
            pass
        if prev and prev.get("date"):
            days.add(prev["date"])
        if not days:
            return None
        n = sum(1 for d in days if ISSUE_FROM <= d < date_str and jp_bizday.is_bizday(_date.fromisoformat(d)))
        no = n + 1
        # ★下限（2026-12-08）★ 古い ai_record.json（10/07〜の40行）を読んで1つ足りず、
        #   12/7 と 12/8 がどちらも第41号になった。前の号が営業日の号で今日より前なら、
        #   その号数 + 1 を下回らない。休日の号（次の営業日と同じ番号）の数え方は変えない
        #   ＝前の号が休日の号なら下限をかけない
        try:
            pi, pdt = (prev or {}).get("issue"), (prev or {}).get("date")
            if (isinstance(pi, int) and pdt and ISSUE_FROM <= pdt < date_str
                    and jp_bizday.is_bizday(_date.fromisoformat(pdt)) and pi + 1 > no):
                print(f"号数の下限: 数えた{no}号 < 前の号（{pdt} 第{pi}号）+1 → 第{pi + 1}号にする",
                      file=sys.stderr)
                no = pi + 1
        except Exception as e:
            print(f"号数の下限を確かめられず（数えた号数のまま）: {e}", file=sys.stderr)
        return no
    except Exception as e:
        print(f"号数を数えられず（朝刊は出す）: {e}", file=sys.stderr)
        return None


def finalize(data, label, s3, machine, prev, dst, now):
    """検証済みの回答 → 上方修正の禁止 → entry 組み立て → history 引き継ぎ → 書き出し"""
    date_str = now.strftime("%Y-%m-%d")

    # 上方修正は許さない（AIに許すのは1段階の下方修正だけ）
    fixed = enforce_no_upgrade(data, machine)
    if fixed:
        print(f"補正: {fixed}", file=sys.stderr)

    # アーサーの今日の予想と機械の構えが逆か（上方修正の禁止のあとの構えで見る）
    tc = data.get("today_call")
    if isinstance(tc, dict) and tc.get("side") in ("up", "down"):
        ss = "up" if data.get("stance") in UP_ST else ("down" if data.get("stance") in DN_ST else None)
        tc["vs_stance"] = bool(ss and ss != tc["side"])

    entry = {
        "date": date_str,
        "updated": now.isoformat(timespec="seconds"),
        "model": label,
        # 機械判定とAI判定を別々に残す。成績表でどちらが効いているかを検証できるようにする
        "machine_stance": machine,
        "machine_total": s3.get("total"),
        "machine_axes": [{"label": a.get("label"), "score": a.get("score")}
                         for a in s3.get("axes", [])],
        "stance_corrected": fixed or "",
        **data,
        # AI朝刊 v2: 成績のスコアボード（機械で作る・AIの回答は使わない）
        "scoreboard": build_scoreboard(now),
    }
    # 2026-11-06〜 機械で付ける2つ（AIの回答に同じ名前があっても上書きする）
    #   issue: 第◯号（2026-10-06 の朝刊 v2 初回＝第1号。営業日の朝刊の通し番号）
    #   record: 今日の記録（日足から機械で作る1行。該当が無い日は付けない）
    entry.pop("record", None)
    entry["issue"] = issue_no(date_str, dst, prev)
    try:
        import day_record
        rec = day_record.today_record()
    except Exception as e:
        rec = None
        print(f"今日の記録を作れず（朝刊は出す）: {e}", file=sys.stderr)
    if rec:
        entry["record"] = rec
    if entry["issue"] is None:
        entry.pop("issue")

    # 既存の履歴を引き継ぐ(直近7件)
    history = []
    try:
        old = json.loads(Path(dst).read_text(encoding="utf-8"))
        history = old.get("history", [])
        if prev and prev.get("date") != date_str:
            history = [prev] + history
        history = [kyujo.mark_past(e) for e in history[:7]]     # 休場日に出してしまった予想の号に印（文は残す）
    except Exception:
        pass

    out = {"latest": entry, "history": history}
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    Path(dst).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"AI分析を出力: {date_str} 機械={machine} → AI={data['stance']} "
          f"sectors={len(data['sectors'])}")


def run_prompt_out(dst, prompt_out, inputs_out):
    """APIを呼ばず、完成したプロンプトと入力データだけを書き出す（routine 用）"""
    load_machine()
    inputs, _prev = build_inputs(dst)
    print(f"入力データ: {len(inputs)}文字")
    if len(inputs) < 300:
        print("入力データが少なすぎるため中止", file=sys.stderr)
        sys.exit(1)
    Path(inputs_out).write_text(inputs, encoding="utf-8")
    prompt = build_prompt(dst, inputs, datetime.now(JST).strftime("%Y-%m-%d"))
    Path(prompt_out).write_text(prompt, encoding="utf-8")
    print(f"プロンプトを出力: {prompt_out} ({len(prompt)}文字) / 入力データ: {inputs_out}")


def run_answer(dst, answer_path, label, inputs_path="inputs.txt"):
    """APIを呼ばず、routine が書いた回答JSONを検証して ai_analysis.json に書き出す。
    回答が不正なら理由を stderr に出して exit 2"""
    print(f"使用モデル: {label}")
    now = datetime.now(JST)
    s3, machine = load_machine()
    prev, _ = prev_analysis(dst)

    try:
        data = _extract_json(Path(answer_path).read_text(encoding="utf-8-sig"))
    except Exception as e:
        print(f"回答不正: JSONとして読めない ({answer_path}): {e}", file=sys.stderr)
        sys.exit(2)
    # 深掘り(deep)は先に単独で検査し、落ちたら deep だけ外す（本体は止めない）
    src = Path(inputs_path).read_text(encoding="utf-8") if inputs_path and Path(inputs_path).exists() else ""
    ichi = take_ichimen(data, src, now, Path(inputs_path or "inputs.txt").with_name("ichimen_ai.json"))
    if isinstance(data, dict):
        data.pop("market_closed", None)      # 機械だけが付ける印
        if kyujo.apply_closed(data, now.strftime("%Y-%m-%d"), machine, src):
            print("東証の休場日: 予想・業種・答え合わせの欄を外し、休みの知らせと海外の動きだけにした")
        check_deep(data, src)
        check_extras(data, src, dst, now.strftime("%Y-%m-%d"))
    ichi()
    err = validate(data)
    if err is not None:
        print(f"回答不正: 検証NG: {err}", file=sys.stderr)
        sys.exit(2)

    finalize(data, label, s3, machine, prev, dst, now)


def run_check(dst, answer_path, inputs_path="inputs.txt"):
    """書き出さずに検査だけする（2026-12-09〜）。routine が push の前に自分の回答を確かめる用。
    本体が落ちる（＝ingest で号ごと止まる）なら exit 2。新しい欄が外れるだけなら外れる欄と理由を出して exit 0"""
    try:
        data = _extract_json(Path(answer_path).read_text(encoding="utf-8-sig"))
    except Exception as e:
        print(f"回答不正: JSONとして読めない ({answer_path}): {e}")
        sys.exit(2)
    src = Path(inputs_path).read_text(encoding="utf-8") if inputs_path and Path(inputs_path).exists() else ""
    if not isinstance(data, dict):
        print("回答不正: dictでない")
        sys.exit(2)
    ichi = take_ichimen(data, src, datetime.now(JST))
    data.pop("market_closed", None)
    if kyujo.apply_closed(data, datetime.now(JST).strftime("%Y-%m-%d"), None, src):
        print("東証の休場日の号: 予想・業種・答え合わせの欄は無くてよい（書いても取り込みで外す）")
    if check_deep(data, src):
        print("外れる欄: deep")
    dropped = check_extras(data, src, dst, datetime.now(JST).strftime("%Y-%m-%d"))
    for k, why in {**(dropped or {}), **{f"ichimen.{k}": w for k, w in ichi().items()}}.items():
        print(f"外れる欄: {k}（{why}）")
    # --check は本体の語も厳しく見る（落ちたら 2）。ingest は既定で止めない（STRICT_BODY_WORDS）
    import copy
    hard = validate(copy.deepcopy(data), strict_body=False)
    err = hard or validate(data, strict_body=True)
    if err is not None:
        why = "このままでは朝刊が出ない" if hard else "本体の語。ingest では今は記録だけで朝刊は出るが、直してから push する"
        print(f"回答不正（{why}）: {err}")
        sys.exit(2)
    print("検査OK（本体は通る）" + ("" if dropped else "・新しい欄もすべて通る"))


def run_api(dst):
    """従来モード: API(Anthropic / Gemini)を呼んで生成する"""
    label, call = pick_provider()
    if call is None:
        print("ANTHROPIC_API_KEY も GEMINI_API_KEY も未設定", file=sys.stderr)
        sys.exit(1)
    print(f"使用モデル: {label}")

    now = datetime.now(JST)
    s3, machine = load_machine()

    inputs, prev = build_inputs(dst)
    print(f"入力データ: {len(inputs)}文字")
    if len(inputs) < 300:
        print("入力データが少なすぎるため中止", file=sys.stderr)
        sys.exit(1)
    # make_x_post.py が数字を拾えるよう入力データを残す(デバッグにも使う)
    Path("inputs.txt").write_text(inputs, encoding="utf-8")

    prompt = build_prompt(dst, inputs, now.strftime("%Y-%m-%d"))

    data = None
    err = None
    for attempt in range(3):
        try:
            cand = call(prompt)
            ichi = take_ichimen(cand, inputs, now, "ichimen_ai.json")
            if isinstance(cand, dict):
                cand.pop("market_closed", None)
                kyujo.apply_closed(cand, now.strftime("%Y-%m-%d"), machine, inputs)
                check_deep(cand, inputs)
                check_extras(cand, inputs, dst, now.strftime("%Y-%m-%d"))
            ichi()
            err = validate(cand)
            if err is None:
                data = cand
                break
            print(f"検証NG(試行{attempt + 1}): {err}", file=sys.stderr)
        except Exception as e:
            err = str(e)
            print(f"生成失敗(試行{attempt + 1}): {e}", file=sys.stderr)
    if data is None:
        print(f"AI分析の生成に失敗: {err}", file=sys.stderr)
        sys.exit(1)

    finalize(data, label, s3, machine, prev, dst, now)


def main():
    import argparse
    ap = argparse.ArgumentParser(description="AI朝刊ジェネレーター")
    ap.add_argument("dst", nargs="?", default="docs/ai_analysis.json")
    ap.add_argument("--prompt-out", help="APIを呼ばず、完成したプロンプトをこのファイルに書いて終了")
    ap.add_argument("--inputs-out", default="inputs.txt", help="--prompt-out 時の入力データの出力先")
    ap.add_argument("--inputs", default="inputs.txt", help="--answer 時に deep の数字を突き合わせる入力データ")
    ap.add_argument("--answer", help="APIを呼ばず、このAI回答JSONを検証して書き出す")
    ap.add_argument("--model-label", default="", help=f"--answer 時の model 表記(既定: {ROUTINE_LABEL})")
    ap.add_argument("--check", help="書き出さずに、このAI回答JSONを検査だけする（routine の push 前の確かめ用）")
    a = ap.parse_args()

    if a.prompt_out and a.answer:
        ap.error("--prompt-out と --answer は同時に指定できません")
    if a.check:
        run_check(a.dst, a.check, a.inputs)
    elif a.prompt_out:
        run_prompt_out(a.dst, a.prompt_out, a.inputs_out)
    elif a.answer:
        run_answer(a.dst, a.answer, a.model_label.strip() or ROUTINE_LABEL, a.inputs)
    else:
        run_api(a.dst)


if __name__ == "__main__":
    main()
