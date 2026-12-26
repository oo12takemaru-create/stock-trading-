# -*- coding: utf-8 -*-
"""判定の検証 → docs/verify.json（株レーダー kaburadar.jp の通算成績ページが読む）

検証1 温度計: daily_scanner_v2_8_0.detect_market_regime() を過去の日付で呼び直す。
              判定ロジックは再実装しない。
検証2 AI朝刊: docs/ai_record.json（公開後の実績）を、比較対象3つと並べて採点する。
検証2A 3軸スコアの遡及: 市場内部データ（25日線超の比率・騰落レシオ）と信用・空売りの
              履歴が5年ぶん無いため、できない。できない理由をそのままJSONに入れる。

共通の作法: 比較対象を並べる／作った期間と確かめる期間を分ける／その時点の情報だけ／
            外れも全件／ルールを先に固定。
"""
import json
import sys
from pathlib import Path

import pandas as pd
import yfinance as yf
from jp_close import cut

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))
from daily_scanner_v2_8_0 import detect_market_regime  # noqa: E402

DOCS = REPO / "docs"
YEARS = 5
ORDER = ["BULLISH", "NEUTRAL", "BEARISH", "PANIC"]
RANK = {"BULLISH": 3, "NEUTRAL": 2, "BEARISH": 1, "PANIC": 0}

# ロジックの判定条件が最後に変わった日（git の履歴で確認・報告に根拠コミットを書いた）
# 温度計: 2026-10-24 に本番の判定を検証エンジン（integrated_backtest_v2_8_0）と同じルールに統一した
#   （PR #716・49e9c06f）。検証エンジンの判定条件は v2.8.0（2026-05-24・c1656782）から変わっていないので、
#   境目は 2026-05-24 のまま。根拠のコミットだけ検証エンジン側に直した。
CUT = {"radar": "2026-05-24", "score3": "2026-09-05", "gauge": "2026-08-11"}
CUT_COMMIT = {"radar": "c1656782（検証エンジン v2.8.0。本番は 2026-10-24 の 49e9c06f でこれに統一）",
              "score3": "5a4104d4", "gauge": "e5a63d56"}
RADAR_RULE_CHANGE = {"d": "2026-10-24", "commit": "49e9c06f", "rule": "bt-2026-10-24",
                     "published_file": "radar_history_published_v1.json"}

ATT = {"attack", "lean_attack"}
DEF = {"defense", "lean_defense"}


def dl(ticker, period="8y", adjust=False):
    df = cut(yf.download(ticker, period=period, progress=False, auto_adjust=adjust, threads=False))
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df.dropna(subset=["Close"])


def radar_table():
    g = {t: dl(t) for t in ("^N225", "^GSPC", "^VIX")}
    topix = dl("1306.T", adjust=True)
    med = topix["Close"].rolling(11, center=True, min_periods=3).median()
    bad = (topix["Close"] / med - 1).abs() > 0.30
    dropped = [str(d.date()) for d in topix.index[bad]]
    topix = topix[~bad]

    end = topix.index[-1]
    days = [d for d in topix.index if d >= end - pd.Timedelta(days=int(365.25 * YEARS))]
    df = pd.DataFrame([{"d": d, "regime": detect_market_regime(g, d.date())[0]}
                       for d in days]).set_index("d")

    idx, o, c = topix.index, topix["Open"], topix["Close"]
    for n in (1, 5, 20):
        vals = []
        for d in df.index:
            i = idx.get_loc(d)
            vals.append((float(c.iloc[i + n]) / float(o.iloc[i + 1]) - 1) * 100
                        if i + n < len(idx) and float(o.iloc[i + 1]) else None)
        df[f"r{n}"] = vals
    dd = []
    for d in df.index:
        i = idx.get_loc(d)
        dd.append((float(c.iloc[i + 1:i + 21].min()) / float(o.iloc[i + 1]) - 1) * 100
                  if i + 20 < len(idx) and float(o.iloc[i + 1]) else None)
    df["dd20"] = dd

    def agg(sub, label):
        s = sub.dropna(subset=["r20"])
        if not len(s):
            return None
        return {"label": label, "n": int(len(s)),
                "r1": round(s["r1"].mean(), 2), "r5": round(s["r5"].mean(), 2),
                "r20": round(s["r20"].mean(), 2), "r20_med": round(s["r20"].median(), 2),
                "up20": round((s["r20"] > 0).mean() * 100, 1),
                "dd20": round(s["dd20"].mean(), 2),
                "sankou": bool(len(s) < 30)}

    def block(sub):
        out = {"all": agg(sub, "全期間平均"), "rows": []}
        for r in ORDER:
            a = agg(sub[sub["regime"] == r], r)
            if a:
                out["rows"].append(a)
        return out

    cut = pd.Timestamp(CUT["radar"])
    df["prev"] = df["regime"].shift(1)
    worse = df[df.apply(lambda x: x["prev"] in RANK
                        and RANK[x["regime"]] < RANK[x["prev"]], axis=1)]

    # 実際に出した判定との一致（確認項目1）
    # 2026-10-24 に radar_history.json の過去分を新ルールの再計算に差し替えたので、
    # 「サイトに出した判定」は当時のまま保存した published_v1 ＋ それ以後の記録で比べる（radar_published.py）。
    # 合わなかった日は理由を2つに分ける:
    #   rule   … 当時の判定ルール（2026-10-24 より前）と今のルールの違い（再計算した値は今の呼び直しと同じ）
    #   timing … 判定を動かした時点でその日の終値が確定していなかった等（ルール変更では説明できない差）
    same = diff = 0
    diffs = []
    rule_changed = {"days": 0, "changed": 0, "pairs": {}}
    try:
        from radar_published import published_items
        hm = {x["d"]: x["regime"] for x in published_items(DOCS)}
        rc = {x["d"]: x["regime"]
              for x in json.loads((DOCS / "radar_history.json").read_text(encoding="utf-8"))["items"]
              if x.get("recalc")}
        for k, v in rc.items():
            if k in hm:
                rule_changed["days"] += 1
                if hm[k] != v:
                    rule_changed["changed"] += 1
                    pk = f"{hm[k]}→{v}"
                    rule_changed["pairs"][pk] = rule_changed["pairs"].get(pk, 0) + 1
        for d in df.index:
            k = str(d.date())
            if k in hm:
                rp = df.loc[d, "regime"]
                if hm[k] == rp:
                    same += 1
                else:
                    diff += 1
                    kind = "rule" if (k in rc and rc[k] == rp) else "timing"
                    diffs.append({"d": k, "published": hm[k], "replay": rp, "kind": kind})
    except Exception as e:
        print(f"公開した判定との突き合わせをスキップ: {e}", file=sys.stderr)

    return {
        "index": "1306.T（TOPIX連動ETF）",
        "period": [str(df.index[0].date()), str(df.index[-1].date())],
        "days": int(len(df)),
        "dropped_bars": dropped,
        "cut": CUT["radar"], "cut_commit": CUT_COMMIT["radar"],
        "built": block(df[df.index < cut]),
        "tested": block(df[df.index >= cut]),
        "whole": block(df),
        "worse": agg(worse, "判定が悪化した日"),
        "match": {"same": same, "diff": diff,
                  "pct": round(same / (same + diff) * 100, 1) if same + diff else None,
                  "diff_rule": sum(1 for x in diffs if x["kind"] == "rule"),
                  "diff_timing": sum(1 for x in diffs if x["kind"] == "timing"),
                  "rows": diffs},
        "rule_change": {**RADAR_RULE_CHANGE, **rule_changed},
    }


WINDOW = 40   # AI朝刊の比べっこは直近40日


def ai_table():
    d = json.loads((DOCS / "ai_record.json").read_text(encoding="utf-8"))
    # ★2026-12-07★ ai_record.json の rows は全部の日になった。ここの比べっこは今までどおり
    # 「直近40日」で数える（数字の意味を変えない）。窓は ai・dual・regime それぞれの直近40行（以前の ai_record.py と同じ切り方）
    rows = d["ai"]["rows"][-WINDOW:]
    ret = {r["d"]: r["ret"] for r in rows if r.get("ret") is not None}
    dual = {x["d"]: x for x in d["dual"]["rows"][-WINDOW:]}
    reg = {x["d"]: x["s"] for x in d["regime"]["rows"][-WINDOW:]}
    MAP = {"BULLISH": "attack", "BEARISH": "defense", "PANIC": "defense", "NEUTRAL": None}

    def hits(pairs, label):
        h = j = 0
        for dd, st in pairs:
            if dd not in ret or st is None:
                continue
            r = ret[dd]
            if st in ATT:
                j += 1
                h += r > 0
            elif st in DEF:
                j += 1
                h += r < 0
        return {"label": label, "hit": h, "judged": j,
                "pct": round(h / j * 100, 1) if j else None, "sankou": bool(j < 30)}

    main = hits([(r["d"], r["s"]) for r in rows], "AI朝刊（公開値）")
    comps = [
        hits([(k, v["m"]) for k, v in dual.items()], "機械の3軸だけ（AIの修正前）"),
        hits([(r["d"], "attack") for r in rows], "毎日「攻め」"),
        hits([(rows[i]["d"], rows[i - 1]["s"]) for i in range(1, len(rows))], "前日と同じ判定"),
        hits([(k, MAP.get(v)) for k, v in reg.items()], "温度計の判定そのまま"),
    ]
    RK = {"attack": 4, "lean_attack": 3, "neutral": 2, "lean_defense": 1, "defense": 0}
    down = [{"d": k, "m": v["m"], "a": v["a"], "ret": v.get("ret"),
             "ok": bool(v.get("ret") is not None and v["ret"] < 0)}
            for k, v in dual.items() if RK.get(v["a"], 9) < RK.get(v["m"], 9)]
    ok = sum(1 for x in down if x["ok"])
    return {
        "period": [rows[0]["d"], rows[-1]["d"]], "days": len(rows),
        "cut": CUT["score3"], "cut_commit": CUT_COMMIT["score3"],
        "main": main, "comparisons": comps,
        "beats_all": bool(main["pct"] is not None
                          and all(c["pct"] is None or main["pct"] > c["pct"] for c in comps)),
        "downgrades": {"rows": down, "ok": ok, "n": len(down),
                       "pct": round(ok / len(down) * 100, 1) if down else None},
    }


def main():
    out = {
        "updated": pd.Timestamp.now(tz="Asia/Tokyo").isoformat(timespec="seconds"),
        "radar": radar_table(),
        "ai": ai_table(),
        "score3_backfill": {
            "possible": False,
            "reason": "3軸スコアの入力のうち、25日線より上の銘柄の比率・騰落レシオ・"
                      "52週高値更新数（市場内部データ）と、信用買い残・大口の空売りの"
                      "銘柄別残高に、過去5年ぶんの履歴が無い。"
                      "いまある手持ちのデータでは当時のスコアを再現できないため、遡及検証はしない。",
            "instead": "2026-10-10 から docs/score3_hist.json に毎日の判定を残している。"
                       "件数がたまったら、公開後の実績として採点する。",
        },
        "crash": {"status": "未実施", "note": "傾斜計の遡及検証は未着手"},
    }
    (DOCS / "verify.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    r, a = out["radar"], out["ai"]
    print(f"verify.json: 温度計 {r['days']}日（確かめる期間 "
          f"{r['tested']['all']['n'] if r['tested']['all'] else 0}日）"
          f" / 一致率 {r['match']['pct']}% / AI朝刊 {a['main']['pct']}%"
          f"（比較対象に勝っている: {a['beats_all']}）")


if __name__ == "__main__":
    main()
