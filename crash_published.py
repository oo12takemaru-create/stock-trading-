# -*- coding: utf-8 -*-
"""暴落の傾斜計の「その日に出した段」の控え → docs/crash_published.json（株レーダー kaburadar.jp）

■ なぜ要るか（2026-12-07）
  crash.json の history は、実行のたびに今のデータで計算し直した直近120日の値で、
  その日にサイトに出した値の控えではない（データの訂正やルールの変更があれば過去の値も変わる）。
  「その日に何段を出したか」は後から作れないので、出したときに1日1行で残す。

■ 決まり
  ・1取引日1行。**既にある日は上書きしない**（最初に出した値を残す。同じ取引日に出し直しても変えない）
  ・crash_fetch.py が crash.json を書いたとき（stale_guard を通ったとき）だけ足す
  ・history（計算し直しの値）はそのまま。こちらとは別のファイル
  ・段の名前（日本語）は残さず、key（calm / warn / danger）と点灯の数を残す

■ 行の形
  {"d": 取引日, "s": 点灯の数, "of": フラグの数, "k": 段の key, "prob": 実測の発生率%, "ratio": 全体の何倍,
   "on": [点灯したフラグの key], "at": 出した時刻, "src": "fetch" か "git:<コミット>"}

■ 使い方
  crash_fetch.py から append(...) を呼ぶ
  python crash_published.py --backfill-git    # git の履歴の crash.json から、まだ無い日を足す
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
PUB = HERE / "docs" / "crash_published.json"
SRC_PATH = "docs/crash.json"


def row_of(data: dict, src: str):
    d = data.get("trade_date")
    s = data.get("score")
    if not d or s is None:
        return None
    return {"d": d, "s": s, "of": data.get("flag_total"), "k": data.get("stage_key"),
            "prob": data.get("prob"), "ratio": data.get("ratio"),
            "on": [f.get("key") for f in data.get("flags") or [] if f.get("on")],
            "at": data.get("updated"), "src": src}


def load(p=PUB) -> dict:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return {"items": []}


def add_rows(doc: dict, rows: list) -> list:
    """無い日だけ足す。足した日の一覧を返す"""
    have = {x.get("d") for x in doc.get("items") or []}
    added = []
    for r in rows:
        if r and r["d"] not in have:
            doc.setdefault("items", []).append(r)
            have.add(r["d"])
            added.append(r["d"])
    doc["items"] = sorted(doc.get("items") or [], key=lambda x: x["d"])
    return added


def save(doc: dict, p=PUB):
    doc = {"note": "暴落の傾斜計で、その日にサイトに出した段の控え（1取引日1行・後から書き換えない）。"
                   "crash.json の history は毎回計算し直した値なので別物。",
           **{k: v for k, v in doc.items() if k != "note"}}
    Path(p).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def append(data: dict, p=PUB) -> bool:
    doc = load(p)
    added = add_rows(doc, [row_of(data, "fetch")])
    if added:
        save(doc, p)
    return bool(added)


def backfill_git(p=PUB):
    revs = subprocess.run(["git", "log", "--reverse", "--format=%H", "--", SRC_PATH],
                          capture_output=True, text=True, check=True, cwd=HERE).stdout.split()
    rows = []
    for h in revs:
        r = subprocess.run(["git", "show", f"{h}:{SRC_PATH}"], capture_output=True, cwd=HERE)
        if r.returncode != 0:
            continue
        try:
            rows.append(row_of(json.loads(r.stdout.decode("utf-8")), f"git:{h[:9]}"))
        except Exception:
            continue
    doc = load(p)
    added = add_rows(doc, rows)     # 古い順に見るので、その取引日で最初に出た版が残る
    save(doc, p)
    print(f"crash_published.json: git の版 {len(revs)} から {len(added)}日を足した（合計 {len(doc['items'])}日）")


if __name__ == "__main__":
    if "--backfill-git" in sys.argv:
        backfill_git()
    else:
        print(__doc__)
