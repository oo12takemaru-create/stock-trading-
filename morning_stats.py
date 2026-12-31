# -*- coding: utf-8 -*-
"""AI朝刊の新しい形（試し・2026-12-01〜）の数字を作る。いまの朝刊とは別の出力（next_stats.json）。

いまの朝刊（ai_analysis.py の inputs.txt・PROMPT.txt・ai_analysis.json）には何も書かない・読まない。
数え方は検証（kaburadar/_検証_AI朝刊）と同じ。過去の割合は data/asakan_next/tables.json（asakan_next_tables.py が作る）。

■ 朝6時の時点で確定している値だけを使う
- 米国・先物・VIX・商品は「米国の日付 < 日本の日付」の最後の足。前営業日より古い足（米国の祝日明けなど）は使わない
- ドル円・ビットコインは日足の締めが朝9時なので使わない（検証と同じ）
- 日経平均の始値は寄り付きの値として使わない。起点は朝の先物（CME日経先物 NIY=F）の水準
- 冬は VIX の確定が6時15分なので、6時05分の値は確定前（影響は小さい・検証の§1-1）

使い方:
  python morning_stats.py next_stats.json                 # 今朝（日本時間の今日）
  python morning_stats.py next_stats.json --asof 2026-11-30   # 手元の見本（その朝より前の足だけを使う）
  --news で GDELT の手がかりを取る（取れなければ空のまま。朝刊は止めない）
"""
import argparse
import json
import math
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
TABLES = HERE / "data" / "asakan_next" / "tables.json"
JST = timezone(timedelta(hours=9))

US_LAB = ["米国株（S&P500）−1%以下", "米国株（S&P500）±1%以内", "米国株（S&P500）+1%以上"]
FG_LAB = ["先物−1%以下", "先物−1〜0%", "先物0〜+1%", "先物+1%以上"]
STANCE_JP = {"attack": "強気", "lean_attack": "やや強気", "neutral": "中立", "lean_defense": "やや守り", "defense": "守り"}

# GDELT の手がかりの語（値段が大きく動いたものに関係する語。英語の報道の見出しの集まりを数えるだけ）
NEWS_KW = {"米10年金利": "Treasury yields", "S&P500": "Wall Street stocks", "ナスダック": "Nasdaq",
           "ダウ": "Dow Jones", "SOX": "chip stocks", "VIX": "stock market selloff", "原油WTI": "oil prices",
           "金": "gold prices", "銅": "copper prices", "米金融XLF": "bank stocks", "米地銀KRE": "regional banks",
           "米エネルギーXLE": "energy stocks", "米ヘルスケアXLV": "healthcare stocks", "米ハイテクXLK": "tech stocks",
           "米公益XLU": "utilities stocks", "米航空JETS": "airline stocks", "香港ハンセン(前日)": "Hang Seng",
           "上海総合(前日)": "China stocks"}


def prev_bizday(d):
    from jp_bizday import is_bizday
    cur = d
    for _ in range(30):
        cur -= timedelta(days=1)
        if is_bizday(cur):
            return cur
    raise ValueError(d)


def nth_bizday(d, n):
    """d を1日目として n 日目の営業日"""
    from jp_bizday import next_bizday
    cur = d
    for _ in range(n - 1):
        cur = next_bizday(cur)
    return cur


def _flat(df):
    if df is None or len(df) == 0:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    idx = pd.to_datetime(df.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    df = df.copy()
    df.index = idx.normalize()
    return df[~df.index.duplicated(keep="last")].sort_index()


def daily(ticker, period, live):
    """日足（Open/High/Low/Close）。今朝の実行なら最新日の終値の空欄を取引所の確定値で埋める（yf_latest）"""
    import yfinance as yf
    from jp_close import cut
    try:
        df = _flat(cut(yf.download(ticker, period=period, progress=False, auto_adjust=False, threads=False)))
    except Exception as e:
        print(f"  {ticker}: 取得失敗 {e}", file=sys.stderr)
        return None
    if df is None:
        return None
    if live and len(df) and pd.isna(df["Close"].iloc[-1]):
        try:
            from yf_latest import fill_latest
            c = fill_latest(ticker, df["Close"])
            df.loc[c.index, "Close"] = c
        except Exception as e:
            print(f"  {ticker}: 最新日の補完に失敗 {e}", file=sys.stderr)
    return df


def before(df, D):
    """日本の日付 D より前の行（米国の日付 < 日本の日付）"""
    if df is None:
        return None
    z = df[df.index < pd.Timestamp(D)]
    return z if len(z) else None


FUT_CUTOFF = "06:05"     # 朝の先物は、この時刻（日本時間）までに閉じた15分足の最後の値
FUT_MIN_CT = 10 * 60     # その足の終わりが、米国の最後の取引日の 10:00（シカゴ）より後であること（古い値を使わない）


def intraday_15m(ticker="NIY=F", period="5d"):
    """15分足の終値（index は日本時間の足の始まり）。取れなければ None"""
    import yfinance as yf
    try:
        h = yf.download(ticker, period=period, interval="15m", progress=False, auto_adjust=False, threads=False)
    except Exception:
        return None
    if h is None or len(h) == 0:
        return None
    if isinstance(h.columns, pd.MultiIndex):
        h.columns = h.columns.get_level_values(0)
    idx = pd.to_datetime(h.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    s = pd.Series(pd.to_numeric(h["Close"].values, errors="coerce"), index=idx.tz_convert("Asia/Tokyo"))
    return s.dropna()


def pick_fut(h15, D, us_day, prev_close):
    """朝の先物（CME日経先物・円建て）を15分足から選ぶ。返り値 ({value, time, bar_ct} または None, 理由)。
    2026-12-01 夜に直した: これまでは日足（NIY=F）の最後の足の終値を使っていたが、
      - 朝6時の時点では、その足（シカゴの取引日）はまだ終わっていない（冬は日本時間7時まで）。途中の足の終値は
        Yahoo が夜のあいだ更新しておらず、12/1 の朝は前日15時ごろの値（60,070円）が入っていた
        （前日の日経平均の終値 60,070.75円とほぼ同じ。6時の本当の値は 59,955円）
      - 終わった日足の終値も、6時の値ではない（9〜11月の39朝で、6時の値と平均0.36%・最大1.9%ずれていた）
    決まり:
      - 日本時間 D の FUT_CUTOFF までに閉じた15分足の最後の値
      - 新しさ: その足の終わりが、米国の最後の取引日（us_day・シカゴの日付）の 10:00 より後（祝日の短縮取引も含む）。
        それより古い足しか無ければ使わない（「取れませんでした」と出す）
      - 取り違え: 前日の日経平均の終値と1円未満の差なら使わない（指数の値を先物として取っていないか）"""
    if h15 is None or not len(h15):
        return None, "15分足が取れなかった"
    cut = pd.Timestamp(f"{D} {FUT_CUTOFF}", tz="Asia/Tokyo")
    z = h15[h15.index + pd.Timedelta(minutes=15) <= cut]
    if not len(z):
        return None, "朝の時刻までに閉じた15分足が無い"
    end = z.index[-1] + pd.Timedelta(minutes=15)
    end_ct = end.tz_convert("America/Chicago")
    if end_ct.date() != us_day or end_ct.hour * 60 + end_ct.minute < FUT_MIN_CT:
        return None, f"最後の15分足が古い（シカゴの {end_ct:%Y-%m-%d %H:%M}・米国の最後の取引日 {us_day}）"
    v = float(z.iloc[-1])
    if prev_close is not None and abs(v - prev_close) < 1:
        return None, f"前日の日経平均の終値（{prev_close:,.2f}）と同じ値（取り違えの疑い）"
    return {"value": v, "time": end.strftime("%Y-%m-%d %H:%M"), "bar_ct": end_ct.strftime("%Y-%m-%d %H:%M")}, None


def gdelt_hints(movers, D, prevJ, timeout=40):
    """GDELT DOC 2.0 で、前日の夕方〜当日の朝の英語の記事を少数（1回だけ。429・時間切れなら空）。
    見出しの文は持たない（URL・ドメイン・時刻・手がかりの語だけ）"""
    kws = [NEWS_KW[m["name"]] for m in movers if m["name"] in NEWS_KW][:3]
    if not kws:
        return {"tried": False, "items": [], "note": "大きく動いたものが無いので取らない"}
    q = "(" + " OR ".join(f'"{k}"' for k in kws) + ") sourcelang:english"
    st = (datetime.combine(prevJ, datetime.min.time()) + timedelta(hours=18) - timedelta(hours=9)).strftime("%Y%m%d%H%M%S")
    en = (datetime.combine(D, datetime.min.time()) + timedelta(hours=6) - timedelta(hours=9)).strftime("%Y%m%d%H%M%S")
    url = ("https://api.gdeltproject.org/api/v2/doc/doc?" + urllib.parse.urlencode(
        {"query": q, "mode": "artlist", "maxrecords": "8", "format": "json", "startdatetime": st, "enddatetime": en, "sort": "hybridrel"}))
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kaburadar-morning/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                txt = r.read().decode("utf-8", "replace")
            js = json.loads(txt) if txt.strip().startswith("{") else {}
            items = []
            for a in (js.get("articles") or [])[:8]:
                u = a.get("url") or ""
                if not u.startswith("http"):
                    continue
                items.append({"url": u, "domain": a.get("domain") or urllib.parse.urlparse(u).netloc,
                              "seen": a.get("seendate"), "kw": next((k for k in kws if k.split()[0].lower() in (a.get("title") or "").lower()), kws[0])})
            return {"tried": True, "items": items, "query": q, "note": "" if items else "記事が返らなかった"}
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 0:
                time.sleep(20)
                continue
            return {"tried": True, "items": [], "note": f"GDELT の返事が {e.code}（この朝はニュース無しで出す）"}
        except Exception as e:
            if attempt == 0:
                time.sleep(20)
                continue
            return {"tried": True, "items": [], "note": f"GDELT が返事をしなかった（{type(e).__name__}）"}
    return {"tried": True, "items": [], "note": "GDELT が返事をしなかった"}


def day_context(D, prevJ, docs, n225_chg=None):
    """2026-12-01 夜〜 ニュース3つの routine への材料（NEXT_PROMPT.txt に書くだけ。文には機械が使わない）。
    prep がもう持っている公開 JSON だけを読む（ネットに出ない）。読めないものは入れないだけで、止めない。
      events: docs/event_score.json の schedule（日銀・FOMC・米CPI・米雇用統計・SQ など）を
              夜の窓（前営業日の日本時間16時〜今日の6時）・今日・この先1週間に分ける
      kessan: docs/kessan.json の今日の決算の予定（社数・大きな会社の名前）
      jp_prev: 前営業日の日本株（日経平均の騰落・docs/sector_moves.json の 1306 と業種の上位・docs/stophigh.json のストップ高の数）。
               対象日が前営業日でないものは使わない"""
    docs = Path(docs)
    out = {}

    def rd(name):
        try:
            return json.loads((docs / name).read_text(encoding="utf-8"))
        except Exception:
            return None
    Ds, Ps = D.isoformat(), prevJ.isoformat()
    lo, hi = f"{Ps}T16:00", f"{Ds}T06:00"
    wk = (D + timedelta(days=7)).isoformat()
    es = rd("event_score.json")
    if es and es.get("schedule"):
        ev = {"night": [], "today": [], "week": []}
        for x in es["schedule"]:
            iso = (x.get("iso") or "")[:16]
            row = {"d": x.get("d"), "time": x.get("time", ""), "t": x.get("t", ""), "k": x.get("k")}
            if lo <= iso <= hi:
                ev["night"].append(row)
            elif x.get("d") == Ds:
                ev["today"].append(row)
            elif Ds < (x.get("d") or "") <= wk:
                ev["week"].append(row)
        ev["week"] = ev["week"][:6]
        out["events"] = ev
    ks = rd("kessan.json")
    if ks and ks.get("days"):
        day = next((x for x in ks["days"] if x.get("d") == Ds), None)
        if day is not None:
            out["kessan"] = {"n": day.get("n", 0), "major": day.get("major", 0),
                             "major_names": [i.get("n") for i in day.get("items", []) if i.get("maj")][:6]}
    jp = {"date": Ps}
    if n225_chg is not None:
        jp["n225"] = n225_chg
    sm = rd("sector_moves.json")
    if sm and (sm.get("dates") or [None])[-1] == Ps:
        try:
            jp["topix_etf"] = sm["mkt"]["etf"][-1]
            secs = sorted(({"s": i["s"], "v": i["w"][-1]} for i in sm["items"] if i.get("w")), key=lambda x: -x["v"])
            jp["up"] = [x for x in secs[:3] if x["v"] > 0]
            jp["down"] = [x for x in secs[::-1][:3] if x["v"] < 0]
        except Exception:
            pass
    sh = rd("stophigh.json")
    if sh and isinstance(sh.get("days"), dict) and Ps in sh["days"]:
        jp["stop_high"] = sh["days"][Ps].get("close_high", 0)
        jp["stop_low"] = sh["days"][Ps].get("close_low", 0)
    if len(jp) > 1:
        out["jp_prev"] = jp
    return out


def pct(k, n):
    return round(k / n * 100) if n else None


def build(D, live, news=False, score3_path=None, docs_dir=None):
    T = json.loads(TABLES.read_text(encoding="utf-8"))
    prevJ = prev_bizday(D)
    st = {"date": D.isoformat(), "prev_date": prevJ.isoformat(), "live": live,
          "made_at": datetime.now(JST).strftime("%Y-%m-%d %H:%M"), "missing": [],
          "tables_made": T["made"]}

    # ── 日経平均の日足（前日終値・前20日の値幅・答え合わせ用の直近の足）
    n = before(daily("^N225", "6mo", live), D)
    if n is None or len(n) < 21:
        st["missing"].append("n225")
        return st
    n = n.dropna(subset=["Close"])
    pC = float(n["Close"].iloc[-1]); pC_d = n.index[-1].date()
    st["prev_close"] = round(pC, 2); st["prev_close_date"] = pC_d.isoformat()
    if pC_d != prevJ:
        st["missing"].append("n225_prev")      # 前営業日の終値が取れていない（古い値で書かない）
    ok = n.dropna(subset=["Open", "High", "Low"])
    ok = ok[(ok.Open > 0) & (ok.High > ok.Low)]
    rng = ((ok.High - ok.Low) / ok.Open * 100).tail(20)
    prng20 = float(rng.mean())
    st["prng20"] = round(prng20, 3)
    st["n225_recent"] = [[i.date().isoformat(), round(float(r.Open), 2), round(float(r.High), 2), round(float(r.Low), 2), round(float(r.Close), 2)]
                         for i, r in ok.tail(15).iterrows()]

    # ── 夜の動き（ふだんの何倍か = その夜の動き ÷ その前の60日の動きの大きさの平均。b3 と同じ）
    night = []
    raw = {}
    for v in T["night"]:
        df = before(daily(v["ticker"], "8mo", live), D)
        if df is None:
            continue
        s = df["Close"].dropna()
        raw[v["name"]] = s
        if len(s) < 62:
            continue
        ch = s.diff() if v["chg"] == "diff" else s.pct_change() * 100
        norm = ch.abs().rolling(60).mean().shift(1)
        last_d = s.index[-1].date()
        # 米国の日付が前営業日より古い（祝日で動いていない）ものは使わない。香港・上海は前日の値（c2 と同じ）
        if last_d < prevJ and not v["name"].startswith(("香港", "上海")):
            continue
        r = float(ch.iloc[-1] / norm.iloc[-1]) if norm.iloc[-1] else float("nan")
        if math.isnan(r):
            continue
        night.append({"name": v["name"], "date": last_d.isoformat(), "value": round(float(ch.iloc[-1]), 2), "unit": v["unit"],
                      "ratio": round(r, 2), "level": round(float(s.iloc[-1]), 2)})
    st["night"] = night
    movers = sorted([x for x in night if abs(x["ratio"]) >= 2], key=lambda x: -abs(x["ratio"]))
    for m in movers:
        m["sectors"] = T["sector"].get(f"{m['name']}|{1 if m['value'] > 0 else -1}", [])
    st["movers_all"] = len(movers)
    st["movers"] = movers[:3]
    if not night:
        st["missing"].append("night")
    spx = next((x for x in night if x["name"] == "S&P500"), None)

    # ── 段1: 朝の先物（2026-12-01 夜〜 15分足から。日足の終値は使わない＝pick_fut の説明）
    fut = None
    if "n225_prev" not in st["missing"]:
        us_day = date.fromisoformat(spx["date"]) if spx else prevJ      # 米国の最後の取引日（祝日なら日本の前営業日）
        x, why = pick_fut(intraday_15m("NIY=F", "5d" if live else "60d"), D, us_day, pC)
        if x:
            fut = (x["value"], x["time"], "CME日経先物（円建て・15分足・日本時間 " + x["time"][11:] + " までの最後の値）")
            st["fut_bar_ct"] = x["bar_ct"]
        elif not live and why.startswith("15分足が取れなかった"):
            # 手元の見本で、15分足が残っていない古い朝だけ（Yahoo の15分足は直近60日）。本番の朝には使わない
            f = before(daily("NIY=F", "1mo", live), D)
            if f is not None and len(f.dropna(subset=["Close"])):
                f = f.dropna(subset=["Close"])
                fut = (float(f["Close"].iloc[-1]), f.index[-1].date().isoformat(), "CME日経先物（円建て・日足の終値。6時の値ではない・見本だけ）")
        if fut is None:
            st["fut_why"] = why
            print(f"  先物を使わない: {why}", file=sys.stderr)
    if fut is None:
        st["missing"].append("fut")
    else:
        g = (fut[0] / pC - 1) * 100
        st["fut"] = {"value": round(fut[0]), "date": fut[1], "source": fut[2], "gap": round(g, 2)}
        a = abs(g)
        cell = next(c for c in T["gap"] if c["lo"] <= a < c["hi"])
        st["gap_stat"] = {"lo": cell["lo"], "hi": cell["hi"], "n": cell["n"], "same": cell["same"], "pct": pct(cell["same"], cell["n"]),
                          "period_from": T["period"][:4]}

    # ── 段3: 寄ったあと（米国3段 × 先物4段の箱）
    if spx is None:
        st["missing"].append("spx")
    if fut is not None and spx is not None:
        ue, fe = T["box"]["us_edges"], T["box"]["fg_edges"]
        ui = int(pd.cut([spx["value"]], ue, labels=False)[0]); fi = int(pd.cut([st["fut"]["gap"]], fe, labels=False)[0])
        c = next(c for c in T["box"]["cells"] if c["us"] == ui and c["fg"] == fi)
        st["box"] = {"us": US_LAB[ui], "fg": FG_LAB[fi], "spx": spx["value"], "n": c["n"], "up": c["up"], "pct": pct(c["up"], c["n"]),
                     "med": c["med"], "n_e": c["n_e"], "up_e": c["up_e"], "pct_e": pct(c["up_e"], c["n_e"])}

    # ── 段4: 2週間の見立て（帯 = 起点 ×（1 + 前20日の値幅 × √h × k）。深い下げ = 前20日の値幅の段・VIX の段で分けた過去の割合）
    vix = next((x for x in night if x["name"] == "VIX"), None)
    H = T["horizon"]
    if fut is not None:
        start, kind = float(fut[0]), "朝の先物の水準"
    else:
        start, kind = pC, "前日の終値（先物が取れなかったため）"
    hz = {"start": round(start), "start_kind": kind, "prng20": round(prng20, 2), "vix": vix["level"] if vix else None}
    qi = sum(prng20 > c for c in H["prng20_cuts"])
    hz["prng20_q"] = qi + 1
    vi = None if vix is None else sum(vix["level"] >= c for c in H["vix_cuts"])
    VLAB = ["15未満", "15〜20", "20〜30", "30以上"]
    for h in (5, 10):
        k = H["band"][str(h)]
        sig = prng20 * math.sqrt(h)
        b = {"lo80": round(start * (1 + sig * k["10"] / 100)), "hi80": round(start * (1 + sig * k["90"] / 100)),
             "lo50": round(start * (1 + sig * k["25"] / 100)), "hi50": round(start * (1 + sig * k["75"] / 100)),
             "end_date": nth_bizday(D, h).isoformat(), "deep_line": round(start * 0.97)}
        dp = H["deep"][str(h)]
        pq = dp["prng20"][qi]
        b["deep_prng"] = {"q": qi + 1, "n": pq["n"], "k": pq["deep3"], "pct": pct(pq["deep3"], pq["n"])}
        if vi is not None:
            pv = dp["vix"][vi]
            b["deep_vix"] = {"bin": VLAB[vi], "n": pv["n"], "k": pv["deep3"], "pct": pct(pv["deep3"], pv["n"])}
        b["deep_all"] = {"n": dp["all"]["n"], "k": dp["all"]["deep3"], "pct": pct(dp["all"]["deep3"], dp["all"]["n"])}
        hz[str(h)] = b
    hz["period"] = H["period"]
    st["horizon"] = hz

    # ── 段5: 数週間の地合い（機械の3軸の構え。いまの朝刊の prep が作った docs/score3.json を読むだけ）
    s3 = None
    if score3_path and Path(score3_path).exists():
        try:
            s3 = json.loads(Path(score3_path).read_text(encoding="utf-8"))
        except Exception:
            s3 = None
    s3_day = (s3 or {}).get("updated", "")[:10] or (s3 or {}).get("d", "")
    if s3 and s3_day != D.isoformat():
        s3 = None              # 今朝の score3.py が失敗して古い値が残っているときは使わない
    if s3 and s3.get("stance"):
        st["stance"] = {"key": s3["stance"], "jp": STANCE_JP.get(s3["stance"], s3["stance"]), "total": s3.get("total"),
                        "axes": {a.get("key"): a.get("score") for a in s3.get("axes", [])} if s3.get("axes") else
                        {k: s3.get(k) for k in ("trend", "risk", "flow")},
                        "trade_date": s3.get("trade_date")}
    else:
        st["missing"].append("stance")

    if news:
        st["news_hints"] = gdelt_hints(movers[:3], D, prevJ)
    # ニュース3つの routine への材料（今日の予定・前日の日本株）。失敗しても新しい形は止めない
    try:
        cl = n["Close"]
        chg = round(float(cl.iloc[-1] / cl.iloc[-2] - 1) * 100, 2) if len(cl) >= 2 and pC_d == prevJ else None
        st["context"] = day_context(D, prevJ, docs_dir or (HERE / "docs"), chg)
    except Exception as e:
        print(f"  材料（予定・前日の日本株）が作れなかった: {e}", file=sys.stderr)
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--asof")
    ap.add_argument("--news", action="store_true")
    ap.add_argument("--score3", default=str(HERE / "docs" / "score3.json"))
    ap.add_argument("--docs", default=str(HERE / "docs"), help="予定・前日の日本株の材料を読む公開 JSON の場所")
    a = ap.parse_args()
    live = a.asof is None
    D = date.fromisoformat(a.asof) if a.asof else datetime.now(JST).date()
    st = build(D, live, news=a.news, score3_path=a.score3, docs_dir=a.docs)
    Path(a.out).write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"next_stats: {D} 欠け={st['missing']} 夜の動き{len(st.get('night', []))}個・2倍以上{st.get('movers_all', 0)}個")


if __name__ == "__main__":
    main()
