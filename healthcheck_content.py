# -*- coding: utf-8 -*-
"""公開JSONの「中身」を点検する（鮮度とは別・data-healthcheck.yml から呼ぶ）

■ なぜ要るか
  FREDが2026-08-15から取れなくなっていたのに、gauge.json は毎日更新され続けた。
  鮮度だけを見る healthcheck は「今日も更新されている」ので何も言わず、
  30日の前回値フォールバックが切れて未判定3つになった9/12以降も黙っていた。
  「毎日更新されているが中身は失敗」を捕まえる仕組みが無かった。

■ 1日では騒がない
  データ元が一時的に落ちるのは日常。**2営業日続いたとき**だけ問題として扱う。
  前日の状態は git の履歴から読む（状態ファイルを持たず、後から検証もできる）。

■ 判定は「明らかに壊れている」ときだけ
  件数のしきい値は平常値のおよそ半分に置く。少し減っただけで鳴る監視は、
  やがて誰も見なくなる。
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
HERE = Path(__file__).parent


def bizdays_between(d1, d2):
    """d1→d2 の営業日数（土日のみ除く。祝日は見ない＝安全側に厳しめ）"""
    n, cur = 0, d1
    while cur < d2:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            n += 1
    return n


def prev_bizday(d):
    cur = d - timedelta(days=1)
    while cur.weekday() >= 5:
        cur -= timedelta(days=1)
    return cur


# ─── 個別の判定 ────────────────────────────────────────────
# 返り値: None なら正常、文字列なら「何が壊れているか」
def ck_gauge_unknown(d, ctx):
    n = d.get("unknown")
    if n is None:
        n = sum(1 for g in d.get("gauges", []) if g.get("on") is None)
    if n >= 2:
        return f"取得失敗が{n}個（5つ中）"
    return None


class Warn(str):
    """⚠️ にとどめる知らせ（2営業日続いても要対応にしない）。
    月次の指標の「前回値で代用」のように、続いていても直ちに問題ではないもの用。
    ここで止めないと本当の失敗が毎日の ❌ に埋もれる"""


def ck_gauge_stale(d, ctx):
    # 前回値で代用している＝取得自体は失敗している。未判定になる前に気づくための早期警報。
    # CAPE（月次）は ck_gauge_cape で別に見る
    st = [g for g in d.get("gauges", []) if g.get("stale") and g.get("key") != "cape"]
    if st:
        keys = "・".join(g.get("label") or g.get("key") for g in st)
        return f"前回値で代用中が{len(st)}個（{keys}）＝取得は失敗している"
    return None


# CAPE の前回値で代用してよい日数（値の月の初日から）。gauge_fetch.CAPE_MAX_AGE_DAYS と同じ。
# 月次の値なので、1か月（最長31日）＋公表の遅れ・連休の余裕2週間＝45日。
# それまでは「月次の値をまだ使える」ので ⚠️ にとどめ、パイプラインを落とさない。
# 超えたら少なくとも1回ぶんの月次の更新を取りこぼしている＝ ❌。
CAPE_MAX_AGE_DAYS = 45


def _month_start(s):
    s = str(s or "")
    return datetime.strptime(s[:10] if len(s) >= 10 else s[:7] + "-01", "%Y-%m-%d").date()


def ck_gauge_cape(d, ctx):
    """CAPE（月次）の取得失敗（2026-12-08 追加）。
    multpl.com が 11/24 から取れず、前回値で代用が続いて「傾斜計（前回値で代用）」が
    2営業日連続になり、Pipeline Daily が毎回 failure になっていた（他の失敗が埋もれる）"""
    c = next((g for g in d.get("gauges", []) if g.get("key") == "cape"), None)
    if c is None:
        return "CAPE の項目が無い"
    if c.get("on") is None:
        return f"CAPE が未判定（{c.get('detail') or '理由不明'}）＝前回値も{CAPE_MAX_AGE_DAYS}日の上限を超えた"
    if not c.get("stale"):
        return None
    try:
        age = (ctx.ref - _month_start(c.get("asof"))).days
    except Exception:
        return f"CAPE を前回値で代用中・asof（{c.get('asof')}）を読めない"
    msg = f"CAPE を前回値で代用中（{c.get('asof')} の値・{age}日前）"
    if age <= CAPE_MAX_AGE_DAYS:
        return Warn(msg + f"＝月次の指標なので{CAPE_MAX_AGE_DAYS}日までは様子見")
    return msg + f"＝{CAPE_MAX_AGE_DAYS}日を超えた。取得先（gauge_fetch.CAPE_SOURCES）を確かめる"


def ck_crash_tradedate(d, ctx):
    """取得に失敗すれば crash_fetch.py は異常終了するが、価格が古いまま返ってきた場合は
    「更新はされたのに中身は一昨日」になる。ここはその取りこぼしを見る。

    ★基準はカレンダーではなくヒートマップの取引日★
      土日しか知らない日数計算で「何営業日前か」を測ると、連休のたびに誤検知する。
      同じ日の相場を見ている別のJSONと突き合わせれば、祝日を知らなくても判定できる。
    """
    td = d.get("trade_date")
    if not td:
        return "trade_date が無い"
    ref = (ctx.at("docs/heatmap.json") or {}).get("trade_date")
    if not ref:
        return None                     # 比べる相手がいなければ判定しない
    if td < ref:
        return f"trade_date が {td}（ヒートマップは {ref} を見ている＝古い相場を表示している）"
    return None


def ck_score3(d, ctx):
    if d.get("inputs_ok") is False:
        return "inputs_ok が false（入力が揃わないまま採点している）"
    return None


def ck_stale_flag(d, ctx):
    if d.get("stale") is True:
        return f"stale が true（中身は {d.get('asof') or d.get('target_date')} 時点）"
    return None


def ck_ai(d, ctx):
    lt = d.get("latest") or {}
    if not (lt.get("headline") or "").strip():
        return "本文（headline）が空"
    return None


def count_check(path, floor, what):
    def f(d, ctx):
        n = len(d.get(path, []))
        if n < floor:
            return f"{what}が{n}件（平常時の半分未満・しきい値{floor}）"
        return None
    return f


def ck_heatmap(d, ctx):
    """件数に加えて、需給レイヤーの列（2026-10-21 v2）が全銘柄で欠けていないか。
    mr（信用倍率）が1つも無い＝shinyo_meigara.json を読めていない。updated は進むので鮮度では捕まらない"""
    msg = count_check("items", 200, "銘柄")(d, ctx)
    if msg:
        return msg
    if not any(i.get("mr") is not None for i in d.get("items") or []):
        return "mr（信用倍率）が全銘柄で空（需給レイヤーが灰色一色になっている）"
    return None


def ck_n225_contrib(d, ctx):
    """日経225の寄与度（2026-10-24）。Σ寄与度と日経平均の前日比の差が ±3円を超えて表示を止めた回を知らせる。
    updated は進むので鮮度では捕まらない。係数（data/n225_coef.json）の割り戻しの失敗と、基準の月末が古すぎるのも見る"""
    nk = d.get("nk")
    if nk is None:
        return "nk（寄与度の要約）が無い＝寄与度を計算していない"
    if not nk.get("ok"):
        return f"寄与度を止めている: {nk.get('why')}（{nk.get('td')}・Σ{nk.get('sum')}円 / 前日比{nk.get('chg')}円）"
    co = ctx.at("data/n225_coef.json") or {}
    if co.get("refit_note"):
        r = co["refit_note"]
        return f"係数の割り戻し直しに失敗（{r.get('from')}〜: {r.get('why')}）"
    asof = (co.get("base") or {}).get("asof")
    if asof and (ctx.ref - datetime.fromisoformat(asof).date()).days > 45:
        return f"係数の基準の月末が {asof}（45日より前）＝月末ウエートを取り込めていない"
    return None


SHINYO_JUMP = 15.0     # 全体の買い残の前日比がこれ（%）を超えたら知らせる


def ck_shinyo_daily(d, ctx):
    """件数に加えて、全銘柄の買い残の合計が前日から±15%を超えて動いていないか（2026-10-21 追加）。
    10/20 申込分で JPX の PDF の総合計が前日比 −27.7%（37.2億株→26.9億株）。取り込みは JPX の
    総合計と一致していたので取り込みの故障ではないが、平常は1日±1%前後しか動かない。
    公表内容の異常（後日の訂正など）に気づけるよう知らせる。updated は進むので鮮度では捕まらない"""
    msg = count_check("items", 2000, "銘柄")(d, ctx)
    if msg:
        return msg
    # JPX が PDF を差し替えた（shinmei_fetch.py が直近5日を取り直して上書きした）日を知らせる
    ref = ctx.ref.isoformat() if ctx is not None else None
    reps = [r for r in d.get("replaced") or [] if ref is None or r.get("at") == ref]
    if reps:
        return "・".join(f"{r['date']} 分が差し替わった（買い残 合計 {r['before'] / 1e8:.2f}億株→{r['after'] / 1e8:.2f}億株）"
                        for r in reps)
    dates = d.get("dates") or []
    if len(dates) < 2:
        return None
    k = len(dates) - 1
    cur = sum(v[k][2] for v in (d.get("items") or {}).values()
              if v and len(v) > k and v[k] and v[k - 1])
    prev = sum(v[k - 1][2] for v in (d.get("items") or {}).values()
               if v and len(v) > k and v[k] and v[k - 1])
    if prev <= 0:
        return None
    chg = (cur / prev - 1) * 100
    if abs(chg) > SHINYO_JUMP:
        return (f"全体の買い残が前日比 {chg:+.1f}%（{dates[k - 1]} {prev / 1e8:.2f}億株 → {dates[k]} {cur / 1e8:.2f}億株）"
                f"＝JPXの公表内容か取り込みの異常。PDFの総合計と見比べる")
    return None


def ck_board(d, ctx):
    want = {"radar.json", "gauge.json", "crash.json", "karauri.json", "kessan.json",
            "shinyo.json", "investor_flow.json", "cot.json", "ai_analysis.json", "heatmap_agg"}
    miss = want - set((d.get("files") or {}).keys())
    if miss:
        return f"トップの要約に {'・'.join(sorted(miss))} が入っていない（元データを読めなかった）"
    return None


SHINYO_MAX_DAYS = 14   # 申込み日（金曜）→翌週火曜ごろ公表。次の公表直前でも11日。祝日ぶんを足して14日


def ck_shinyo_datadate(d, ctx):
    """信用買い残（全体）の申込み日が古すぎないか（2026-10-16 追加）。
    JPX が 9/25 申込み分から様式（mtseisan*.xls → *_mtcurrent.xlsx）を変え、shinyo_fetch.py が
    新しいファイルを1つも拾えないまま「成功」し続け、9/18 のまま4週止まっていた。
    updated は毎日進むので鮮度（data_targets）では捕まらない。中身の日付を見る"""
    dt = d.get("date")
    if not dt:
        return "date（申込み日）が無い"
    age = (ctx.ref - datetime.fromisoformat(dt).date()).days
    if age > SHINYO_MAX_DAYS:
        return f"申込み日が {dt}（{age}日前）＝JPXの新しい公表を取り込めていない"
    return None


HORIZON_DAYS = 60     # 定例イベントの、分かっている一番先の日程がこれより手前なら知らせる


def ck_event_horizon(d, ctx):
    """日程表の貼り忘れ・取り忘れ（積上⑥ Fable判断 2026-10-08）。
    米CPI・雇用統計の日程は BLS が bot を弾くので手で貼っていて、2025年分で止まったまま
    2026年の発表回が10か月統計に入っていなかった。翌年分は BLS が秋〜年末に出す。

    ★知らせるのは週1回（火曜の点検）だけ★ 公表を待つ間は毎晩同じ内容になるので、
    毎晩鳴らすと通知を見なくなる。月曜は「今日だけ」、火曜に前営業日（月曜）も同じ
    ＝2営業日連続として要対応に上がる、という既存の仕組みに乗せている。"""
    if ctx.ref.weekday() not in (0, 1):
        return None
    hz = d.get("horizon") or {}
    names = {"boj": "日銀会合", "fomc": "FOMC", "cpi": "米CPI", "payroll": "米雇用統計"}
    short = []
    for k, nm in names.items():
        last = hz.get(k)
        if not last or (datetime.fromisoformat(last).date() - ctx.ref).days < HORIZON_DAYS:
            short.append(f"{nm}（最終 {last or 'なし'}）")
    if short:
        return (f"日程の先行きが{HORIZON_DAYS}日未満: " + "・".join(short)
                + "。公表されたら event_dates.py に足す（BLS は BLS_CPI / BLS_EMP に貼る）")
    return None


HOLIDAY_NOTICE_MONTH = 11     # この月になっても翌年の休場日の表が無ければ知らせる


def holiday_table_gaps(ref):
    """休場日の表（東証=cron-worker/src/holidays.js・米国=us_bizday.py）の穴を文字列の一覧で返す。

    - 今年の表が無い／11月からは翌年の表が無い
    - 東証: 表の日付が、祝日法どおりの計算（jp_bizday）と食い違う（書き漏れ・書き間違い）
    """
    import us_bizday
    from jp_bizday import holidays
    try:
        from check_freshness import _load_holidays
        days, years = _load_holidays()
    except SystemExit as e:                # 表が読めない・書きかけ（check_freshness は異常終了で知らせる）
        return [f"東証の休場日の表が読めない（{e}）"]
    need = [ref.year] + ([ref.year + 1] if ref.month >= HOLIDAY_NOTICE_MONTH else [])
    out = []
    for y in need:
        if y not in years:
            out.append(f"東証の{y}年分が無い（cron-worker/src/holidays.js に足して wrangler deploy）")
        else:
            want = {d.isoformat() for d in holidays(y) if d.weekday() < 5}
            got = {d for d in days if d.startswith(f"{y}-")}
            if want != got:
                out.append(f"東証の{y}年分が計算と違う（{'・'.join(sorted(want ^ got))}）")
        if y not in us_bizday.KNOWN_YEARS:
            out.append(f"米国の{y}年分が無い（us_bizday.py と cron-worker/src/us_market.js の両方に足す）")
    return out


def ck_holiday_table(d, ctx):
    """休場日の表の足し忘れ（2026-12-29）。2027年分が元日しか無いことに年末まで気づかなかった。

    出し方は ck_event_horizon と同じ＝月・火だけ見て、火曜に要対応へ上げる（週1回）。
    パイプラインの中の点検（HEALTHCHECK_MODE=check）では ⚠️ にとどめる。急ぎではないので、
    18:00・21:00 のパイプラインを失敗にしない。スマホへは夜の単独の点検が知らせる。
    d（読んだ JSON）は使わない。"""
    if ctx.ref.weekday() not in (0, 1):
        return None
    gaps = holiday_table_gaps(ctx.ref)
    if not gaps:
        return None
    msg = "・".join(gaps)
    return Warn(msg) if os.environ.get("HEALTHCHECK_MODE") == "check" else msg


CHECKS = [
    # 休場日の表は docs の JSON ではないので、必ずある event_score.json を置き場として借りる（中身は見ない）
    ("docs/event_score.json",  "休場日の表（翌年分）",   ck_holiday_table),
    ("docs/event_score.json",  "相場の暦の日程（先行き）", ck_event_horizon),
    ("docs/gauge.json",        "傾斜計（取得失敗）",     ck_gauge_unknown),
    ("docs/gauge.json",        "傾斜計（前回値で代用）", ck_gauge_stale),
    ("docs/gauge.json",        "傾斜計 CAPE（月次）",    ck_gauge_cape),
    ("docs/crash.json",        "着火判定",               ck_crash_tradedate),
    # ★2026-10-07 追加★ movers_daily.py は「成功」して updated も進んだのに、取得した日足が
    #   前々日までしか無く trade_date が古いままだった（10/7 深夜の回）。鮮度（updated）では
    #   捕まらないので、着火判定と同じくヒートマップの取引日と突き合わせる
    ("docs/prices.json",       "全銘柄の値動き",         ck_crash_tradedate),
    ("docs/prices_ma.json",    "全銘柄の移動平均線",     ck_crash_tradedate),   # 2026-12-17 追加
    ("docs/score3.json",       "3軸スコア",              ck_score3),
    ("docs/free_scanner.json", "無料スキャナー",         ck_stale_flag),
    ("docs/market_jiai.json",  "地合い",                 ck_stale_flag),
    ("docs/ai_analysis.json",  "AI朝刊",                 ck_ai),
    ("docs/board.json",        "トップの要約",           ck_board),
    ("docs/heatmap.json",      "ヒートマップ",           ck_heatmap),
    ("docs/heatmap_225.json",  "日経225の寄与度",        ck_n225_contrib),
    ("docs/karauri.json",      "空売り残高",             count_check("stocks", 700, "銘柄")),
    ("docs/tenbagger.json",    "十倍株スキャナー",       count_check("items", 10, "銘柄")),
    ("docs/investor_flow.json", "投資部門別",            count_check("items", 4, "主体")),
    # 平常は約4,250銘柄。PDFの様式が変わって行を読み落とすと、まずここが減る
    ("docs/shinyo_daily.json", "銘柄別信用残（日次）",   ck_shinyo_daily),
    ("docs/shinyo.json",       "信用買い残（全体の週次）", ck_shinyo_datadate),
]


class Ctx:
    """「いつ時点の docs/ を見るか」をまとめたもの。

    今日ぶんは作業ツリーを、前営業日ぶんは git の履歴を読む。判定関数は
    どちらを渡されても同じコードで動く（着火判定のようにJSONをまたぐ判定があるため）。
    """

    def __init__(self, ref, cutoff=None):
        self.ref = ref
        self.cutoff = cutoff        # None なら「今」＝作業ツリー
        self._cache = {}

    def at(self, path):
        if path not in self._cache:
            try:
                self._cache[path] = (self._from_git(path) if self.cutoff
                                     else json.loads((HERE / path).read_text(encoding="utf-8")))
            except Exception:
                self._cache[path] = None
        return self._cache[path]

    def _from_git(self, path):
        sha = subprocess.run(
            ["git", "rev-list", "-1", f"--before={self.cutoff.isoformat()}", "HEAD", "--", path],
            cwd=HERE, capture_output=True).stdout.decode().strip()
        if not sha:
            return None
        blob = subprocess.run(["git", "show", f"{sha}:{path}"], cwd=HERE, capture_output=True).stdout
        return json.loads(blob.decode("utf-8"))


def main():
    now = datetime.now(JST)
    ref = (now - timedelta(hours=7)).date()          # 鮮度チェックと同じ基準日
    prev = prev_bizday(ref)
    today_ctx = Ctx(ref)
    prev_ctx = Ctx(prev, datetime.combine(prev, datetime.max.time(), JST))

    rows, problems = [], []
    for path, label, fn in CHECKS:
        d = today_ctx.at(path)
        if d is None:
            # 読めない・存在しない。鮮度チェック側でも「読込失敗」として出る
            rows.append(f"| {label} | ❌ | 読み込めない |")
            problems.append(f"**{label}**: {path} を読み込めない")
            continue
        try:
            today = fn(d, today_ctx)
        except Exception as e:
            today = f"判定できない（{e}）"
        if today is None:
            rows.append(f"| {label} | ✅ | - |")
            continue
        if isinstance(today, Warn):
            # 続いていても要対応にしない（パイプラインを落とさない）
            rows.append(f"| {label} | ⚠️ 様子見（続いても失敗にしない） | {today} |")
            continue

        # 今日おかしい。前営業日も同じだったかを git から見る（1日で騒がないため）
        old = prev_ctx.at(path)
        if old is None:
            rows.append(f"| {label} | ⚠️ 今日だけ（前営業日の版が無い） | {today} |")
            continue
        try:
            yday = fn(old, prev_ctx)
        except Exception:
            yday = None
        if yday is not None and not isinstance(yday, Warn):
            problems.append(f"**{label}**: {today}（前営業日も同じ状態＝2営業日連続）")
            rows.append(f"| {label} | ❌ 2営業日連続 | {today} |")
        else:
            rows.append(f"| {label} | ⚠️ 今日だけ（様子見） | {today} |")

    print(f"\n## 中身の点検（{now:%Y-%m-%d %H:%M} JST・前営業日={prev}）\n")
    print("更新はされているのに中身が失敗していないかを見る。**2営業日続いたときだけ**問題として扱う。\n")
    print("| データ | 状態 | 中身 |")
    print("|---|---|---|")
    print("\n".join(rows))
    if problems:
        print("\n### ⚠️ 要対応（中身）\n")
        for p in problems:
            print(f"- {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
