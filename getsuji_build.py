# -*- coding: utf-8 -*-
"""月次売上 × 株価 → docs/getsuji.json（公開・2026-12-17）

data/getsuji/records.json（getsuji_fetch.py が読んだ月次）から、会社ごとに直近12か月の数字・「なぜ」の材料・開示日・
PDF の URL をまとめ、株価の3か月（63営業日）の騰落を ETF 1306（TOPIX の代わり）と比べて並べる。

■ 載せないもの（PUBLIC リポジトリ）: メールアドレス・登録者数・鍵・サイトのアクセス数。PDF の本文（URL だけ）。
■ 株価: yfinance の日足（対象の会社＋1306.T・半年分・1回のまとめ取り）。取れなければ株価の欄を空にして数字は出す。

使い方:
  python -X utf8 getsuji_build.py [--no-price]
"""
import argparse
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
TARGETS = ROOT / "getsuji_targets.json"
RECORDS = ROOT / "data" / "getsuji" / "records.json"
OUT = ROOT / "docs" / "getsuji.json"
ETF = "1306.T"

LEGEND = {
    "kizon_sales": "既存店売上の前年比（%）", "kizon_cust": "既存店客数の前年比（%）", "kizon_price": "既存店客単価の前年比（%）",
    "zen_sales": "全店売上の前年比（%）", "zen_cust": "全店客数の前年比（%）", "zen_price": "全店客単価の前年比（%）",
    "stores": "店舗数（会社の数え方のまま）",
}


def prices(codes):
    """銘柄と 1306 の終値（半年）。値の飛び（前後の中央値の半分未満・2倍超）は外す"""
    try:
        import yfinance as yf
        from jp_close import cut
        tick = [f"{c}.T" for c in codes] + [ETF]
        df = cut(yf.download(tick, period="9mo", interval="1d", auto_adjust=False, progress=False, group_by="ticker", threads=True))
    except Exception as e:
        print(f"株価が取れない: {e}")
        return {}
    out = {}
    for t in [f"{c}.T" for c in codes] + [ETF]:
        try:
            s = df[t]["Close"].dropna()
            med = s.rolling(5, center=True, min_periods=1).median()
            s = s[(s / med).between(0.5, 2)]
            out[t] = s
        except Exception:
            continue
    return out


def rel3m(px, code):
    s, e = px.get(f"{code}.T"), px.get(ETF)
    if s is None or e is None or len(s) < 64:
        return None
    j = s.index.intersection(e.index)
    s, e = s.loc[j], e.loc[j]
    if len(s) < 64:
        return None
    r = float(s.iloc[-1] / s.iloc[-64] - 1)
    t = float(e.iloc[-1] / e.iloc[-64] - 1)
    return {"asof": str(s.index[-1].date()), "from": str(s.index[-64].date()),
            "stock_pct": round(r * 100, 1), "etf1306_pct": round(t * 100, 1), "diff_pt": round((r - t) * 100, 1)}


def ym_minus(ym, k):
    y, m = int(ym[:4]), int(ym[5:])
    m -= k
    while m <= 0:
        m += 12
        y -= 1
    return f"{y:04d}-{m:02d}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-price", action="store_true")
    a = ap.parse_args()
    T = json.loads(TARGETS.read_text(encoding="utf-8"))
    recs = json.loads(RECORDS.read_text(encoding="utf-8")) if RECORDS.exists() else {}
    by = {}
    for pid, r in recs.items():
        by.setdefault(r["code"], []).append(r)
    px = {} if a.no_price else prices([c["code"] for c in T["companies"]])
    comps, n_ok, n_bad = [], 0, 0
    for c in T["companies"]:
        rs = by.get(c["code"], [])
        ok = {}
        unread = []
        for r in sorted(rs, key=lambda r: r["disclosed"]):
            if r.get("status") == "ok":
                ok[r["month"]] = r                  # 同じ月が2本あれば新しい開示
            else:
                unread.append({"disclosed": r["disclosed"], "month": r.get("month"), "url": r["url"], "reason": r.get("reason")})
        n_ok += len(ok)
        n_bad += len(unread)
        months = sorted(ok)[-12:]
        rows = []
        for m in months:
            r = ok[m]
            row = {"m": m, **r["vals"], "disclosed": r["disclosed"], "url": r["url"]}
            if r.get("segments"):
                row["segments"] = r["segments"]
            rows.append(row)
        item = {"code": c["code"], "name": c["name"], "kind": c["kind"], "business": c["business"], "items": c["items"],
                "months": rows, "read_months": len(ok), "unread": unread[-6:]}
        if rows:
            last = ok[months[-1]]
            v = last["vals"]
            item["latest"] = {"m": months[-1], "disclosed": last["disclosed"], "url": last["url"], **v}
            # 100%超が続いている月数（月が飛んだら止める）
            n, m = 0, months[-1]
            while m in ok and ok[m]["vals"]["kizon_sales"] > 100:
                n += 1
                m = ym_minus(m, 1)
            item["streak_over100"] = n
            # なぜの材料 (a) 客数×客単価 (b) 新店の寄与 (c) 会社の言葉 (d) 業態別
            why = {}
            if "kizon_cust" in v and "kizon_price" in v:
                s, cu, pr = v["kizon_sales"], v["kizon_cust"], v["kizon_price"]
                if s > 0 and cu > 0 and pr > 0 and abs(math.log(s / 100)) > 1e-9:
                    why["cust_price"] = {"cust_pt": round(cu - 100, 1), "price_pt": round(pr - 100, 1),
                                         "cust_share_pct": round(100 * math.log(cu / 100) / math.log(s / 100))
                                         if abs(s - 100) >= 0.5 else None,
                                         "note": "既存店売上の前年比 ≒ 客数の前年比 × 客単価の前年比。share は売上の伸び（対数）のうち客数が占める割合"}
            if "zen_sales" in v:
                why["new_store_gap_pt"] = round(v["zen_sales"] - v["kizon_sales"], 1)
            if last.get("why"):
                why["company_said"] = {**last["why"], "url": last["url"], "m": months[-1],
                                       "note": "会社の月次のコメント欄から抜き出した原文（40字まで）。要約ではない"}
            if last.get("segments"):
                why["segments"] = last["segments"]
            if why:
                item["why"] = why
        p = rel3m(px, c["code"]) if px else None
        if p:
            item["price_3m"] = p
        comps.append(item)
    # 並び: 既存店の100%超が続いている月数が長く、株価の3か月が 1306 より下の会社を上に（ずれ）
    def key(x):
        gap = 1 if (x.get("streak_over100", 0) >= 3 and x.get("price_3m", {}).get("diff_pt", 0) < 0) else 0
        return (-gap, -x.get("streak_over100", 0), x.get("price_3m", {}).get("diff_pt", 0))
    comps.sort(key=key)
    out = {
        "v": 1,
        "updated": datetime.now(JST).isoformat(timespec="seconds"),
        "what": f"月次売上（既存店の前年比）と株価の3か月の動きを並べたもの（{len(comps)}社）。月次は会社が TDnet に出した PDF から機械で読んだ値",
        "legend": LEGEND,
        "price_note": "price_3m は直近63営業日の終値の騰落。etf1306_pct は TOPIX の代わりに ETF 1306 の騰落。diff_pt はその差（ポイント）",
        "gap_rule": "並び順: 既存店の前年比が3か月以上続けて100%超で、株価の3か月が 1306 より下の会社を先に（事実を並べただけ。この先の値動きは言っていない）",
        "read_note": "読めなかった開示は数字を作らず unread に理由を残す。前年比が30〜300%の外の値は捨てる。対象月が開示日の前月・当月でないものは使わない",
        "source": "TDnet・JPX 上場会社情報サービスの各社の月次開示（PDF の URL を各月に付けた）。株価は yfinance",
        "read_count": {"ok": n_ok, "unread": n_bad},
        "companies": comps,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{OUT}: {len(comps)}社・読めた {n_ok}・読めず {n_bad}")


if __name__ == "__main__":
    main()
