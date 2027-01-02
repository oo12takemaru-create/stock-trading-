# -*- coding: utf-8 -*-
"""東証の休場日: AI朝刊が予想を出さない・採点に入らない・鮮度の数え方（ネットにはつながない）

python -X utf8 tests/test_kyujo.py
"""
import contextlib
import copy
import io
import json
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai_analysis as A        # noqa: E402
import ai_record as R          # noqa: E402
import data_targets as T       # noqa: E402
import kyujo as K              # noqa: E402

DAY = json.loads((ROOT / "docs/ai_days/2026-12-31.json").read_text(encoding="utf-8"))["entry"]
SRC = ("日経平均: 61,060.46 (前日+0.5% / 5日+1.4%)\nS&P500: 7,331.44 (前日-0.8% / 5日+0.2%)\n"
       "VIX: 16.83 (前日+8.2% / 5日-3.1%)\nドル円: 162.35 (前日-0.2% / 5日+0.5%)\nWTI原油: 76.35 (前日-3.3% / 5日-9.5%)\n")
S3 = {"stance": "lean_attack", "stance_jp": "やや強気", "total": 1, "axes": []}


def entry(d, side="down"):
    return {"date": d, "stance": "lean_defense", "headline": f"{d} の号", "stance_reason": "", "today_watch": "",
            "today_call": {"side": side, "line": 1.0}}


def at(s):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(s).replace(tzinfo=tz)
    return Clock


@contextlib.contextmanager
def clock(s):
    keep = {k: getattr(A, k) for k in ("datetime", "load_site_json", "build_scoreboard", "fetch_market", "fetch_rss",
                                       "futures_gap_lines", "extra_material_lines", "deep_material_lines", "fresh_world")}
    A.datetime = at(s)
    A.load_site_json = lambda name: S3 if name == "score3.json" else None
    A.build_scoreboard = lambda now: {}
    A.fetch_market = lambda: SRC.splitlines()
    A.fetch_rss = lambda: ["[見出し] x" * 60]
    A.futures_gap_lines = lambda: []
    A.deep_material_lines = lambda world=None: []
    A.fresh_world = lambda: None
    A.extra_material_lines = lambda dst, prev: [f"成績の相手: {(prev or {}).get('date')}"]
    try:
        yield
    finally:
        for k, v in keep.items():
            setattr(A, k, v)


def raw_answer():
    """12/31 に実際に出た予想入りの回答（印を外した形）"""
    d = copy.deepcopy(DAY)
    for k in ("date", "updated", "model", "market_closed", "scoreboard", "issue", "record"):
        d.pop(k, None)
    d["headline"] = d["headline"].replace(K.MARK, "")
    return d


def ingest(now, dates):
    """予想入りの回答を now の時計で取り込む。戻り値: 書かれた ai_analysis.json"""
    tmp = Path(tempfile.mkdtemp())
    es = [entry(d) for d in dates]
    (tmp / "a.json").write_text(json.dumps({"latest": es[0], "history": es[1:]}), encoding="utf-8")
    (tmp / "ans.json").write_text(json.dumps(raw_answer(), ensure_ascii=False), encoding="utf-8")
    (tmp / "in.txt").write_text(SRC, encoding="utf-8")
    import day_record
    day_record.today_record = lambda *a, **k: None
    with clock(now), contextlib.redirect_stderr(io.StringIO()):
        A.run_check(tmp / "a.json", tmp / "ans.json", tmp / "in.txt") if K.is_closed(now[:10]) else None
        A.run_answer(tmp / "a.json", tmp / "ans.json", "test", tmp / "in.txt")
    return json.loads((tmp / "a.json").read_text(encoding="utf-8"))


def prompt(now, dates):
    tmp = Path(tempfile.mkdtemp())
    es = [entry(d) for d in dates]
    (tmp / "a.json").write_text(json.dumps({"latest": es[0], "history": es[1:]}), encoding="utf-8")
    with clock(now), contextlib.redirect_stderr(io.StringIO()):
        inputs, prev = A.build_inputs(tmp / "a.json")
        return inputs, prev, A.build_prompt(tmp / "a.json", inputs, now[:10])


def test_closed_ingest():
    for now, nxt, dates in (("2026-12-31 06:18", "1/4（月）", ["2026-12-30", "2026-12-29"]),
                            ("2027-01-01 06:18", "1/4（月）", ["2026-12-31", "2026-12-30", "2026-12-29"]),
                            ("2027-01-11 06:18", "1/12（火）", ["2027-01-08", "2027-01-07"])):
        doc = ingest(now, dates)
        L = doc["latest"]
        assert L["headline"] == f"今日は東証は休み。次に開くのは{nxt}", L["headline"]
        assert not set(K.DROP) & set(L) and L["sectors"] == [] and L["world_flow"]
        blob = json.dumps({k: v for k, v in L.items() if k != "market_closed"}, ensure_ascii=False)
        for w in ("引ける", "予想", "寄り", "15:30"):
            assert w not in blob, (now, w, blob)
        # 過去の休場日の号には印だけ付き、元の文と予想は残る。営業日の号には付かない
        for e in doc["history"]:
            assert bool(e.get("market_closed")) == K.is_closed(e["date"])
            assert e["headline"].endswith(f"{e['date']} の号") and e["today_call"]["side"] == "down"


def test_open_ingest_unchanged():
    for now, dates in (("2026-12-30 06:18", ["2026-12-29"]), ("2027-01-04 06:18", ["2027-01-01", "2026-12-31", "2026-12-30"])):
        L = ingest(now, dates)["latest"]
        assert L["today_call"]["side"] == "down" and "market_closed" not in L
        assert L["headline"] == raw_answer()["headline"] and L["sectors"] and L["review"]


def test_prompt():
    for now in ("2026-12-31 06:05", "2027-01-01 06:05", "2027-01-11 06:05"):
        inputs, prev, p = prompt(now, ["2026-12-30"])
        assert "今日は東証の休場日" in p and "厳守事項" in p and '"today_call"' not in p and "成績の相手" not in inputs
    # 休み明けの 1/4: 答え合わせと成績の相手は 12/30。履歴に回す prev は latest（1/1）のまま
    inputs, prev, p = prompt("2027-01-04 06:05", ["2027-01-01", "2026-12-31", "2026-12-30"])
    assert "日付: 2026-12-30" in inputs and "成績の相手: 2026-12-30" in inputs and prev["date"] == "2027-01-01"
    assert '"today_call"' in p and "今日は東証の休場日" not in p
    inputs, _prev, p = prompt("2026-12-30 06:05", ["2026-12-29"])
    assert "日付: 2026-12-29" in inputs and "東証は休み" not in p


def test_not_scored():
    st = {d: {"stance": "lean_attack", "call": {"side": "down", "line": 1.0}}
          for d in ("2026-12-30", "2026-12-31", "2027-01-01", "2027-01-04", "2027-01-11")}
    same = {d: 0.5 for d in st}      # Yahoo が休場日の行を返してしまっても
    got = R.build_calls(R.open_days(st), same)
    assert [r["d"] for r in got["rows"]] == ["2026-12-30", "2027-01-04"]
    # 今ある成績に休場日の行は無い（＝この変更で過去の勝敗は変わらない）
    rec = json.loads((ROOT / "docs/ai_record.json").read_text(encoding="utf-8"))
    for k in ("ai", "dual", "call"):
        assert not [r["d"] for r in rec[k]["rows"] if K.is_closed(r["d"])]


def test_mark_1231():
    assert DAY["market_closed"] and DAY["today_call"]["side"] == "down"
    assert DAY["headline"].endswith("米株安の朝、61,060円より下で引ける予想")
    assert K.mark_past(copy.deepcopy(DAY)) == DAY


def test_bizdays():
    D = date.fromisoformat
    n = lambda a, b, p=None: T.bizdays_between(D(a), D(b), p)     # noqa: E731
    assert n("2026-12-29", "2026-12-30") == 1
    assert n("2026-12-30", "2026-12-31") == 0 and n("2026-12-30", "2027-01-01") == 0
    assert n("2026-12-30", "2027-01-04") == 1 and n("2026-12-29", "2027-01-04") == 2
    assert n("2027-01-08", "2027-01-11") == 0 and n("2027-01-08", "2027-01-12") == 1
    # 休場日も動くものは平日で数える
    assert n("2026-12-30", "2026-12-31", "docs/world.json") == 1


def test_stale_list():
    tmp = Path(tempfile.mkdtemp())
    (tmp / "docs").mkdir()
    (tmp / "docs/radar.json").write_text('{"updated": "2026-12-30T22:00:00+09:00"}', encoding="utf-8")
    f = lambda s: [x["f"] for x in T.stale_list(tmp, now=datetime.fromisoformat(s).replace(tzinfo=T.JST))]   # noqa: E731
    for s in ("2026-12-30 23:43", "2026-12-31 23:43", "2027-01-01 23:43"):
        assert f(s) == [], s
    assert f("2027-01-04 23:43") == ["radar.json"]        # 休み明けに止まっていれば今までどおり知らせる


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
