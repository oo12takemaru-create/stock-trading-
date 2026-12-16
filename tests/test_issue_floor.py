# -*- coding: utf-8 -*-
"""AI朝刊の号数（ai_analysis.issue_no）の下限のテスト（ネットにはつながない）

- 今の公開ファイル（docs/ai_record.json・docs/ai_analysis.json）を入力に、12/9 が第43号になる
- 12/8 の事故の再現: 採点の行が1日欠けて数えると1つ足りない → 前の号 +1 の下限で正しい番号になる
- 休日の号は次の営業日と同じ番号のまま。前の号が休日の号なら下限をかけない
- 同じ日の出し直しでは下限をかけない（号数が上がらない）
公開済みのファイルは読むだけで書き換えない（dst は一時フォルダへ写す）
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai_analysis   # noqa: E402

NG = 0


def ok(cond, label):
    global NG
    if not cond:
        NG += 1
        print(f"  NG {label}")
    else:
        print(f"  ok {label}")


TMP = Path(tempfile.mkdtemp())
REC = json.loads((ROOT / "docs" / "ai_record.json").read_text(encoding="utf-8"))
DST = TMP / "ai_analysis.json"
shutil.copy(ROOT / "docs" / "ai_analysis.json", DST)
CUR = json.loads(DST.read_text(encoding="utf-8"))


def use_record(rec):
    ai_analysis.load_site_json = lambda name: rec if name == "ai_record.json" else None


# ---- 1. 今の公開ファイルから 12/9 を数える
use_record(REC)
prev = CUR["latest"]
print(f"入力: latest={prev['date']} 第{prev.get('issue')}号 / ai_record の行 {len(REC['ai']['rows'])}"
      f"（{REC['ai']['rows'][0]['d']}〜{REC['ai']['rows'][-1]['d']}）")
#   公開ファイルは毎日進むので、12/8 号が latest の間だけ「12/9＝43」を確かめる
SNAP = prev["date"] == "2026-12-08"
if SNAP:
    n = ai_analysis.issue_no("2026-12-09", DST, prev)
    ok(n == 43, f"12/9 は第43号（結果 {n}）")
else:
    print(f"  skip 12/9＝43 の確認（latest が {prev['date']} に進んでいる）")

# ---- 2. 12/8 の事故の再現: 採点の行が欠けて数えが1つ足りない
short = json.loads(json.dumps(REC))
short["ai"]["rows"] = [r for r in short["ai"]["rows"] if r.get("d") not in ("2026-10-20",)
                       and r.get("d", "") < "2026-12-08"]
dst2 = TMP / "ai_analysis_1207.json"
old = {"latest": {"date": "2026-12-07", "issue": 41},
       "history": [h for h in CUR.get("history", []) if h.get("date", "") < "2026-12-07"]}
dst2.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
use_record(short)
prev2 = old["latest"]
raw = ai_analysis.issue_no("2026-12-08", dst2, {"date": "2026-12-07"})   # issue 無し＝下限なし
ok(raw == 41, f"下限なしだと12/8が第41号に重なる（再現・結果 {raw}）")
fixed = ai_analysis.issue_no("2026-12-08", dst2, prev2)
ok(fixed == 42, f"下限ありなら12/8は第42号（結果 {fixed}）")

# ---- 3. 休日の号は次の営業日と同じ番号のまま
#   12/9〜12/11 が出て採点された（43・44・45号）と仮定して行を足す
fut = json.loads(json.dumps(REC))
fut["ai"]["rows"] += [{"d": d} for d in ("2026-12-09", "2026-12-10", "2026-12-11")]
use_record(fut)
fri = {"date": "2026-12-11", "issue": 45}
sat = ai_analysis.issue_no("2026-12-12", DST, fri)
mon = ai_analysis.issue_no("2026-12-14", DST, fri)
ok(sat == mon == 46, f"土曜(12/12)と月曜(12/14)は同じ第46号（土 {sat} / 月 {mon}）")
# 前の号が休日の号（土曜 第46号）でも、月曜は 47 にしない
mon2 = ai_analysis.issue_no("2026-12-14", DST, {"date": "2026-12-12", "issue": 46})
ok(mon2 == 46, f"前の号が休日の号なら下限をかけない（月曜 {mon2}）")

# ---- 4. 同じ日の出し直しでは下限をかけない（前の号が今日の号なら、数えた番号のまま）
use_record(REC)
same = ai_analysis.issue_no("2026-12-08", DST, CUR["latest"])
bare = ai_analysis.issue_no("2026-12-08", DST, {"date": CUR["latest"]["date"]})
ok(same == bare, f"同じ日の出し直しは下限の影響なし（下限あり {same} / なし {bare}）")
#   前の号の番号が数えた番号より小さいときも下げない（下限であって上書きではない）
if SNAP:
    low = ai_analysis.issue_no("2026-12-09", DST, {"date": "2026-12-08", "issue": 10})
    ok(low == 43, f"前の号の番号が小さくても数えた番号を下げない（結果 {low}）")

# ---- 5. 公開済みの 12/8 の控えは書き換えていない
d8 = json.loads((ROOT / "docs" / "ai_days" / "2026-12-08.json").read_text(encoding="utf-8"))
iss = (d8.get("entry") or {}).get("issue")
ok(iss == 41, f"docs/ai_days/2026-12-08.json は第41号のまま（{iss}）")

shutil.rmtree(TMP, ignore_errors=True)
print("NG", NG)
sys.exit(1 if NG else 0)
