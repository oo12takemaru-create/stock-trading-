# -*- coding: utf-8 -*-
"""材料カルテ: 月次売上の型の「出来事台帳」と「検証」（2026-12-18）

設計書 v1（運営者 2026-12-18）の着手順1〜2。定義は数える前に文書
（kaburadar/_検証_材料カルテ_月次売上_2026-12-18.md の0章）に書いて固定したもの。ここで線は動かさない。

■ 3つの使い方
  ledger : 毎日（getsuji-daily.yml）。data/getsuji/records.json（getsuji_fetch.py が読んだ月次）から
           docs/zairyo_ledger.json（1出来事1行・発表日時・出典 URL）を作り直す。株価は使わない。
           docs/zairyo_getsuji.json があれば、その「出来事の一覧」に新しい出来事を足す（集計は前回の verify のまま）。
  verify : 手元（全銘柄の日足 10年分が要る。yochou_px5y.py --period 10y の出力を --px に）。
           「発表」と「その後20営業日」を数え、銘柄ごとの集計・反応の一行・型の合算を docs/zairyo_getsuji.json に書く。
  fill   : 毎日（getsuji-daily.yml・ledger のあと）。docs/zairyo_getsuji.json の出来事のうち、発表の日・20営業日後の値が空で
           その足がもう出ているものだけを、その銘柄と 1306 の日足（yfinance・9か月）で埋める。集計はさわらない。
           様式が崩れたら書かずに前のファイルを残す（2026-12-22）。

■ 発表の日（D）の決め方（0-2）
  時刻あり（TDnet の一覧の記録）: 立会の終わり（〜2024-11-04 は 15:00・2024-11-05〜は 15:30）より前なら開示日、以降なら翌取引日。
  時刻なし: 本線＝その会社の発表時刻の習慣（記録がすべて立会中なら開示日、ほかは翌取引日）。
            比べる1＝日付だけ（全部翌取引日）、比べる2＝時刻なしを外す。

使い方:
  python -X utf8 zairyo_build.py ledger
  python -X utf8 zairyo_build.py verify --px .cache/px10y
  python -X utf8 zairyo_build.py fill
"""
import argparse
import gzip
import json
import re
import statistics as st
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import jp_bizday as BZ

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "getsuji"
RECORDS = DATA / "records.json"
TARGETS = ROOT / "getsuji_targets.json"
KESSAN_DAYS = DATA / "kessan_days.json"
KREACT = ROOT / "docs" / "kessan_react_hist"
HIST = ROOT / "docs" / "tdnet_hist"
LEDGER = ROOT / "docs" / "zairyo_ledger.json"
OUT = ROOT / "docs" / "zairyo_getsuji.json"
ETF = "1306"
H_AFTER = 20
MIN_N = 30
TYPE = "月次売上"
CLOSE_CHANGE = "2024-11-05"          # 東証の立会の終わりが 15:00 → 15:30 になった日

# サイトで使わない言葉（反応の一行に入っていたら出さない）
BANNED = ["買い", "買われ", "売られ", "狙い目", "仕込み時", "材料出尽くし", "推奨", "おすすめ", "必ず", "有望",
          "チャンス", "過熱", "底", "天井", "警戒", "候補", "割安", "割高", "好調", "勝てる", "予想"]
BANNED_SOLO = r"(?<![売上前])売り(?![上場])"   # 「売り」単独（売上・売場は別）

# 設計書の10銘柄のうち今は台帳に入れない会社と理由（2026-12-18 に確かめたこと）
NOT_INCLUDED = {
    "9983": "ファーストリテイリング: 月次（国内ユニクロ事業の既存店＋Eコマースの売上高・客数・客単価の前年比）は自社サイトだけに載る。"
            "robots.txt は無く（404）、サイトご利用方法に自動取得・転載の決まりは見当たらない。年度ごとの PDF（MonthlySales_YYYY.pdf、2008年8月期〜）に数字はあるが、"
            "各月の発表日・時刻が書かれていない（PDF の日付は最後に直した日だけ）ので、台帳の決まり（発表日時と出典）を満たせない。"
            "2026-12-22 に見直し: IR ニュースの年ごとの一覧（2018〜）は月次の行を最新の1件しか残さないので過去の発表日は取れない。"
            "IR ニュースの RSS（jp/ir/news/index.xml）は発表日時つきで出るので、これから先の分は貯められる（まだ取っていない）",
    "9843": "ニトリHD: 自社サイトに接続できない（robots.txt も応答なし・2026-12-18）。取っていない。月次は TDnet に出していない",
    "7453": "良品計画: 自社サイトがブラウザ確認の画面（自動の取得を止める仕組み）を返す。回り道をせず取っていない。月次は TDnet に出していない",
    "8227": "しまむら: 自社サイトが自動の取得を断る（Access Denied・robots.txt も 403）。取っていない。月次は TDnet に出していない",
    "7550": "ゼンショーHD: 月次（すき家・はま寿司の業態別、既存店の売上高・客数・客単価）は自社サイトの HTML（2022年3月期〜の5年分）。"
            "robots.txt は無い（404）。月次の表には各月の発表日が書かれていない（「毎月第3営業日に更新予定」とあるだけ）。"
            "2026-12-22 に見直し: IR ニュースの一覧（JSON）に「すき家◯月度月次推移」の掲載日時が2015年4月から残っているので、発表日の道はある。"
            "ただし表の数字は後から確定値に置き換わる（掲載日の速報値は残らない）ので、発表日に出た数字と食い違う恐れがあり今は入れない",
    "3397": "トリドールHD: 月次は自社サイトの Excel 1本（monthly-sales-report）。robots.txt はすべて許可。各月の発表日が書かれていないので台帳の決まりを満たせない。"
            "2026-12-22 に見直し: ニュースの一覧はブラウザで組み立てる作りで、月次の掲載日の記録は見つからず、IR ニュースの一覧は自動の取得に 403 を返す。発表日の道は無い",
}


def log(*a):
    print(*a, flush=True)


def load(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def dump(p, obj, indent=None):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=indent, separators=None if indent else (",", ":")),
                       encoding="utf-8")


def jpx_url(code4, pid):
    return f"https://www2.jpx.co.jp/disc/{code4}0/{pid}.pdf"


def prev_ym(m):
    y, mo = int(m[:4]), int(m[5:])
    return f"{y - 1}-12" if mo == 1 else f"{y:04d}-{mo - 1:02d}"


def close_time(d):
    return "15:30" if d >= CLOSE_CHANGE else "15:00"


def is_intraday(d, t):
    """開示日 d・時刻 t（HH:MM）が立会の終わりより前か（9:00 前の開示も「その日の立会で受ける」ので True）"""
    return t < close_time(d)


# ---------- 材料 ----------
def tdnet_times():
    """TDnet の一覧の記録（tdnet_hist）の id → 時刻"""
    out = {}
    for f in sorted(HIST.glob("????-??-??.json")):
        j = load(f, {})
        cols = j.get("cols") or []
        if "id" not in cols or "t" not in cols:
            continue
        ii, it = cols.index("id"), cols.index("t")
        for r in j.get("rows", []):
            if r[it]:
                out[r[ii]] = r[it]
    return out


def kessan_days(codes):
    kd = {c: set(v) for c, v in load(KESSAN_DAYS, {}).items()}
    for c in codes:
        j = load(KREACT / f"{c}.json", {})
        for it in j.get("items", []) if isinstance(j, dict) else []:
            if it.get("date"):
                kd.setdefault(c, set()).add(it["date"])
    return kd


def habit_of(events):
    """会社ごとの発表時刻の習慣: 時刻ありの記録がすべて立会中なら intraday、それ以外は after（記録が無ければ none）"""
    by = {}
    for e in events:
        if e.get("time"):
            by.setdefault(e["code"], []).append(is_intraday(e["announced"], e["time"]))
    out = {}
    for c, xs in by.items():
        out[c] = {"habit": "intraday" if all(xs) else "after", "n": len(xs)}
    return out


def build_events(records, T, times, kd):
    comps = {c["code"]: c for c in T["companies"]}
    by = {}
    for pid, r in records.items():
        if r.get("status") != "ok" or "month" not in r or r["code"] not in comps:
            continue
        k = (r["code"], r["month"])
        if k not in by or r["disclosed"] > by[k]["disclosed"]:
            by[k] = {**r, "id": pid}
    ev = []
    for (c, m), r in sorted(by.items(), key=lambda kv: (kv[1]["disclosed"], kv[0][0])):
        v = r["vals"]
        p = by.get((c, prev_ym(m)))
        t = r.get("time") or times.get(r["id"])
        comp = comps[c]
        e = {
            "id": r["id"], "code": c, "name": comp["name"], "type": TYPE,
            "event": f"{int(m[:4])}年{int(m[5:])}月の月次売上（既存店 前年比 {v['kizon_sales']:.1f}%）",
            "month": m,
            "announced": r["disclosed"],
            "time": t,
            "time_src": ("TDnet の当日一覧" if t else None),
            "time_flag": (None if t else "時刻なし"),
            "realized": m,      # 月次は対象月がそのまま「実現」の時期（設計書の実現日＝対象月）
            "measure": r.get("measure") or comp.get("business"),
            "kizon_sales": v["kizon_sales"],
            "kizon_cust": v.get("kizon_cust"), "kizon_price": v.get("kizon_price"),
            "zen_sales": v.get("zen_sales"),
            "prev_kizon_sales": (p["vals"]["kizon_sales"] if p else None),
            # 出典は JPX 上場会社情報サービスの写し（同じ ID・消えない）。TDnet の URL は約1か月で消える
            "source": jpx_url(c, r["id"]) if r.get("src") == "tdnet" else r["url"],
            "source_tdnet": r["url"] if r.get("src") == "tdnet" else None,
            "kessan_same_day": r["disclosed"] in kd.get(c, set()),
        }
        if e["prev_kizon_sales"] is not None:
            e["diff_prev"] = round(e["kizon_sales"] - e["prev_kizon_sales"], 1)
        e["groups"] = groups_of(e)
        ev.append(e)
    return ev


def groups_of(e):
    g = ["all"]
    if e["kizon_sales"] > 100:
        g.append("up")
    elif e["kizon_sales"] < 100:
        g.append("down")
    d = e.get("diff_prev")
    if d is not None:
        if d >= 5:
            g.append("accel")
        elif d <= -5:
            g.append("decel")
    return g


GROUPS = {
    "all": "読めた月次すべて（比べる土台）",
    "up": "既存店売上高が前年を上回った月（前年比100%超）",
    "down": "既存店売上高が前年を下回った月（前年比100%未満）",
    "accel": "既存店前年比が前の月より5ポイント以上伸びた月",
    "decel": "既存店前年比が前の月より5ポイント以上落ちた月",
}


def reaction_day_cal(announced, t, habit):
    """暦（jp_bizday）での D。verify では株価のある日で決め直す"""
    d = date.fromisoformat(announced)
    same = (t and is_intraday(announced, t)) or (not t and habit == "intraday")
    if same and BZ.is_bizday(d):
        return d.isoformat()
    return BZ.next_bizday(d).isoformat()


def ledger(T, records):
    times = tdnet_times()
    codes = [c["code"] for c in T["companies"]]
    kd = kessan_days(codes)
    ev = build_events(records, T, times, kd)
    hb = habit_of(ev)
    for e in ev:
        h = hb.get(e["code"], {}).get("habit", "none")
        e["habit"] = h
        try:
            e["reaction_day"] = reaction_day_cal(e["announced"], e["time"], h)
        except Exception:
            e["reaction_day"] = None
    n_rec = sum(1 for r in records.values() if r.get("code") in set(codes))
    n_ok = sum(1 for r in records.values() if r.get("code") in set(codes) and r.get("status") == "ok")
    comps = {c["code"]: c for c in T["companies"]}
    per = {}
    for e in ev:
        p = per.setdefault(e["code"], {"code": e["code"], "name": e["name"], "measure": comps[e["code"]].get("business"),
                                       "first_month": e["month"], "last_month": e["month"], "n": 0, "n_time": 0})
        p["first_month"] = min(p["first_month"], e["month"])
        p["last_month"] = max(p["last_month"], e["month"])
        p["n"] += 1
        p["n_time"] += 1 if e["time"] else 0
        p["habit"] = e["habit"]
    for c, p in per.items():
        y0, m0 = int(p["first_month"][:4]), int(p["first_month"][5:])
        y1, m1 = int(p["last_month"][:4]), int(p["last_month"][5:])
        p["years"] = round(((y1 - y0) * 12 + (m1 - m0) + 1) / 12, 1)
        rs = [r for r in records.values() if r.get("code") == c]
        p["disclosures"] = len(rs)
        p["read_ok"] = sum(1 for r in rs if r.get("status") == "ok")
    out = {
        "v": 1,
        "updated": datetime.now(JST).isoformat(timespec="seconds"),
        "what": "材料カルテの出来事台帳（型＝月次売上）。1出来事1行。発表日時と出典（開示の PDF の URL）つき。出典の無い出来事・読めなかった開示は載せない",
        "type": TYPE,
        "fields": {
            "event": "出来事名", "announced": "発表日（開示日）", "time": "発表の時刻（TDnet の当日一覧にあったものだけ。無ければ null）",
            "time_flag": "時刻なし の印", "habit": "その会社の発表時刻の習慣（TDnet の記録から。intraday=立会中・after=引け後・none=記録なし）",
            "reaction_day": "発表を受けた最初の取引日（暦で出した目安。検証では株価のある日で決め直す）",
            "realized": "実現の時期（月次は対象月）", "measure": "何の数字か", "kizon_sales": "既存店売上高の前年比（%）",
            "prev_kizon_sales": "前の月の既存店前年比", "diff_prev": "前の月との差（ポイント）", "source": "出典（開示の PDF）",
            "kessan_same_day": "決算短信と同じ日の開示（検証の集計から外す）", "groups": "検証の分け方（all/up/down/accel/decel）",
        },
        "counts": {"disclosures": n_rec, "read_ok": n_ok, "events": len(ev),
                   "with_time": sum(1 for e in ev if e["time"]), "kessan_same_day": sum(1 for e in ev if e["kessan_same_day"])},
        "companies": sorted(per.values(), key=lambda p: p["code"]),
        "not_included": [{"code": c, "why": w} for c, w in NOT_INCLUDED.items()],
        "note": "PDF は再配布しない（URL と読んだ数字だけ）。数字は会社ごとの既存店の定義のまま（13・18・24か月など）",
        "events": ev,
    }
    dump(LEDGER, out)
    log(f"台帳 {len(ev)} 出来事（時刻あり {out['counts']['with_time']}・決算と同じ日 {out['counts']['kessan_same_day']}）→ {LEDGER}")
    return out


# ---------- 検証 ----------
def load_px(d):
    import pandas as pd
    frames = []
    for p in sorted(Path(d).glob("chunk_*.csv.gz")):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            frames.append(pd.read_csv(f, usecols=["date", "code", "close"], dtype={"code": str}))
    df = pd.concat(frames, ignore_index=True).drop_duplicates(["date", "code"], keep="last")
    cl = df.pivot(index="date", columns="code", values="close").sort_index()
    cl.index = pd.to_datetime(cl.index)
    return cl


def is_stock(code):
    c = str(code)
    if not c[:4].isdigit():
        return True
    n = int(c[:2])
    return not (13 <= n <= 16 or n == 25)


def fixed_line(name, grp_word, n, m, k):
    """反応の一行（決まった型）。言葉の検査に通らなければ None"""
    s = (f"月次の既存店売上高が{grp_word}月は、発表の日に市場（TOPIX 連動 ETF）を上回った回が過去{n}回中{m}回でした"
         f"（同じ日にでたらめに選んだ銘柄なら約{k}回）。")
    if n < MIN_N:
        s += "回数が少なく、まだ判断できません。"
    return s if words_ok(s) else None


def words_ok(s):
    if any(w in s for w in BANNED):
        return False
    return not re.search(BANNED_SOLO, s)


def verify(T, px_dir):
    import numpy as np
    import pandas as pd
    led = ledger(T, load(RECORDS, {}))
    ev = led["events"]
    cl = load_px(px_dir)
    if ETF not in cl.columns:
        raise SystemExit("1306 の値が無い")
    # 1306 の1日だけ桁の違う日（Yahoo の飛び）を外す（12/17 の検証と同じ）
    s = cl[ETF]
    med = s.rolling(5, center=True, min_periods=1).median()
    cl.loc[~(s / med).between(0.5, 2), ETF] = np.nan
    cl = cl[cl[ETF].notna()]
    days = cl.index
    stocks = [c for c in cl.columns if is_stock(c)]
    S = cl[stocks]
    r1 = S / S.shift(1)
    jump_cum = ((r1 > 2.5) | (r1 < 0.4)).fillna(False).cumsum()
    etf = cl[ETF]

    rand_cache = {}

    def rand_rate(i_from, i_to):
        k = (i_from, i_to)
        if k not in rand_cache:
            a, b = S.iloc[i_from], S.iloc[i_to]
            ret = b / a - 1
            bad = (jump_cum.iloc[i_to] - jump_cum.iloc[i_from]) > 0
            ret[bad] = np.nan
            ret[(a <= 0) | a.isna() | b.isna()] = np.nan
            er = etf.iloc[i_to] / etf.iloc[i_from] - 1
            ok = ret.notna()
            rand_cache[k] = float((ret[ok] > er).sum() / ok.sum()) if ok.sum() else None
        return rand_cache[k]

    def day_index(announced, same_day):
        d = pd.Timestamp(announced)
        return int(days.searchsorted(d, side="left" if same_day else "right"))

    rows = []
    for e in ev:
        c = e["code"]
        if c not in cl.columns:
            continue
        variants = {
            "main": (e["time"] and is_intraday(e["announced"], e["time"])) or (not e["time"] and e["habit"] == "intraday"),
            "dateonly": bool(e["time"] and is_intraday(e["announced"], e["time"])),
        }
        rec = {"id": e["id"], "code": c, "month": e["month"], "announced": e["announced"], "time": e["time"],
               "kizon_sales": e["kizon_sales"], "diff_prev": e.get("diff_prev"), "groups": e["groups"],
               "kessan_same_day": e["kessan_same_day"], "source": e["source"]}
        for vn, same in variants.items():
            i = day_index(e["announced"], same)
            if i <= 0 or i >= len(days):
                continue
            x = {"D": str(days[i].date()), "i": i}
            a, b = cl[c].iloc[i - 1], cl[c].iloc[i]
            j1 = (jump_cum[c].iloc[i] - jump_cum[c].iloc[i - 1]) > 0 if c in jump_cum.columns else False
            if pd.notna(a) and pd.notna(b) and a > 0 and not j1:
                x["ann"] = round((b / a - 1 - (etf.iloc[i] / etf.iloc[i - 1] - 1)) * 100, 3)
                x["ann_rnd"] = rand_rate(i - 1, i)
            if i + H_AFTER < len(days):
                a2, b2 = cl[c].iloc[i], cl[c].iloc[i + H_AFTER]
                j2 = (jump_cum[c].iloc[i + H_AFTER] - jump_cum[c].iloc[i]) > 0 if c in jump_cum.columns else False
                if pd.notna(a2) and pd.notna(b2) and a2 > 0 and not j2:
                    x["aft"] = round((b2 / a2 - 1 - (etf.iloc[i + H_AFTER] / etf.iloc[i] - 1)) * 100, 3)
                    x["aft_rnd"] = rand_rate(i, i + H_AFTER)
            rec[vn] = x
        rows.append(rec)

    def summarize(sel, vn, key):
        xs = [r for r in sel if not r["kessan_same_day"] and vn in r and key in r[vn]]
        xs.sort(key=lambda r: (r["code"], r[vn]["i"]))
        if key == "aft":
            keep, last = [], {}
            for r in xs:
                if r["code"] in last and r[vn]["i"] - last[r["code"]] <= H_AFTER:
                    continue
                keep.append(r)
                last[r["code"]] = r[vn]["i"]
        else:
            keep = xs

        def part(z):
            if not z:
                return {"n": 0}
            v = [r[vn][key] for r in z]
            rr = [r[vn][key + "_rnd"] for r in z if r[vn].get(key + "_rnd") is not None]
            m = sum(1 for x in v if x > 0)
            return {"n": len(z), "beat": m, "beat_pct": round(100 * m / len(z), 1),
                    "rand_pct": round(100 * st.mean(rr), 1) if rr else None,
                    "rand_n": round(sum(rr) * len(z) / len(rr)) if rr else None,
                    "mean": round(st.mean(v), 2), "median": round(st.median(v), 2),
                    "days": len({r[vn]["D"] for r in z}), "companies": len({r["code"] for r in z})}

        res = {"all": part(xs), "no_overlap": part(keep)}
        n = res["no_overlap"]["n"]
        if n < MIN_N:
            res["verdict"] = f"まだ判断できない（重ならない回数 {n} 回・{MIN_N} 回未満）"
        else:
            d = res["no_overlap"]["beat_pct"] - res["no_overlap"]["rand_pct"]
            res["verdict"] = ("差は小さい" if abs(d) <= 5 else ("でたらめより上回る回が多い" if d > 0 else "でたらめより上回る回が少ない")) + \
                f"（上回った {res['no_overlap']['beat_pct']}% 対 でたらめ {res['no_overlap']['rand_pct']}%・{n} 回）"
        if keep:
            mid = sorted(r[vn]["i"] for r in keep)[len(keep) // 2]
            h1, h2 = part([r for r in keep if r[vn]["i"] < mid]), part([r for r in keep if r[vn]["i"] >= mid])
            res["halves"] = {"前半": h1, "後半": h2}
            if h1["n"] and h2["n"] and h1.get("rand_pct") is not None and h2.get("rand_pct") is not None:
                s1 = h1["beat_pct"] - h1["rand_pct"]
                s2 = h2["beat_pct"] - h2["rand_pct"]
                res["halves_same_direction"] = (s1 > 0) == (s2 > 0)
            res["halves_split_day"] = str(days[mid].date())
        return res

    def show_rule(n):
        return "一覧だけ" if n <= 4 else ("過去N回中M回" if n <= 19 else "過去N回中M回と中央値")

    variants_note = {
        "main": "本線: 時刻ありは時刻で、時刻なしはその会社の発表時刻の習慣で「発表」の日を決めた",
        "dateonly": "比べる1: 時刻なしはすべて引け後（翌取引日）とした",
        "timeonly": "比べる2: 時刻ありの出来事だけ（時刻なしを外した）",
    }
    pooled = {}
    for vn in ("main", "dateonly", "timeonly"):
        src_vn = "main" if vn == "timeonly" else vn
        base = [r for r in rows if (r["time"] if vn == "timeonly" else True)]
        pooled[vn] = {"what": variants_note[vn], "groups": {}}
        for g in GROUPS:
            sel = [r for r in base if g in r["groups"]]
            pooled[vn]["groups"][g] = {"what": GROUPS[g], "ann": summarize(sel, src_vn, "ann"), "aft": summarize(sel, src_vn, "aft")}

    comps = {c["code"]: c for c in T["companies"]}
    per = []
    for c in sorted({r["code"] for r in rows}):
        rs = [r for r in rows if r["code"] == c]
        p = {"code": c, "name": comps[c]["name"], "measure": comps[c].get("business"),
             "first_month": min(r["month"] for r in rs), "last_month": max(r["month"] for r in rs),
             "n_events": len(rs), "n_kessan_same_day": sum(1 for r in rs if r["kessan_same_day"]), "groups": {}}
        for g in GROUPS:
            sel = [r for r in rs if g in r["groups"]]
            a, b = summarize(sel, "main", "ann"), summarize(sel, "main", "aft")
            for x in (a, b):
                x["show"] = show_rule(x["no_overlap"]["n"])
                if x["no_overlap"]["n"] < 20:
                    x["no_overlap"].pop("median", None)
                    x["no_overlap"].pop("mean", None)
                x.pop("halves", None)
            p["groups"][g] = {"ann": a, "aft": b}
        lines = []
        for g, word in (("up", "前年を上回った"), ("down", "前年を下回った")):
            no = p["groups"][g]["ann"]["no_overlap"]
            if no["n"] >= 5 and no.get("rand_n") is not None:
                ln = fixed_line(p["name"], word, no["n"], no["beat"], no["rand_n"])
                if ln:
                    lines.append(ln)
        p["reaction_lines"] = lines
        per.append(p)

    ev_out = []
    for r in rows:
        m = r.get("main", {})
        ev_out.append({"id": r["id"], "code": r["code"], "month": r["month"], "announced": r["announced"], "time": r["time"],
                       "D": m.get("D"), "kizon_sales": r["kizon_sales"], "diff_prev": r["diff_prev"], "groups": r["groups"],
                       "kessan_same_day": r["kessan_same_day"], "ann_vs_1306": m.get("ann"), "after20_vs_1306": m.get("aft"),
                       "source": r["source"]})
    Ds = sorted(r["main"]["D"] for r in rows if "main" in r)
    out = {
        "v": 1,
        "updated": datetime.now(JST).isoformat(timespec="seconds"),
        "counted": datetime.now(JST).date().isoformat(),
        "what": "材料カルテ（型＝月次売上）: 月次の発表の日と、その後20営業日に、株価が市場（ETF 1306）を上回ったか。銘柄ごとの集計・反応の一行・型の合算",
        "how": "発表＝発表を受けた最初の取引日の前日終値→当日終値。その後20営業日＝その日の終値→20取引日後の終値。どちらも分割調整済みの終値で、ETF 1306 の騰落を引いた差。"
               "でたらめ＝同じ日・同じ区間で全銘柄のうち 1306 を上回った銘柄の割合（rand_base.json の vs_topix と同じ数え方を出来事の日ごとに当てて平均）。"
               "決算短信と同じ日の月次は外す。重ならない＝同じ会社で20取引日以内に続いた出来事を外した回数。重ならない回数30未満は「まだ判断できない」",
        "fixed_before": "定義は数える前に文書（_検証_材料カルテ_月次売上_2026-12-18.md の0章）に書いて固定した。結果を見て線は動かしていない",
        "price_source": "yfinance の日足（実行日時点の分割調整済み・配当は未調整）。上場廃止の会社は入らない",
        "period": [Ds[0], Ds[-1]] if Ds else None,
        "events_total": len(rows),
        "show_rule": "重ならない回数で、4回以下＝一覧だけ／5〜19回＝「過去N回中M回」／20回以上＝中央値も",
        "groups": GROUPS,
        "pooled": pooled,
        "companies": per,
        "not_included": led["not_included"],
        "limits": "今も上場している会社だけ（生き残りの偏り）。既存店の定義は会社ごとに違う。月次の開示は月初の数日に集まるので1回ずつ独立ではない。"
                  "過去の発表時刻は記録が無く、今の会社の習慣を過去へ当てた推定（比べる1・2を並べた）",
        "events": ev_out,
    }
    dump(OUT, out)
    log(f"検証 {len(rows)} 出来事・{len(per)} 社 → {OUT}")
    for vn in pooled:
        for g in GROUPS:
            for k in ("ann", "aft"):
                s_ = pooled[vn]["groups"][g][k]
                no = s_["no_overlap"]
                log(vn, g, k, no.get("n"), no.get("beat_pct"), no.get("rand_pct"), no.get("mean"), no.get("median"),
                    "|", s_["verdict"], "| 前後半同じ向き" if s_.get("halves_same_direction") else "| 前後半で違う")
    return out


def refresh_events_only(led):
    """毎日: 前回の verify の結果は残し、台帳の新しい出来事を「まだ数えていない」として一覧に足す"""
    cur = load(OUT, None)
    if not cur:
        return
    have = {e["id"] for e in cur.get("events", [])}
    add = [{"id": e["id"], "code": e["code"], "month": e["month"], "announced": e["announced"], "time": e["time"],
            "D": e.get("reaction_day"), "kizon_sales": e["kizon_sales"], "diff_prev": e.get("diff_prev"), "groups": e["groups"],
            "kessan_same_day": e["kessan_same_day"], "ann_vs_1306": None, "after20_vs_1306": None,
            "not_counted": "前回の検証のあとの出来事（まだ数えていない）", "source": e["source"]}
           for e in led["events"] if e["id"] not in have]
    if add:
        cur["events"].extend(add)
        cur["updated"] = datetime.now(JST).isoformat(timespec="seconds")
        dump(OUT, cur)
        log(f"zairyo_getsuji.json に新しい出来事 {len(add)} を足した（集計は {cur.get('counted')} のまま）")


# ---------- 毎日の穴埋め（fill・2026-12-22） ----------
# verify は全銘柄の日足10年分が要るので手元でしか回せない。そのあいだに出た出来事は「発表」と「その後20営業日」が
# 空のままになる。fill はその出来事だけを、その銘柄と ETF 1306 の日足（yfinance・getsuji_build.py と同じ取り方）で埋める。
# 数え方は verify の本線と同じ（D の決め方・1306 の飛びを外す・銘柄の飛びを外す・小数3桁）。
# 「でたらめ」と会社ごと・型の合算はさわらない（前回の verify のまま。counted の日付も変えない）。
FILL_WINDOW_DAYS = 150      # 発表日がこれより古い出来事は見ない（日足は9か月取る）
FILL_MAX_ABS = 80.0         # 市場との差（%）がこれを超えたら様式の崩れとみなして書かない
FILL_NOTE = "集計には入っていない（発表の日と20営業日後の値は毎日の fill で数えた）"


def _clean_etf(series):
    """1306 の1日だけ桁の違う日（前後5日の中央値の半分未満・2倍超）を外す。series=[(date, close)] 日付順"""
    vals = [v for _, v in series]
    out = []
    for k, (d, v) in enumerate(series):
        w = sorted(vals[max(0, k - 2):k + 3])
        n = len(w)
        med = w[n // 2] if n % 2 else (w[n // 2 - 1] + w[n // 2]) / 2
        if med and 0.5 <= v / med <= 2:
            out.append((d, v))
    return out


def fill_events(events, px, info, last_day, today):
    """反応が空の出来事を埋める（ネットにつながない部品。テストはここを見る）。
    events: zairyo_getsuji.json の events（その場で書き換える）
    px: {"1306": {"YYYY-MM-DD": 終値}, "コード": {...}}（分割調整済みの終値）
    info: {id: {"time": ..., "habit": ...}}（台帳から。無ければ出来事の time と habit=none）
    last_day: これより後の日の足は使わない（立会中の途中の足を避ける）
    返り値: (発表を埋めた数, 20営業日後を埋めた数)"""
    from bisect import bisect_left, bisect_right
    etf_raw = sorted((d, float(v)) for d, v in (px.get(ETF) or {}).items() if v and d <= last_day)
    etf = _clean_etf(etf_raw)
    days = [d for d, _ in etf]
    ev_ = dict(etf)
    if len(days) < H_AFTER + 2:
        return 0, 0
    since = (date.fromisoformat(today) - timedelta(days=FILL_WINDOW_DAYS)).isoformat()

    def jumped(s, i0, i1):
        """verify と同じ: 前の取引日からの比が 2.5倍超・0.4倍未満の日が区間 (i0, i1] にあるか"""
        for k in range(i0 + 1, i1 + 1):
            v, p = s.get(days[k]), s.get(days[k - 1])
            if v and p and (v / p > 2.5 or v / p < 0.4):
                return True
        return False

    n_ann = n_aft = 0
    for e in events:
        if e.get("ann_vs_1306") is not None and e.get("after20_vs_1306") is not None:
            continue
        if not e.get("announced") or e["announced"] < since:
            continue
        s = px.get(e["code"]) or {}
        if not s:
            continue
        inf = info.get(e["id"]) or {}
        t = inf.get("time", e.get("time"))
        habit = inf.get("habit", "none")
        same = bool((t and is_intraday(e["announced"], t)) or (not t and habit == "intraday"))
        i = (bisect_left if same else bisect_right)(days, e["announced"])
        if i <= 0 or i >= len(days):
            continue          # 発表の日の足がまだ無い（あすの fill で）
        filled = False
        if e.get("ann_vs_1306") is None:
            a, b = s.get(days[i - 1]), s.get(days[i])
            if a and b and a > 0 and not jumped(s, i - 1, i):
                e["ann_vs_1306"] = round((b / a - 1 - (ev_[days[i]] / ev_[days[i - 1]] - 1)) * 100, 3)
                n_ann += 1
                filled = True
        if e.get("after20_vs_1306") is None and i + H_AFTER < len(days):
            a2, b2 = s.get(days[i]), s.get(days[i + H_AFTER])
            if a2 and b2 and a2 > 0 and not jumped(s, i, i + H_AFTER):
                e["after20_vs_1306"] = round((b2 / a2 - 1 - (ev_[days[i + H_AFTER]] / ev_[days[i]] - 1)) * 100, 3)
                n_aft += 1
                filled = True
        if filled:
            e["D"] = days[i]
            if "not_counted" in e:
                e["not_counted"] = FILL_NOTE
    return n_ann, n_aft


EVENT_KEYS = ("id", "code", "announced", "ann_vs_1306", "after20_vs_1306")


def fill_shape_ok(before_ids, cur):
    """書く前の様式の確かめ。崩れていたら理由の文字、よければ None"""
    import math
    if not isinstance(cur, dict) or not isinstance(cur.get("events"), list):
        return "events が無い"
    if [e.get("id") for e in cur["events"]] != before_ids:
        return "出来事の並びが変わった"
    for e in cur["events"]:
        if not all(k in e for k in EVENT_KEYS):
            return f"欄が足りない {e.get('id')}"
        for k in ("ann_vs_1306", "after20_vs_1306"):
            v = e[k]
            if v is None:
                continue
            if not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > FILL_MAX_ABS:
                return f"値がおかしい {e['id']} {k}={v}"
    return None


def fetch_px(codes):
    """銘柄と 1306 の終値（9か月・分割調整済み・配当は未調整）。getsuji_build.prices と同じ yfinance の取り方"""
    import yfinance as yf
    tick = [f"{c}.T" for c in codes] + [f"{ETF}.T"]
    df = yf.download(tick, period="9mo", interval="1d", auto_adjust=False, progress=False, group_by="ticker", threads=True)
    out = {}
    for c in list(codes) + [ETF]:
        try:
            s = df[f"{c}.T"]["Close"].dropna()
        except Exception:
            continue
        out[c] = {str(d.date()): float(v) for d, v in s.items() if v == v}
    return out


def fill():
    cur = load(OUT, None)
    if not cur or not isinstance(cur.get("events"), list):
        log("fill: zairyo_getsuji.json が無い・読めない（何もしない）")
        return 0
    now = datetime.now(JST)
    today = now.date().isoformat()
    since = (now.date() - timedelta(days=FILL_WINDOW_DAYS)).isoformat()
    todo = [e for e in cur["events"]
            if (e.get("ann_vs_1306") is None or e.get("after20_vs_1306") is None) and (e.get("announced") or "") >= since]
    if not todo:
        log("fill: 埋める出来事は無い")
        return 0
    codes = sorted({e["code"] for e in todo})
    try:
        px = fetch_px(codes)
    except Exception as ex:
        log(f"fill: 株価が取れない（前のファイルのまま）: {ex}")
        return 1
    if ETF not in px:
        log("fill: 1306 の値が無い（前のファイルのまま）")
        return 1
    # 立会の終わり（15:30）の少しあとまでは、きょうの足は途中の値なので使わない
    last_day = today if now.strftime("%H:%M") >= "16:00" else (now.date() - timedelta(days=1)).isoformat()
    led = load(LEDGER, {})
    info = {e["id"]: {"time": e.get("time"), "habit": e.get("habit", "none")} for e in led.get("events", []) if "id" in e}
    before_ids = [e.get("id") for e in cur["events"]]
    n_ann, n_aft = fill_events(cur["events"], px, info, last_day, today)
    if not (n_ann or n_aft):
        log(f"fill: 対象 {len(todo)} 件・まだ埋められる足が無い（書かない）")
        return 0
    bad = fill_shape_ok(before_ids, cur)
    if bad:
        log(f"fill: 様式が崩れたので書かない（前のファイルのまま）: {bad}")
        return 1
    cur["updated"] = now.isoformat(timespec="seconds")
    cur["filled"] = {"at": cur["updated"], "price_source": "yfinance の日足（銘柄と 1306 だけ・9か月）",
                     "note": "集計（会社ごと・型の合算・でたらめ）は counted の日の verify のまま"}
    tmp = OUT.with_suffix(".json.tmp")
    dump(tmp, cur)
    if fill_shape_ok(before_ids, load(tmp, None)):
        tmp.unlink(missing_ok=True)
        log("fill: 書いたものが読み戻せない（前のファイルのまま）")
        return 1
    tmp.replace(OUT)
    log(f"fill: 発表の日 {n_ann} 件・20営業日後 {n_aft} 件を埋めた（対象 {len(todo)} 件）→ {OUT}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["ledger", "verify", "fill"])
    ap.add_argument("--px", default=str(ROOT / ".cache" / "px10y"))
    a = ap.parse_args()
    T = load(TARGETS, {})
    if a.mode == "ledger":
        led = ledger(T, load(RECORDS, {}))
        refresh_events_only(led)
    elif a.mode == "fill":
        return fill()
    else:
        verify(T, a.px)
    return 0


if __name__ == "__main__":
    sys.exit(main())
