# -*- coding: utf-8 -*-
"""株式分割の「権利落ち後20日」の訂正（split_fix.py・2026-12-26）のテスト

python -X utf8 tests/test_split_fix.py
（本番の場所には何も書かない。実データを読み、前の値に戻してから当てるので、訂正の前でも後でも通る）
"""
import copy
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import split_fix as F                # noqa: E402

NG = 0


def ok(c, label):
    global NG
    if not c:
        NG += 1
        print("  NG", label)


doc = json.loads(F.SRC.read_text(encoding="utf-8"))
items = doc["items"]
real = json.loads((ROOT / "docs/splits_hist/_returns.json").read_text(encoding="utf-8"))
ok(len(items) == 42 and len({k for k, *_ in items}) == 42, "42件・重なりなし")
ok(all(k in real for k, *_ in items), "控えに全部ある")
# 動くのは個別株の側だけ（TOPIX の側は同じ）。小数2桁の丸めの差は許す
ok(all(abs((o[0] - o[1]) - (n[0] - n[1])) < 0.03 for _, o, n in items), "TOPIX の側は変わらない")

old = copy.deepcopy(real)
for k, o, _ in items:
    old[k].update(zip(F.KEYS, o))
with tempfile.TemporaryDirectory() as td:
    m = Path(td) / "_fix_post20.json"
    c = copy.deepcopy(old)
    ok(F.apply(c, m, now=datetime(2026, 12, 28, 21, 0, tzinfo=F.JST)) == (42, 0, 0), "42件直る")
    ok(all([c[k][x] for x in F.KEYS] == n for k, _, n in items), "正しい値になる")
    tgt = {k for k, *_ in items}
    ok(all(c[k] == old[k] for k in old if k not in tgt), "ほかの銘柄は変わらない")
    ok(all({x: v for x, v in c[k].items() if x not in F.KEYS} == {x: v for x, v in old[k].items() if x not in F.KEYS}
           for k in tgt), "ほかの欄は変わらない")
    b, c2 = m.read_bytes(), copy.deepcopy(c)
    ok(F.apply(c2, m) == (0, 42, 0) and c2 == c and m.read_bytes() == b, "二度目は何も変わらない")
    k0 = items[0][0]
    d = copy.deepcopy(old)
    d[k0]["post20"] = 99.9
    ok(F.apply(d, m) == (41, 0, 1) and d[k0]["post20"] == 99.9, "前の値と違うものは触らない")
    m2 = Path(td) / "none.json"
    ok(F.apply({}, m2) == (0, 0, 42) and not m2.exists(), "控えが無ければ日付も書かない")

print("OK" if not NG else f"NG {NG}件")
sys.exit(1 if NG else 0)
