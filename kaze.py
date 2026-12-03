# -*- coding: utf-8 -*-
"""相場の風予報（温度計の週間予報・2026-12-02〜）: 毎朝、値動きの大きさ（風）の見込みを作り、答え合わせを貯める。

■ 出すもの（検証 kaburadar/_検証_週間予報 で読めたものだけ。係数は data/kaze/tables.json・後から合わせ込まない）
  - 週の「大きく動く日がある確率」（今週の残り・来週）。大きく動く＝その日の値幅（高値−安値）÷始値が、ふだん（前の250営業日の真ん中）の1.5倍を超える
  - 日ごと（今日から5営業日）の値動きの段（小・ふつう・やや大きい・大きい）と、その日に大きく動く確率
  - 温度計の温度の8割の幅（日ごと・来週末）
  - 予定されている発表（事実・docs/event_score.json の日程表）と、過去の荒れ方の倍率（差が無かったものは「過去はふだん並み」）
  - 日経平均の8割の幅（5営業日後。AI朝刊の新しい形 morning_stats.py の next_stats.json の horizon をそのまま使う＝朝の先物は #982 の15分足）
■ 出さないもの: 向き・−3%以上下げる確率・段階が変わる日・雇用統計の翌日の向き（読めなかった／強かった側＝有料用）

■ いまの朝刊とは完全に別
  読むのは next_stats.json（AI朝刊の新しい形）・docs/thermo_long_hist.json・docs/event_score.json・日経平均の日足（Yahoo）だけ。
  書くのは docs/kaze.json・docs/kaze/日付.json・docs/kaze_log.json・docs/kaze_record.json だけ（tests/test_kaze.py で確かめる）。

使い方:
  python kaze.py forecast next_stats.json --docs DIR [--asof 2026-12-01 --sample]   # 毎朝（ai-morning-prep.yml の最後）
  python kaze.py score --docs DIR                                                  # 引けのあと（thermo-plus-daily.yml）
  python kaze.py record --docs DIR                                                 # 成績の JSON だけ作り直す
"""
import argparse
import json
import math
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
TABLES = HERE / "data" / "kaze" / "tables.json"
JST = timezone(timedelta(hours=9))
WD = "月火水木金土日"
STAGE_NAMES = ["小", "ふつう", "やや大きい", "大きい"]
REG_JP = {"PANIC": "総崩れ", "BEARISH": "弱気", "NEUTRAL": "中立", "BULLISH": "強気"}

# 発表の倍率（検証 T5・値幅÷前20日の平均の真ん中どうしの比・2013年〜／SQ・月初・月末は1990年〜）。None は「過去はふだん並み」
EVENT_KIND = {
    "sq": ("メジャーSQ", 1.30),
    "fomc": ("FOMCの翌日", 1.16),
    "boj": ("日銀の会合の日", 1.13),
    "payroll": ("米雇用統計の翌日", None),
    "cpi": ("米CPIの翌日", None),
}
MONTH_FIRST = ("月初", 1.08)
MONTH_LAST = ("月末", None)
CLOSE_T = time(15, 30)


# ────────────────────────── 小道具
def sigmoid(z):
    return 1.0 / (1.0 + math.exp(-z))


def lin(w, x):
    return w[0] + sum(a * b for a, b in zip(w[1:], x))


def biz_days_from(D, n):
    """D（営業日）から n 営業日（D を含む）"""
    from jp_bizday import is_bizday, next_bizday
    out = []
    cur = D
    if not is_bizday(cur):
        cur = next_bizday(cur)
    while len(out) < n:
        out.append(cur)
        cur = next_bizday(cur)
    return out


def week_split(D):
    """今週の残り（D を含む・同じ月〜金の営業日）と来週（その次の5営業日）。返り値 (this, next, ahead15)"""
    ahead = biz_days_from(D, 15)
    wk = D.isocalendar()[:2]
    lr = sum(1 for x in ahead if x.isocalendar()[:2] == wk)
    return ahead[:lr], ahead[lr:lr + 5], ahead


def effect_day(iso, is_biz):
    """発表が値動きに出る日本の営業日: 発表の時刻のあとに引ける（15:30）最初の営業日"""
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is not None:
        dt = dt.astimezone(JST).replace(tzinfo=None)
    d = dt.date()
    if dt.time() > CLOSE_T:
        d += timedelta(days=1)
    for _ in range(15):
        if is_biz(d):
            return d
        d += timedelta(days=1)
    return None


def events_for(days, schedule, is_biz, prev_biz, next_biz):
    """days（営業日の list）に当たる発表。{date: [ {k, label, mult, src} ]}"""
    out = {d: [] for d in days}
    lo, hi = days[0] - timedelta(days=10), days[-1]
    for x in schedule or []:
        k = x.get("k")
        if k not in EVENT_KIND or not x.get("iso"):
            continue
        try:
            xd = date.fromisoformat(x["d"])
        except Exception:
            continue
        if not (lo <= xd <= hi):
            continue
        e = effect_day(x["iso"], is_biz)
        if e in out:
            lab, mult = EVENT_KIND[k]
            out[e].append({"k": k, "label": lab, "mult": mult, "src": f"{x.get('t', '')}・{xd.month}/{xd.day} {x.get('time', '')}".strip()})
    for d in days:
        if prev_biz(d).month != d.month:
            out[d].append({"k": "m_first", "label": MONTH_FIRST[0], "mult": MONTH_FIRST[1], "src": "その月の最初の営業日"})
        if next_biz(d).month != d.month:
            out[d].append({"k": "m_last", "label": MONTH_LAST[0], "mult": MONTH_LAST[1], "src": "その月の最後の営業日"})
    return out


def features_from_bars(bars):
    """bars: [(date_iso, O, H, L, C), ...]（起点の朝より前・古い順）。検証（a3_build・w0_common）と同じ数え方:
    値幅 = (高値−安値)÷始値。値の異常（値幅0.05%未満・高値=安値）は捨てる。
    ふだん = 前の250営業日の値幅の真ん中（120日以上）・前20日／前5日の平均・直近5日の騰落・250日高値からの下げ"""
    ok = [b for b in bars if b[1] and b[1] > 0 and b[2] is not None and b[3] is not None and b[2] > b[3]
          and (b[2] - b[3]) / b[1] * 100 >= 0.05 and b[4]]
    if len(ok) < 140:
        return None
    rng = [(b[2] - b[3]) / b[1] * 100 for b in ok]
    cl = [b[4] for b in ok]
    last = rng[-250:]
    s = sorted(last)
    m = len(s)
    norm = s[m // 2] if m % 2 else (s[m // 2 - 1] + s[m // 2]) / 2
    return {"norm": norm, "prng20": sum(rng[-20:]) / 20, "prng5": sum(rng[-5:]) / 5,
            "ret5": (cl[-1] / cl[-6] - 1) * 100, "dd": (cl[-1] / max(cl[-250:]) - 1) * 100,
            "last_bar": ok[-1][0], "prev_close": cl[-1]}


def xvec(f, vix, treg, feat):
    v = {"lrel20": math.log(f["prng20"] / f["norm"]), "lrel5": math.log(f["prng5"] / f["norm"]), "lvix": math.log(vix),
         "s_PANIC": float(treg == "PANIC"), "s_BEARISH": float(treg == "BEARISH"), "s_BULLISH": float(treg == "BULLISH"),
         "ret5": f["ret5"], "dd": f["dd"]}
    return [v[k] for k in feat]


def stage_of(ratio, cuts):
    return sum(ratio >= c for c in cuts)


def thermo_before(items, D):
    """D より前の最後の温度（前営業日の引けの値）"""
    Ds = D.isoformat()
    xs = [x for x in items or [] if x.get("d", "") < Ds and x.get("tc") is not None and x.get("r") in REG_JP]
    return xs[-1] if xs else None


# ────────────────────────── 朝の見込み
def forecast(D, bars, vix, thermo, schedule, T, stats=None, sample=False, made_at=None):
    """返り値: kaze.json の中身（作れなければ {"date", "missing": [...]}）"""
    from jp_bizday import is_bizday, next_bizday
    from morning_stats import prev_bizday
    out = {"v": 1, "date": D.isoformat(), "made_at": made_at or datetime.now(JST).strftime("%Y-%m-%d %H:%M"),
           "sample": sample, "missing": [], "tables_made": T["made"]}
    f = features_from_bars(bars)
    if f is None:
        out["missing"].append("n225")
    if vix is None or not (vix > 0):
        out["missing"].append("vix")
    if thermo is None:
        out["missing"].append("thermo")
    if out["missing"]:
        return out
    treg, tc = thermo["r"], float(thermo["tc"])
    X = xvec(f, vix, treg, T["feat"])
    this, nxt, ahead = week_split(D)
    days5 = ahead[:5]
    cuts = T["stage_cuts"]
    thr = T["big_mult"] * f["norm"]
    base = None
    hz = (stats or {}).get("horizon") or {}
    if hz.get("start"):
        base, base_kind = float(hz["start"]), hz.get("start_kind", "")
    else:
        base, base_kind = float(f["prev_close"]), "前日の終値"
    ev = events_for(ahead[:len(this) + len(nxt)], schedule, is_bizday, prev_bizday, next_bizday)
    out["inputs"] = {"tc": tc, "treg": treg, "treg_jp": REG_JP[treg], "thermo_date": thermo["d"], "vix": round(vix, 2),
                     "norm": round(f["norm"], 3), "prng20": round(f["prng20"], 3), "prng5": round(f["prng5"], 3),
                     "ret5": round(f["ret5"], 2), "dd": round(f["dd"], 2), "last_bar": f["last_bar"]}
    out["def"] = {"mult": T["big_mult"], "norm_pct": round(f["norm"], 2), "thr_pct": round(thr, 2),
                  "thr_yen": int(round(base * thr / 100, -1)), "base": round(base), "base_kind": base_kind,
                  "stage_cuts": cuts, "stage_names": STAGE_NAMES}
    days = []
    for k, d in enumerate(days5):
        m = T["t4"][str(k)]
        p = sigmoid(lin(m["w"], X))
        ratio = math.exp(lin(m["wo"], X))
        b = T["t1_bands"][str(k + 1)][treg]
        si = stage_of(ratio, cuts)
        days.append({"d": d.isoformat(), "wd": WD[d.weekday()], "p": round(p, 3), "ratio": round(ratio, 3), "stage_i": si,
                     "stage": STAGE_NAMES[si], "exp_rng": round(ratio * f["norm"], 2),
                     "t_lo": round(tc + b[0]), "t_hi": round(tc + b[2]),
                     "events": ev.get(d, []), "this_week": d in this})
    out["days"] = days

    def wk(ds, a):
        key = f"{a}_{len(ds)}"
        m = T["week"].get(key)
        if not ds or not m:
            return None
        return {"from": ds[0].isoformat(), "to": ds[-1].isoformat(), "n": len(ds), "dates": [x.isoformat() for x in ds],
                "p": round(sigmoid(lin(m["w"], X)), 3), "usual": m["usual"], "key": key}
    out["week"] = {"this": wk(this, 0), "next": wk(nxt, len(this))}
    h_end = len(this) + len(nxt)
    bend = T["t1_bands"].get(str(h_end), {}).get(treg)
    if nxt and bend:
        out["temp_end"] = {"d": nxt[-1].isoformat(), "h": h_end, "t_lo": round(tc + bend[0]), "t_hi": round(tc + bend[2])}
    out["events_next"] = [dict(e, d=d.isoformat()) for d in nxt for e in ev.get(d, [])]
    out["events_this"] = [dict(e, d=d.isoformat()) for d in this for e in ev.get(d, [])]
    sched_last = max((x.get("d", "") for x in schedule or []), default="")
    if not schedule:
        out["events_note"] = "予定の一覧が読めませんでした（発表の札は出していません）"
    elif sched_last < (nxt[-1] if nxt else days5[-1]).isoformat():
        out["events_note"] = f"手元の予定の一覧は {sched_last} までです"
    h5 = hz.get("5")
    if h5:
        out["n225"] = {"end_date": h5["end_date"], "lo80": h5["lo80"], "hi80": h5["hi80"], "lo50": h5["lo50"], "hi50": h5["hi50"],
                       "start": hz.get("start"), "start_kind": hz.get("start_kind"), "checked80": 81, "checked50": 54}
    out["valid_until"] = datetime.combine(next_bizday(D), time(9, 0)).strftime("%Y-%m-%dT%H:%M:00+09:00")
    return out


# ────────────────────────── 控えと答え合わせ
def log_entry(fc):
    w = fc.get("week") or {}
    e = {"date": fc["date"], "made_at": fc.get("made_at"), "sample": fc.get("sample", False),
         "norm": fc["inputs"]["norm"], "thr_pct": fc["def"]["thr_pct"], "tc": fc["inputs"]["tc"], "treg": fc["inputs"]["treg"],
         "days": [{"d": x["d"], "p": x["p"], "stage_i": x["stage_i"], "t_lo": x["t_lo"], "t_hi": x["t_hi"]} for x in fc["days"]]}
    for k in ("this", "next"):
        if w.get(k):
            e[k] = {"dates": w[k]["dates"], "p": w[k]["p"]}
    if fc.get("temp_end"):
        e["temp_end"] = {k: fc["temp_end"][k] for k in ("d", "t_lo", "t_hi")}
    return e


def add_to_log(log, fc):
    items = {x["date"]: x for x in log.get("items", [])}
    old = items.get(fc["date"])
    if old and not old.get("sample") and fc.get("sample"):
        pass                  # 本番の記録を見本で上書きしない
    elif old and old.get("graded_any"):
        pass                  # 答えが付き始めたものは書き直さない（外れも消さない）
    else:
        items[fc["date"]] = log_entry(fc)
    log["items"] = [items[k] for k in sorted(items)]
    return log


def grade(log, bars, thermo_items, today=None):
    """bars: [(d, O, H, L, C)]（引けまで）。thermo_items: thermo_long_hist.json の items。
    日ごと: その日の値幅・段・大きく動いたか・温度が幅に入ったか。週: 1日でも大きく動けばその時点で「あった」、全部の日が出て無ければ「なかった」"""
    bm = {}
    for b in bars:
        if b[1] and b[1] > 0 and b[2] is not None and b[3] is not None and b[2] > b[3] and (b[2] - b[3]) / b[1] * 100 >= 0.05:
            bm[b[0]] = (b[2] - b[3]) / b[1] * 100
    last_bar = max(bm) if bm else ""
    first_bar = min(bm) if bm else ""
    tm = {x["d"]: x.get("tc") for x in thermo_items or [] if x.get("tc") is not None}
    T = json.loads(TABLES.read_text(encoding="utf-8"))
    cuts = T["stage_cuts"]
    n_new = 0
    for e in log.get("items", []):
        thr, norm = e["thr_pct"], e["norm"]

        def act(d):
            if d in bm:
                return {"rng": round(bm[d], 3), "big": bm[d] >= thr}
            if last_bar and first_bar <= d < last_bar:
                return {"rng": None, "big": False, "no_bar": True}   # 立会が無かった（臨時の休みなど）
            return None
        for x in e.get("days", []):
            if "act" not in x:
                a = act(x["d"])
                if a is not None:
                    if a["rng"] is not None:
                        a["stage_i"] = stage_of(a["rng"] / norm, cuts)
                        a["stage_hit"] = a["stage_i"] == x["stage_i"]
                    x["act"] = a
                    n_new += 1
                    e["graded_any"] = True
            if "t_in" not in x and x["d"] in tm:
                x["tc_act"] = tm[x["d"]]
                x["t_in"] = x["t_lo"] <= tm[x["d"]] <= x["t_hi"]
        for k in ("this", "next"):
            w = e.get(k)
            if not w or "big" in w:
                continue
            acts = [act(d) for d in w["dates"]]
            if any(a and a["big"] for a in acts):
                w["big"] = True
            elif all(a is not None for a in acts):
                w["big"] = False
            if "big" in w:
                w["big_days"] = [d for d, a in zip(w["dates"], acts) if a and a["big"]]
                n_new += 1
                e["graded_any"] = True
        te = e.get("temp_end")
        if te and "t_in" not in te and te["d"] in tm:
            te["tc_act"] = tm[te["d"]]
            te["t_in"] = te["t_lo"] <= tm[te["d"]] <= te["t_hi"]
    log["graded_at"] = (today or datetime.now(JST)).strftime("%Y-%m-%d %H:%M")
    log["note"] = ("相場の風予報の控え。毎朝の見込みを残し、引けのあとに答えを付ける（外れも消さない）。"
                   "sample=true は手元で作った見本で、成績には入れない")
    return n_new


# ────────────────────────── 成績（言った確率の箱ごとの実際の割合）
def boxes(pairs, step=0.1):
    out = []
    for i in range(int(round(1 / step))):
        lo = i * step
        xs = [(p, y) for p, y in pairs if lo <= p < lo + step or (i == int(round(1 / step)) - 1 and p >= 1)]
        if not xs:
            continue
        out.append({"lo": round(lo, 2), "hi": round(lo + step, 2), "n": len(xs), "said": round(sum(p for p, _ in xs) / len(xs) * 100, 1),
                    "actual": round(sum(1 for _, y in xs if y) / len(xs) * 100, 1)})
    return out


def summary_pairs(pairs):
    hi = [y for p, y in pairs if p >= 0.6]
    lo = [y for p, y in pairs if p < 0.4]
    return {"n": len(pairs), "boxes": boxes(pairs),
            "hi60": {"n": len(hi), "yes": sum(1 for y in hi if y), "pct": round(sum(1 for y in hi if y) / len(hi) * 100) if hi else None},
            "lo40": {"n": len(lo), "no": sum(1 for y in lo if not y), "pct": round(sum(1 for y in lo if not y) / len(lo) * 100) if lo else None},
            "base": round(sum(1 for _, y in pairs if y) / len(pairs) * 100, 1) if pairs else None}


def live_record(log, base_stage):
    items = [x for x in log.get("items", []) if not x.get("sample")]
    wk, day, st, tp = [], [], [], []
    for e in items:
        w = e.get("next")
        if w and "big" in w:
            wk.append((w["p"], w["big"]))
        ds = e.get("days", [])
        if ds and ds[0].get("act") and ds[0]["act"].get("rng") is not None:
            day.append((ds[0]["p"], ds[0]["act"]["big"]))
        for x in ds:
            a = x.get("act")
            if a and a.get("rng") is not None:
                st.append((a["stage_i"] == x["stage_i"], a["stage_i"] == base_stage))
            if "t_in" in x:
                tp.append(x["t_in"])
    rec = {"since": items[0]["date"] if items else None, "mornings": len(items),
           "week_next": summary_pairs(wk), "day0": summary_pairs(day),
           "stage": {"n": len(st), "hit": sum(1 for a, _ in st if a), "pct": round(sum(1 for a, _ in st if a) / len(st) * 100) if st else None,
                     "base_pct": round(sum(1 for _, b in st if b) / len(st) * 100) if st else None},
           "temp": {"n": len(tp), "in": sum(tp), "pct": round(sum(tp) / len(tp) * 100) if tp else None}}
    return rec


def build_record(log, T):
    return {"v": 1, "updated": datetime.now(JST).strftime("%Y-%m-%d %H:%M"),
            "definition": "大きく動く＝その日の値幅（高値−安値）÷始値が、ふだん（前の250営業日の真ん中）の1.5倍を超えること。上げも下げも含む",
            "backfill": T["backfill"], "live": live_record(log, T["backfill"]["stage"]["base_stage_i"]),
            "weakness": T["weakness"]}


# ────────────────────────── 書き出し
def write_forecast(fc, docs):
    docs = Path(docs)
    (docs / "kaze").mkdir(parents=True, exist_ok=True)
    js = json.dumps(fc, ensure_ascii=False, indent=1)
    (docs / "kaze" / f"{fc['date']}.json").write_text(js, encoding="utf-8")
    latest = docs / "kaze.json"
    cur = None
    if latest.exists():
        try:
            cur = json.loads(latest.read_text(encoding="utf-8"))
        except Exception:
            cur = None
    if cur is None or cur.get("date", "") < fc["date"] or (cur.get("date") == fc["date"] and (cur.get("sample") or not fc.get("sample"))):
        latest.write_text(js, encoding="utf-8")


def read_json(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def write_log_record(log, docs):
    T = json.loads(TABLES.read_text(encoding="utf-8"))
    docs = Path(docs)
    (docs / "kaze_log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    (docs / "kaze_record.json").write_text(json.dumps(build_record(log, T), ensure_ascii=False, indent=1), encoding="utf-8")


def n225_bars(period, live):
    from morning_stats import daily
    df = daily("^N225", period, live)
    if df is None:
        return []
    out = []
    for i, r in df.iterrows():
        try:
            out.append((i.date().isoformat(), float(r.Open), float(r.High), float(r.Low), float(r.Close)))
        except Exception:
            continue
    return [b for b in out if all(v == v for v in b[1:])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["forecast", "score", "record"])
    ap.add_argument("stats", nargs="?")
    ap.add_argument("--docs", default=str(HERE / "docs"))
    ap.add_argument("--src", default=str(HERE / "docs"), help="温度計・予定の一覧を読む公開 JSON の場所")
    ap.add_argument("--asof")
    ap.add_argument("--sample", action="store_true")
    a = ap.parse_args()
    T = json.loads(TABLES.read_text(encoding="utf-8"))
    log = read_json(Path(a.docs) / "kaze_log.json", {"items": []})
    if a.cmd == "forecast":
        live = a.asof is None
        D = date.fromisoformat(a.asof) if a.asof else datetime.now(JST).date()
        stats = read_json(a.stats, None) if a.stats else None
        if stats and stats.get("date") != D.isoformat():
            print(f"::warning::next_stats の日付 {stats.get('date')} が今日 {D} と違う（日経平均の幅と VIX は使わない）")
            stats = None
        bars = [b for b in n225_bars("2y", live) if b[0] < D.isoformat()]
        vix = None
        if stats:
            vix = next((x["level"] for x in stats.get("night", []) if x["name"] == "VIX"), None)
        if vix is None:
            from morning_stats import before, daily
            v = before(daily("^VIX", "1mo", live), D)
            vix = float(v["Close"].dropna().iloc[-1]) if v is not None and len(v["Close"].dropna()) else None
        th = read_json(Path(a.src) / "thermo_long_hist.json", {}).get("items")
        sch = read_json(Path(a.src) / "event_score.json", {}).get("schedule")
        fc = forecast(D, bars, vix, thermo_before(th, D), sch, T, stats, sample=a.sample)
        if fc["missing"]:
            print(f"::warning::風予報を作れなかった（欠け: {fc['missing']}）。公開 JSON は書かない")
            sys.exit(1)
        write_forecast(fc, a.docs)
        add_to_log(log, fc)
        grade(log, bars, th)
        write_log_record(log, a.docs)
        w = fc["week"]
        print(f"kaze: {D} 今週の残り {w['this']['p'] * 100:.0f}%（{w['this']['key']}）・来週 {w['next']['p'] * 100:.0f}%（{w['next']['key']}）"
              f"・大きく動く＝{fc['def']['thr_pct']}%（約{fc['def']['thr_yen']:,}円）")
        for x in fc["days"]:
            print(f"  {x['d']}（{x['wd']}）{x['stage']} {x['p'] * 100:.0f}% 温度 {x['t_lo']}〜{x['t_hi']}℃ "
                  + "・".join(e["label"] for e in x["events"]))
    else:
        if a.cmd == "score":
            bars = n225_bars("3mo", True)
            th = read_json(Path(a.src) / "thermo_long_hist.json", {}).get("items")
            n = grade(log, bars, th)
            print(f"kaze score: 答えを付けた {n}件（日経平均の最後の足 {bars[-1][0] if bars else '—'}）")
        write_log_record(log, a.docs)


if __name__ == "__main__":
    main()
