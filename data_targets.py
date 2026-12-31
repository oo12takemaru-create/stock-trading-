# -*- coding: utf-8 -*-
"""どのJSONが何営業日まで古くてよいか（鮮度の基準表・唯一の置き場）

■ 1か所で持つ理由
  同じ表を夜の監視（data-healthcheck.yml）とトップの表示（make_board.py）に
  別々に書くと、必ず片方だけ古くなる。トップが「正常」と言っている横で
  夜にIssueが立つ、という食い違いがいちばん困る。

■ 許容日数の意味
  0 = その日のうちに更新されていること。夜23:43の点検はその日の全ジョブが
      終わった後なので0でよい。営業日は東証の休場日の表（cron-worker/src/holidays.js）で数える（2026-12-31〜）。

■ トップのバッジには1営業日の猶予を足す（slack=1）
  トップは朝も昼も描画される。その時点ではまだ当日の夕方ジョブが走っていないので、
  0のまま判定すると毎朝「止まっています」と出てしまう。
  読者に見せる警告は「1営業日ぶん余計に遅れている」ときだけにする。
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import sys

JST = timezone(timedelta(hours=9))

# (ファイル, 表示名, 許容遅れ営業日数)
TARGETS = [
    ("docs/heatmap.json",       "ヒートマップ/出来高", 0),
    # ★2026-10-09 入口強化★ 日経225・グロース（heatmap.yml）と業種別（movers-daily.yml）
    ("docs/heatmap_225.json",   "日経225ヒートマップ", 0),
    ("docs/heatmap_growth.json", "グロースヒートマップ", 0),
    # ★2026-10-24 寄与度とウエート★ 係数（n225_coef.py・heatmap.yml の毎回）。検算の結果を毎回書くので updated は毎回進む。
    #   検算が合わない日は healthcheck_content.py の「日経225の寄与度」が知らせる
    ("data/n225_coef.json",     "日経225の寄与度の係数", 0),
    ("docs/heatmap_sector.json", "業種別ヒートマップ", 0),
    # ★2026-10-24 米国株ヒートマップ★（heatmap-us.yml・cron-worker が米国東部の 9:45/12:30/16:15/18:00 に起こす）
    #   許容1営業日。米国の休場日（us_bizday.py）は続いても1日なので、休場の前後の場中の回が updated を進める
    #   （例: 感謝祭の木曜は動かないが、金曜の日本時間 23:45 ごろの回が入る。グッドフライデー明けは月曜夜の回）。
    #   ここの営業日の数え方は平日（RUNS_ON_JP_HOLIDAY）なので、米国の休場1日ぶんはこの「1」で吸収する。
    ("docs/heatmap_us.json",    "米国株ヒートマップ", 1),
    # ★2026-10-30 世界の値動きの地図★（world.yml・cron-worker が JST 7:00 火〜土／16:00・23:00 月〜金に起こす）。
    #   東証の休場日も動くので、ここの許容は1日（月曜の朝は金曜23時の回が最新＝1営業日）
    ("docs/world.json",         "世界の値動きの地図", 1),
    # ★2026-10-10 進化①★ 閲覧数の書き出し（kr-export.yml・毎朝06:17 JST）。サイトには未掲載
    ("docs/views.json",         "閲覧数の記録",       1),
    ("docs/radar.json",         "地合い判定",         0),
    ("docs/ai_analysis.json",   "AI朝刊",             0),
    ("docs/score3.json",        "3軸スコア",          0),
    ("docs/cot.json",           "投機筋(COT)",        6),
    ("docs/investor_flow.json", "投資部門別",         6),
    ("docs/investor_hist.json", "投資部門別の履歴",   9),
    ("docs/tenbagger.json",     "十倍株スキャナー",   6),
    ("docs/karauri.json",       "空売り残高",         2),
    ("docs/shorts.json",        "空売り機関トラッカー", 2),   # karauri.json に続けて作るので同じ許容
    ("docs/karauri_hist.json",  "空売り 機関ごとの積み上げ", 2),   # 2026-09-17〜10-08 監視漏れで止まっていた
    ("docs/kessan.json",        "決算カレンダー",     2),
    ("docs/gauge.json",         "暴落の傾斜計",       0),
    ("docs/crash.json",         "着火判定",           0),
    # ★2026-10-16 追加★ 次の波（wave-daily.yml・pipeline-daily の gauge の後）。wave.html の元
    ("docs/wave.json",          "次の波",             1),
    ("docs/shinyo.json",        "信用取引の需給",     6),
    # 2026-09-25 から日次公表。週次の頃の 6 のままだと、止まっても1週間以上気づけない
    ("docs/shinyo_meigara.json", "銘柄別信用残",      2),
    ("docs/shinyo_daily.json",   "銘柄別信用残（日次）", 2),
    ("docs/shinyo_weekly.json",  "信用残の週次推移",  2),
    ("docs/ai_record.json",     "AI・地合いの成績表", 2),
    ("docs/sector_record.json", "セクター答え合わせ", 2),
    ("docs/buyback.json",       "自社株買い開示",     2),
    # 決算速報は平日に3回走る。決算が0件の日も updated は進むので当日更新を求める
    ("docs/kessan_flash.json",  "決算速報",           0),
    # ★2026-10-24 追加★ 配当の記録（kessan_flash.py が同じ zip から追記・表示はまだしない）。
    #   index.json は決算速報が走るたびに更新される。TDnet は31日で消えるので、止まると取り返せない
    ("docs/dividend_hist/index.json", "配当の記録",   3),
    ("docs/board.json",         "トップの要約",       0),
    ("docs/karauri_score.json", "空売りの答え合わせ", 9),
    ("docs/cot_score.json",     "投機筋の答え合わせ", 9),
    ("docs/cot_scale.json",     "投機筋の10年の物差し", 9),
    ("docs/event_score.json",   "相場の暦",           40),
    ("docs/event_result.json",  "指標の早見表",       40),   # 2026-10-09 公開。相場の暦と同じ月次
    ("docs/ai_weekly.json",     "週末版AI",           8),
    # ★2026-09-23 追加★ どちらの監視からも漏れていた。
    #   builder_example.json は 9/15 の初版のまま8日間動かず、誰も気づかなかった
    #   （更新ステップが一度も成功していない。GH_PAT が ruletrade-app を読めず404・
    #   引継ぎ.md §33）。「失敗したら止まる」は作ってあったが、
    #   **成功し続けているのに中身が動かない**を見ていなかった。
    #   ※ equity_curve.json はここに置かない。この検査は土日しか見ず祝日を知らないので、
    #     休場明けに必ず誤報が出る。市場を知っている check_freshness.py 側に置いた
    #     （portfolio_stats.json と必ず同じコミットで出るため）。
    # 月次。event_score は 40 だが、40 だと1回飛んでも約2か月気づけない
    # （9月の8日間より悪い）。毎月1日起動なので 25。
    ("docs/builder_example.json", "閾値を変えたら",   25),
    # ★2026-10-03 追加★ エンジン③（movers_daily.py・平日18:07 JST）。
    #   銘柄ページの値動き欄（エンジン①）の供給源なので当日更新必須。
    ("docs/prices.json",        "全銘柄の値動き",     0),
    # ★2026-12-17 追加★ 同じ movers_daily.py が書く 50日線・200日線ほか（銘柄ページの点検表・見つける）
    ("docs/prices_ma.json",     "全銘柄の移動平均線", 0),
    # ★2026-10-07 追加★ シグナル台帳（ledger-daily.yml・平日19:30 JST）。公開はしないが、
    #   止まると3か月後の検証が欠けるので監視する
    ("docs/ledger/summary.json", "シグナル台帳",     1),
    # ★2026-10-11 追加（掲示板）★ 予想の採点（board-score.yml・平日19:30 JST）。止まると期限の来た予想が
    #   銘柄ページに残り続け、成績も増えない。board_activity.json は採点のたびに書き出す
    ("docs/board_activity.json", "掲示板の採点",     1),
    # ★2026-10-08 追加（積上⑦）★ 宝探し（treasure-daily.yml・平日19:00 JST）。treasure.html の元
    ("docs/treasure.json",      "宝探し",             0),
    # ★2026-10-08 追加（積上⑧）★ 大量保有の人物・機関（holders-daily.yml・edinet-daily の完了に続けて）。
    #   ページ公開前から監視する（止まると提出者ページの数字が古くなる）
    ("docs/holders.json",       "大量保有の人物・機関", 1),
    # ★2026-10-08 追加（積上①-b）★ pipeline-daily の各ジョブの出力で、ここに無かったもの。
    #   free_scanner / market_jiai は朝の関門（check_freshness.py）でも見ているが、そちらは
    #   夜の点検・状況ページ・トップのバッジに出ない。equity_curve / portfolio_stats は
    #   祝日を知らないこの表では休場明けに必ず誤報が出るので、今までどおり check_freshness 側だけ。
    ("docs/free_scanner.json",  "無料スキャナー",     0),
    ("docs/market_jiai.json",   "地合い（無料版）",   0),
    ("docs/kessan_react.json",  "決算の答え合わせ",   1),
    # ★2026-10-07 追加★ 積上③ EDINET 大量保有（edinet-daily.yml・毎朝07:30 JST）。記録だけで未公開
    ("docs/edinet_latest.json", "大量保有報告書",     2),
    # ★2026-10-08 追加（積上⑤）★ 決算反応カルテ（kessan-react-hist.yml・平日19:00 JST）
    ("docs/kessan_react_hist/index.json", "決算反応カルテ", 1),
    # ★2026-10-10 追加（進化③）★ 信用残・需給の検証（jukyu-events.yml・毎週土曜）
    ("docs/jukyu_stats.json",   "信用残・需給の検証", 8),
    # ★2026-10-24 追加★ 株式分割（split-daily.yml・平日19:23 JST）。split.html と銘柄ページの「株式分割」欄の元。
    #   予定の一覧は基準日・権利付き最終日を出すので、止まると日付の近い分割が抜ける。split_stats は株価の取得に
    #   失敗しても splits.json は出す作りなので、別々に見る
    # ★2026-10-24 追加★ ストップ高・ストップ安（movers-daily.yml の stophigh.py・平日18:07 JST）。
    #   stophigh.html の元。prices.json と同じジョブなので当日更新
    ("docs/stophigh.json",      "ストップ高・ストップ安", 0),
    # ★2026-10-24 追加★ 制限値幅の拡大の記録（stophigh.py が毎営業日に読む）。取り込み元は JPX の2つ:
    #   マーケットニュース「制限値幅の拡大」（RSS https://www.jpx.co.jp/rss/markets_news.xml・約1か月で消える）と
    #   制限値幅のページ（06.html）の「本日(1)または(2)に該当した銘柄」CSV（その日の分だけ置かれる）。
    #   止まると拡大の日を通常の値幅で判定してしまい、RSS から消えた分は取り返せない
    ("docs/stophigh_kakudai.json", "制限値幅の拡大の記録", 0),
    ("docs/splits.json",        "株式分割の予定",     1),
    ("docs/split_stats.json",   "株式分割の答え合わせ", 2),
    # ★2026-10-29 追加（第2波F）★ PER の過去の幅（edinet-eps.yml・毎朝08:37 JST）。銘柄カルテの「PER 過去5期の幅」の元。
    #   有報は年1回だが、分割の反映と updated は毎朝進む
    ("docs/eps_hist.json",      "PERの過去の幅（有報のEPS）", 2),
    # ★2026-11-10 追加★ 業績の5期（edinet-eps.yml の edinet_yuho.py・毎朝08:37 JST）。銘柄カルテの「業績の5期」の元。
    #   有報は年1回だが updated は毎朝進む（読む書類が無い日も書き直す）
    ("docs/yuho/latest.json",   "業績の5期（有報の主要な経営指標）", 2),
]

# トップのバッジには出さないもの。board.json 自身は「自分の鮮度」なので無意味。
BOARD_SKIP = {"docs/board.json"}


# 東証の休場日も平日なら更新されるもの。平日で数える（休場日に止まったのを見逃さないため）
RUNS_ON_JP_HOLIDAY = {"docs/heatmap_us.json", "docs/world.json", "docs/ai_analysis.json"}


def _trading_day(d):
    """東証が開いている日か。正本は cron-worker/src/holidays.js（check_freshness.py が読む）。
    表を読めないときは土日だけで数える（以前の動き＝厳しめ。ここでトップの作り直しを止めない）"""
    try:
        from check_freshness import is_trading_day
        return is_trading_day(d)
    except (Exception, SystemExit) as e:
        print(f"::warning::休場日の表を読めず土日だけで数える: {e}", file=sys.stderr)
        return d.weekday() < 5


def bizdays_between(d1, d2, path=None):
    """d1→d2 の営業日数（土日と東証の休場日を除く）。path が RUNS_ON_JP_HOLIDAY なら平日の日数"""
    n, cur = 0, d1
    while cur < d2:
        cur += timedelta(days=1)
        if cur.weekday() < 5 and (path in RUNS_ON_JP_HOLIDAY or _trading_day(cur)):
            n += 1
    return n


def ref_date(now=None):
    """「その晩のチェック」としての基準日。

    23:43のcronがGitHub側の遅延で日付をまたぐと、金曜更新の日次データが
    月曜0時に「1営業日前」と誤検知される（2026-08-24 Issue #321）。
    7時間引いた時点の日付で評価する。
    """
    now = now or datetime.now(JST)
    return (now - timedelta(hours=7)).date()


# ★2026-12-25 追加★ 18:00 のパイプライン（点検は 18:19 ごろ）より後に更新されるもの。
#   許容 0（当日更新）のままだと 18:00 の回は毎日「まだ走っていないだけ」で不合格になる。
#   それまで気づかなかったのは、GitHub の遅れた schedule が日付をまたいで走り、updated が「今日」に
#   なっていたため（宝探しと業種別はいまもそう。遅れた回が無い月曜だけ 12/21 に不合格）。
#   {ファイル: この時刻（JST）までは前営業日の分でよい}。時刻は「起動＋ワークフローの timeout」。
#     movers-daily.yml   18:30 起動・timeout 40分 → 19:10（ふだんは 18:36 ごろ終わる）
#     treasure-daily.yml 19:00 起動・timeout 15分 → 19:15（ふだんは 19:01 ごろ終わる）
#   起動の時刻（cron-worker/src/index.js の PLAN）を変えたら、ここも直す
UPDATE_BY = {
    "docs/prices.json": "19:10",
    "docs/prices_ma.json": "19:10",
    "docs/stophigh.json": "19:10",
    "docs/stophigh_kakudai.json": "19:10",
    "docs/heatmap_sector.json": "19:10",
    "docs/treasure.json": "19:15",
}


def before_update(path, updated, now=None):
    """今日の更新時刻の前で、前営業日の分がそろっているか（＝古いのではなく、まだ更新前）。

    前営業日は祝日も数える（jp_bizday）。前営業日の分も無ければ、更新前の時刻でも False（本当に止まっている）
    """
    if path not in UPDATE_BY:
        return False
    now = now or datetime.now(JST)
    today = ref_date(now)
    # ref_date は7時間引いた日付。0〜7時はまだ「前の日の晩」なので、更新時刻は過ぎている
    if now.date() != today or now.strftime("%H:%M") >= UPDATE_BY[path]:
        return False
    from jp_bizday import is_bizday
    prev = today - timedelta(days=1)
    while not is_bizday(prev):
        prev -= timedelta(days=1)
    return updated >= prev


def age_of(path, today, key=None):
    """更新からの営業日数。読めない・日付が無いときは None。key は TARGETS の書き方のパス"""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None
    # updated を優先し、無いときだけ asof を見る（夜の監視と同じ順序にする）
    upd = (d.get("updated") or (d.get("latest") or {}).get("updated")
           or d.get("asof") or "")
    try:
        return bizdays_between(datetime.fromisoformat(upd).date(), today, key)
    except Exception:
        return None


# ★2026-11-06 追加★ 世界の値動きの地図の「日本とアジアの指数の最終の取引日」。
#   world.json は毎回 updated が進むので、上の表（updated の鮮度）では中身の日付の遅れを捕まえられない。
#   11/6 の7時の確定版で、日経平均など6つが 11/4 のまま出た（yfinance の最新日の終値が空欄・world_fetch.py で直した）。
#   古いと判定する条件（どれか1つ）:
#     ・world_fetch.py が stale を付けた（7時の確定版で、前の東京の営業日より古く、現地の休場でもない）
#     ・日経平均（と TOPIX の代用 1306）が、updated の日付の前の東京の営業日より古い（東京の祝日は jp_bizday で正しく数える）
#     ・ほかのアジアの指数が、前の東京の営業日から WORLD_ASIA_HOLIDAY 営業日より古い（国慶節など現地の長い休場は許す）
WORLD_JSON = "docs/world.json"
WORLD_LABEL = "世界の地図（日本とアジアの指数の日付）"
WORLD_TOKYO = ("^N225", "1306.T", "^TOPX")
WORLD_ASIA_HOLIDAY = 5


def world_asia_lag(root="."):
    """world.json の日本とアジアの指数で、日付が古いもの。

    戻り値: (遅れの営業日数の最大, ["日経平均 11/4", ...])。問題が無ければ (0, [])。読めなければ (None, [])
    """
    try:
        from jp_bizday import is_bizday
        d = json.loads((Path(root) / WORLD_JSON).read_text(encoding="utf-8"))
        day = datetime.fromisoformat(d["updated"]).date()
    except Exception:
        return None, []
    exp = day - timedelta(days=1)
    while not is_bizday(exp):
        exp -= timedelta(days=1)
    worst, bad = 0, []
    for i in d.get("items") or []:
        if i.get("g") != "as" or i.get("k") != "idx" or not i.get("ok") or not i.get("d"):
            continue
        try:
            last = datetime.fromisoformat(i["d"]).date()
        except Exception:
            continue
        lag = bizdays_between(last, exp)
        tokyo = i.get("t") in WORLD_TOKYO
        if i.get("stale") or (lag >= 1 and tokyo) or lag > WORLD_ASIA_HOLIDAY:
            worst = max(worst, lag, 1)
            bad.append(f"{i.get('n')} {i['d']}")
    return worst, bad


def stale_list(root=".", now=None, slack=0, skip=None):
    """許容を超えて古いものを返す。

    [{"f": "karauri.json", "label": "空売り残高", "age": 6, "tol": 2}, ...]
    古い順（＝いちばん困っているものが先頭）。
    """
    root = Path(root)
    today = ref_date(now)
    skip = BOARD_SKIP if skip is None else skip
    out = []
    for path, label, tol in TARGETS:
        if path in skip:
            continue
        age = age_of(root / path, today, path)
        if age is None or age <= tol + slack:
            continue
        out.append({"f": Path(path).name, "label": label, "age": age, "tol": tol})
    lag, bad = world_asia_lag(root)
    if lag and WORLD_JSON not in skip:
        out.append({"f": Path(WORLD_JSON).name, "label": WORLD_LABEL, "age": lag, "tol": 0, "items": bad})
    return sorted(out, key=lambda x: -(x["age"] - x["tol"]))


def freshness_table(root=".", now=None, slack=1):
    """状況ページ（status.html）用の全データの鮮度表。TARGETS の順のまま全部返す。

    [{"f": "karauri.json", "label": "空売り残高", "tol": 2, "updated": "...", "age": 1, "state": "ok"}, ...]
    state: ok＝許容内 / wait＝許容を超えたが猶予（slack）の内＝その日の更新待ち / stale＝止まっている / unknown＝読めない
    トップのバッジ（stale_list の slack=1）と同じ物差しにする。閾値はここ（TARGETS）にしか書かない。
    """
    root = Path(root)
    today = ref_date(now)
    out = []
    for path, label, tol in TARGETS:
        upd = None
        try:
            d = json.loads((root / path).read_text(encoding="utf-8"))
            upd = (d.get("updated") or (d.get("latest") or {}).get("updated") or d.get("asof") or None)
        except Exception:
            pass
        age = age_of(root / path, today, path)
        state = ("unknown" if age is None else "ok" if age <= tol
                 else "wait" if age <= tol + slack else "stale")
        out.append({"f": path.replace("docs/", ""), "label": label, "tol": tol,
                    "updated": upd, "age": age, "state": state})
        if path == WORLD_JSON:
            lag, bad = world_asia_lag(root)
            out.append({"f": "world.json（日本とアジアの指数の日付）", "label": WORLD_LABEL, "tol": 0,
                        "updated": upd, "age": lag,
                        "state": "unknown" if lag is None else "stale" if lag else "ok",
                        **({"items": bad} if bad else {})})
    return out
