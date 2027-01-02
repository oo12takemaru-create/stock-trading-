# -*- coding: utf-8 -*-
"""朝の一面（ichimen.py）: AI の欄の検査・休場日・古いデータ・先物の確かめ・一報の選び方（ネットにはつながない）

python -X utf8 tests/test_ichimen.py
"""
import copy
import json
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import ai_analysis as A          # noqa: E402
import ichimen as I              # noqa: E402
import test_kyujo as TK          # noqa: E402

SRC = ("日経平均: 60,755.81 (前日+1.3%)\nナスダック: 24,000 (前日-0.6%)\n米10年債利回り: 5.06\n"
       "## 8〜30日先の予定\n9日後(1/8): 米雇用統計（12月分） 22:30\n23日後(1/22): 日銀会合 結果発表（1/21-22開催） 昼ごろ\n")
SCHED = [{"d": "2027-01-08", "t": "米雇用統計（12月分）", "time": "22:30", "iso": "2027-01-08T22:30:00+09:00"},
         {"d": "2027-01-22", "t": "日銀会合 結果発表（1/21-22開催）", "time": "昼ごろ", "iso": "2027-01-22T12:00:00+09:00"},
         {"d": "2027-01-13", "t": "米CPI（12月分）", "time": "22:30", "iso": "2027-01-13T22:30:00+09:00"},
         {"d": "2026-12-18", "t": "日銀会合 結果発表（12/17-18開催）", "time": "昼ごろ", "iso": "2026-12-18T12:00:00+09:00"}]
AI = {"tate": "主役は米国の金利", "lead": "米金利が5.06%に上がり、下で引ける予想です。",
      "reason": "ナスダックが-0.6%で、上げを伸ばす材料が足りません。",
      "forks": {"date": "2027-01-08", "event": "米雇用統計（12月分）",
                "roads": [{"name": "金利が下がる道", "note": "株の重しが軽くなる"}, {"name": "円高に振れる道", "note": "自動車の追い風が消える"}]}}


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=I.JST)


NOW = at("2026-12-30 06:18")


def chk(side="down", closed=False, now=NOW, **kw):
    v = copy.deepcopy(AI)
    v.update(kw)
    return I.check_ai(v, SRC, {"side": side} if side else None, closed, SCHED, now)


# ───────── AI の欄
def test_ai_ok():
    out, why = chk()
    assert why == {} and out["tate"] == AI["tate"]
    assert out["forks"]["when"] == "2027-01-08 22:30" and len(out["forks"]["roads"]) == 2
    out, why = chk(forks={**AI["forks"], "date": "2027-01-22", "event": SCHED[1]["t"]})
    assert why == {} and out["forks"]["time_text"] == "昼ごろ"
    assert chk(forks=None) == ({**chk()[0], "forks": None}, {})


def test_ai_only_bad_field_is_dropped():
    bad = [("tate", "金利"), ("tate", "主役は今日も米国の金利です"), ("tate", "主役は5%の金利だ"), ("tate", None), ("lead", "あ" * 61),
           ("reason", "あ" * 91), ("lead", "日経平均は上で引ける予想です"), ("reason", "ドル円は199.99円です"),
           ("lead", "米金利が5.06%で、上がる予想です")]
    bad += [("lead", f"今朝は{w}という見方です") for w in
            ("買い", "売り", "推奨", "おすすめ", "必ず", "リアルタイム", "狙い目", "チャンス", "過熱", "大底", "天井", "警戒", "要注意",
             "儲かる", "候補", "割安", "割高", "勝てる")]
    for k, v in bad:
        out, why = chk(**{k: v})
        assert list(why) == [k] and out[k] is None, (k, v, why)
        assert all(out[x] for x in I.AI_KEYS if x != k)
    # 外れの線の言い方は向きの矛盾ではない
    assert chk(lead="この線より上で引けたら、私の外れです")[1] == {}


def test_ai_forks():
    f = AI["forks"]
    r = f["roads"]
    for v in ({**f, "event": "米国の小売売上高"}, {**f, "date": "2027-01-09"}, {**f, "date": "2027-01-13", "event": "米CPI（12月分）"},
              {**f, "date": "2026-12-18", "event": SCHED[3]["t"]}, {**f, "roads": r[:1]}, {**f, "roads": r * 2},
              {**f, "roads": [r[0], r[0]]}, {**f, "roads": [r[0], {"name": "とても長い名前の道です", "note": "a"}]},
              {**f, "roads": [r[0], {"name": "荒れる道", "note": "恐怖指数が99を超える"}]}, "x"):
        out, why = chk(forks=v)
        assert list(why) == ["forks"] and out["forks"] is None and out["lead"], v
    assert "forks" in chk(now=at("2027-01-08 23:00"))[1]        # 終わった予定


def test_ai_no_call_and_closed():
    out, why = chk(side=None)
    assert set(why) == {"lead", "reason"}
    out, why = chk(side=None, closed=True, lead="米金利が5.06%に上がりました")
    assert set(why) == {"reason"} and out["lead"]
    assert "lead" in chk(side=None, closed=True, lead="9:00の寄り付きを見ます")[1]
    assert I.check_ai(None, SRC, None, False, SCHED, NOW)[0] == dict.fromkeys(I.AI_KEYS)
    assert "ichimen" in I.check_ai(AI, "", {"side": "down"}, False, SCHED, NOW)[1]


def test_ingest_keeps_morning_paper():
    """ichimen の中身が何であっても、ai_analysis.json は同じ物が出る"""
    def run(extra):
        tmp = Path(tempfile.mkdtemp())
        ans = TK.raw_answer()
        if extra is not None:
            ans["ichimen"] = extra
        (tmp / "a.json").write_text(json.dumps({"latest": TK.entry("2026-12-30"), "history": []}), encoding="utf-8")
        (tmp / "ans.json").write_text(json.dumps(ans, ensure_ascii=False), encoding="utf-8")
        (tmp / "in.txt").write_text(TK.SRC, encoding="utf-8")
        with TK.clock("2027-01-04 06:18"):
            A.run_answer(str(tmp / "a.json"), str(tmp / "ans.json"), "x", str(tmp / "in.txt"))
        return json.loads((tmp / "a.json").read_text(encoding="utf-8")), json.loads((tmp / "ichimen_ai.json").read_text(encoding="utf-8"))
    base, none = run(None)
    assert none == {"date": "2027-01-04", **dict.fromkeys(I.AI_KEYS)}
    for x in (AI, "こわれた欄", {"tate": "買うべき（1234）", "forks": [1]}):
        got, _ = run(x)
        assert got == base and "ichimen" not in json.dumps(got)
    assert run({"tate": "主役は米国の金利"})[1]["tate"] == "主役は米国の金利"


def test_prompt_has_fields():
    with TK.clock("2026-12-30 06:05"):
        p = A.build_prompt("none.json", TK.SRC, "2026-12-30")
    assert '"ichimen"' in p and "分かれ道" in p and '"today_call"' in p
    with TK.clock("2026-12-31 06:05"):
        p = A.build_prompt("none.json", TK.SRC, "2026-12-31")
    assert '"ichimen"' in p and '"forks"' not in p


# ───────── 先物
def bars(*xs):
    idx = pd.DatetimeIndex([pd.Timestamp(t, tz="Asia/Tokyo") for t, _ in xs])
    return pd.Series([float(v) for _, v in xs], index=idx)


def test_futures():
    h = bars(("2026-12-20 09:00", 1), ("2026-12-25 02:45", 110), ("2026-12-29 05:45", 110), ("2026-12-29 06:00", 90),
             ("2026-12-30 05:45", 90))
    assert I.verify_future("2026-12-25", "up", 100, h)["ok"]
    x = I.verify_future("2026-12-28", "up", 100, h)               # クリスマスで CME が休み＝前営業日の引けより前の値
    assert not x["ok"] and "引けより前" in x["why"]
    assert I.verify_future("2026-12-29", "up", 100, h)["ok"]      # 6:00〜6:15 の足はまだ閉じていないので使わない
    assert not I.verify_future("2026-12-29", "down", 100, h)["ok"]
    assert I.verify_future("2026-12-31", "up", 100, h) is None    # その朝の足がまだ届いていない＝決めない
    assert I.verify_future("2026-12-18", "up", 100, h) is None    # 履歴の外
    assert I.verify_future("2026-12-29", "up", 100, None) is None and I.verify_future("2026-12-29", None, 100, h) is None


def test_committed_book():
    """12月の記録: アーサーは既存の採点と同じ・先物は確かめた日だけ"""
    book = {r["d"]: r for r in I.jload(ROOT / "data/ichimen/futures.json")}
    rec = I.jload(ROOT / "docs/ai_record.json")["call"]["rows"]
    dec = [r for r in rec if r["d"] <= "2026-12-30"]
    assert len(dec) == 16 and all(r["fst"] for r in dec)
    assert [d for d, r in sorted(book.items()) if not r["ok"] and d <= "2026-12-30"] == ["2026-12-28"]
    assert all(book[r["d"]]["side"] == r["f"] for r in dec)


# ───────── 組み立て
def site(tmp, pbd="2026-12-29", issue="2026-12-30", tc=-7, ev=None, rows=((("2026-12-29"), "up", "up", 1.35),)):
    docs, data = tmp / "docs", tmp / "data"
    (docs / "yochou").mkdir(parents=True, exist_ok=True)
    data.mkdir(exist_ok=True)

    def w(p, o):
        p.write_text(json.dumps(o, ensure_ascii=False), encoding="utf-8")
    w(docs / "thermo100.json", {"updated": f"{pbd}T22:00:00+09:00"})
    w(docs / "thermo100_hist.json", {"items": [{"d": "2026-12-01", "tc": -6, "r": "BEARISH"}, {"d": pbd, "tc": tc, "r": "BEARISH"}]})
    w(docs / "ai_analysis.json", {"latest": {"date": issue, "today_call": {"side": "down", "line": 60755.81, "fut_side": "down"}}})
    w(docs / "ai_record.json", {"call": {"rows": [{"d": d, "a": a, "f": f, "line": 100, "ret": r} for d, a, f, r in rows]}})
    w(docs / "yochou" / "events_today.json", {"date": pbd, "items": ev if ev is not None else {
        "1": [{"d": pbd, "type": "stop_high"}], "2": [{"d": pbd, "type": "gap_up"}, {"d": pbd, "type": "volume_surge"}],
        "3": [{"d": "2026-12-01", "type": "stop_high"}]}})
    n, k = 10000, {"stop_high": 3400, "gapvol": 4000, "gap_up": 4200, "volume_surge": 4300}
    w(docs / "yochou" / "stats.json", {"updated": "u", "types": [
        {"type": t, "rows": [{"band": "all", "window": 5, "vs_all_n": n, "vs_all_up": u, "signal_ok": True, "vs_all_status": "confirmed"}]}
        for t, u in k.items()]})
    w(data / "base5.json", {"types": {t: {"n": n, "k": u, "days": 1200, "rand_pct": 46.5, "from": "2021-11-24", "to": "2026-11-13"}
                                      for t, u in k.items()}})
    return docs, data


H = bars(("2026-12-20 09:00", 1), ("2026-12-29 05:45", 110), ("2026-12-30 05:45", 60000))


def test_build_open_day():
    docs, data = site(Path(tempfile.mkdtemp()))
    ai = {"date": "2026-12-30", "tate": "t", "lead": "l", "reason": None, "forks": None}
    d, book = I.build(NOW, docs, data, ai, H)
    assert d["open_today"] and d["next_open"] == "2027-01-04"
    assert d["thermo"] == {"c": -7, "prev_c": -6, "label": "弱気", "close_date": "2026-12-29", "final": False}
    assert d["yosou"] == {"dir": "down", "line": 60755.81, "futures_dir": "down"}
    assert d["yesterday"] == {"date": "2026-12-29", "arthur": True, "futures": True, "chg_pct": 1.35}
    assert d["arthur"] == {"tate": "t", "lead": "l", "reason": None}
    assert d["record"]["arthur"] == [{"date": "2026-12-29", "hit": True}] == d["record"]["futures"]
    i = d["ippou"]
    assert (i["kind"], i["count"], i["n"], i["k"], i["base_pct"], i["event_date"]) == ("stop_high", 1, 10000, 3400, 46.5, "2026-12-29")
    # 先物の足が取れない朝: 向きも成績も出さない
    d, _ = I.build(NOW, docs, data, ai, None)
    assert d["yosou"]["futures_dir"] is None and d["record"]["futures"] == [] and d["yesterday"]["futures"] is None
    assert d["record"]["futures_unknown"] == ["2026-12-29"]


def test_build_missing_or_old():
    docs, data = site(Path(tempfile.mkdtemp()), issue="2026-12-29")
    d, _ = I.build(NOW, docs, data, {"date": "2026-12-29", "tate": "昨日の文"}, H)
    assert d["arthur"] is None and d["yosou"] is None and d["forks"] is None and d["thermo"] and d["date"] == "2026-12-30"
    docs, data = site(Path(tempfile.mkdtemp()), pbd="2026-12-28", rows=(("2026-12-28", "up", "up", -0.5),))
    d, _ = I.build(NOW, docs, data, None, H)
    assert d["thermo"] is None and d["ippou"] is None and d["yesterday"] is None and d["yosou"]
    d, _ = I.build(NOW, Path(tempfile.mkdtemp()), data, None, None)          # 何も無い
    assert d["thermo"] is None and d["arthur"] is None and d["ippou"] is None and d["record"]["arthur"] == []


def test_build_closed_days():
    tmp = Path(tempfile.mkdtemp())
    docs, data = site(tmp, pbd="2026-12-30", issue="2026-12-31", rows=(("2026-12-30", "down", "down", 0.5),))
    d, book = I.build(at("2026-12-31 06:18"), docs, data, None, H)
    assert not d["open_today"] and d["yosou"] is None and d["next_open"] == "2027-01-04" and d["ippou"]["kind"] == "stop_high"
    assert d["yesterday"]["date"] == "2026-12-30" and d["yesterday"]["arthur"] is False
    I.write(d, book, docs, data)
    d, _ = I.build(at("2027-01-01 06:18"), docs, data, None, H)
    assert d["ippou"] is None and d["next_open"] == "2027-01-04"              # 12/30 の出来事は 12/31 の朝に出した


def test_thermo_final():
    tmp = Path(tempfile.mkdtemp())

    def final(pbd, now, updated):
        docs, _ = site(tmp, pbd=pbd)
        (docs / "thermo100.json").write_text(json.dumps({"updated": updated}), encoding="utf-8")
        return I.thermo_of(docs, now)["final"]
    assert not final("2026-12-29", "2026-12-30", "2026-12-30T05:55:00+09:00")
    assert final("2026-12-29", "2026-12-30", "2026-12-30T08:04:00+09:00")
    assert final("2026-12-25", "2026-12-28", "2026-12-25T18:00:00+09:00")     # 米国だけ休場の日は待つものが無い
    docs, _ = site(tmp)
    doc, book = I.build(NOW, docs, tmp / "data", None, H)
    I.write(doc, book, docs, tmp / "data")
    assert not I.refresh_thermo(NOW, docs)
    (docs / "thermo100.json").write_text('{"updated": "2026-12-30T08:04:00+09:00"}', encoding="utf-8")
    assert I.refresh_thermo(NOW, docs) and I.jload(docs / "ichimen.json")["thermo"]["final"]
    assert not I.refresh_thermo(NOW + timedelta(days=1), docs)                # 前の日の版は直さない


# ───────── 一報
def test_ippou_rotation():
    tmp = Path(tempfile.mkdtemp())
    docs, data = site(tmp)
    base = I.jload(data / "base5.json")
    t = I.thermo_of(docs, "2026-12-30")
    got = []
    days = (docs / "ichimen_days")
    days.mkdir()
    for d in ("2027-01-05", "2027-01-06", "2027-01-07", "2027-01-08", "2027-01-12"):
        p = I.prev_bizday(d)
        ev = {"1": [{"d": p, "type": "stop_high"}], "2": [{"d": p, "type": "gap_up"}, {"d": p, "type": "volume_surge"}]}
        (docs / "yochou/events_today.json").write_text(json.dumps({"date": p, "items": ev}), encoding="utf-8")
        i = I.ippou_of(docs, base, d, t)
        got.append(i["kind"])
        (days / f"{d}.json").write_text(json.dumps({"date": d, "ippou": i}), encoding="utf-8")
    assert got == ["stop_high", "gapvol", "gap_up", "volume_surge", "stop_high"]
    assert I.ippou_of(docs, base, "2027-01-12", t)["kind"] == "stop_high"      # 同じ朝に作り直しても変わらない


def test_ippou_strong_only():
    docs, data = site(Path(tempfile.mkdtemp()))
    st, base = I.jload(docs / "yochou/stats.json"), I.jload(data / "base5.json")
    assert set(I.strong(st, base)) == {"stop_high", "gapvol", "gap_up", "volume_surge"}
    r = st["types"][0]["rows"][0]
    for k, v in (("signal_ok", False), ("vs_all_status", "weak"), ("vs_all_n", 2000), ("vs_all_n", 11000), ("vs_all_up", 3700)):
        s2 = copy.deepcopy(st)
        s2["types"][0]["rows"][0] = {**r, k: v}
        assert "stop_high" not in I.strong(s2, base), (k, v)
    assert I.strong(st, None) == {} and I.strong(None, base) == {}


def test_ippou_cold_or_none():
    docs, _ = site(Path(tempfile.mkdtemp()), ev={})
    it = I.jload(ROOT / "docs/thermo_long_hist.json")
    (docs / "thermo_long_hist.json").write_text(json.dumps(it), encoding="utf-8")
    i = I.ippou_of(docs, {}, "2026-12-30", {"c": -7})
    assert i["kind"] == "thermo_cold" and i["k"] is None and i["base_pct"] is None and i["n"] > 1200
    assert 1.4 < i["move_pct"] < 1.7 and 0.9 < i["move_base_pct"] < 1.2 and "−7℃" in i["head"]
    assert I.ippou_of(docs, {}, "2026-12-30", {"c": -3}) is None and I.ippou_of(docs, {}, "2026-12-30", None) is None


def test_committed_base():
    b = I.jload(ROOT / "data/ichimen/base5.json")
    assert set(b["types"]) == set(I.KINDS) and b["check"]["mean_diff_median"] < 0.1
    for v in b["types"].values():
        assert 40 < v["rand_pct"] < 50 and v["from"] >= "2021-11-22"
    st = I.strong(I.jload(ROOT / "docs/yochou/stats.json"), b)
    assert {"stop_high", "gapvol", "gap_up"} <= set(st), st


def test_words():
    import ai_morning_extra as X
    import deep_material as dm
    for h, n in I.KINDS.values():
        for t in (h, n):
            assert not X.banned_word(t, X.ARTHUR_ALLOW) and not dm.words_ok(t) and not I.NG.search(t), t


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
