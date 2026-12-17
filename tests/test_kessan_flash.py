# -*- coding: utf-8 -*-
"""決算速報（kessan_flash.py）の読み取りのテスト

断片はすべて 2026-09-14 にTDnetで開示された実物の短信から採った。
数字の読み違いはそのまま公開ページの誤りになるので、壊れやすい所を固定する。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kessan_flash import (extract, forecast_from_text, fc_rev,  # noqa: E402
                          fy_from_title, kind_of, progress, verdict)

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"  NG {label}\n     期待={want!r}\n     実際={got!r}")


def preamble(rows):
    """PreambleToForecasts の中身（表）を組む"""
    body = "".join("<tr>" + "".join(f"<td><p>{c}</p></td>" for c in r) + "</tr>" for r in rows)
    return ('<ix:nonNumeric contextRef="x" name="tse-ed-t:PreambleToForecasts">'
            f"<table>{body}</table></ix:nonNumeric>")


# ---- 表題の分類（訂正短信を今日の決算に混ぜない）
eq(kind_of("2027年１月期 第２四半期（中間期）決算短信〔日本基準〕（連結）"), "new", "通常の短信")
eq(kind_of("2026年７月期 決算短信（ＲＥＩＴ）"), "new", "REIT短信も短信")
eq(kind_of("(訂正・数値データ訂正)「2024年12月期 第3四半期決算短信〔日本基準〕（連結）」 の一部訂正に関するお知らせ"),
   "fix", "過去の期の訂正短信")
eq(kind_of("四半期連結財務諸表に対して公認会計士等による期中レビューを受けた2026年10月期第３四半期決算短信の開示が四半期末後45日を超えることに関するお知らせ"),
   None, "短信ではないお知らせ")
eq(kind_of("業績予想の修正に関するお知らせ"), None, "短信ではない")

# ---- 期は表題から（XBRLに FiscalYearEnd が無い様式がある）
eq(fy_from_title("2027年４月期 第１四半期決算短信〔日本基準〕（連結）"), "2027/04", "全角数字の期")
eq(fy_from_title("2026年10月期 第3四半期決算短信〔IFRS〕（連結）"), "2026/10", "2桁の月")

# ---- 予想表を文字で埋めている短信（イムラ 3955）
t = forecast_from_text(preamble([
    ["(％表示は、対前期増減率)"],
    ["売上高", "営業利益", "経常利益", "親会社株主に帰属する当期純利益", "1株当たり当期純利益"],
    ["百万円", "％", "百万円", "％", "百万円", "％", "百万円", "％", "円銭"],
    ["通期", "22,500", "3.1", "700", "△38.4", "750", "△36.7", "460", "△51.8", "46.07"],
    ["（注）直近に公表されている業績予想からの修正の有無：無"],
]))
eq((t.get("fc_sales"), t.get("fc_op"), t.get("fc_np"), t.get("fc_rev_flag")),
   (22500.0, 700.0, 460.0, "無"), "文字の予想表を列に当てはめる")

# 赤字予想（ReYuuJapan 9425）
t = forecast_from_text(preamble([
    ["売上高", "営業利益", "経常利益", "当期純利益", "1株当たり当期純利益"],
    ["百万円", "％", "百万円", "％", "百万円", "％", "百万円", "％", "円銭"],
    ["通期", "8,400", "134.2", "△52", "－", "△105", "－", "△107", "－", "△15.67"],
]))
eq((t.get("fc_sales"), t.get("fc_op"), t.get("fc_np")), (8400.0, -52.0, -107.0), "△は負の数")

# 売上と営業利益しか出さない会社（WHY HOW DO 3823）。第2四半期の行は読まない
t = forecast_from_text(preamble([
    ["売上高", "営業利益"],
    ["百万円", "％", "百万円", "％"],
    ["第2四半期(累計)", "―", "―", "―", "―"],
    ["通期", "6,259", "―", "165", "―"],
]))
eq((t.get("fc_sales"), t.get("fc_op"), t.get("fc_np")), (6259.0, 165.0, None), "列が少ない表・通期の行だけ")

# レンジ予想（Link-Uグループ 4446）は1つの数字にしない
t = forecast_from_text(preamble([
    ["売上収益", "営業利益", "税引前利益", "親会社の所有者に帰属する当期利益", "基本的１株当たり当期利益"],
    ["百万円", "％", "百万円", "％", "百万円", "％", "百万円", "％", "円銭"],
    ["通期", "4,000～4,200", "△16.7～△12.5", "400～480", "－～－", "370～450", "－～－",
     "241～293", "－～－", "17.00～20.67"],
]))
eq((t.get("fc_sales"), t.get("fc_op"), t.get("fc_range")), (None, None, True), "レンジ予想は数字にしない")

# セル数が合わない表は読まない（列を取り違えるくらいなら空にする）
t = forecast_from_text(preamble([
    ["売上高", "営業利益"],
    ["百万円", "％", "百万円", "％"],
    ["通期", "6,259", "165"],
]))
eq(t, {}, "セル数が合わない表は読まない")

# ---- 判定
eq(verdict(0.9, -1.9), "増収減益", "増収減益")
eq(verdict(-12.9, None), None, "前年が赤字で営業の率が無ければ判定しない")
base = {"q": "3Q", "fc_op": 5900.0, "fc_sales": 62900.0, "op": 4713.0}
eq(fc_rev({**base, "fc_rev_flag": "無"}, None), "据置", "修正無＝据置")
eq(fc_rev({**base, "fc_rev_flag": "有"}, 6500.0), "下方", "前回より低い＝下方")
eq(fc_rev({**base, "fc_rev_flag": "有"}, None), None, "修正有でも前回が分からなければ空")
eq(fc_rev({"q": "本決算", "fc_op": 485.0, "fc_sales": 3195.0}, None), "新規", "本決算は来期の新規予想")
eq(fc_rev({"q": "1Q", "fc_op": None, "fc_sales": None}, None), "なし", "予想を出していない")
eq(progress(base), 79.9, "進捗率（巴工業 6309）")
eq(progress({"q": "3Q", "fc_op": -552.0, "op": -300.0}), None, "赤字予想の進捗は出さない")


# ---- 売上高のタグ違い（2026-10-04 に直した）
#   小売の「営業収益」は OperatingRevenues、IFRS には NetSalesIFRS の会社がある。
#   NetSales / SalesIFRS に決め打ちしていた頃は売上高が空になり、判定も出せなかった。
def summary_zip(kind, tags):
    """最小のサマリーixbrlを1枚だけ入れたZIPを作る（実物の短信と同じ書式）"""
    import io
    import zipfile
    body = "".join(
        f'<ix:nonFraction name="tse-ed-t:{n}" contextRef="{c}" scale="6" decimals="-6">{v}</ix:nonFraction>'
        for n, c, v in tags)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"XBRLData/Summary/tse-{kind}-00000-20260925-ixbrl.htm", f"<html>{body}</html>")
    return buf.getvalue()


CUR = "CurrentAccumulatedQ2Duration_ConsolidatedMember_ResultMember"
PRI = "PriorAccumulatedQ2Duration_ConsolidatedMember_ResultMember"
q2 = ("QuarterlyPeriod", "CurrentAccumulatedQ2Instant", "2")
r = extract(summary_zip("qcedjpsm", [
    q2, ("OperatingRevenues", CUR, "119,023"), ("ChangeInOperatingRevenues", CUR, "6.7"),
    ("OperatingIncome", CUR, "5,708"), ("ChangeInOperatingIncome", CUR, "-2.6")]))
eq((r["sales"], r["sales_yoy"], verdict(r["sales_yoy"], r["op_yoy"])), (119023.0, 6.7, "増収減益"),
   "営業収益で売上を出す会社（ハローズ 2742）")

r = extract(summary_zip("qcedifsm", [
    q2, ("NetSalesIFRS", CUR, "1,986,357"), ("ChangeInNetSalesIFRS", CUR, "2.4"),
    ("OperatingIncomeIFRS", CUR, "100,000"), ("OperatingIncomeIFRS", PRI, "120,000")]))
eq((r["sales"], r["sales_yoy"]), (1986357.0, 2.4), "IFRSで NetSalesIFRS を使う会社（ニデック 6594）")



# ---- 空欄の自己終了タグと nonNumeric の入れ子（2026-10-24 に直した）
#   旧式の正規表現は `<ix:nonFraction … xsi:nil="true"/>` を開始タグとみなし、次の閉じタグまで
#   飲み込んでいた → 隣の欄の値が空欄の文脈に付き、本来の欄が消える。
#   7725 インターアクション 1Q（2026-10-09）: 短信は 経常 -125・純利益 -81 なのに ord/np が null だった
def raw_zip(kind, body):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"XBRLData/Summary/tse-{kind}-00000-20261009-ixbrl.htm", f"<html>{body}</html>")
    return buf.getvalue()


C1 = "CurrentAccumulatedQ1Duration_ConsolidatedMember_ResultMember"
NIL = '<ix:nonFraction name="tse-ed-t:{n}" contextRef="{c}" xsi:nil="true"/>'
VAL = '<ix:nonFraction name="tse-ed-t:{n}" contextRef="{c}" scale="6" decimals="-6" format="ixt:numdotdecimal"{s}>{v}</ix:nonFraction>'
body = (VAL.format(n="QuarterlyPeriod", c="CurrentAccumulatedQ1Instant", s="", v="1")
        + VAL.format(n="NetSales", c=C1, s="", v="816")
        + VAL.format(n="OperatingIncome", c=C1, s=' sign="-"', v="142")
        + NIL.format(n="ChangeInOperatingIncome", c=C1)          # 前年が黒字で比較不能＝空欄
        + VAL.format(n="OrdinaryIncome", c=C1, s=' sign="-"', v="125")
        + NIL.format(n="ChangeInOrdinaryIncome", c=C1)
        + VAL.format(n="ProfitAttributableToOwnersOfParent", c=C1, s=' sign="-"', v="81"))
r = extract(raw_zip("qcedjpsm", body))
eq((r["op"], r["ord"], r["np"], r["op_yoy"]), (-142.0, -125.0, -81.0, None),
   "空欄の自己終了タグで隣の欄を取り違えない（7725）")

# 注記の nonNumeric の中に数値タグが入れ子（さらに nonNumeric の入れ子・空欄の nonNumeric）
body = (VAL.format(n="QuarterlyPeriod", c="CurrentAccumulatedQ1Instant", s="", v="1")
        + '<ix:nonNumeric name="tse-ed-t:PreambleToForecasts" contextRef="x" xsi:nil="true"/>'
        + '<ix:nonNumeric name="tse-ed-t:NoteToDividends" contextRef="x"><p>注記'
        + '<ix:nonNumeric name="tse-ed-t:Other" contextRef="x">中</ix:nonNumeric>'
        + VAL.format(n="NetSales", c=C1, s="", v="1,000")
        + '</p></ix:nonNumeric>'
        + VAL.format(n="OperatingIncome", c=C1, s="", v="50"))
r = extract(raw_zip("qcedjpsm", body))
eq((r["sales"], r["op"], r.get("fc_src")), (1000.0, 50.0, None),
   "nonNumeric の入れ子の中の数値も拾う・空欄の予想注記を表として読まない")

# ---- 配当の状況（kessan_div.py・2026-10-24〜記録だけ）
from kessan_div import extract_div  # noqa: E402

D = '<ix:nonFraction name="tse-ed-t:DividendPerShare" contextRef="{w}YearDuration_{s}Member_NonConsolidatedMember_{t}Member" scale="0" decimals="2" format="ixt:numdotdecimal">{v}</ix:nonFraction>'
DN = '<ix:nonFraction name="tse-ed-t:DividendPerShare" contextRef="{w}YearDuration_{s}Member_NonConsolidatedMember_{t}Member" xsi:nil="true"/>'
body = (D.format(w="Prior", s="SecondQuarter", t="Result", v="10.00")
        + D.format(w="Prior", s="YearEnd", t="Result", v="34.00")
        + D.format(w="Prior", s="Annual", t="Result", v="44.00")
        + DN.format(w="Current", s="YearEnd", t="Lower")          # レンジでない会社の空欄
        + D.format(w="Current", s="YearEnd", t="Forecast", v="45.00")
        + D.format(w="Current", s="Annual", t="Forecast", v="55.00")
        + '<ix:nonNumeric name="tse-ed-t:CorrectionOfDividendForecastInThisQuarter" contextRef="x">無</ix:nonNumeric>'
        + '<ix:nonNumeric name="tse-ed-t:NoteToDividends" contextRef="x"><p>期末配当金45円00銭には、特別配当金10円00銭が含まれております。</p></ix:nonNumeric>')
v = extract_div(f"<html>{body}</html>", "qcedjpsm", "1Q")
eq((v["dps_prior"], v["dps_fc"], v["dps_fc_fy"], v["per"]["current_forecast"].get("ye"), v["rev"], v["special"]),
   (44.0, 55.0, "当期", 45.0, "無", True), "配当: 前期実績・今期予想・空欄のレンジを取り違えない（7725）")
v = extract_div("<html>" + D.format(w="Prior", s="Annual", t="Result", v="0.00")
                + '<td>' + DN.format(w="Current", s="Annual", t="Forecast") + '未定</td></html>', "qcedjpsm", "2Q")
eq((v["dps_prior"], v["dps_fc"], v.get("dps_fc_null")), (0.0, None, "予想未定"), "配当: 無配は0・未定は null と理由")
eq(extract_div("<html></html>", "qcrejpsm", "本決算"), None, "配当: REITは記録しない")

# ---- 売上の欄の名前が違う会社（2026-12-18 に直した）
#   銀行の「経常収益」・保険の「経常収益」・証券の「営業収益」・広告の「収益」などの要素名を足し、
#   数値タグの無い「事業収益」（130A VIS）は表の列の位置から読む
from kessan_flash import SALES_ALT, SALES_NG  # noqa: E402

eq([n for names in SALES_ALT.values() for n in names if SALES_NG.search(n)], [],
   "売上の候補に利益（Income/Profit/Loss）や1株当たりの要素を入れない")

r = extract(summary_zip("qcedjpsm", [
    q2, ("OrdinaryRevenuesBK", CUR, "149,783"), ("ChangeInOrdinaryRevenuesBK", CUR, "13.8"),
    ("OrdinaryIncome", CUR, "51,570"), ("ProfitAttributableToOwnersOfParent", CUR, "34,933")]))
eq((r["sales"], r["sales_yoy"], r.get("sales_label"), r["ord"]), (149783.0, 13.8, "経常収益", 51570.0),
   "銀行の経常収益を売上の欄に（群馬銀 8334）")

r = extract(summary_zip("qcedjpsm", [
    q2, ("NetSales", CUR, "1,000"), ("OperatingIncome", CUR, "50")]))
eq((r["sales"], r.get("sales_label")), (1000.0, None), "売上高のときは sales_label を出さない")

r = extract(summary_zip("qcedjpsm", [
    q2, ("Revenue2", CUR, "986"), ("ChangeInRevenue2", CUR, "10.2"), ("OperatingIncome", CUR, "-119")]))
eq((r["sales"], r["sales_yoy"], r.get("sales_label")), (986.0, 10.2, "収益"), "広告の「収益」（セーラー広告 2156）")

# 検査: 日本基準で営業利益が売上より大きければ、売上を読み違えたとみなして空にする
r = extract(summary_zip("qcedjpsm", [
    q2, ("OperatingRevenuesSpecific", CUR, "100"), ("OperatingIncome", CUR, "5,000")]))
eq((r["sales"], r["sales_yoy"], r.get("sales_ng")), (None, None, "営業利益が売上より大きい"),
   "営業利益より小さい売上は入れない")


def table(heads, units, rows):
    """経営成績の表（見出し・単位・データ行）。セルの中身は文字列か (要素名, 文脈, 値, 符号) のタグ"""
    def cell(c):
        if isinstance(c, tuple):
            n, ctx, v, sign = c
            s = ' sign="-"' if sign else ""
            return (f'<td>△<ix:nonFraction contextRef="{ctx}" decimals="-6" scale="6" name="tse-ed-t:{n}"{s}>'
                    f'{v}</ix:nonFraction></td>' if sign else
                    f'<td><ix:nonFraction contextRef="{ctx}" decimals="-6" scale="6" name="tse-ed-t:{n}">'
                    f'{v}</ix:nonFraction></td>')
        return f"<td><p>{c}</p></td>"
    trs = [heads, units, *rows]
    return "<table>" + "".join("<tr>" + "".join(cell(c) for c in r) + "</tr>" for r in trs) + "</table>"


Q3N = "CurrentAccumulatedQ3Duration_NonConsolidatedMember_ResultMember"
FCN = "CurrentYearDuration_NonConsolidatedMember_ForecastMember"
UNITS = ["", "百万円", "％", "百万円", "％", "百万円", "％", "百万円", "％", ""]
vis = (VAL.format(n="QuarterlyPeriod", c="CurrentAccumulatedQ3Instant", s="", v="3")
       + table(["", "事業収益", "営業利益", "経常利益", "四半期純利益", ""], UNITS,
               [["2026年12月期第３四半期", "55", "△15.7", ("OperatingIncome", Q3N, "369", True), "―",
                 ("OrdinaryIncome", Q3N, "364", True), "―", ("NetIncome", Q3N, "513", True), "―", ""]])
       + table(["", "事業収益", "営業利益", "経常利益", "当期純利益", ""], UNITS,
               [["通期", "80", "0.0", ("OperatingIncome", FCN, "515", True), "―",
                 ("OrdinaryIncome", FCN, "510", True), "―", ("NetIncome", FCN, "700", True), "―", ""]]))
r = extract(raw_zip("qnedjpsm", vis))
eq((r["sales"], r["sales_yoy"], r.get("sales_label"), r.get("sales_src"), r["op"], r["fc_sales"], r["fc_op"]),
   (55.0, -15.7, "事業収益", "text", -369.0, 80.0, -515.0),
   "数値タグの無い「事業収益」を表の列から読む（130A VIS）")

# 売上が「－」（売上の無いバイオ）は空のまま
bio = (VAL.format(n="QuarterlyPeriod", c="CurrentAccumulatedQ3Instant", s="", v="3")
       + table(["", "事業収益", "営業利益", "経常利益", "四半期純利益", ""], UNITS,
               [["2026年12月期第３四半期", "－", "－", ("OperatingIncome", Q3N, "612", True), "－",
                 ("OrdinaryIncome", Q3N, "557", True), "－", ("NetIncome", Q3N, "559", True), "－", ""]]))
r = extract(raw_zip("qnedjpsm", bio))
eq((r["sales"], r.get("sales_src"), r["op"]), (None, None, -612.0), "売上が「－」なら空のまま")

# 先頭の列が売上に当たらない言葉（保有契約年換算保険料）なら読まない（ライフネット生命 7157）
U2 = ["", "百万円", "％", "百万円", "％", "百万円", "％", ""]
ln = (VAL.format(n="QuarterlyPeriod", c="CurrentAccumulatedQ2Instant", s="", v="2")
      + table(["", "保有契約年換算保険料", "保険収益", "税引前利益", ""], U2,
              [["2027年3月期中間期", "38,283", "6.9", "18,295", "9.1",
                ("ProfitBeforeTaxIFRS", CUR, "5,289", False), "△16.1", ""]]))
r = extract(raw_zip("qcedifsm", ln))
eq((r["sales"], r["ord"]), (None, 5289.0), "売上に当たらない見出しの列は読まない")

# 先頭の列の見出しが利益なら読まない（売上の列が無い表で、営業利益を売上に入れない）
op_first = (VAL.format(n="QuarterlyPeriod", c="CurrentAccumulatedQ2Instant", s="", v="2")
            + table(["", "営業利益", "経常利益", ""], ["", "百万円", "％", "百万円", "％", ""],
                    [["2027年3月期中間期", "700", "1.0", ("OrdinaryIncome", CUR, "750", False), "2.0", ""]]))
r = extract(raw_zip("qcedjpsm", op_first))
eq((r["sales"], r["ord"]), (None, 750.0), "見出しが利益の列は売上にしない")

# 実績と違う欄（総売上高）を予想として読まない（セーラー広告 2156）
FCC = "CurrentYearDuration_ConsolidatedMember_ForecastMember"
sailor = (VAL.format(n="QuarterlyPeriod", c="CurrentAccumulatedQ2Instant", s="", v="2")
          + VAL.format(n="Revenue2", c=CUR, s="", v="986")
          + VAL.format(n="OperatingIncome", c=CUR, s=' sign="-"', v="119")
          + table(["", "総売上高", "営業利益", ""], ["", "百万円", "％", "百万円", "％", ""],
                  [["通期", "8,200", "1.0", ("OperatingIncome", FCC, "180", False), "―", ""]]))
r = extract(raw_zip("qcedjpsm", sailor))
eq((r["sales"], r.get("sales_label"), r["fc_sales"], r["fc_op"]), (986.0, "収益", None, 180.0),
   "実績（収益）と違う見出しの予想（総売上高）は読まない")

print(f"{'NG ' + str(NG) + '件' if NG else '全て一致 ✓'}")
sys.exit(1 if NG else 0)
