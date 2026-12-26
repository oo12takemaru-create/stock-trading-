# -*- coding: utf-8 -*-
"""取引時間中の途中の株価で入った「その後」の値の訂正（2026-12-26 作成）

■ 何を直すか（材料は data/corrections/20261226b_after.json。前の値も全部そこに残る）
  GitHub の定時が遅れて取引時間中に走り、答えの日の途中の株価を終値として記録していた。守りは jp_close.py（#1171）。
  値が最初に入ったコミットの時刻を1件ずつたどり、答えの日の取引時間中（15:45 より前）だったものだけを直す。
  台帳・ストップ高安・開示のあと・宝探しは fix_intraday.py（#1172）。ここはそれとは独立に動く。

  --part kessan（kessan-react-hist.yml） 決算反応の履歴の反応日の終値・騰落・出来高倍率・5日後・20日後
  --part holders（holders-daily.yml）    大量保有の新規報告の 20・60営業日後
  --part split（split-daily.yml）        株式分割の計算済みの控え（1件ごと入れ替え。まとめは split_score.py が作り直す）
  --part kaze（thermo-plus-daily.yml）   相場の風予報の答え（予報の側は触らない。成績は kaze.py が作り直す）

■ 何度動かしても同じ
  値は「前の値と一致するときだけ」入れ替える。直すものが無ければファイルに触らない。
  直した日は docs/corrections/after_<part>.json に1回だけ書く（サイトの「訂正の記録」が読む。
  違うワークフローが同じファイルを同時に書いて push が止まらないように、別々のファイルにしている）

使い方: python -X utf8 fix_after.py --part kessan|holders|split|kaze [--root <試験用の置き場所>] [--dry-run]
"""
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
JST = timezone(timedelta(hours=9))
SRC = "data/corrections/20261226b_after.json"


def load(root=HERE):
    p = Path(root) / SRC
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def swap(cur, old, new):
    """(入れる値, 状態)。前の値のままなら入れ替え、もう正しければ何もしない。どちらでもなければ触らない"""
    if cur == new:
        return cur, "済み"
    if cur == old:
        return new, "直した"
    return cur, "触らない"


def fix_kessan(root, doc, dry):
    n = {"直した": 0, "済み": 0, "触らない": 0}
    by = {}
    for x in doc["kessan"]:
        by.setdefault(x[0], []).append(x)
    for c, xs in sorted(by.items()):
        f = root / "docs" / "kessan_react_hist" / f"{c}.json"
        o = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"items": []}
        recs = {e["key"]: e for e in o["items"]}
        hit = 0
        for _, key, k, old, new in xs:
            e = recs.get(key)
            if e is None:
                n["触らない"] += 1
                continue
            e[k], s = swap(e.get(k), old, new)
            n[s] += 1
            hit += s == "直した"
        if hit and not dry:
            f.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"決算反応の履歴: {n}")
    return n["直した"], n["触らない"]


def fix_holders(root, doc, dry):
    f = root / "docs" / "holders_events.json"
    ev = json.loads(f.read_text(encoding="utf-8"))
    n = {"直した": 0, "済み": 0, "触らない": 0}
    for i, k, old, new in doc["holders"]:
        if i not in ev:
            n["触らない"] += 1
            continue
        ev[i][k], s = swap(ev[i].get(k), old, new)
        n[s] += 1
    if n["直した"] and not dry:
        f.write_text(json.dumps(ev, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    print(f"大量保有のその後: {n}")
    return n["直した"], n["触らない"]


def fix_split(root, doc, dry):
    """前の控えのままなら入れ替え。違っていたら split_score.py が計算し直したあとなので触らない"""
    f = root / "docs" / "splits_hist" / "_returns.json"
    cache = json.loads(f.read_text(encoding="utf-8"))
    hit = 0
    for key, old, new in doc["split"]:
        if cache.get(key) == old:
            cache[key] = new
            hit += 1
    if hit and not dry:
        f.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"株式分割のその後: {hit}件を直した（{len(doc['split']) - hit}件は済み）")
    return hit, 0


def fix_kaze(root, doc, dry):
    f = root / "docs" / "kaze_log.json"
    log = json.loads(f.read_text(encoding="utf-8"))
    items = {e["date"]: e for e in log["items"]}
    n = {"直した": 0, "済み": 0, "触らない": 0}
    for d0, where, d, k, old, new in doc["kaze"]:
        e = items.get(d0) or {}
        t = next((x for x in e.get("days", []) if x["d"] == d), None) if where == "days" else e.get(where)
        if t is None:
            n["触らない"] += 1
            continue
        t[k], s = swap(t.get(k), old, new)
        n[s] += 1
    if n["直した"] and not dry:
        f.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"風予報の答え: {n}")
    return n["直した"], n["触らない"]


PARTS = {"kessan": fix_kessan, "holders": fix_holders, "split": fix_split, "kaze": fix_kaze}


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
    left = PARTS[a.part](root, doc, a.dry_run)[1]
    if left:
        print(f"::warning::前の値と違っていて触らなかったものが {left}件ある")
    p = root / "docs" / "corrections" / f"after_{a.part}.json"
    if not p.exists() and not a.dry_run:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"id": doc["id"], "part": a.part, "at": now.isoformat(timespec="seconds")}), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
