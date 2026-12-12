# -*- coding: utf-8 -*-
"""pxm_hist.py の小さな検査（取得はしない）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd  # noqa: E402

import pxm_hist as P  # noqa: E402

assert P.ym_add("2026-11", 1) == "2026-12"
assert P.ym_add("2026-12", 1) == "2027-01"
assert P.ym_add("2026-01", -1) == "2025-12"

s = pd.Series([100.0, float("nan"), 120.04, 130.0, 140.0],
              index=pd.to_datetime(["2025-09-01", "2025-10-01", "2025-11-01", "2025-12-01", "2026-01-01"]))
m0, cs, to = P.series(s, "2025-12")
assert m0 == "2025-09" and to == "2025-12", (m0, to)
assert cs == [100, None, 120.0, 130], cs          # 無い月は null・途中の月（2026-01）は入れない

assert not P.odd([100, None, 120, 90])
assert P.odd([100, 1200])                          # 10倍の段差
assert P.odd([100, 9])                             # 1/10 の段差
assert P.odd([0, 100])
print("test_pxm_hist: ok")
