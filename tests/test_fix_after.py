# -*- coding: utf-8 -*-
"""「その後」の値の訂正（fix_after.py・2026-12-26）のテスト

python -X utf8 tests/test_fix_after.py
（本番の場所には何も書かない。実データを一時フォルダへ写し、前の値に戻してから当てるので、訂正の前でも後でも通る）
"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fix_after as F                # noqa: E402
import kessan_react_hist as KH       # noqa: E402

NG = 0


def ok(c, label):
    global NG
    if not c:
        NG += 1
        print("  NG", label)


def rd(p):
    return json.loads(p.read_text(encoding="utf-8"))


def tree(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def run(root, now):
    with contextlib.redirect_stdout(io.StringIO()) as o:
        for part in F.PARTS:
            F.main(["--part", part, "--root", str(root)], now=datetime.fromisoformat(now + "+09:00"))
    return o.getvalue()


doc = F.load(ROOT)
with tempfile.TemporaryDirectory() as td:
    r = Path(td)
    (r / "data/corrections").mkdir(parents=True)
    (r / "docs/kessan_react_hist").mkdir(parents=True)
    (r / "docs/splits_hist").mkdir()
    shutil.copy(ROOT / F.SRC, r / F.SRC)
    for c in {x[0] for x in doc["kessan"]}:
        shutil.copy(ROOT / f"docs/kessan_react_hist/{c}.json", r / "docs/kessan_react_hist")
    for f in ("docs/holders_events.json", "docs/kaze_log.json", "docs/splits_hist/_returns.json"):
        shutil.copy(ROOT / f, r / f)

    # 前の値に戻す
    for c, key, k, old, new in doc["kessan"]:
        p = r / f"docs/kessan_react_hist/{c}.json"
        o = rd(p)
        next(e for e in o["items"] if e["key"] == key)[k] = old
        p.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    ev = rd(r / "docs/holders_events.json")
    for i, k, old, new in doc["holders"]:
        ev[i][k] = old
    (r / "docs/holders_events.json").write_text(json.dumps(ev, ensure_ascii=False), encoding="utf-8")
    log = rd(r / "docs/kaze_log.json")
    for d0, w, d, k, old, new in doc["kaze"]:
        e = next(x for x in log["items"] if x["date"] == d0)
        (next(x for x in e["days"] if x["d"] == d) if w == "days" else e[w])[k] = old
    (r / "docs/kaze_log.json").write_text(json.dumps(log, ensure_ascii=False), encoding="utf-8")
    sp = rd(r / "docs/splits_hist/_returns.json")
    for key, old, new in doc["split"]:
        sp[key] = old
    (r / "docs/splits_hist/_returns.json").write_text(json.dumps(sp, ensure_ascii=False), encoding="utf-8")
    keep = {c: rd(r / f"docs/kessan_react_hist/{c}.json") for c in {x[0] for x in doc["kessan"]}}

    out = run(r, "2026-12-28T19:00:00")
    ok("::warning::" not in out, "触らなかったものは無い\n" + out)
    ok(all(next(e for e in rd(r / f"docs/kessan_react_hist/{c}.json")["items"] if e["key"] == key)[k] == new
           for c, key, k, old, new in doc["kessan"][:80]), "決算反応に新しい値が入る")
    ev2, sp2 = rd(r / "docs/holders_events.json"), rd(r / "docs/splits_hist/_returns.json")
    ok(all(ev2[i][k] == new for i, k, old, new in doc["holders"]), "大量保有に新しい値が入る")
    ok(all(sp2[key] == new for key, old, new in doc["split"]), "分割に新しい控えが入る")
    # 直す欄のほかは変わらない
    want = {(x[0], x[1], x[2]) for x in doc["kessan"]}
    for c, o in keep.items():
        for a, b in zip(o["items"], rd(r / f"docs/kessan_react_hist/{c}.json")["items"]):
            bad = [k for k in b if a.get(k) != b[k] and (c, a["key"], k) not in want]
            ok(not bad and not {k for k in b if a.get(k) != b[k]} - KH.FILL_KEYS, f"{c} の直さない欄が変わった {bad}")
    hs = {(i, k) for i, k, *_ in doc["holders"]}
    ok(all(ev2[i] == ev[i] or any((i, k) in hs for k in ("r20", "r60")) for i in ev), "ほかの書類は不変")
    lg = rd(r / "docs/kaze_log.json")
    ok(all(a[k] == b[k] for a, b in zip(log["items"], lg["items"]) for k in ("date", "norm", "thr_pct", "tc", "treg"))
       and all(x["p"] == y["p"] and x["stage_i"] == y["stage_i"] for a, b in zip(log["items"], lg["items"])
               for x, y in zip(a["days"], b["days"])), "風予報の予報の側は不変")
    ok(sorted(p.name for p in (r / "docs/corrections").iterdir()) == sorted(f"after_{p}.json" for p in F.PARTS), "直した日")

    # 二度目は1バイトも変わらない
    t1 = tree(r)
    run(r, "2026-12-29T19:00:00")
    ok(tree(r) == t1, "二度目は1バイトも変わらない")
    # ほかの処理が書き換えたあとの値は触らない
    i, k, old, new = doc["holders"][0]
    ev2[i][k] = 999.0
    (r / "docs/holders_events.json").write_text(json.dumps(ev2, ensure_ascii=False), encoding="utf-8")
    ok("::warning::" in run(r, "2026-12-30T19:00:00") and rd(r / "docs/holders_events.json")[i][k] == 999.0, "知らない値は触らない")

print("NG" if NG else "OK", f"(不一致 {NG})")
sys.exit(1 if NG else 0)
