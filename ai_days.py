# -*- coding: utf-8 -*-
"""AI朝刊の本文を日付ごとに残す → docs/ai_days/YYYY-MM-DD.json（株レーダー kaburadar.jp）

■ なぜ要るか（2026-12-07）
  ai_analysis.json は毎朝上書きされ、history も直近7日しか持たない。サイトの ai.html も毎朝上書きで、
  日付の URL が無い。これでは「その朝に何と書いて、当たったか外れたか」を後から示せない。
  採点（ai_record.json）は残っていても、採点した文そのものの控えが無かった。
  → 朝刊を取り込んだ直後に、その朝に公開した号（ai_analysis.json の latest）を日付のファイルに写す。

■ 決まり
  ・中身は公開した latest をそのまま写す（見出し・構え・本文の各欄）。ここで書き換えない・要約しない
  ・**既にある日のファイルは上書きしない**（後から書き換えられない控え）。同じ日に号を出し直しても、
    最初に公開した号が残る
  ・git の履歴から過去の朝刊を戻すときも同じ。その日付が latest として最初に入った版を使う。
    latest として一度も入っていない日は、history に最初に入った版を使い、source にそう書く。
    履歴に無い日は作らない（推測で埋めない）
  ・docs/ai_days/index.json に、残っている日付・構え・出どころの一覧を置く（読み手が日付を探すため）

■ 使い方
  python ai_days.py [docs/ai_analysis.json]      # 朝刊の取り込みのあと（ai-morning-ingest.yml）。
                                                 # latest と、まだ無い history の日を残す
  python ai_days.py --backfill-git               # git の履歴から過去の朝刊を戻す（無い日だけ足す）
"""
import json
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

JST = timezone(timedelta(hours=9))
HERE = Path(__file__).parent
DAYS = HERE / "docs" / "ai_days"
AI_PATH = "docs/ai_analysis.json"
FIRST = "2026-08-03"   # 毎朝の公開を始めた日


def _now():
    return datetime.now(JST).isoformat(timespec="seconds")


def _ok_date(d):
    if not isinstance(d, str) or len(d) != 10:
        return False
    try:
        datetime.strptime(d, "%Y-%m-%d")
    except ValueError:
        return False
    return d >= FIRST


def write_day(entry, source, days_dir=DAYS, saved=None):
    """1日分を書く。既にあれば書かない。書いたら True"""
    d = (entry or {}).get("date")
    if not _ok_date(d) or not entry.get("stance"):
        return False
    p = Path(days_dir) / f"{d}.json"
    if p.exists():
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    doc = {"date": d, "saved": saved or _now(), "source": source, "entry": entry}
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


def write_index(days_dir=DAYS):
    """残っている日付の一覧（日付・構え・出どころ）"""
    days_dir = Path(days_dir)
    items = []
    for p in sorted(days_dir.glob("????-??-??.json")):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        e = doc.get("entry") or {}
        src = str(doc.get("source", ""))
        # 見出しは入れない（AI の文は日付のファイルにそのまま。一覧には機械の欄だけ）
        it = {"d": doc.get("date"), "s": e.get("stance"), "src": "git" if src.startswith("git") else ("history" if src.endswith("history") else "ingest")}
        if src.startswith("git"):
            # git の履歴で一番早い版のコミット時刻。寄り付き（9:00）より後なら、朝の版は履歴に無く、その後の版を残している
            it["at"] = src.split(" ")[1] if " " in src else None
        items.append(it)
    idx = {"updated": _now(),
           "note": "AI朝刊の、その朝に公開した号の控え（1日1ファイル・後から書き換えない）。"
                   "2026-12-07 より前の日は git の履歴から戻した。履歴に無い日はファイルが無い。",
           "n": len(items), "items": items}
    (days_dir / "index.json").write_text(json.dumps(idx, ensure_ascii=False, separators=(",", ":")),
                                         encoding="utf-8")
    return idx


def git(*args):
    r = subprocess.run(["git"] + list(args), capture_output=True, cwd=HERE)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:300])
    return r.stdout.decode("utf-8", "replace")


def backfill_git(days_dir=DAYS):
    """git の履歴（古い順）から、日付ごとに最初に公開された号を集める。
    戻り値: {日付: (entry, source)}"""
    revs = git("log", "--reverse", "--format=%H %ct", "--", AI_PATH).split("\n")
    first_latest, first_hist = {}, {}
    for line in revs:
        if not line.strip():
            continue
        h, ts = line.split(" ", 1)
        when = datetime.fromtimestamp(int(ts), JST).isoformat(timespec="seconds")   # コミットの時刻（日本時間）
        try:
            doc = json.loads(git("show", f"{h}:{AI_PATH}"))
        except Exception:
            continue
        L = doc.get("latest") or {}
        d = L.get("date")
        if d and d not in first_latest:
            first_latest[d] = (L, f"git:{h[:9]} {when}")
        for e in doc.get("history") or []:
            d = (e or {}).get("date")
            if d and d not in first_hist:
                first_hist[d] = (e, f"git:{h[:9]} {when} (history)")
    out = dict(first_hist)
    out.update(first_latest)        # latest として入った版を優先する
    return out


def main(argv):
    if "--backfill-git" in argv:
        found = backfill_git()
        wrote = [d for d in sorted(found)
                 if write_day(found[d][0], found[d][1], saved=_now())]
        idx = write_index()
        print(f"git の履歴から: 見つかった日 {len([d for d in found if _ok_date(d)])} / 新しく書いた日 {len(wrote)} / "
              f"控えの合計 {idx['n']}日")
        hist_only = [d for d in sorted(found) if _ok_date(d) and found[d][1].endswith("(history)")]
        if hist_only:
            print(f"  latest に無く history から戻した日: {', '.join(hist_only)}")
        return
    src = argv[0] if argv else AI_PATH
    doc = json.loads(Path(src).read_text(encoding="utf-8"))
    e = doc.get("latest") or {}
    if write_day(e, "ingest"):
        print(f"ai_days: {e.get('date')} を残した")
    else:
        print(f"ai_days: {e.get('date')} は既にある（または日付・構えが無い）ので書かない")
    # 取り込みが止まっていた日（この仕組みが main に入るまでの間など）は、history（直近7件）に残っていれば足す。
    # 出どころは "ingest:history"（その朝の latest そのものではなく、翌朝以降に history に移った版）
    for h in doc.get("history") or []:
        if write_day(h or {}, "ingest:history"):
            print(f"ai_days: {h.get('date')} を history から残した")
    write_index()


if __name__ == "__main__":
    main(sys.argv[1:])
