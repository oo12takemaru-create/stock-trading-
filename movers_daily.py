# -*- coding: utf-8 -*-
"""全銘柄の日足 → prices.json / ±5%動いた銘柄に「その日あったこと」→ movers.json

企画書: kaburadar\\企画書_100万PV_銘柄エンジン3本_2026-10-03.md（§2エンジン③・§4の契約）

■ 出力
  docs/prices.json                 全銘柄の終値・騰落・52週・25日線・出来高倍率・売買代金
  docs/prices_ma.json              全銘柄の50日線・200日線からの離れ・60日騰落・20日高値・平均出来高・業種内の位置
                                   （2026-12-17。sh5＝直近5営業日のストップ高は同じジョブの stophigh.py が後から書き足す）
  docs/movers.json                 当日 ±5% 以上（売買代金1億円未満は除外）
  docs/movers_hist/YYYY-MM-DD.json 同じものを日付別に。**消さない**（銘柄ページの「大きく動いた日」用）
  docs/movers_hist/index.json      日付の一覧（静的サイトはディレクトリを列挙できないため）

■ ユニバース
  tenbagger_universe.csv ＋ JPX公式の上場銘柄一覧（月次 xlsx）で抜けている分を補う（load_jpx）。

■ facts の約束
  k は tdnet / karauri / shinyo / sector / volume / regime の6種だけ。
  文は数字から機械的に作る事実文のみ。「材料視」「失望売り」「理由は〜」のような推定・評価は書かない。

■ tdnet は後付け
  docs/tdnet_list.json（エンジン②が作る）が無ければスキップする。
  毎回、直近の movers_hist のうち tdnet を照合できていない日を見直し、
  一覧が届いていれば後から付ける（tdnet_checked で管理）。

■ yfinance の負荷
  チャンク200銘柄・間に2秒。失敗チャンクは1回だけ再試行。
  それでも欠けた銘柄は前回の prices.json の値を残して stale:true を付ける。
"""
import csv
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
UNIVERSE = ROOT / "tenbagger_universe.csv"
PRICES = DOCS / "prices.json"
MOVERS = DOCS / "movers.json"
HIST = DOCS / "movers_hist"

CHUNK = 200
WAIT = 2.0
THRESHOLD = 5.0        # ±5%
MIN_VALUE = 100.0      # 売買代金(百万円)。1億円未満は除外
TDNET_LOOKBACK = 14    # tdnet を後付けしに行く日数（暦日。TDnet一覧は直近10営業日ぶん）
KS = ("tdnet", "karauri", "shinyo", "sector", "volume", "regime")
REGIME_JP = {"BULLISH": "強気", "NEUTRAL": "中立", "BEARISH": "弱気", "PANIC": "パニック"}


def log(*a):
    print(*a, flush=True)


def rd(x, n=1):
    if x is None:
        return None
    try:
        if pd.isna(x):
            return None
    except Exception:
        pass
    return round(float(x), n)


def load_json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


def signed(x, unit="%", n=1):
    """+1.2% / −0.4%（マイナスは全角ダッシュでなく数学のマイナス記号で統一）"""
    s = f"{abs(x):.{n}f}{unit}"
    return ("+" if x > 0 else "−" if x < 0 else "±") + s


# ─────────────────────────────────────────────
#  1. ユニバース
# ─────────────────────────────────────────────
JPX_LIST = "https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xlsx"


def load_jpx():
    """JPX公式の上場銘柄一覧（月次）。プライム/スタンダード/グロースの内国・外国株式。

    tenbagger_universe.csv は 2026-08-03 から更新されておらず、それ以降の新規上場
    （604A ビーエイブル等）が抜けていた。株探の値上がり率上位との突合で発覚（2026-10-03）。
    CSV は tenbagger_rank.py の入力なので触らず、こちらで毎回補う。取れなければ CSV だけで続行。
    """
    try:
        import io
        import urllib.request
        req = urllib.request.Request(JPX_LIST, headers={"User-Agent": "kaburadar.jp movers_daily"})
        raw = urllib.request.urlopen(req, timeout=60).read()
        df = pd.read_excel(io.BytesIO(raw), dtype=str)
        df = df[df["市場・商品区分"].str.contains("プライム|スタンダード|グロース", na=False)]
        out = []
        for _, r in df.iterrows():
            c = str(r["コード"]).strip()
            out.append({"t": f"{c}.T", "c": c, "n": str(r["銘柄名"]).strip(),
                        "s": str(r["33業種区分"]).strip()})
        log(f"JPX一覧: {len(out)}銘柄（{df['日付'].iloc[0]}版）")
        return out
    except Exception as e:
        log(f"JPX一覧の取得に失敗（CSVだけで続行）: {e}")
        return []


JPX_NEW = "https://www.jpx.co.jp/listing/stocks/new/index.html"


def load_jpx_new():
    """JPXの新規上場ページ。月次一覧（load_jpx）に載るまでの約1か月の穴を埋める。

    646A クラサスケミカル（9/29上場）が売買代金100億円で−8.6%動いたのに漏れていた（2026-10-03 突合）。
    業種はこのページに無いので空（sector の事実は付かない）。上場日が今日より後の行は入れない。
    """
    import re
    import urllib.request
    try:
        req = urllib.request.Request(JPX_NEW, headers={"User-Agent": "kaburadar.jp movers_daily"})
        h = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
    except Exception as e:
        log(f"JPX新規上場ページの取得に失敗（スキップ）: {e}")
        return []
    today = datetime.now(JST).date()
    out = []
    for m in re.finditer(r'<span id="([0-9][0-9A-Z]{3})"></span>', h):
        before = h[max(0, m.start() - 3000):m.start()]
        ds = re.findall(r"(\d{4})/(\d{2})/(\d{2})<br", before)
        nm = re.findall(r'issuename-word-break"[^>]*>\s*(?:<a[^>]*>)?([^<]+)', before)
        if not ds or not nm:
            continue
        y, mo, d = map(int, ds[-1])
        if date(y, mo, d) > today:
            continue
        c = m.group(1)
        out.append({"t": f"{c}.T", "c": c, "n": nm[-1].replace("（株）", "").strip(), "s": ""})
    log(f"JPX新規上場: {len(out)}銘柄（上場済み）")
    return out


def load_universe():
    rows = []
    with open(UNIVERSE, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r.get("ticker") and r.get("code"):
                rows.append({"t": r["ticker"].strip(), "c": r["code"].strip(),
                             "n": (r.get("name") or "").strip(),
                             "s": (r.get("sector33") or "").strip()})
    have = {r["c"] for r in rows}
    add = []
    for r in load_jpx() + load_jpx_new():
        if r["c"] not in have:
            have.add(r["c"])
            add.append(r)
    if add:
        log(f"JPX一覧で補った銘柄: {len(add)}（例 {', '.join(r['c'] for r in add[:5])}）")
    return rows + add


# ─────────────────────────────────────────────
#  2. 日足の取得
# ─────────────────────────────────────────────
def fetch_chunk(tickers):
    df = yf.download(tickers, period="1y", interval="1d", progress=False,
                     auto_adjust=False, group_by="ticker", threads=True)
    out = {}
    if df is None or df.empty:
        return out
    for t in tickers:
        try:
            sub = df[t] if isinstance(df.columns, pd.MultiIndex) else df
            sub = sub.dropna(subset=["Close"])
            if len(sub) >= 2:
                out[t] = sub
        except Exception:
            continue
    return out


def fetch_all(tickers):
    data, failed = {}, []
    chunks = [tickers[i:i + CHUNK] for i in range(0, len(tickers), CHUNK)]
    for i, ch in enumerate(chunks, 1):
        try:
            got = fetch_chunk(ch)
        except Exception as e:
            log(f"  チャンク{i}/{len(chunks)} 失敗: {e}")
            got = {}
        data.update(got)
        miss = [t for t in ch if t not in got]
        log(f"  チャンク{i}/{len(chunks)}: {len(got)}/{len(ch)}")
        if len(got) == 0:
            failed.append(ch)          # チャンクごと落ちた
        elif miss:
            failed.append(miss)        # 一部だけ欠けた
        time.sleep(WAIT)
    # 1回だけ再試行
    retry = [t for ch in failed for t in ch]
    if retry:
        # 欠けの多くは YFRateLimitError。すぐ叩き直しても同じなので少し空ける
        log(f"  再試行: {len(retry)}銘柄（30秒待ってから）")
        time.sleep(30)
        for i in range(0, len(retry), CHUNK):
            ch = retry[i:i + CHUNK]
            try:
                data.update(fetch_chunk(ch))
            except Exception as e:
                log(f"  再試行チャンク失敗: {e}")
            time.sleep(WAIT)
    return data


def metrics(sub):
    close = sub["Close"].astype(float)
    vol = sub["Volume"].astype(float).fillna(0)
    high = sub["High"].astype(float) if "High" in sub else close
    p = float(close.iloc[-1])

    def chg(back):
        if len(close) > back:
            b = float(close.iloc[-(back + 1)])
            return (p / b - 1) * 100 if b > 0 else None
        return None

    v20 = vol.iloc[-21:-1]
    v20 = v20[v20 > 0]
    vr = float(vol.iloc[-1]) / float(v20.mean()) if len(v20) >= 5 and v20.mean() > 0 else None
    hi = float(high.iloc[-250:].max())
    hi52 = (p / hi - 1) * 100 if hi > 0 else None
    g25 = (p / float(close.iloc[-25:].mean()) - 1) * 100 if len(close) >= 25 else None
    return {
        "p": rd(p, 1), "c": rd(chg(1), 2), "c5": rd(chg(5), 1), "c20": rd(chg(20), 1),
        "hi52": rd(hi52, 1), "g25": rd(g25, 1), "vr": rd(vr, 1),
        "v": rd(p * float(vol.iloc[-1]) / 1e6, 0),
    }


# ─────────────────────────────────────────────
#  移動平均線まわり（2026-12-17・docs/prices_ma.json）
#  銘柄ページの「注文の前の点検表」と「見つける」用。prices.json の既存キーは変えない。
#  prices.json に足すと +30% を超えるので別ファイルにした（大きさは PR に記録）。
# ─────────────────────────────────────────────
PRICES_MA = DOCS / "prices_ma.json"
MA_GAP_LO = -90.0      # g50・g200 がこれより下は Yahoo の分割の取り込み漏れ等とみなして出さない
MA_GAP_HI = 2000.0     # 上側は急騰株の本物の値を消さないよう、明らかな壊れ値（+2000%超）だけ落とす（2026-12-17 統括の判断）
RK_MIN = 10            # rk25: 同じ業種（東証33業種）の新しい値がこれ未満なら出さない


def metrics_ma(sub):
    """1銘柄の日足 → 移動平均線まわりの値（キーの定義は PR と prices_ma.json の def に書く）。
    値の検査に通らないものは None。終値が 0 以下・数でないときは空（全部 None 扱い）"""
    import px_sanity as S
    close = sub["Close"].astype(float)
    vol = sub["Volume"].astype(float).fillna(0)
    high = sub["High"].astype(float) if "High" in sub else close
    p = float(close.iloc[-1])
    if not (p > 0):
        return {}, "nonpos"
    # 終値の並びの検査（px_sanity と同じ規則: 0以下・1日2.5倍の飛び・桁違い）。
    # 引っかかった銘柄は長い期間の値（g50・g200・r60）を出さない（分割の取り込み漏れで 200日線が壊れるため）
    pts = [(ts.date(), float(c)) for ts, c in close.iloc[-250:].items()]
    bad = bool(S.problems(pts))

    def gap(n):
        if len(close) < n:
            return None
        m = float(close.iloc[-n:].mean())
        return (p / m - 1) * 100 if m > 0 else None

    g50 = None if bad else gap(50)
    g200 = None if bad else gap(200)
    why = "sanity" if bad else None
    if g50 is not None and not (MA_GAP_LO <= g50 <= MA_GAP_HI):
        g50, why = None, "g50"
    if g200 is not None and not (MA_GAP_LO <= g200 <= MA_GAP_HI):
        g200, why = None, "g200"
    r60 = None
    if not bad and len(close) > 60:
        b = float(close.iloc[-61])
        r60 = (p / b - 1) * 100 if b > 0 else None
    # 直近20営業日の高値は「今日を含まない」（今日の終値が抜いたかを見るため。hi52 は今日を含む）
    hi20 = b20 = None
    if len(high) >= 21:
        h20 = float(high.iloc[-21:-1].max())
        if h20 > 0:
            hi20 = (p / h20 - 1) * 100
            b20 = 1 if p > h20 else 0
    # 20営業日の平均出来高（株数）。vr の分母と同じ（今日を含まない直近20本・出来高0の日を除く・5本以上）
    v20 = vol.iloc[-21:-1]
    v20 = v20[v20 > 0]
    av20 = float(v20.mean()) if len(v20) >= 5 else None
    return {
        "g50": rd(g50, 1), "g200": rd(g200, 1), "r60": rd(r60, 1),
        "hi20": rd(hi20, 1), "b20": b20, "av20": None if av20 is None else int(round(av20)),
    }, why


def add_rank25(ma, items, meta):
    """rk25: 同じ東証33業種の中での g25 の位置（下から何%・0〜100の整数）。
    新しい値（stale でない）で g25 がある銘柄だけで比べる。業種が空・10銘柄未満の業種は None"""
    by_sec = defaultdict(list)
    for c, it in items.items():
        if it.get("stale") or it.get("g25") is None or c not in ma:
            continue
        s = (meta.get(c) or {}).get("s") or ""
        if s and s != "-":
            by_sec[s].append((it["g25"], c))
    for s, rows in by_sec.items():
        if len(rows) < RK_MIN:
            continue
        vals = sorted(v for v, _ in rows)
        n = len(vals)
        import bisect
        for v, c in rows:
            lo = bisect.bisect_left(vals, v)
            hi = bisect.bisect_right(vals, v)
            # 同じ値は真ん中の順位。いちばん下=0・いちばん上=100
            ma[c]["rk25"] = int(round(((lo + hi - 1) / 2) / (n - 1) * 100))
    for c in ma:
        ma[c].setdefault("rk25", None)


# ─────────────────────────────────────────────
#  発行済株式数 sh（2026-12-18・docs/prices_ma.json）
#  「AIに聞く」で大口の空売り残高が平均出来高の何日分かを出すための材料。
#  出どころ: tenbagger_shares.csv（yfinance の sharesOutstanding＝発行済から自己株を除いた数）。
#    2026-08-03 に全銘柄ぶんを一度取り、その後は新しく上場した銘柄だけ追記（tenbagger_universe_refresh.py）。
#    **取り直していないので、それより後の株式分割・増資・自社株買いは入っていない**。
#  そこで会社の開示から出した2つの値と照らし、どちらとも 30% より離れていたら null にする:
#    ① 有報（docs/yuho/latest.json）の 親会社株主に帰属する当期純利益 ÷ 1株当たり当期純利益（＝期中平均の発行済−自己株）
#       または 純資産 ÷ 1株当たり純資産。有報の提出日より後の分割は docs/splits.json の比率を掛ける（cost_dist.py と同じ）
#    ② 大口の空売りの報告（docs/karauri_state.json）の 残高株数 ÷ 割合（＝JPX が割合の分母にした発行済株式総数）
#  照らす相手がどちらも無い銘柄も null（確かめていない値は出さない）。
# ─────────────────────────────────────────────
SHARES_CSV = ROOT / "tenbagger_shares.csv"
SH_TOL = 0.30          # 照らした値とこれより離れていたら null（分割は 1:2 以上なので必ず外れる）


def shares_refs(code, yuho, splits, karauri_imp, asof):
    """照らす相手の株数の並び（有報から最大2つ・空売りの報告から1つ）"""
    import math
    refs = []
    y = yuho.get(code) or {}
    fy = (y.get("fy") or [{}])[-1]
    try:
        if fy.get("eps") and abs(fy["eps"]) >= 0.01 and fy.get("ni") and fy["ni"] / fy["eps"] > 0:
            refs.append(fy["ni"] / fy["eps"])
        if fy.get("bps") and fy["bps"] > 0 and fy.get("na") and fy["na"] > 0:
            refs.append(fy["na"] / fy["bps"])
    except (TypeError, ZeroDivisionError):
        pass
    if refs:
        sub = y.get("sub") or "0000"
        mul = math.prod(r for ex, r in splits.get(code, []) if sub < ex <= asof)
        refs = [x * mul for x in refs]
    if karauri_imp.get(code):
        refs.append(karauri_imp[code])
    return refs


def check_shares(v, refs, tol=SH_TOL):
    """(sh か None, 外した理由か None)。refs のどれか1つと tol 以内なら採る"""
    if not v or v != v or v <= 0:
        return None, "csvに無い"
    if not refs:
        return None, "照らす相手なし"
    if any(abs(v / r - 1) <= tol for r in refs if r and r > 0):
        return int(round(v)), None
    return None, "開示と食い違い"


def load_shares_checked(codes, asof, root=ROOT):
    """{code: sh か None} と外した理由の件数"""
    import statistics
    csv_sh = {}
    try:
        with open(root / "tenbagger_shares.csv", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                try:
                    csv_sh[(r.get("ticker") or "").replace(".T", "")] = float(r.get("shares") or "nan")
                except ValueError:
                    continue
    except OSError:
        pass
    yuho = (load_json(root / "docs" / "yuho" / "latest.json", {}) or {}).get("codes") or {}
    splits = defaultdict(list)
    for c, lst in ((load_json(root / "docs" / "splits.json", {}) or {}).get("by_code") or {}).items():
        for s in lst or []:
            try:
                r = float(s.get("ratio") or 0)
            except (TypeError, ValueError):
                continue
            if s.get("ex") and r > 0:
                splits[c].append((s["ex"], r))
    imp = defaultdict(list)
    for p in ((load_json(root / "docs" / "karauri_state.json", {}) or {}).get("positions") or {}).values():
        try:
            if p.get("c") and p.get("sh") and (p.get("r") or 0) >= 0.005:   # 0.5%未満（解消）は割合が粗いので使わない
                imp[p["c"]].append(p["sh"] / p["r"])
        except (TypeError, ZeroDivisionError):
            continue
    karauri_imp = {c: statistics.median(v) for c, v in imp.items()}
    out, why = {}, Counter()
    for c in codes:
        sh, w = check_shares(csv_sh.get(c), shares_refs(c, yuho, splits, karauri_imp, asof))
        out[c] = sh
        if w:
            why[w] += 1
    return out, why


MA_DEF = {
    "g50": "終値の50日移動平均線からの離れ（%）。今日を含む直近50営業日の終値の単純平均。日数が足りない・−90%未満・+2000%超は null",
    "g200": "終値の200日移動平均線からの離れ（%）。今日を含む直近200営業日。日数が足りない・−90%未満・+2000%超は null",
    "r60": "60営業日前の終値からの騰落（%）。20営業日は prices.json の c20",
    "hi20": "今日を含まない直近20営業日の高値（日中の高値）からの離れ（%）。プラスなら今日の終値がその高値を抜いた",
    "b20": "今日の終値が、今日を含まない直近20営業日の高値を抜いたら 1、抜いていなければ 0",
    "av20": "今日を含まない直近20営業日の平均出来高（株数・出来高0の日を除く・5日以上）。prices.json の vr の分母と同じ",
    "rk25": "同じ東証33業種の中での g25（25日線からの離れ）の位置。下から何%（0〜100）。10銘柄未満の業種は null",
    "sh5": "直近5営業日（今日を含む）のストップ高。2=終値ストップ高あり・1=一時ストップ高だけ。無い銘柄はキーなし（stophigh.py が書く。sh5_asof が無ければ未判定）",
    "sh": "発行済株式数（株）。自己株式を含まない（発行済株式総数−自己株式）。出どころは yfinance の sharesOutstanding を"
          "2026-08-03（以後に上場した銘柄はユニバースに入った週）に取った tenbagger_shares.csv で、取得後の分割・増資・自社株買いは"
          "入っていない。有報の 純利益÷EPS・純資産÷BPS（有報より後の分割は splits.json で調整）か、大口空売りの報告の"
          "残高株数÷割合のどれとも30%より離れていたら null。照らす相手が無い銘柄も null（理由の件数は sh_null）",
    "stale": "その日に取れず前回の値を残した銘柄",
    "null": "値の検査（終値の並びの飛び・g50・g200 が −90%未満か +2000%超）に通らなかった・日数が足りない",
}


# ─────────────────────────────────────────────
#  3. facts の材料
# ─────────────────────────────────────────────
def load_tdnet():
    """docs/tdnet_list.json を {code: [{d,time,t,u}]} に。無ければ None（＝照合できない）。

    ②の形式が確定する前なので、次のどれでも読めるようにしておく:
      {"days":[{"d":"YYYY-MM-DD","items":[{code,name,time,title,pdf_url}]}]}
      {"items":[{date|d, code|c, time, title|t, pdf_url|u}]}
      [ {...同上...} ]
    """
    raw = load_json(DOCS / "tdnet_list.json")
    if raw is None:
        return None
    rows = []

    def take(it, d=None):
        c = str(it.get("code") or it.get("c") or "").strip()
        if len(c) == 5 and c.endswith("0"):   # TDnetの5桁コード（末尾0）→4桁
            c = c[:4]
        t = it.get("title") or it.get("t") or ""
        dd = it.get("date") or it.get("d") or d or ""
        if c and t and dd:
            rows.append((c, {"d": str(dd)[:10], "time": it.get("time") or "",
                             "t": t, "u": it.get("pdf_url") or it.get("u") or it.get("pdf") or ""}))

    if isinstance(raw, dict) and isinstance(raw.get("days"), list):
        for day in raw["days"]:
            for it in day.get("items") or []:
                take(it, day.get("d") or day.get("date"))
    else:
        items = raw.get("items") if isinstance(raw, dict) else raw
        for it in items or []:
            if isinstance(it, dict):
                take(it)
    idx = defaultdict(list)
    for c, r in rows:
        idx[c].append(r)
    dates = sorted({r["d"] for _, r in rows})
    return {"idx": idx, "dates": set(dates)}


def tdnet_facts(td, code, d_prev, d_today):
    out = []
    for r in td["idx"].get(code, []):
        if r["d"] in (d_prev, d_today):
            out.append(r)
    out.sort(key=lambda r: (r["d"], r["time"]))
    facts = []
    for r in out[:6]:
        f = {"k": "tdnet", "d": r["d"], "t": r["t"], "u": r["u"]}
        if r["time"]:
            f["tm"] = r["time"]
        facts.append(f)
    return facts


def tdnet_covers(td, d_prev, d_today):
    return td is not None and d_prev in td["dates"] and d_today in td["dates"]


def load_karauri():
    raw = load_json(DOCS / "karauri.json", {}) or {}
    rep = raw.get("report_date") or ""
    m = {}
    for s in raw.get("stocks") or []:
        m[str(s.get("c"))] = s
    return m, rep


def karauri_fact(k, rep, code):
    s = k.get(code)
    if not s:
        return None
    total = s.get("total")
    d1 = s.get("d1")
    if total is None:
        return None
    t = f"大口空売り残高の合計は{total:.2f}%（{s.get('cnt', 0)}社・JPX公表 {rep}）"
    if d1:
        # d1 は「この日に公表された報告の、各機関の前回の報告からの変化」の合計（karauri_fetch.py）。
        # 前日の合計との差ではないので「前回の報告から」と書く（2026-12-02・旧「前回公表から」）
        t += f"、前回の報告から{signed(d1, 'pt', 2)}"
    return {"k": "karauri", "t": t}


def load_shinyo():
    raw = load_json(DOCS / "shinyo_meigara.json", {}) or {}
    return {str(i.get("c")): i for i in raw.get("items") or []}, raw.get("asof") or ""


# 信用倍率がこれを超える（売り残がごく少ない）銘柄は倍率の数字を出さない（サイト全体の決まり・統括 2026-11-05。
# gen_stocks.py の RATIO_CAP・karte_ai_prep.py の RATIO_CAP と同じ）。売り残0は今までどおり倍率を書かない
RATIO_CAP = 100.0
RATIO_CAP_TXT = "信用倍率100倍超（売り残がごく少ない）"


def ratio_tail(b, s):
    """事実文の末尾に付ける信用倍率（・から始まる）。売り残0は空・100倍超は数字を出さない"""
    if not s or s <= 0:
        return ""
    r = b / s
    return f"・{RATIO_CAP_TXT}" if r > RATIO_CAP else f"・信用倍率{r:.1f}倍"


def shinyo_fact(sh, asof, code):
    """信用残の事実文。shinyo_meigara.json の bd/sd は「5営業日前比」（直近5申込日の前日比の和・shinmei_fetch.py）。
    ★2026-12-02★ 前は「前週比」と書いていた（日次の公表に移った 9/25 以降は前週比ではない）。asof は申込日"""
    i = sh.get(code)
    if not i:
        return None
    parts = []
    for key, dkey, label in (("b", "bd", "信用買い残"), ("s", "sd", "信用売り残")):
        cur, d = i.get(key), i.get(dkey)
        if cur is None or d is None:
            continue
        prev = cur - d
        if prev > 0:
            parts.append(f"{label}は5営業日前比{signed(d / prev * 100, '%', 0)}")
    if not parts:
        return None
    b, s = i.get("b") or 0, i.get("s") or 0
    tail = f"（{asof}申込分" + ratio_tail(b, s) + "）"
    return {"k": "shinyo", "t": "、".join(parts) + tail}


DAILY_SINCE = "2026-09-25"     # JPX の銘柄別信用残が日次になった最初の申込日（shinmei_fetch.py）
_OLD_SHINYO = re.compile(r"^(?P<body>.*?)（(?P<asof>\d{4}-\d{2}-\d{2})時点(?:・信用倍率(?P<r>[\d.]+)倍)?）$")


def relabel_fact(f):
    """過去の movers_hist に残る文を今の書き方に直す（2026-12-02・一度直せば以後は何もしない＝何度走らせても同じ）。
      信用残: 「前週比」→「5営業日前比」・「◯時点」→「◯申込分」・100倍超の倍率は数字を出さない
      空売り: 「前回公表から」→「前回の報告から」
    いま残っている movers_hist（10/2〜）は全部日次の信用残（shinyo_meigara.json の5営業日前比）で作っている。
    念のため申込日が DAILY_SINCE より前（週次の頃）の文は直さない。戻り値は直したか"""
    t = f.get("t") or ""
    if f.get("k") == "karauri" and "、前回公表から" in t:
        f["t"] = t.replace("、前回公表から", "、前回の報告から")
        return True
    if f.get("k") != "shinyo":
        return False
    m = _OLD_SHINYO.match(t)
    if not m or "前週比" not in m.group("body") or m.group("asof") < DAILY_SINCE:
        return False         # 週次の頃（9/18 申込分まで）の文は本当に前週比なので触らない
    body = m.group("body").replace("は前週比", "は5営業日前比")
    r = m.group("r")
    tail = ""
    if r is not None:
        tail = f"・{RATIO_CAP_TXT}" if float(r) > RATIO_CAP else f"・信用倍率{r}倍"
    f["t"] = f"{body}（{m.group('asof')}申込分{tail}）"
    return True


def relabel_hist():
    """docs/movers_hist/*.json と docs/movers.json の古い書き方を直す。直したファイルだけ書く。戻り値は直したファイルの数"""
    n = 0
    for p in sorted(HIST.glob("????-??-??.json")) + [MOVERS]:
        mv = load_json(p)
        if not mv:
            continue
        hit = False
        for side in ("up", "down"):
            for r in mv.get(side) or []:
                for f in r.get("facts") or []:
                    hit = relabel_fact(f) or hit
        if hit:
            write_json(p, mv)
            n += 1
    return n


def load_regime():
    r = load_json(DOCS / "radar.json", {}) or {}
    reg = r.get("regime")
    if reg not in REGIME_JP:
        return None
    return {"k": "regime", "t": f"この日の地合い判定は{REGIME_JP[reg]}（{reg}・{(r.get('updated') or '')[:10]}）"}


# ─────────────────────────────────────────────
#  4. 本体
# ─────────────────────────────────────────────
def main():
    t0 = time.time()
    uni = load_universe()
    tickers = [u["t"] for u in uni]
    log(f"ユニバース: {len(tickers)}銘柄")

    data = fetch_all(tickers)
    t_fetch = time.time() - t0
    log(f"取得: {len(data)}/{len(tickers)}銘柄  {t_fetch:.0f}秒")
    dump_ohlc(uni, data)
    dump_close_1y(uni, data)

    # 取引日 = 最終行の日付の最頻値。そこに届いていない銘柄は当日の足が無い（停止・取得漏れ）
    last_dates = Counter(sub.index[-1].date() for sub in data.values())
    if not last_dates:
        log("::error::1銘柄も取れなかった。前回の prices.json を残して終了")
        sys.exit(1)
    trade_date = last_dates.most_common(1)[0][0]
    # 前営業日 = 当日足を持つ銘柄の1本前の日付の最頻値
    prev_dates = Counter(sub.index[-2].date() for sub in data.values()
                         if sub.index[-1].date() == trade_date and len(sub) >= 2)
    d_prev = prev_dates.most_common(1)[0][0].isoformat() if prev_dates else ""
    d_today = trade_date.isoformat()
    log(f"取引日: {d_today}（前営業日 {d_prev}）")

    # ★2026-10-24★ 前回より古い取引日では書かない。10/24 00:24 JST の遅れた予備の回で、Yahoo の日足の
    # 最終行が 10/22 になっており（10/23 の足が一時的に消えていた）、10/23 の prices.json / movers.json を
    # 10/22 の値で上書きしていた（翌朝のサイト再生成に 10/22 の株価が出た）
    old_td = (load_json(PRICES, {}) or {}).get("trade_date") or ""
    if old_td and d_today < old_td:
        log(f"::warning::取得した取引日 {d_today} が前回の prices.json（{old_td}）より古い。書き出さずに終了")
        sys.exit(0)

    old = (load_json(PRICES, {}) or {}).get("items") or {}
    old_ma = (load_json(PRICES_MA, {}) or {}).get("items") or {}
    items, stale, missing = {}, 0, 0
    ma, ma_null = {}, Counter()
    for u in uni:
        sub = data.get(u["t"])
        if sub is not None and sub.index[-1].date() == trade_date:
            try:
                items[u["c"]] = metrics(sub)
            except Exception as e:
                log(f"  {u['c']} 計算失敗: {e}")
            else:
                # 移動平均線まわり（失敗しても prices.json は止めない）
                try:
                    m_, why = metrics_ma(sub)
                    ma[u["c"]] = m_
                    if why:
                        ma_null[why] += 1
                except Exception as e:
                    ma_null["error"] += 1
                    log(f"  {u['c']} 移動平均の計算失敗: {e}")
                continue
        if u["c"] in old_ma:
            o = dict(old_ma[u["c"]])
            o["stale"] = True
            o.pop("sh5", None)
            ma[u["c"]] = o
        if u["c"] in old:
            o = dict(old[u["c"]])
            o["stale"] = True
            items[u["c"]] = o
            stale += 1
        else:
            missing += 1
    fresh = len(items) - stale
    log(f"prices: {len(items)}件（新しい値 {fresh} / 前回値 stale {stale} / 欠損 {missing}）")

    if fresh < len(tickers) * 0.5:
        log("::error::新しい値が半分に届かない。取得側の障害とみなし、書き出さずに終了")
        sys.exit(1)

    now = datetime.now(JST).isoformat(timespec="seconds")
    write_json(PRICES, {"updated": now, "trade_date": d_today, "count": len(items),
                        "fresh": fresh, "stale": stale, "missing": missing,
                        "items": items})

    # ── 移動平均線まわり（docs/prices_ma.json）。失敗しても prices / movers は止めない ──
    try:
        add_rank25(ma, items, {u["c"]: u for u in uni})
        # 発行済株式数 sh（2026-12-18）。読めなくても他のキーは書く
        sh_null = {}
        try:
            shm, sh_why = load_shares_checked(list(ma), d_today)
            for c in ma:
                ma[c]["sh"] = shm.get(c)
            sh_null = dict(sh_why)
            log(f"prices_ma sh: {sum(v is not None for v in shm.values())}件（null の理由 {sh_null}）")
        except Exception as e:
            log(f"::warning::発行済株式数 sh を付けられなかった（他のキーは書く）: {e}")
        write_json(PRICES_MA, {"updated": now, "trade_date": d_today, "count": len(ma),
                               "src": "prices.json と同じ日足（yfinance・分割調整済みの Close）",
                               "null": dict(ma_null), "sh_null": sh_null, "def": MA_DEF, "items": ma})
        log(f"prices_ma: {len(ma)}件（値の検査で外した {dict(ma_null)}）")
    except Exception as e:
        log(f"::warning::prices_ma.json を書けなかった（prices / movers は公開する）: {e}")

    # ── movers ──
    meta = {u["c"]: u for u in uni}
    sec_sum = defaultdict(list)
    for c, it in items.items():
        if not it.get("stale") and it.get("c") is not None and meta[c]["s"]:
            sec_sum[meta[c]["s"]].append(it["c"])
    sec_avg = {s: (sum(v) / len(v), len(v)) for s, v in sec_sum.items() if v}

    td = load_tdnet()
    td_ok = tdnet_covers(td, d_prev, d_today)
    kr, kr_rep = load_karauri()
    sh, sh_asof = load_shinyo()
    regime = load_regime()

    up, down = [], []
    for c, it in items.items():
        if it.get("stale") or it.get("c") is None:
            continue
        if abs(it["c"]) < THRESHOLD or (it.get("v") or 0) < MIN_VALUE:
            continue
        m = meta[c]
        facts = []
        if td_ok:
            facts += tdnet_facts(td, c, d_prev, d_today)
        f = karauri_fact(kr, kr_rep, c)
        if f:
            facts.append(f)
        f = shinyo_fact(sh, sh_asof, c)
        if f:
            facts.append(f)
        if m["s"] in sec_avg:
            avg, n = sec_avg[m["s"]]
            facts.append({"k": "sector", "t": f"同業種（{m['s']}・{n}銘柄）の平均は{signed(avg, '%', 1)}"})
        if it.get("vr") is not None:
            facts.append({"k": "volume", "t": f"出来高は20日平均の{it['vr']:.1f}倍"})
        if regime:
            facts.append(dict(regime))
        row = {"c": c, "n": m["n"], "s": m["s"], "chg": rd(it["c"], 1), "vr": it.get("vr"),
               "p": it["p"], "v": it.get("v"), "facts": facts}
        (up if it["c"] > 0 else down).append(row)
    up.sort(key=lambda r: -r["chg"])
    down.sort(key=lambda r: r["chg"])

    mv = {"updated": now, "trade_date": d_today, "prev_date": d_prev, "threshold": THRESHOLD,
          "min_value": MIN_VALUE, "tdnet_checked": td_ok,
          "count": {"up": len(up), "down": len(down)}, "up": up, "down": down}
    write_json(MOVERS, mv)
    write_json(HIST / f"{d_today}.json", mv)
    log(f"movers: 急騰 {len(up)} / 急落 {len(down)}  tdnet照合={'あり' if td_ok else 'なし（後付け）'}")

    # ── 過去日に tdnet を後付け ──
    refilled = backfill_tdnet(td, trade_date)
    if refilled:
        log(f"tdnet 後付け: {', '.join(refilled)}")

    # ── 過去の文の書き方を直す（2026-12-02「前週比」→「5営業日前比」ほか。直す所が無くなれば何もしない）──
    try:
        fixed = relabel_hist()
        if fixed:
            log(f"過去の文の書き方を直した: {fixed}ファイル")
    except Exception as e:      # 直せなくても今日の movers は止めない
        log(f"::warning::過去の文の書き方を直せなかった: {e}")

    # ── 日付一覧 ──
    dates = sorted((p.stem for p in HIST.glob("????-??-??.json")), reverse=True)
    write_json(HIST / "index.json", {"updated": now, "dates": dates})

    log(f"所要時間: {time.time() - t0:.0f}秒（取得 {t_fetch:.0f}秒）")


OHLC_CACHE = ROOT / ".cache" / "ohlc_recent.pkl"
OHLC_KEEP = 30


def dump_ohlc(uni, data):
    """直近30本の日足を同じジョブの stophigh.py に渡す（同じ銘柄を Yahoo からもう一度取らないため）。
    コミットしない（.gitignore）。失敗しても prices / movers は止めない"""
    try:
        import pickle
        OHLC_CACHE.parent.mkdir(exist_ok=True)
        keep = {}
        for t, sub in data.items():
            cols = [c for c in ("Open", "High", "Low", "Close", "Adj Close", "Volume") if c in sub]
            keep[t] = sub[cols].iloc[-OHLC_KEEP:].copy()
        tmp = OHLC_CACHE.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            pickle.dump({"saved": datetime.now(JST).isoformat(timespec="seconds"), "uni": uni, "data": keep}, f)
        tmp.replace(OHLC_CACHE)
    except Exception as e:
        log(f"日足のキャッシュを書けなかった（stophigh.py は自分で取る）: {e}")


CLOSE_CACHE = ROOT / ".cache" / "close_1y.pkl"


def dump_close_1y(uni, data):
    """1年分の終値（分割調整済みの Close）だけを同じジョブの myboard_px.py に渡す（2026-11-18・マイボード）。
    Yahoo にもう一度取りに行かないため。コミットしない（.cache/）。失敗しても prices / movers は止めない"""
    try:
        import pickle
        CLOSE_CACHE.parent.mkdir(exist_ok=True)
        keep = {t: sub["Close"].astype("float64").copy() for t, sub in data.items() if "Close" in sub}
        tmp = CLOSE_CACHE.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            pickle.dump({"saved": datetime.now(JST).isoformat(timespec="seconds"), "uni": uni, "close": keep}, f)
        tmp.replace(CLOSE_CACHE)
    except Exception as e:
        log(f"1年分の終値のキャッシュを書けなかった（マイボードの日足は今日は更新しない）: {e}")


def backfill_tdnet(td, trade_date):
    if td is None:
        return []
    done = []
    since = trade_date - timedelta(days=TDNET_LOOKBACK)
    for p in sorted(HIST.glob("????-??-??.json")):
        try:
            d = date.fromisoformat(p.stem)
        except ValueError:
            continue
        if d < since or d >= trade_date:
            continue
        mv = load_json(p)
        if not mv or mv.get("tdnet_checked"):
            continue
        d_today, d_prev = mv.get("trade_date"), mv.get("prev_date")
        if not tdnet_covers(td, d_prev, d_today):
            continue
        for side in ("up", "down"):
            for r in mv.get(side) or []:
                rest = [f for f in r.get("facts") or [] if f.get("k") != "tdnet"]
                r["facts"] = tdnet_facts(td, r["c"], d_prev, d_today) + rest
        mv["tdnet_checked"] = True
        write_json(p, mv)
        done.append(p.stem)
    return done


if __name__ == "__main__":
    main()
