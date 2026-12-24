# -*- coding: utf-8 -*-
"""月次売上 × 株価（世の中の動きと株価のずれ 第1弾）: 月次の PDF を取って数字を読む（2026-12-17）

■ 何をするか
  getsuji_targets.json の会社（2026-12-22 に足して増えた）について、月次の開示（既存店売上の前年比など）の PDF を取り、
  既存店売上・客数・客単価・全店売上・店舗数・対象月と、会社自身のコメントの1文（40字まで）、業態別の内訳を読む。
  読めなかった開示は「読めず」と理由を残し、数字を作らない。

■ 取る先
  daily    : 収集側が毎日残している TDnet の一覧（docs/tdnet_hist/・docs/tdnet_list.json）の表題から月次を拾う。
             一覧の取得は増やさない。増えるのは月次の PDF だけ（月に1社1本）。
  backfill : JPX 上場会社情報サービスの会社ごとの開示一覧（2016年11月ごろ〜）から --since 以降を拾う。1社3回＋PDF。
             同じ一覧から決算短信の開示日も data/getsuji/kessan_days.json に控える（材料カルテの「決算と同じ日」の判定用）。

■ 取り方の約束（getsuji_jpx.py）
  1本ごとに 2.5秒空ける・同じ PDF は二度取らない（data/getsuji/fetched.json に控える）・UA はサイト名だけ。
  PDF は .cache/getsuji_pdf/（リポジトリの外）。公開するのは URL と読んだ数字だけ。

■ 出力（docs の外。公開用の形は getsuji_build.py が作る）
  data/getsuji/fetched.json : 取った PDF の一覧（id → 会社・開示日・表題・URL・取った日・結果）
  data/getsuji/records.json : 読んだ結果（id → 対象月・数字・なぜの材料・業態別・読めず の理由）

使い方:
  python -X utf8 getsuji_fetch.py daily [--days 40]
  python -X utf8 getsuji_fetch.py backfill [--since 2023-10-01] [--codes 3547,3193]
  python -X utf8 getsuji_fetch.py reparse          # 手元の PDF（.cache）だけで読み直す（取得しない）
"""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import getsuji_jpx as J
import getsuji_parse as P

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
TARGETS = ROOT / "getsuji_targets.json"
DATA = ROOT / "data" / "getsuji"
FETCHED = DATA / "fetched.json"
RECORDS = DATA / "records.json"
KESSAN_DAYS = DATA / "kessan_days.json"
KESSAN_RE = r"決算短信"
KESSAN_NOT = r"訂正|Summary|Consolidated|Financial|補足|説明"
HIST = ROOT / "docs" / "tdnet_hist"
TLIST = ROOT / "docs" / "tdnet_list.json"


def log(*a):
    print(*a, flush=True)


def load(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def save(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")


def targets():
    t = json.loads(TARGETS.read_text(encoding="utf-8"))
    return t, {c["code"]: c for c in t["companies"]}


def is_monthly(title, comp, T):
    t = P.nz(title)
    if re.search(T["title_not"], t):
        return False
    return bool(re.search(comp.get("title_re") or T["title_re"], t))


def from_tdnet(days, T, comps):
    """TDnet の一覧の記録（tdnet_hist・tdnet_list）から月次の開示"""
    out = {}
    files = sorted(HIST.glob("????-??-??.json"))[-days:]
    for f in files:
        j = load(f, {})
        cols = j.get("cols") or []
        base = j.get("pdf_base") or J.TDNET
        for r in j.get("rows", []):
            row = dict(zip(cols, r))
            c4 = str(row.get("c", ""))[:4]
            if c4 in comps and is_monthly(row.get("ti", ""), comps[c4], T):
                out[row["id"]] = {"code": c4, "date": j["d"], "title": row["ti"], "url": f"{base}{row['id']}.pdf", "src": "tdnet"}
                if row.get("t"):
                    out[row["id"]]["time"] = row["t"]       # 発表の時刻（TDnet の一覧。材料カルテの「発表」の日を決める）
    tl = load(TLIST, {})
    for day in tl.get("days", []) if isinstance(tl, dict) else []:
        for it in day.get("items", []):
            c4 = str(it.get("code", ""))[:4]
            if c4 in comps and is_monthly(it.get("title", ""), comps[c4], T) and it.get("id"):
                out.setdefault(it["id"], {"code": c4, "date": day.get("d"), "title": it["title"], "url": it["pdf_url"], "src": "tdnet"})
    return out


def from_jpx(codes, since, T, comps):
    """JPX の一覧から月次の開示。ついでに同じ一覧の「決算短信」の開示日を data/getsuji/kessan_days.json に控える
    （決算発表と同じ日の月次を集計から外すため。取得は増えない）"""
    out = {}
    kd = load(KESSAN_DAYS, {})
    for c in codes:
        try:
            rows = J.jpx_list(c)
        except Exception as e:
            log(f"  {c} JPX の一覧が取れない: {e}")
            continue
        ks = {r["date"] for r in rows if re.search(KESSAN_RE, r["title"]) and not re.search(KESSAN_NOT, r["title"])}
        kd[c] = sorted(set(kd.get(c, [])) | ks)
        save(KESSAN_DAYS, kd)
        n = 0
        for r in rows:
            if r["date"] >= since and is_monthly(r["title"], comps[c], T):
                out[r["id"]] = {"code": c, "date": r["date"], "title": r["title"], "url": r["url"], "src": "jpx"}
                n += 1
        log(f"  {c} JPX 一覧 {len(rows)}件 → 月次 {n}件")
    return out


def parse_one(item, b, comp):
    """PDF 1本 → 読んだ結果。読めなければ status=読めず と理由"""
    rec = {"code": item["code"], "disclosed": item["date"], "title": item["title"], "url": item["url"]}
    if item.get("time"):
        rec["time"] = item["time"]
    try:
        pw, tx = J.pdf_words(b)
    except Exception as e:
        rec.update(status="読めず", reason=f"PDF を開けない: {e}")
        return rec
    if not any(t.strip() for t in tx):
        rec.update(status="読めず", reason="文字が入っていない PDF（画像だけ）")
        return rec
    ym = None if comp.get("month_from") == "prev" else P.target_month(item["title"], item["date"])
    guessed = ym is None
    if guessed:
        ym = P.prev_month(item["date"])
    rec["month"] = ym
    if not P.month_ok(ym, item["date"]):
        rec.update(status="読めず", reason=f"対象月 {ym} が開示日 {item['date']} の前月・当月でない")
        return rec
    vals, which = P.read_company(pw, tx, int(ym[5:]), comp["read"], item["date"])
    vals, bad = P.check(vals)
    if guessed and vals:
        rec["month_note"] = "表題に月が無い（または決算期だけ）ので開示日の前月とした"
    segs = {}
    for s in comp.get("segments", []):
        sv, _ = P.read_company(pw, tx, int(ym[5:]), s["read"], item["date"])
        sv, sbad = P.check(sv)
        if sv:
            segs[s["name"]] = sv
        bad += [f"{s['name']}: {x}" for x in sbad]
    # 客数×客単価との突き合わせ（2026-12-18）: 3つとも読めて、既存店売上の前年比が 客数×客単価 と2ポイント超ずれるなら
    # 列の取り違えの恐れがあるので既存店売上を使わない（読めなければ数字を作らない）
    if all(k in vals for k in ("kizon_sales", "kizon_cust", "kizon_price")):
        calc = vals["kizon_cust"] * vals["kizon_price"] / 100
        if abs(calc - vals["kizon_sales"]) > 2.0:
            bad.append(f"既存店売上 {vals['kizon_sales']} が 客数×客単価 {calc:.1f} と合わない")
            vals.pop("kizon_sales")
    rec["vals"] = vals
    if segs:
        rec["segments"] = segs
    w = P.why_line(tx)
    if w:
        rec["why"] = w
    if bad:
        rec["dropped"] = bad
    if "kizon_sales" not in vals:
        rec.update(status="読めず", reason="既存店売上の前年比が読めなかった" + ("（" + "・".join(bad) + "）" if bad else ""))
    else:
        rec.update(status="ok", read_as=which, read_type=comp["read"][which]["type"])
        if comp["read"][which].get("measure"):
            rec["measure"] = comp["read"][which]["measure"]      # 何の数字か（書式・範囲が年で変わる会社）
        # 翌月の確かめ用: 同じ PDF の表から前の月の既存店前年比も読んでおく（文の型は前の月を読めないので読まない）
        if rec["read_type"] != "text":
            pm = P.prev_month(ym + "-15")
            pv, _ = P.read_company(pw, tx, int(pm[5:]), [comp["read"][which]])
            pv, _ = P.check(pv)
            if "kizon_sales" in pv:
                rec["prev"] = {"m": pm, "kizon_sales": pv["kizon_sales"]}
    return rec


MAX_FAILS = 3   # 取れなかった PDF は、あとの回で3回まで取り直す（2026-12-18 直し: 前は「取れず」も控えに入り二度と取らなかった）


def skip_fetch(entry):
    """控え（fetched.json の1件）から、この PDF を取らずに飛ばすか。
    取れた PDF は二度取らない。「取れず」は失敗が MAX_FAILS 回に届くまで取り直す"""
    if not entry:
        return False
    if str(entry.get("result", "")).startswith("取れず"):
        return entry.get("fails", 1) >= MAX_FAILS
    return True


TOL = 1.0      # 翌月の表との食い違いの許し（速報の小さな直しは入る）


def cross_check(records):
    """月 m の記録を、翌月の開示の表にある「前の月」の値と突き合わせる。1ポイントを超えて食い違えば読めずにする"""
    by = {}
    for pid, r in records.items():
        if r.get("status") == "ok":
            by.setdefault((r["code"], r["month"]), []).append(pid)
    n_ok = n_bad = 0
    for pid, r in records.items():
        pv = r.get("prev")
        if r.get("status") != "ok" or not pv:
            continue
        for qid in by.get((r["code"], pv["m"]), []):
            q = records[qid]
            if q.get("status") != "ok":
                continue
            d = abs(q["vals"]["kizon_sales"] - pv["kizon_sales"])
            if d <= TOL:
                q["checked"] = "翌月の表と一致" if d <= 0.15 else f"翌月の表と{d:.1f}ポイント差（速報の直しの範囲）"
                n_ok += 1
            else:
                q.update(status="読めず", reason=f"翌月の開示の表の値（{pv['kizon_sales']}）と食い違う（{q['vals']['kizon_sales']}）。読み違いの恐れがあるので使わない")
                n_bad += 1
    return n_ok, n_bad


def run(items, T, comps, refetch=False, cache_only=False):
    fetched = load(FETCHED, {})
    records = load(RECORDS, {})
    now = datetime.now(JST).isoformat(timespec="seconds")
    new = 0
    for pid, it in sorted(items.items(), key=lambda kv: kv[1]["date"]):
        comp = comps.get(it["code"])
        if not comp:
            continue
        if not is_monthly(it["title"], comp, T):
            records.pop(pid, None)                # 表題の決まりを直して外れたもの（説明動画など）は記録から外す
            continue
        cached = (J.CACHE / f"{pid}.pdf").exists()
        if not cached and not refetch and skip_fetch(fetched.get(pid)):
            continue                              # 前に取った（手元に PDF が無くても二度は取らない）
        if cache_only and not cached:
            continue
        try:
            b, got = J.pdf_bytes(pid, it["url"], it["code"])
        except Exception as e:
            fails = (fetched.get(pid) or {}).get("fails", 0) + 1
            fetched[pid] = {**it, "fetched": now, "result": f"取れず: {e}", "fails": fails}
            log(f"  {it['code']} {it['date']} 取れず: {e}")
            continue
        if got:
            new += 1
            fetched[pid] = {**it, "fetched": now}
        elif pid not in fetched:
            fetched[pid] = {**it, "fetched": "手元の写し"}
        rec = parse_one(it, b, comp)
        rec["src"] = it["src"]
        records[pid] = rec
        fetched[pid]["result"] = rec["status"]
        if got:
            save(FETCHED, fetched)                # 途中で止まっても取った一覧は残す
    for r in records.values():                    # 突き合わせはやり直すので、前回の結果を戻す
        if r.get("reason", "").startswith("翌月の開示の表の値"):
            r["status"] = "ok"
            r.pop("reason", None)
        r.pop("checked", None)
    c_ok, c_bad = cross_check(records)
    log(f"翌月の表との突き合わせ: 合う {c_ok}・食い違いで外した {c_bad}")
    save(FETCHED, fetched)
    save(RECORDS, records)
    ok = sum(1 for r in records.values() if r.get("status") == "ok")
    log(f"新しく取った PDF {new}本 / 記録 {len(records)}件（読めた {ok}・読めず {len(records) - ok}）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["daily", "backfill", "reparse"])
    ap.add_argument("--days", type=int, default=40)
    ap.add_argument("--since", default="2023-10-01")
    ap.add_argument("--codes", default="")
    a = ap.parse_args()
    T, comps = targets()
    codes = [c for c in a.codes.split(",") if c] or list(comps)
    if a.mode == "daily":
        items = from_tdnet(a.days, T, {c: comps[c] for c in codes})
        log(f"TDnet の一覧から月次 {len(items)}件")
        run(items, T, comps)
    elif a.mode == "backfill":
        items = from_jpx(codes, a.since, T, comps)
        log(f"JPX の一覧から月次 {len(items)}件")
        run(items, T, comps)
    else:
        fetched = load(FETCHED, {})
        items = {pid: {k: v[k] for k in ("code", "date", "title", "url", "src", "time") if k in v} for pid, v in fetched.items()
                 if v.get("code") in codes}
        run(items, T, comps, cache_only=True)


if __name__ == "__main__":
    sys.exit(main())
