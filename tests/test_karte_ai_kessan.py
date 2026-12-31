# -*- coding: utf-8 -*-
"""AIの読み上げ（karte_ai_prep.py）の決算の行と、取り込み（karte_ai_ingest.py）の「翌営業日」の取り違えの検査のテスト（2026-12-15）。
docs/ は一時フォルダの偽物・数字は作り物。ネットにつながない
python -X utf8 tests/test_karte_ai_kessan.py

  1. 場中の発表（反応の日＝発表の日）: 騰落は決算またぎ帳の「発表前の終値→発表後の最初の終値」、出来高倍率は「発表の日」と書く
  2. 引け後の発表（反応の日＝翌営業日）: 出来高倍率は「発表の翌営業日」と書く
  3. 決算またぎ帳にまだ無い回だけ kessan_react_hist の騰落を、反応の日の言い方つきで足す
  4. 直近の決算の時間帯（facts.json の kessan_timing）
  5. 取り込み: 場中・寄り前の銘柄で「翌営業日」と書いた文は捨てる（読み上げ・ひとこと）。引け後の銘柄は通す
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import karte_ai_ingest as KI  # noqa: E402
import karte_ai_prep as KP    # noqa: E402

NG = 0
TMP = Path(tempfile.mkdtemp())


def ok(cond, label):
    global NG
    if not cond:
        NG += 1
        print("  NG", label)


def put(rel, obj):
    p = TMP / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


KR_COLS = ["date", "time", "timing", "q", "react_date", "gap", "chg", "vr", "r5", "r20",
           "sales_yoy", "op_yoy", "progress_op", "fc_rev", "fc_rev_flag", "verdict"]
put("kessan_react_hist/all.json", {"cols": KR_COLS, "items": {
    # 場中の発表: 反応の日＝発表の日。chg は発表の日の値（前の日の終値→発表の日の終値）
    "1111": [["2026-11-05", "13:55", "場中", "2Q", "2026-11-05", None, 16.68, 4.8, -2.34, -0.46,
              9.5, 9.2, 56.2, None, "有", "増収増益"]],
    # 引け後の発表: 反応の日＝翌営業日
    "2222": [["2026-11-05", "15:30", "引け後", "2Q", "2026-11-06", 3.1, 2.75, 2.7, 1.0, None,
              9.4, 42.9, 58.8, None, "有", "増収増益"]],
    # 決算またぎ帳に無い銘柄（寄り前の発表）
    "3333": [["2026-11-10", "08:30", "寄り前", "2Q", "2026-11-10", 1.0, -4.25, 3.3, None, None,
              None, None, None, None, None, None]],
}})
ATO_ROW = ["発表日", "時刻", "四半期", "窓", "翌営業日", "5営業日後", "前の終値→翌営業日の終値", "翌営業日の対TOPIX"]
put("kessan_ato/all.json", {"asof": "2026-12-11", "cols_sum": ["回数"], "cols_row": ATO_ROW, "items": {
    "1111": [[2], [["2026-11-05", "13:55", "2Q", 15.59, -4.63, -2.63, 10.24, -3.71],      # 新しい順
                   ["2026-08-04", "14:00", "1Q", -2.04, 0.4, 3.32, -1.65, -0.59]]],
    "2222": [[1], [["2026-11-05", "15:30", "2Q", 5.0, -1.0, 2.0, 3.95, 0.5]]],
}})
KP.DOCS = TMP
S = KP.Src("2026-12-15")


def line(c, head):
    rows = [x for x in KP.kessan_lines(S, c) if x.startswith(head)]
    return rows[0] if rows else None


# ── 1. 場中の発表（7203 型）──
L = KP.kessan_lines(S, "1111")
ok(line("1111", "決算発表後の最初の終値（発表前の終値から・記録2回・古い順）: -1.6%,+10.2%") is not None,
   f"場中: 騰落は決算またぎ帳の c1（古い順） {L}")
ok(not any("16.7" in x for x in L), f"場中: 発表の日の chg（帳にある回）は重ねて出さない {L}")
ok(line("1111", "決算発表の日の出来高倍率（20日平均比・記録1回・古い順）: 4.8") is not None, f"場中: 出来高倍率は発表の日 {L}")
ok(not any("翌営業日" in x for x in L), f"場中: 行に「翌営業日」が無い {L}")
row = KP.facts_row(S, "1111", [])
ok("決算の翌営業日" not in row, "facts_row に以前の見出しが無い")

# ── 2. 引け後の発表 ──
L = KP.kessan_lines(S, "2222")
ok(line("2222", "決算発表後の最初の終値（発表前の終値から・記録1回・古い順）: +4.0%") is not None, f"引け後: 騰落 {L}")
ok(line("2222", "決算発表の翌営業日の出来高倍率（20日平均比・記録1回・古い順）: 2.7") is not None, f"引け後: 出来高倍率は翌営業日 {L}")

# ── 3. 帳に無い回は kessan_react_hist の chg を反応の日の言い方つきで ──
L = KP.kessan_lines(S, "3333")
ok(line("3333", "決算発表の日の騰落（その前の営業日の終値から・直近1回・古い順）: -4.2%") is not None
   or line("3333", "決算発表の日の騰落（その前の営業日の終値から・直近1回・古い順）: -4.3%") is not None,
   f"帳に無い: 発表の日の騰落 {L}")
ok(not any(x.startswith("決算発表後の最初の終値") for x in L), "帳に無い: 最初の終値の行は出さない")
# 混ざっているときは値ごとに付ける
mixed = [{"date": "2026-08-04", "react_date": "2026-08-05", "vr": 1.2}, {"date": "2026-11-05", "react_date": "2026-11-05", "vr": 4.8}]
day, vals = KP._tagged(mixed, "vr", lambda x: f"{x:.1f}")
ok(day is None and vals == "1.2（翌営業日）,4.8（発表の日）", f"混ざっているとき {day} {vals}")
ok(KP.react_day({"timing": "寄り前"}) == "発表の日" and KP.react_day({"timing": "引け後"}) == "翌営業日"
   and KP.react_day({}) == "翌営業日", "react_date が無いときは時間帯で")
ok(KP.ato_timing("2024-08-01", "15:10") == "引け後" and KP.ato_timing("2026-08-01", "15:10") == "場中"
   and KP.ato_timing("2026-08-01", "08:30") == "寄り前" and KP.ato_timing("2026-08-01", None) is None, "帳の時刻→時間帯")

# ── 4. 直近の決算の時間帯 ──
ok(KP.latest_timing(S, "1111") == "場中" and KP.latest_timing(S, "2222") == "引け後"
   and KP.latest_timing(S, "3333") == "寄り前" and KP.latest_timing(S, "9999") is None, "latest_timing")

# ── 5. 取り込みの検査 ──
ok(KI.yoku_mixup("決算の翌営業日は +16.7%だった。", "場中") is not None, "場中で翌営業日 → 止める")
ok(KI.yoku_mixup("決算の翌営業日は +4.0%だった。", "寄り前") is not None, "寄り前で翌営業日 → 止める")
ok(KI.yoku_mixup("決算の翌営業日は +2.7%だった。", "引け後") is None, "引け後は通す")
ok(KI.yoku_mixup("決算発表の日の出来高倍率は4.8だった。", "場中") is None, "翌営業日が無ければ通す")
ok(KI.yoku_mixup("決算の翌営業日は +1.0%だった。", None) is None, "時間帯が分からなければ通す")
ok(KI.kessan_timing({}, TMP) == {"1111": "場中", "2222": "引け後", "3333": "寄り前"}, "facts.json に無いときは kessan_react_hist から")
ok(KI.kessan_timing({"kessan_timing": {"1111": "引け後"}}, TMP) == {"1111": "引け後"}, "facts.json にあればそれを使う")

# main を通して、場中の銘柄の「翌営業日」の文だけ落ちること
f1, f2 = KP.facts_row(S, "1111", []), KP.facts_row(S, "2222", [])
F = {"batch": "karte-2026-12-15-1:abc", "date": "2026-12-15", "mode": "top", "model": "m", "codes": ["1111", "2222"],
     "events": {}, "facts": {"1111": f1, "2222": f2}, "common": "",
     "kessan_timing": {c: KP.latest_timing(S, c) for c in ("1111", "2222")}}
A = {"batch": F["batch"], "items": [
    {"c": "1111", "t": "決算の翌営業日の出来高倍率は4.8だった。", "o": "決算の翌営業日の出来高は20日平均の4.8倍でした。次は決算短信の数字です。"},
    {"c": "2222", "t": "決算の翌営業日の出来高倍率は2.7だった。", "o": "決算の翌営業日の出来高は20日平均の2.7倍でした。次は決算短信の数字です。"}]}
(TMP / "facts.json").write_text(json.dumps(F, ensure_ascii=False), encoding="utf-8")
(TMP / "ans.json").write_text(json.dumps(A, ensure_ascii=False), encoding="utf-8")
docs = TMP / "out_docs"
r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "karte_ai_ingest.py"), "--answer", str(TMP / "ans.json"),
                    "--facts", str(TMP / "facts.json"), "--docs", str(docs)],
                   capture_output=True, text=True, encoding="utf-8", cwd=str(TMP))
ok(r.returncode == 0, f"ingest の終了コード {r.returncode} {r.stderr[-300:]}")
lat = json.loads((docs / "karte_ai" / "latest.json").read_text(encoding="utf-8"))["items"]
one = json.loads((docs / "karte_ai" / "one.json").read_text(encoding="utf-8"))["items"]
ok("1111" not in lat and "2222" in lat, f"読み上げ: 場中は落ち、引け後は通る {list(lat)}")
ok("1111" not in one and "2222" in one, f"ひとこと: 場中は落ち、引け後は通る {list(one)}")
ok("翌営業日の取り違えで止めた文: 2件" in r.stdout, f"ログに件数 {r.stdout[-400:]}")

print("OK" if NG == 0 else f"NG {NG}件")
sys.exit(1 if NG else 0)
