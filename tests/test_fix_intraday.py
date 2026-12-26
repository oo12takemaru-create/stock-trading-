# -*- coding: utf-8 -*-
"""取引時間中の株価で作った記録の訂正（fix_intraday.py・2026-12-26）のテスト

python -X utf8 tests/test_fix_intraday.py
（本番の場所には何も書かない。必要なファイルだけ一時フォルダへ写して動かす。実データに当てるので、訂正の前でも後でも通る）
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
import fix_intraday as F             # noqa: E402
import stophigh as SH                # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want}\n     実際={got}")


def tree(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def run(root, now):
    with contextlib.redirect_stdout(io.StringIO()) as o:
        for part in ("prices", "v1", "v2"):
            F.main(["--part", part, "--root", str(root)], now=datetime.fromisoformat(now + "+09:00"))
    return o.getvalue()


doc = F.load()
with tempfile.TemporaryDirectory() as T:
    T = Path(T)
    for p in (F.SRC, "docs/ledger/2026-11.jsonl", "docs/ledger/2026-12.jsonl", "docs/stophigh_hist/2026-11.jsonl",
              "docs/stophigh_hist/2026-12.jsonl", "docs/kaiji_after/2026-11.json", "docs/kaiji_after/2026-12.json",
              "data/ledger2/events/2026-12.jsonl", "data/ledger2/scores/2026-12.jsonl"):
        (T / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / p, T / p)
    before = tree(T)
    log = run(T, "2026-12-28T19:30:00")
    eq("::warning::" in log, False, "前の値と違って触らなかったものが無い")
    once = tree(T)
    run(T, "2027-01-05T19:30:00")
    eq(tree(T) == once, True, "二度目は1バイトも変わらない（月をまたいでも）")

    k = "data/ledger2/events/2026-12.jsonl".replace("/", str(Path("a/b"))[1])
    eq(once[k], before[k], "台帳 v2 の出来事の行は触らない")
    sc = F.jl(T / "data/ledger2/scores/2026-12.jsonl")
    inv = [r["event_id"] for r in sc if r.get("anomaly") == "intraday"]
    eq((len(inv), len(set(inv))), (len(doc["v2"]["event_ids"]),) * 2, "台帳 v2 の印は1件ずつ")

    # v1: 行は減らない・採点以外の欄は変わらない・値は訂正ファイルのとおり
    old = {r["id"]: r for m in ("11", "12") for r in F.jl(ROOT / f"docs/ledger/2026-{m}.jsonl")}
    new = {r["id"]: r for m in ("11", "12") for r in F.jl(T / f"docs/ledger/2026-{m}.jsonl")}
    eq(list(new), list(old), "台帳 v1 の行と並びは同じ")
    keys = {(i, k_) for i, k_, _, _ in doc["v1"]["scores"]}
    eq([i for i in old if any(old[i].get(k_) != new[i].get(k_) and (i, k_) not in keys
                              for k_ in set(old[i]) | set(new[i]))], [], "台帳 v1 で直す欄のほかは同じ")
    eq([x for x in doc["v1"]["scores"] if x[3] is not None and new[x[0]][x[1]] != x[3]], [], "台帳 v1 の値")
    eq(set(doc["v1"]["exclude"]) - set(new), set(), "外す id はすべて台帳 v1 にある")

    # ストップ高・安: 件数は同じ・書き直した行が効く・前の行も残る
    o_, n_ = (sum((F.jl(r / f"docs/stophigh_hist/2026-{m}.jsonl") for m in ("11", "12")), []) for r in (ROOT, T))
    eq(len(SH.merge(n_)), len(SH.merge(o_)), "ストップの件数は変わらない")
    eq([r for r in o_ if r not in n_], [], "ストップの前の行は残る")
    mg = SH.merge(n_)
    eq([(r["d"], r["c"]) for r in doc["stophigh"]["rows"] if r["t"] == "ev" and mg[(r["d"], r["c"])]["cl"] != r["cl"]],
       [], "ストップの終値")
    eq([(r["d"], r["c"]) for r in doc["stophigh"]["rows"] if r["t"] == "fu" and mg[(r["d"], r["c"])]["fu"]["n5c"] != r["n5c"]],
       [], "ストップの5日後")

    # 予兆の集計は印の付いた出来事を数えない
    import yochou                    # noqa: E402
    ev, scores = yochou.load_all(T / "data/ledger2")
    eq({i for i, _ in scores} & set(inv), set(), "集計に入らない")
    eq(set(inv) <= set(ev), True, "出来事としては残る")
    eq(set(inv) <= set(yochou.load_invalid(T / "data/ledger2")), True, "理由が引ける")

# 宝探し: 直した版は元の記録と同じ形
for d, x in doc["treasure"].items():
    a, b = (json.loads((ROOT / "docs/treasure_hist" / s / f"{d}.json").read_text(encoding="utf-8")) for s in ("", "fixed"))
    eq(set(b) - set(a), {"fix"}, f"宝探し {d} の形")
    eq((len(b["quiet"]), b["card"]["c"]), (x["new"]["quiet"], x["new"]["card"]), f"宝探し {d} の件数")

print("OK" if not NG else f"NG {NG}件")
sys.exit(1 if NG else 0)
