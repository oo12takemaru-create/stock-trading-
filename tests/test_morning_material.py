# -*- coding: utf-8 -*-
"""AI朝刊に渡す材料: 見出しの日時と新しさ・止まった配信元・先の予定・世界の値動きの残り（ネットにはつながない）

python -X utf8 tests/test_morning_material.py
"""
import contextlib
import io
import sys
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai_analysis as A        # noqa: E402
import deep_material as D      # noqa: E402
import qa_material as Q        # noqa: E402

NOW = datetime(2026, 12, 31, 6, 6, tzinfo=A.JST)


def ok(c, msg):
    assert c, msg
    print("ok:", msg)


def feed(*rows):
    return ET.fromstring("<rss><channel><title>配信元</title>" + "".join(
        f"<item><title>{t}</title>" + (f"<pubDate>{p}</pubDate>" if p else "") + "</item>" for t, p in rows)
        + "</channel></rss>")


def run(f, *a):
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        r = f(*a)
    return r, log.getvalue()


# ── 見出し
L, log = run(A.feed_lines, "NHK 経済", feed(
    ("円相場 162円台", "Wed, 30 Dec 2026 18:08:01 +0900"),
    ("世界時の記事", "Wed, 30 Dec 2026 20:30:00 GMT"),
    ("ちょうど48時間", "Tue, 29 Dec 2026 06:06:00 +0900"),
    ("48時間を1分過ぎた", "Tue, 29 Dec 2026 06:05:00 +0900"),
    ("日時なし", None), ("日時がこわれている", "きのう")), NOW)
ok(L == ["[NHK 経済] 円相場 162円台（12/30 18時）", "[NHK 経済] 世界時の記事（12/31 5時）",
         "[NHK 経済] ちょうど48時間（12/29 6時）"], "日時つき・48時間以内だけ・世界時は日本時間に直す")
ok(log == "", "新しい見出しがあるときは警告を出さない")

old = [(f"古い記事{i}", "Sat, 08 Aug 2026 15:10:11 +0900") for i in range(9)]
L, _ = run(A.feed_lines, "x", feed(*old, *[(f"新{i}", "Wed, 30 Dec 2026 18:00:00 +0900") for i in range(9)]), NOW)
ok(len(L) == 8 and all("新" in x for x in L), "古い物を外したあとで8本まで取る")

stop, log = run(A.feed_lines, "NHK 国際", feed(*old), NOW)
ok(len(stop) == 1 and "この配信元は止まっている" in stop[0] and "2026/8/8 15時" in stop[0] and "古い記事" not in stop[0],
   "8月で止まった配信元は、見出しを渡さず止まっていると出す")
ok(log.startswith("::warning::") and "NHK 国際" in log, "ログ（Actions の警告）でも分かる")
L, log = run(A.feed_lines, "x", feed(("日時なし", None)), NOW)
ok("日時の読める見出しなし・全1本" in L[0] and "::warning::" in log, "日時が全部読めないときも知らせる")
L, log = run(A.feed_lines, "x", feed(), NOW)
ok("全0本" in L[0] and "::warning::" in log, "空の配信元も知らせる")
ok(all("www3.nhk.or.jp" not in u for _l, u in A.RSS_FEEDS), "更新の止まった NHK の配信先を使わない")

# 日曜の質問箱は同じ節を読む: 日時を外して同じ見出しを1つにし、止まった知らせは拾わない
txt = "## 直近ニュース見出し\n[A 経済] 日銀 会合へ（11/2 5時）\n" + stop[0] + "\n## x"
W = Q.week_news(date(2026, 11, 2), date(2026, 11, 6), sunday=date(2026, 11, 8),
                fetch=lambda d: txt if d == "2026-11-02" else "")
ok(W == ["[11/02 A 経済] 日銀 会合へ"], "質問箱の見出しの形は変わらない")


# ── 予定
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


keep = A.datetime, A.schedule_events
A.datetime = Clock
A.schedule_events = lambda: [((NOW.date() + timedelta(days=n)).isoformat(), f"予定{n}") for n in (-1, 0, 7, 8, 30, 31)]
ok(A.upcoming_events() == ["今日: 予定0", "7日後(1/7): 予定7"], "7日以内の節は今までどおり")
ok(A.upcoming_events(8, 30) == ["8日後(1/8): 予定8", "30日後(1/30): 予定30"], "8〜30日先は別に出す（重ならない）")
A.schedule_events = lambda: []
ok(A.upcoming_events(8, 30, "(予定なし)") == ["(予定なし)"], "先の予定が無い日")
A.datetime, A.schedule_events = keep


# ── 世界の値動きの残り
def item(t, n, **k):
    return {"t": t, "n": n, "k": "idx", "ok": 1, "d": "2026-12-30", "p": 22773.48,
            "r": {"d1": 0.22, "d5": 0.8, "d20": None}, **k}


w = {"updated": "2026-12-30T23:01:13+09:00", "edition_label": "23時の回（途中経過）", "items": [
    item("^HSI", "香港 ハンセン"), item("^GSPC", "S&P500"), item("^TWII", "台湾 加権", stale=1),
    {"t": "^NSEI", "n": "インド", "ok": 0, "note": "取得できず"},
    item("^TYX", "米30年金利", k="rate", p=5.543, r={"d1": 0.072, "d5": 0.117, "d20": 0.118})]}
L = D.world_more_lines(w, NOW)
ok(L[1:] == ["  香港 ハンセン: 22,773.48（12/30） +0.22 / +0.80 / —", "  米30年金利: 5.543（12/30） +0.072 / +0.117 / +0.118"],
   "渡し済みの物・前の日の値しか無い物・取れなかった物は出さない")
ok("12/30 23時の回（途中経過）" in L[0], "いつの回かを頭に書く")
L, log = run(D.world_more_lines, w, NOW + timedelta(days=3))
ok(len(L) == 1 and "更新されていない" in L[0] and "::warning::" in log, "古い world.json の値は渡さず、ログに出す")
ok(D.world_more_lines(None, NOW) == [], "world.json が無い日")
print("all ok")
