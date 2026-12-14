# -*- coding: utf-8 -*-
"""朝の地図の印だけを小さな JSON にする → docs/morning_marks.json（2026-12-14）

サイトのヒートマップの「朝の地図」（kaburadar の hm_morning.js）は、寄り付き前に
tdnet_list.json・shinyo_meigara.json・karauri.json の3つ（合わせて約1MB 前後）を読んで
タイルに 開／需 の印を付けている。その印の「どの銘柄か」だけを先に作っておく。
サイト側の切り替え（hm_morning.js がこれを読む）は別の回。ここは出す所まで。

■ 条件は hm_morning.js と同じ
  前提: 地図 = docs/heatmap.json（主要の地図）。base_date = その trade_date（前の営業日の終値の回）。
        印を付けるのは地図に載っている銘柄（items のうち cnt の無いもの）だけ（hm_morning.js の main）。
  開: tdnet_list.json の日のうち base_date〜今日。base_date の日は時刻 15:30 以降だけ。
      コードは先頭4桁。値は表題（並び順で最初の1本・40字まで）。
  需: shinyo_meigara.json の asof が地図の md より新しいとき、信用買残の前日比が ±20% 以上
        （前日の買残 = b − bd1 が 0 より大きく、bd1 がある銘柄）
      karauri.json の report_date が地図の sd より新しいとき、その回の moves に入った銘柄
  ※ 決（今日が決算発表の予定日）は地図（heatmap.json の kd）がもう持っているので入れない。

■ 持ち出せる形にしない
  銘柄コードと開示の表題だけ。信用残・空売りの数値（JPX 由来の値）は入れない。

■ いつ作るか
  kessan-flash.yml の朝の回（平日 7:00・cron-worker から）。tdnet_list.py の直後（通信はしない）。
  読めないファイルがあれば、その印は数えない（hm_morning.js と同じ）。地図が読めなければ書かない（前回を残す）。

使い方:
  python -X utf8 morning_marks.py
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
HERE = Path(__file__).parent
DOCS = HERE / "docs"
OUT = DOCS / "morning_marks.json"

KAI_FROM = "15:30"   # hm_morning.js の KAI_FROM
JUK_MB = 0.20        # hm_morning.js の JUK_MB（信用買残の前日比）
TITLE_MAX = 40


def build(hm, tdnet, shinyo, karauri, today):
    """4つの JSON（読めなかったものは None）と今日（YYYY-MM-DD）→ morning_marks の中身。地図が無ければ None"""
    if not hm or not hm.get("trade_date"):
        return None
    base = str(hm["trade_date"])
    main = {str(i.get("t")) for i in (hm.get("items") or []) if i.get("t") and not i.get("cnt")}
    md = str(hm.get("md") or "")
    sd = str(hm.get("sd") or "")

    kai = {}
    for day in (tdnet or {}).get("days") or []:
        d = (day or {}).get("d")
        if not d or d < base or d > today:
            continue
        for x in day.get("items") or []:
            c = str(x.get("code") or "")[:4]
            tm = str(x.get("time") or "")
            if d == base and not (tm >= KAI_FROM):
                continue
            if c in main and c not in kai:
                kai[c] = str(x.get("title") or "")[:TITLE_MAX]

    ju, seen = [], set()

    def add(c):
        if c in main and c not in seen:
            seen.add(c)
            ju.append(c)

    s_asof = (shinyo or {}).get("asof")
    s_used = bool(md and s_asof and str(s_asof) > md)
    if s_used:
        for x in shinyo.get("items") or []:
            bd1 = x.get("bd1")
            if bd1 is None:
                continue
            b0 = (x.get("b") or 0) - (bd1 or 0)
            if not b0 > 0:
                continue
            if abs(bd1 / b0) >= JUK_MB:
                add(str(x.get("c")))

    k_date = (karauri or {}).get("report_date")
    k_used = bool(sd and k_date and str(k_date) > sd)
    if k_used:
        for m in karauri.get("moves") or []:
            add(str(m.get("c")))

    return {
        "updated": datetime.now(JST).isoformat(timespec="seconds"),
        "base_date": base,
        "today": today,
        "note": "朝の地図の印（開＝base_date の15:30以降〜今朝の適時開示の表題の先頭1本・需＝信用買残の前日比±20%以上か大口の空売り残高の報告に動き）。"
                "heatmap.json の主要の銘柄だけ。数値は持たない",
        # 需をどの公表から作ったか（日付だけ）。地図より新しくなければ null
        "ju_from": {"shinyo_asof": str(s_asof) if s_used else None,
                    "karauri_report_date": str(k_date) if k_used else None},
        "kai": kai,
        "ju": ju,
    }


def _read(name):
    try:
        return json.loads((DOCS / name).read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  {name} が読めない（その印は数えない）: {e}", file=sys.stderr)
        return None


def main():
    today = datetime.now(JST).strftime("%Y-%m-%d")
    out = build(_read("heatmap.json"), _read("tdnet_list.json"),
                _read("shinyo_meigara.json"), _read("karauri.json"), today)
    if out is None:
        print("heatmap.json が読めないので morning_marks.json は書き換えない", file=sys.stderr)
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"→ {OUT.name}: base_date {out['base_date']} / 開 {len(out['kai'])} / 需 {len(out['ju'])} "
          f"({OUT.stat().st_size / 1024:.1f}KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
