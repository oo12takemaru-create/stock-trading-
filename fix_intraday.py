# -*- coding: utf-8 -*-
"""取引時間中の途中の株価で作った記録の訂正（2026-12-26 作成）

■ 何を直すか（材料は data/corrections/20261226_intraday.json。前の値も全部そこに残る）
  GitHub の定時が遅れて取引時間中に走り、2026-12-10・11・15・16 の途中の株価を終値として記録していた。
  書き込み側の守りは #1170 と jp_close.py。ここは、もう書かれた分だけを直す。

■ 直し方
  --part v2（ledger-daily.yml の答え合わせの前）
    台帳 v2: 終値では条件に当てはまらない出来事に、答えの側（scores/）で status=invalid・anomaly=intraday の行を足す。
             出来事の行（events/）は触らない。集計（yochou.load_all）は anomaly の付いた出来事を数えない
  --part v1（ledger-daily.yml の採点の前）
    台帳 v1: 誤った r5/r20 を、終値で計算した値に入れ直す（照合できなかった分は空に戻し、次の採点で埋まる）。
             行は消さない。集計から外す id は訂正ファイルにあり、excluded_v1() で読む
  --part prices（movers-daily.yml の stophigh.py の前）
    ストップ高・安の履歴: void ＋ 正しい行 ＋ 正しい答え（fu）を追記。前の行は残る
    開示のあとの値動き: 誤った n1/n5 を入れ直す
  本来は条件に当てはまっていたのに記録に無い出来事は、後から足さない（件数だけ訂正ファイルの missing に残す）。
  宝探しの3日分の正しい版は docs/treasure_hist/fixed/（元の記録はそのまま。treasure_daily.py が読む）。

■ 何度動かしても同じ
  値は「前の値と一致するときだけ」入れ替える。足す行は、もうあれば足さない。直すものが無ければファイルに触らない。
  直した日は docs/corrections.json に1回だけ書く（サイトが「直した」と言ってよいかの目印）

使い方: python -X utf8 fix_intraday.py --part v1|v2|prices [--root <試験用の置き場所>] [--dry-run]
"""
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
JST = timezone(timedelta(hours=9))
SRC = "data/corrections/20261226_intraday.json"
ID = "intraday_20261226"


def load(root=HERE):
    p = Path(root) / SRC
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def excluded_v1(root=HERE):
    """台帳 v1 で集計から外す行の id（終値では条件に当てはまらなかったもの）"""
    return set((load(root).get("v1") or {}).get("exclude") or [])


def jl(p):
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def line(r):
    return json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n"


def append(p, rows, dry):
    if not rows or dry:
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.writelines(line(r) for r in rows)


def swap(cur, old, new):
    """(入れる値, 状態)。前の値のままなら入れ替え、もう正しければ何もしない。どちらでもなければ触らない"""
    if cur == new:
        return cur, "済み"
    if cur == old:
        return new, "直した"
    return cur, "触らない"


def fix_v2(root, doc, now, dry):
    base = root / "data" / "ledger2"
    want = doc["v2"]["event_ids"]
    dates = {e["event_id"]: e["date"] for m in sorted({x[:6] for x in want})
             for e in jl(base / "events" / f"{m[:4]}-{m[4:]}.jsonl")}
    done = {r["event_id"] for f in sorted((base / "scores").glob("*.jsonl")) for r in jl(f) if r.get("anomaly")}
    rows = [{"event_id": i, "date": dates[i], "status": "invalid", "anomaly": "intraday",
             "reason": doc["v2"]["reason"], "scored_at": now.isoformat(timespec="seconds")}
            for i in want if i in dates and i not in done]
    append(base / "scores" / f"{now:%Y-%m}.jsonl", rows, dry)
    lost = [i for i in want if i not in dates]
    print(f"台帳 v2: 集計から外す印 {len(rows)}件を追記（印つき {len(want) - len(rows) - len(lost)}件・出来事が無い {len(lost)}件）")
    return len(rows), len(lost)


def fix_v1(root, doc, now, dry):
    by = {}
    for i, k, old, new in doc["v1"]["scores"]:
        by.setdefault(i, []).append((k, old, new))
    n = {"直した": 0, "済み": 0, "触らない": 0}
    seen = set()
    for m in sorted({i[:6] for i in by}):
        f = root / "docs" / "ledger" / f"{m[:4]}-{m[4:]}.jsonl"
        rows, hit = jl(f), 0
        for r in rows:
            for k, old, new in by.get(r["id"], []):
                seen.add(r["id"])
                # 空に戻した分は、次の採点で終値から埋まる（済みとして扱い、もう触らない）
                r[k], st = swap(r.get(k), old, new)
                n["済み" if new is None and st == "触らない" else st] += 1
                hit += st == "直した"
        if hit and not dry:
            f.write_text("".join(line(r) for r in rows), encoding="utf-8", newline="\n")
    lost = len(set(by) - seen)
    print(f"台帳 v1 の採点: {n}・行が無い {lost}件")
    return n["直した"], n["触らない"] + lost


def fix_stophigh(root, doc, now, dry):
    add = 0
    by = {}
    for r in doc["stophigh"]["rows"]:
        by.setdefault(r["d"][:7], []).append(r)
    for m, rows in sorted(by.items()):
        f = root / "docs" / "stophigh_hist" / f"{m}.jsonl"
        have = {(r["t"], r["d"], r["c"]) for r in jl(f) if r.get("fix") == ID}
        new = [r for r in rows if (r["t"], r["d"], r["c"]) not in have]
        append(f, new, dry)
        add += len(new)
    print(f"ストップ高・安の履歴: {add}行を追記")
    return add, 0


def fix_kaiji(root, doc, now, dry):
    n = {"直した": 0, "済み": 0, "触らない": 0}
    by = {}
    for x in doc["kaiji_after"]:
        by.setdefault(x[0][:7], []).append(x)
    for m, xs in sorted(by.items()):
        f = root / "docs" / "kaiji_after" / f"{m}.json"
        st = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        hit = 0
        for d, c, k, old, new in xs:
            rec = ((st.get("days") or {}).get(d) or {}).get(c)
            if rec is None:
                n["触らない"] += 1
                continue
            rec[k], s = swap(rec.get(k), old, new)
            n[s] += 1
            hit += s == "直した"
        if hit and not dry:
            f.write_text(json.dumps(st, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    print(f"開示のあとの値動き: {n}")
    return n["直した"], n["触らない"]


PARTS = {"v1": (fix_v1,), "v2": (fix_v2,), "prices": (fix_stophigh, fix_kaiji)}


def mark(root, part, now, dry):
    """docs/corrections.json に、その部分を直した日を1回だけ書く"""
    p = root / "docs" / "corrections.json"
    try:
        o = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        o = {"note": "記録の訂正を反映した日（サイトの「訂正の記録」が読む）", "items": {}}
    it = o["items"].setdefault(ID, {})
    if part in it or dry:
        return
    it[part] = now.isoformat(timespec="seconds")
    p.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main(argv=None, now=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", choices=sorted(PARTS), required=True)
    ap.add_argument("--root", default=str(HERE))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    root, now = Path(a.root), now or datetime.now(JST)
    doc = load(root)
    if not doc:
        print(f"{SRC} が無い（何もしない）")
        return 0
    left = 0
    for fn in PARTS[a.part]:
        left += fn(root, doc, now, a.dry_run)[1]
    if left:
        print(f"::warning::前の値と違っていて触らなかったものが {left}件ある")
    mark(root, a.part, now, a.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
