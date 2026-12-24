"""日本株ヒートマップ用データ → docs/heatmap.json (株レーダー用)

デイリースキャナーの監視銘柄(STOCKS・341銘柄)の当日騰落率と売買代金を
一括取得してJSON化する。TradingViewの日本株ヒートマップの代替(自前版)。

■ 2026-10-09 入口強化（起動文 A-1・A-3）で追加
  docs/heatmap_225.json     日経平均の構成225銘柄（data/n225.csv・日経の公表リスト）
  docs/heatmap_growth.json  グロース市場の売買代金上位300（前営業日の docs/prices.json で選ぶ）
  どちらも heatmap.json と同じ形・同じ回（ザラ場中5回＋引け後）に作る。業種は東証33業種。
  各銘柄に kd（次の決算発表予定日）などを足す（タイルのツールチップ用。需給の列は下の v2 を参照）。
  ★追加分の取得に失敗しても heatmap.json は今までどおり出す（トップの数字を巻き込まない）★

■ 2026-10-21 ヒートマップ v2（需給レイヤー）で列を足した（別JSONは増やさない・4本とも同じ列）
  mr  信用倍率（shinyo_meigara の 買残÷売残。売残0は出さない）  ※10/9〜10/21 は sr がこれだった
  mb  信用買い残の5営業日前比%（shinyo_meigara の bd。銘柄ページの「5営業日前比」と同じ式）
  sr  大口の空売り残高%（karauri.json の total・発行済比）。報告の無い銘柄は出さない
  sx  空売り残高の前回報告日比 pt（karauri の d1）／ sn 報告している機関の数（karauri の cnt）
  kd  次の決算発表予定日（既存）
  先頭に md（信用残の申込日）・sd（空売りの計算日＝karauri の report_date）を1回だけ。
  取れない値はキーごと出さない（サイトでは null と同じ扱い。null を337回書くと容量だけ増える）
  サイトは karauri.json（約330KB）を別に読まなくてよくなる

■ 2026-10-24 日経225の寄与度とウエート（heatmap_225.json だけ・n225_coef.py）
  ct  寄与度（円）＝（当日の株価 − 前日終値）× 係数 ÷ 除数。係数・除数は株レーダーが月末ウエートから割り戻した値
  wt  ウエート（%）＝ 株価 × 係数 ÷ Σ(株価 × 係数)。毎回計算（日経の CSV の値は載せない）
  先頭に nk（ok・Σ寄与度 sum・日経平均の前日比 chg・差 diff・係数の基準日 base）。
  ★Σ寄与度と日経平均の前日比の差が ±3円を超えた回は ct・wt を出さない（nk.ok=false と理由だけ）★

■ 2026-10-30 今日の3行（起動文_実務_ヒートマップの再生と今日の3行_2026-10-30.md）
  ix  日経平均とTOPIXの前日比。{"n225":{"p":終値,"c":前日比%},"topix":{"p","c","etf":"1306"}}。3本とも同じ値。
      TOPIX は指数そのものが yfinance で取れないため、連動ETF（1306.T）の値で代用（世界の値動きの地図と同じ）。
      株価の取引日が trade_date と違う指数は出さない。取れなければキーごと出さない（サイトは「—」）

■ 2026-12-04 場中15分おき（下調べ _調査_ヒートマップの更新間隔_2026-12-04.md の B）
  場中の回（JST 9:00〜15:59・その日のベースがあるとき）は 400日分を取り直さず、Yahoo の spark で
  「今の値・前日終値・今日の出来高」だけ取り、朝の回に貯めた「今日より前の足」（.hm_base/base.json.gz・
  actions/cache に置く）の最後に1行足して同じ式で計算する（hm_light.py）。出す JSON のキー・列は変えない。
  spark で取れない銘柄が1割を超えたら今までどおり yf.download で全部取る。1割以下なら、その銘柄は前の回の値を残す。
  環境変数 HM_MODE=full で今までの取り方に固定できる（auto が既定・light はベースがあれば時刻を問わず使う）。

使い方: python heatmap_fetch.py docs/heatmap.json
依存: yfinance, pandas
"""
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

from stale_guard import keep_newest
from heatmap_abbr import abbr
import hm_light

JST = timezone(timedelta(hours=9))
HERE = Path(__file__).resolve().parent
GROWTH_TOP = 300
# 地図に出す業種名だけを差し替える（STOCKS の業種は売買ルールの基準にも使うので、そちらは変えない）。
# 7259 アイシンは STOCKS に「アイスペース／宇宙」と誤って入っていた（ispace は 9348）。2026-12-24
DISPLAY_SECTOR = {"7259": "自動車部品"}
BASE_PATH = HERE / ".hm_base" / "base.json.gz"


class Source:
    """日足の DataFrame を渡す役（full = yf.download 400日分／light = ベース＋spark の今日の1行）"""

    def __init__(self, yf, mode="auto", base_path=BASE_PATH, now=None, spark_get=None, wait=0.3):
        self.yf, self.now = yf, now or datetime.now(JST)
        self.today = self.now.strftime("%Y-%m-%d")
        self.base_path = Path(base_path)
        self.spark_get, self.wait = spark_get, wait
        self.base = None
        if mode in ("auto", "light"):
            b = hm_light.load_base(self.base_path, self.today)
            if b and (mode == "light" or hm_light.light_window(self.now)):
                self.base = b
        self.light = self.base is not None
        self.known_none = hm_light.load_asked(self.base_path) if self.base else set()
        self.asked_full = set()
        self.started_light = self.light
        self.missing = set()          # 今の値を取れなかった銘柄（コード。.T を外したもの・指数はそのまま）
        self.new_base = {}
        self.calls = {"spark": 0, "yf": 0}
        self.fellback = False
        self.quotes, self.asked = {}, set()

    def _yf(self, tickers):
        self.calls["yf"] += len(tickers)
        return self.yf.download(tickers, period="400d", progress=False, auto_adjust=False,
                                group_by="ticker", threads=True)

    def _full(self, tickers):
        df = self._yf(tickers)
        self.new_base.update(hm_light.base_from_df(df, self.today))
        self.asked_full.update(tickers)
        return df

    def download(self, tickers):
        if not self.light:
            return self._full(tickers)
        kw = {"wait": self.wait}
        if self.spark_get:
            kw["get"] = self.spark_get
        # 主要と日経225・グロースで重なる銘柄は取り直さない（同じ回の中で1銘柄1回）
        need = [t for t in tickers if t not in self.asked]
        if need:
            got, calls = hm_light.fetch_spark(need, **kw)
            self.quotes.update(got)
            self.asked.update(need)
            self.calls["spark"] += calls
        df, missing, nobase = hm_light.build_df(self.base, self.quotes, tickers)
        judged = len(tickers) - len(nobase)
        if not judged or len(missing) / judged > hm_light.MAX_MISS:
            print(f"::warning::spark で今の値を取れない銘柄が多い（{len(missing)}/{judged}）。今までの取り方（400日分）で取り直す",
                  file=sys.stderr)
            self.fellback = True
            self.light = False          # この回の残り（日経225・グロース）も今までの取り方で
            return self._full(tickers)
        nobase = [t for t in nobase if t not in self.known_none]   # 朝の回でも取れなかった銘柄（上場廃止など）は飛ばす
        if nobase:
            import pandas as pd
            print(f"ベースに無い {len(nobase)}銘柄は yf.download で取る（{'・'.join(nobase[:5])}）")
            df2 = self._yf(nobase)
            if df2 is not None and not df2.empty:
                if not isinstance(df2.columns, pd.MultiIndex) and len(nobase) == 1:
                    df2.columns = pd.MultiIndex.from_product([nobase, df2.columns])
                if getattr(df2.index, "tz", None) is not None:
                    df2.index = df2.index.tz_localize(None)
                df = pd.concat([df, df2], axis=1).sort_index() if not df.empty else df2
        self.missing |= {t[:-2] if t.endswith(".T") else t for t in missing}
        return df

    def finish(self):
        """full で取った回は、その日のベースが無ければ書く（workflow が actions/cache に置く）"""
        if self.new_base and hm_light.load_base(self.base_path, self.today) is None:
            hm_light.save_base(self.base_path, self.new_base, self.today, self.now, asked=self.asked_full)
            print(f"ベースを書いた: {len(self.new_base)}銘柄（{self.today} より前の足）→ {self.base_path.name}")

    def summary(self):
        mode = "light" + ("→full" if self.fellback else "") if self.started_light else "full"
        return (f"取り方: {mode} / spark {self.calls['spark']}本 / yf.download {self.calls['yf']}銘柄"
                f" / 取れなかった {len(self.missing)}銘柄")


def carry_ix(ix, dst, trade_date, missing):
    """light で指数の今の値を取れなかったとき、前の回の ix（同じ取引日のもの）を残す"""
    if not missing:
        return ix
    try:
        prev = json.loads(Path(dst).read_text(encoding="utf-8"))
    except Exception:
        return ix
    if prev.get("trade_date") != trade_date:
        return ix
    out = dict(ix or {})
    for k, t in IX_TICKERS.items():
        code = t[:-2] if t.endswith(".T") else t
        if k not in out and code in missing and (prev.get("ix") or {}).get(k):
            out[k] = prev["ix"][k]
    return out


def load_shares():
    """時価総額用の発行済株式数(十倍株スキャナーのCSVを流用。無ければ時価総額を出さない)"""
    shares = {}
    try:
        with open("tenbagger_shares.csv", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                code = (row.get("ticker") or row.get("code") or "").strip().replace(".T", "")
                try:
                    n = float(row.get("shares") or 0)
                except ValueError:
                    n = 0
                if code and n > 0:
                    shares[code] = n
        print(f"発行済株式数: {len(shares)}銘柄", file=sys.stderr)
    except Exception as e:
        print(f"株式数CSV読込スキップ: {e}", file=sys.stderr)
    return shares


def display_meta(stocks):
    """STOCKS {ticker: (社名, 業種)} → 地図に出す {ticker: (社名, 業種)}"""
    return {t: (n, DISPLAY_SECTOR.get(t.replace(".T", ""), s)) for t, (n, s) in stocks.items()}


def make_items(df, tickers, meta, shares, trade_dates):
    """yf.download の結果 → タイルの行。meta = {ticker: (name, sector)}"""
    import pandas as pd
    items = []
    for t in tickers:
        try:
            sub = df[t] if isinstance(df.columns, pd.MultiIndex) else df
            sub = sub.dropna(subset=["Close"])
            if len(sub) < 2:
                continue
            last = float(sub["Close"].iloc[-1])
            prev = float(sub["Close"].iloc[-2])
            vol = float(sub["Volume"].iloc[-1] or 0)
            if prev <= 0:
                continue
            change = (last / prev - 1) * 100
            turnover = last * vol  # 売買代金(円)
            name, sector = meta[t]
            # 価格データの取引日(最新行の日付)
            try:
                dstr = sub.index[-1].strftime("%Y-%m-%d")
                trade_dates[dstr] = trade_dates.get(dstr, 0) + 1
            except Exception:
                pass
            item = {
                "t": t.replace(".T", ""),
                "n": name,
                "a": abbr(t.replace(".T", ""), name),   # タイルが狭いときの略称（heatmap_abbr.py）
                "s": sector,
                "c": round(change, 2),
                "p": round(last, 1),
                "v": round(turnover / 1e8, 1),  # 億円
            }
            # 出来高倍率(当日出来高 ÷ 直近20日平均・当日除く) = 資金流入のサイン
            vols = sub["Volume"].iloc[-21:-1].dropna()
            if len(vols) >= 10:
                avg = float(vols.mean())
                if avg > 0:
                    item["r"] = round(vol / avg, 2)
            # 期間別騰落率(1週=5営業日 / 1ヶ月=20 / 3ヶ月=60)
            for key, back in (("c5", 5), ("c20", 20), ("c60", 60)):
                if len(sub) >= back + 1:
                    pb = float(sub["Close"].iloc[-(back + 1)])
                    if pb > 0:
                        item[key] = round((last / pb - 1) * 100, 1)
            # 52週高値からの位置と移動平均線との乖離。
            # 定義は十倍株スキャナー(tenbagger_rank.py)と同じ終値ベースに揃える。
            closes = sub["Close"]
            hi52 = float(closes.iloc[-252:].max())
            if hi52 > 0:
                item["hi"] = round((last / hi52 - 1) * 100, 1)   # 0=今日が52週高値
            if len(closes) >= 25:
                ma25 = float(closes.iloc[-25:].mean())
                if ma25 > 0:
                    item["g25"] = round((last / ma25 - 1) * 100, 1)
            if len(closes) >= 200:   # 上場1年未満はMA200を出さない(誤解のもと)
                ma200 = float(closes.iloc[-200:].mean())
                if ma200 > 0:
                    item["g200"] = round((last / ma200 - 1) * 100, 1)
            # 時価総額(億円) = 終値 × 発行済株式数
            sh = shares.get(t.replace(".T", ""))
            if sh:
                item["m"] = round(last * sh / 1e8)
            items.append(item)
        except Exception:
            continue
    return items


def load_facts():
    """タイルの需給レイヤーに足す事実（2026-10-21 v2）。
    返す: facts = {code: {mr, mb, sr, sx, sn, kd}}, asof = {md, sd}"""
    facts, asof = {}, {}

    def put(c, k, v):
        facts.setdefault(str(c), {})[k] = v
    try:
        sh = json.loads((HERE / "docs" / "shinyo_meigara.json").read_text(encoding="utf-8"))
        asof["md"] = sh.get("asof")
        if sh.get("anomaly"):              # 市場全体の買い残が±15%超の申込日（凡例の下に注記）
            asof["mx"] = sh["anomaly"]
        for i in sh.get("items") or []:
            b, s_, bd = i.get("b"), i.get("s"), i.get("bd")
            if b is None:
                continue
            if s_:
                put(i["c"], "mr", round(b / s_, 2))
            if bd is not None and (b - bd) > 0:
                put(i["c"], "mb", round(bd / (b - bd) * 100, 1))
    except Exception as e:
        print(f"信用残の読込スキップ: {e}", file=sys.stderr)
    try:
        ka = json.loads((HERE / "docs" / "karauri.json").read_text(encoding="utf-8"))
        asof["sd"] = ka.get("report_date")
        for x in ka.get("stocks") or []:
            if x.get("total") is None:
                continue
            put(x["c"], "sr", round(x["total"], 2))
            put(x["c"], "sx", round(x.get("d1") or 0, 2))
            if x.get("cnt"):
                put(x["c"], "sn", x["cnt"])
    except Exception as e:
        print(f"空売り残高の読込スキップ: {e}", file=sys.stderr)
    try:
        k = json.loads((HERE / "docs" / "kessan.json").read_text(encoding="utf-8"))
        today = datetime.now(JST).strftime("%Y-%m-%d")
        for day in k.get("days") or []:
            if day.get("d", "") < today:
                continue
            for it in day.get("items") or []:
                c = str(it.get("c"))
                if "kd" not in facts.get(c, {}):
                    put(c, "kd", day["d"])
    except Exception as e:
        print(f"決算予定の読込スキップ: {e}", file=sys.stderr)
    return facts, asof


IX_TICKERS = {"n225": "^N225", "topix": "1306.T"}     # TOPIX は連動ETFで代用（指数そのものが取れない）


def index_moves(df, trade_date):
    """日経平均とTOPIXの前日比（今日の3行・2026-10-30）。取引日が trade_date と違う・取れないものは出さない"""
    import pandas as pd
    out = {}
    for k, t in IX_TICKERS.items():
        try:
            sub = (df[t] if isinstance(df.columns, pd.MultiIndex) else df).dropna(subset=["Close"])
            if len(sub) < 2 or sub.index[-1].strftime("%Y-%m-%d") != trade_date:
                continue
            last, prev = float(sub["Close"].iloc[-1]), float(sub["Close"].iloc[-2])
            if prev <= 0:
                continue
            out[k] = {"p": round(last, 2), "c": round((last / prev - 1) * 100, 2)}
            if k == "topix":
                out[k]["etf"] = "1306"
        except Exception as e:
            print(f"指数 {t} を取れない: {e}", file=sys.stderr)
    if out:
        print("指数: " + " / ".join(f"{k} {v['c']:+.2f}%" for k, v in out.items()))
    return out


def enrich(items, facts):
    for i in items:
        i.update(facts.get(i["t"]) or {})


def write_map(dst, items, trade_dates, label, floor, asof=None):
    if len(items) < floor:
        print(f"{label}: 取得数が少なすぎる {len(items)}（{floor}未満）。書かない", file=sys.stderr)
        return False
    trade_date = max(trade_dates, key=trade_dates.get) if trade_dates else None
    out = {"updated": datetime.now(JST).isoformat(timespec="seconds"),
           "trade_date": trade_date, "count": len(items)}
    out.update({k: v for k, v in (asof or {}).items() if v})     # md / sd（需給レイヤーの基準日）
    out["items"] = items
    if not keep_newest(dst, out, "trade_date", label):
        return False
    up = sum(1 for i in items if i["c"] > 0)
    dn = sum(1 for i in items if i["c"] < 0)
    print(f"{Path(dst).name} 生成: {len(items)}銘柄 取引日={trade_date} (上昇{up}/下落{dn})")
    return True


def universe():
    """{code: (name, sector33, market)}（tenbagger_universe.csv・JPX公式一覧から毎週作り直し）"""
    u = {}
    with open(HERE / "tenbagger_universe.csv", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            u[r["code"].strip()] = ((r.get("name") or "").strip(), (r.get("sector33") or "").strip(),
                                    (r.get("market") or "").strip())
    return u


def extra_maps(src, shares, facts, asof):
    """日経225とグロース上位300（heatmap_225.json / heatmap_growth.json）"""
    import unicodedata
    u = universe()
    nk = []
    with open(HERE / "data" / "n225.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            nk.append(r["code"])
    # グロースは前営業日の売買代金で上位300を選ぶ（prices.json は全銘柄の終値・18時台に更新）
    pr = json.loads((HERE / "docs" / "prices.json").read_text(encoding="utf-8")).get("items") or {}
    gr = sorted((c for c, v in u.items() if v[2] == "グロース" and c in pr and (pr[c].get("v") or 0) > 0),
                key=lambda c: -(pr[c].get("v") or 0))[:GROWTH_TOP]

    def name(c, fallback=""):
        n = (u.get(c) or (fallback, "", ""))[0] or fallback
        return unicodedata.normalize("NFKC", n)

    meta = {}
    for c in nk + gr:
        meta[c + ".T"] = (name(c, c), (u.get(c) or ("", "その他", ""))[1] or "その他")
    tickers = sorted(meta) + ["^N225"]      # 日経平均は寄与度の検算に使う（タイルにはしない）
    df = src.download(tickers)
    for key, codes, dst, floor in (("日経225", nk, "docs/heatmap_225.json", 200),
                                   ("グロース", gr, "docs/heatmap_growth.json", 200)):
        td = {}
        items = make_items(df, [c + ".T" for c in codes], meta, shares, td)
        hm_light.carry_prev(items, dst, src.missing & set(codes))
        enrich(items, facts)
        head = dict(asof)
        if key == "日経225":
            # 寄与度とウエート（2026-10-24・n225_coef.py）。検算が ±3円を超えた回は items に足さず、nk に印だけ
            try:
                import n225_coef
                head["nk"] = n225_coef.apply(items, df)
                nkh = head["nk"]
                print(f"寄与度: {'出す' if nkh.get('ok') else '止める'}（{nkh.get('td')} Σ{nkh.get('sum')}円 / 前日比{nkh.get('chg')}円"
                      f" / 差{nkh.get('diff')}円{' / ' + nkh['why'] if nkh.get('why') else ''}）")
                if not nkh.get("ok"):
                    print(f"::warning::日経225の寄与度を止めた: {nkh.get('why')}", file=sys.stderr)
            except Exception as e:
                head["nk"] = {"ok": False, "why": "計算できなかった"}
                print(f"::warning::寄与度を計算できなかった: {e}", file=sys.stderr)
        write_map(dst, items, td, f"ヒートマップ（{key}）", floor, head)


def main():
    dst = sys.argv[1] if len(sys.argv) > 1 else "docs/heatmap.json"
    import yfinance as yf
    from daily_scanner_v2_8_0 import STOCKS

    t0 = time.time()
    src = Source(yf, mode=os.environ.get("HM_MODE", "auto"))
    print(f"取り方: {'light（ベース＋今の値）' if src.light else 'full（400日分）'}・JST {src.now:%H:%M}")
    shares = load_shares()
    facts, asof = load_facts()
    tickers = list(STOCKS.keys())
    # 52週高値とMA200の計算に約1年分が必要（400暦日≒270営業日）。指数2本（今日の3行）は同じ回で取る
    # （light のときは、その分を朝の回のベースから使い回す）
    df = src.download(tickers + list(IX_TICKERS.values()))
    trade_dates = {}
    items = make_items(df, tickers, display_meta(STOCKS), shares, trade_dates)
    if len(items) < 200:
        print(f"取得数が少なすぎる: {len(items)}", file=sys.stderr)
        sys.exit(1)
    hm_light.carry_prev(items, dst, src.missing & {t.replace(".T", "") for t in tickers})
    enrich(items, facts)
    td_main = max(trade_dates, key=trade_dates.get) if trade_dates else None
    ix = carry_ix(index_moves(df, td_main), dst, td_main, src.missing)
    if ix:
        asof = dict(asof, ix=ix)
    # 既に出ている取引日より古ければ書かない（stale_guard 参照）
    write_map(dst, items, trade_dates, "ヒートマップ", 200, asof)

    # 追加分（日経225・グロース）。失敗しても上の heatmap.json には影響させない
    try:
        extra_maps(src, shares, facts, asof)
    except Exception as e:
        print(f"::warning::日経225/グロースのヒートマップを作れなかった: {e}", file=sys.stderr)
    try:
        src.finish()
    except Exception as e:
        print(f"::warning::ベースを書けなかった（次の回も full になるだけ）: {e}", file=sys.stderr)
    print(f"{src.summary()} / {time.time() - t0:.1f}秒")


if __name__ == "__main__":
    main()
