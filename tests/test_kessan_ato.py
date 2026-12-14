# -*- coding: utf-8 -*-
"""kessan_ato.py の起点・物差し・表題の読み取りの試験（python -X utf8 tests/test_kessan_ato.py）"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import kessan_ato as K  # noqa: E402

CAL = ["2026-11-02", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12"]


def px():
    T = len(CAL)
    O = np.array([[100 + i, 50.0] for i in range(T)], dtype=float)
    C = np.array([[100.5 + i, 50.0] for i in range(T)], dtype=float)
    return K.Px(CAL, ["1111", "1306"], O, C)


def test_timing():
    assert K.timing_of("2026-11-05", "08:30") == "pre"
    assert K.timing_of("2026-11-05", "13:55") == "in"
    assert K.timing_of("2026-11-05", "15:15") == "in"       # 2024-11-05 から引けは 15:30
    assert K.timing_of("2024-08-01", "15:15") == "after"    # それより前は 15:00
    assert K.timing_of("2026-11-05", "15:30") == "after"
    assert K.timing_of("2026-11-05", None) is None


def test_anchor():
    p = px()
    # 引け後: p＝その日、a＝翌営業日
    assert p.idx("2026-11-05", "15:30", "after") == (2, 3)
    # 場中: p＝前の営業日、a＝翌営業日
    assert p.idx("2026-11-05", "13:55", "in") == (1, 3)
    # 寄り前: p＝前の営業日、a＝その日
    assert p.idx("2026-11-05", "08:00", "pre") == (1, 2)
    # 休日（11/03）の引け後: p＝前の営業日、a＝次の営業日
    assert p.idx("2026-11-03", "15:30", "after") == (0, 1)
    # 休日の寄り前でも同じ
    assert p.idx("2026-11-03", "08:00", "pre") == (0, 1)
    # 表の外
    assert p.idx("2026-11-12", "15:30", "after") is None


def test_measure():
    p = px()
    m = K.measure(p, {"code": "1111", "date": "2026-11-05", "time": "15:30"})
    # p=2（終値102.5）a=3（始値103・終値103.5）、5本目 a+4=7（終値107.5）
    assert m["anchor"] == "2026-11-06"
    assert abs(m["gap"] - round((103 / 102.5 - 1) * 100, 2)) < 1e-9
    assert abs(m["d1"] - round((103.5 / 103 - 1) * 100, 2)) < 1e-9
    assert abs(m["d5"] - round((107.5 / 103 - 1) * 100, 2)) < 1e-9
    assert abs(m["c1"] - round((103.5 / 102.5 - 1) * 100, 2)) < 1e-9
    assert m["x1"] == m["d1"]      # TOPIX は動いていない
    # 5本目がまだ無い回は d5 なし
    m2 = K.measure(p, {"code": "1111", "date": "2026-11-09", "time": "15:30"})
    assert m2["d5"] is None and m2["d1"] is not None


def px_long(n=30):
    """2026-11-02 から n 営業日（土日を飛ばす）。終値は 100.5+i、始値は 100+i"""
    from datetime import date, timedelta
    cal, d = [], date(2026, 11, 2)
    while len(cal) < n:
        if d.weekday() < 5:
            cal.append(d.isoformat())
        d += timedelta(days=1)
    O = np.array([[100 + i, 50.0] for i in range(n)], dtype=float)
    C = np.array([[100.5 + i, 50.0] for i in range(n)], dtype=float)
    return K.Px(cal, ["1111", "1306"], O, C)


def test_c5_c20():
    p = px_long()
    # 引け後 11/04（i=2）: p=2（終値102.5）a=3、5本目 a+4=7（107.5）、20本目 a+19=22（122.5）
    m = K.measure(p, {"code": "1111", "date": p.cal[2], "time": "15:30"})
    assert abs(m["c5"] - round((107.5 / 102.5 - 1) * 100, 2)) < 1e-9
    assert abs(m["c20"] - round((122.5 / 102.5 - 1) * 100, 2)) < 1e-9
    # c5 は窓と始値→5本目を合わせたもの（四捨五入の差まで）
    assert abs(m["c5"] - K.c5_from_seed(m)) <= 0.02
    # 20本目がまだ無い回は c20 なし（c5 はある）
    m2 = K.measure(p, {"code": "1111", "date": p.cal[-10], "time": "15:30"})
    assert m2["c20"] is None and m2["c5"] is not None
    # 区間の途中に飛びがあれば c20 は出さない
    p.C[15, 0] = 400.0
    m3 = K.measure(p, {"code": "1111", "date": p.cal[2], "time": "15:30"})
    assert m3["c20"] is None


def test_seed_c5_c20():
    p = px_long()
    assert K.c5_from_seed({"gap": 2.0, "d5": 3.0}) == round((1.02 * 1.03 - 1) * 100, 2)
    assert K.c5_from_seed({"gap": None, "d5": 3.0}) is None
    # 日足の範囲の中の回は測る（measure と同じ値）
    e = {"code": "1111", "date": p.cal[2], "time": "13:00"}
    assert K.c20_only(p, e) == K.measure(p, e)["c20"]
    # 表の最初の日より前の発表は測らない（発表の前の終値が表に無い）
    assert K.c20_only(p, {"code": "1111", "date": "2026-10-30", "time": "15:30"}) is None
    assert K.c20_only(p, {"code": "1111", "date": p.cal[0], "time": "13:00"}) is None
    assert K.c20_only(p, {"code": "9999", "date": p.cal[2], "time": "15:30"}) is None


def test_row_cols():
    # 新しい列は後ろに足す（銘柄ページの生成は前の8列の位置を読む）
    assert K.ROW_COLS[:12] == ["発表日", "時刻", "時間帯", "四半期", "決算期", "窓", "翌営業日", "5営業日後",
                               "前の終値→翌営業日の終値", "窓の対TOPIX", "翌営業日の対TOPIX", "5営業日後の対TOPIX"]
    assert K.ROW_COLS[12:] == [K.C5_COL, K.C20_COL]
    o = K.file_obj("1111", "テスト", [{"date": "2026-11-05", "time": "15:30", "timing": "after", "q": "2Q", "fy": "2027-03",
                                       "gap": 1.0, "d1": 1.0, "d5": 2.0, "c1": 2.01, "xg": 0, "x1": 0, "x5": 0,
                                       "c5": 3.02, "c20": 5.0}], None, "2026-12-11")
    assert len(o["rows"][0]) == len(K.ROW_COLS) and o["rows"][0][12:] == [3.02, 5.0]


def test_jump_guard():
    p = px()
    p.C[3, 0] = 400.0      # 1日で4倍＝取り込み漏れの類
    m = K.measure(p, {"code": "1111", "date": "2026-11-05", "time": "15:30"})
    assert m is None or m["d1"] is None or m["gap"] is None


def test_title():
    assert K.q_from_title("2027年３月期 第２四半期（中間期）決算短信〔日本基準〕（連結）") == "2Q"
    assert K.q_from_title("2026年12月期 第３四半期決算短信〔日本基準〕(連結)") == "3Q"
    assert K.q_from_title("2026年９月期 決算短信〔日本基準〕（非連結）") == "本決算"
    assert K.q_from_title("2027年３月期 中間決算短信〔日本基準〕（連結）") == "2Q"
    assert K.q_from_title("（訂正）「2027年３月期 第２四半期（中間期）決算短信〔日本基準〕（連結）」の一部訂正について") is None
    assert K.q_from_title("自己株式の取得状況に関するお知らせ") is None
    assert K.fy_from_title("2027年３月期 第２四半期決算短信") == "2027-03"


def test_summary():
    evs = [{"date": "2025-01-01", "time": "15:30", "timing": "after", "gap": 3.0, "d1": 1.0, "x1": 0.5, "c1": 4.0},
           {"date": "2025-04-01", "time": "15:30", "timing": "after", "gap": -5.0, "d1": -2.0, "x1": -1.0, "c1": -7.0},
           {"date": "2025-07-01", "time": "13:00", "timing": "in", "gap": 1.0, "d1": 0.5, "x1": 0.2, "c1": 1.5}]
    s = K.summarize(evs)
    assert s["n"] == 3 and s["up_x1"] == 2 and s["med_abs_d1"] == 1.0 and s["med_abs_gap"] == 3.0
    assert s["usual_time"] == "15:30" and s["usual_time_n"] == 2
    assert s["max"]["date"] == "2025-04-01"


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_") and callable(f):
            f()
            print("ok", k)
