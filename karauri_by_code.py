# -*- coding: utf-8 -*-
"""空売り残高の「機関別の履歴」を銘柄ごとに → docs/karauri_by_code/{コード}.json（2026-12-04）

銘柄ページ（kaburadar.jp/stocks/{コード}.html）の空売りの欄で、機関ごとの割合の移り変わりを出すための材料。
サイト側の karauri_rireki.js が、その欄が見える所の手前まで来たら1銘柄ぶんだけ読む。

■ 材料（新しい取得はしない）
  報告の履歴  shorts_build.py が組んだもの（karauri_events/events.json＋JPXの抜けた公表日をメモリで足した版）。
              単独で動かすときは events.json だけ（--offline と同じ扱い）。
  今の残高    docs/karauri_state.json の positions（(銘柄, 機関) ごとの最新の報告。karauri.json と同じ元）。
  名寄せ表    data/sellers.csv（報告書上の名前 → 機関ページID・表示名）。

■ 出すもの（事実だけ）
  機関ごと: 今の割合・その報告の計算日・直前の報告からの増減・記録の中で初めて0.5%以上を報告した公表日・割合の段の列。
  銘柄の合計: 公表日ごとの合計（変わった日だけ）。最後の点は今の残高の合計にそろえる。
  **報告のあとの株価（d5・d20）は入れない**（「検証は無料と有料に分ける」決まり。成績は有料側の材料）。
  JSON は1銘柄ずつの小さなファイル。CSV やまとめてダウンロードできる形にはしない。

■ 記録の性質（サイトの「?」に書く内容と同じ）
  - 記録は 2026-06-01 公表分から（JPX の一覧は約1か月で消えるので、これより前には遡れない）。
  - events.json は「0.1pt 以上の変化」と「新規・解消」だけを持つ（karauri_score.classify_event）。
    0.1pt 未満の小さな変化は段に入らない。今の割合は karauri_state.json の値（小さな変化も入った最新）を使う。
  - 報告義務は発行済株式の0.5%以上だけ。0.5%を割ると「解消」として報告から外れる（その後の量は分からない）。

■ ファイルの形（キーは短く。1銘柄 平均数KB）
  {"v":1, "from":"2026-06-01",
   "s":[{"n":報告書上の名前, "id":機関ページID|null, "nm":表示名,
         "r":今の割合% | null(解消), "d":今の割合の計算日 | null,
         "c":段の1つ前の値からの増減pt | null(6月より前から変化なし), "k":"new"|"up"|"down"|"out"|null,
         "lp":段の最後の公表日 | null, "f":記録の中で初めて0.5%以上を報告した公表日 | null(6月より前から),
         "o":解消の公表日 | null, "p":[[公表日, 割合%], …]}],
   "t":[[公表日, 合計%], …]}
  毎日変わる値（作った日時・最後の公表日）は入れない。変化のあった銘柄のファイルだけが書き換わる（git の量を抑える）。

使い方:
  python -X utf8 karauri_by_code.py      # events.json と karauri_state.json だけで組む（ネットに出ない）
  shorts_build.py の最後から build(...) が呼ばれる（JPXの抜けを足した履歴で組む・毎営業日）
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
EVENTS = HERE / "karauri_events" / "events.json"
STATE = HERE / "docs" / "karauri_state.json"
PRICES = HERE / "docs" / "prices.json"
SELLERS_CSV = HERE / "data" / "sellers.csv"
OUT_DIR = HERE / "docs" / "karauri_by_code"

KIND = {"新規": "new", "増加": "up", "減少": "down", "解消": "out"}


def pct(x):
    return round((x or 0.0) * 100, 2)


def load_sellers():
    try:
        with SELLERS_CSV.open(encoding="utf-8") as f:
            return {r["name"]: r for r in csv.DictReader(f)}
    except Exception as e:
        print(f"  名寄せ表を読めない（IDは付けない）: {e}", file=sys.stderr)
        return {}


def build(evs, positions, sellers=None, stock_codes=None):
    """{code: dict} を返す（書き出しは write）。
    evs: 報告の履歴（events.json の形のリスト）/ positions: karauri_state.json の positions
    sellers: 報告書上の名前 → sellers.csv の行 / stock_codes: 個別株のコードの集合（空・None なら絞らない）"""
    sellers = sellers or {}
    pubs = sorted({e["pub"] for e in evs})
    if not pubs:
        return {}
    first_pub, last_pub = pubs[0], pubs[-1]
    # 計算日 → 公表日。今の報告（計算日だけを持つ）を段に足すときに使う。
    # 1つの計算日の報告は2〜3の公表日に分かれて出る（計算日の書き違いも混ざる）ので、いちばん多く出た公表日にする
    cnt = defaultdict(lambda: defaultdict(int))
    for e in evs:
        if e.get("calc"):
            cnt[e["calc"]][e["pub"]] += 1
    calc2pub = {c: max(v.items(), key=lambda x: (x[1], x[0]))[0] for c, v in cnt.items()}

    # (code, seller) ごとの報告（公表日順。同じ公表日に2件あれば計算日の遅いほうが後）
    pair = defaultdict(list)
    for e in evs:
        if e.get("event") in KIND:
            pair[(e["code"], e["seller"])].append(e)
    for k in pair:
        pair[k].sort(key=lambda e: (e["pub"], e.get("calc") or ""))

    now = {}                                    # (code, seller) -> 今の報告
    for p in (positions or {}).values():
        now[(p["c"], p["s"])] = p

    codes = {c for c, _ in pair} | {c for c, _ in now}
    if stock_codes:
        codes &= set(stock_codes)

    out = {}
    for code in sorted(codes):
        keys = sorted({k for k in pair if k[0] == code} | {k for k in now if k[0] == code})
        rows, levels = [], {}
        for key in keys:
            seller = key[1]
            es = pair.get(key, [])
            cur = now.get(key)

            # 段の列（公表日, 割合）。最初の報告が新規でなければ、記録の始めの時点で前回の割合だけ持っていた
            pts = []
            if es:
                e0 = es[0]
                if e0["event"] != "新規" and (e0.get("prev") or 0) > 0:
                    pts.append([first_pub, pct(e0["prev"])])
                for e in es:
                    v = 0.0 if e["event"] == "解消" else pct(e["ratio"])
                    if pts and pts[-1][0] == e["pub"]:
                        pts[-1][1] = v
                    else:
                        pts.append([e["pub"], v])
            elif cur:
                pts.append([first_pub, pct(cur["r"])])     # 記録の間に0.1pt以上の変化が無い（6月より前から）

            # 初めの報告（記録の中で最初の「新規」）。最初の報告が新規でなければ6月より前から
            f = es[0]["pub"] if es and es[0]["event"] == "新規" else None

            last = es[-1] if es else None
            row = {"n": seller}
            sv = sellers.get(seller) or {}
            row["id"] = sv.get("id") or None
            row["nm"] = sv.get("display") or seller
            if cur:
                row["r"] = pct(cur["r"])
                row["d"] = cur.get("d")
                # 段の最後を今の割合にそろえる（0.1pt未満の小さな変化の分）
                if pts and pts[-1][1] != row["r"]:
                    at = max(calc2pub.get(cur.get("d") or "", last_pub), pts[-1][0])
                    if pts[-1][0] == at:
                        pts[-1][1] = row["r"]
                    else:
                        pts.append([at, row["r"]])
                # 前回からの増減 = 段の1つ前の値との差（線と同じ数字）。段が1つだけ（6月より前から変化なし）は null
                if len(pts) >= 2:
                    pv = pts[-2][1]
                    row["c"] = round(row["r"] - pv, 2)
                    row["k"] = "new" if pv == 0 else ("up" if row["c"] > 0 else ("down" if row["c"] < 0 else None))
                elif pts and f == pts[0][0]:
                    row["c"], row["k"] = row["r"], "new"          # 記録の中の新規が1回だけ
                else:
                    row["c"], row["k"] = None, None
                row["o"] = None
            else:
                if not es:
                    continue
                row["r"], row["d"], row["c"] = None, None, None
                row["k"] = "out"
                # 解消の報告が記録にあればその日。無ければ（抜けた日に外れた）日付は分からない
                row["o"] = last["pub"] if last["event"] == "解消" else None
                if pts and pts[-1][1] != 0:
                    pts.append([last_pub, 0.0])
            row["lp"] = pts[-1][0] if len(pts) >= 2 or f else None
            row["f"] = f
            row["p"] = pts
            rows.append(row)
            levels[seller] = pts

        if not rows:
            continue
        # 並び: 今報告している機関を割合の大きい順 → 外れた機関を外れた日の新しい順
        act = sorted((r for r in rows if r["r"] is not None), key=lambda r: (-r["r"], r["n"]))
        gone = sorted((r for r in rows if r["r"] is None), key=lambda r: (r["o"] or "", r["n"]), reverse=True)

        # 合計（変わった公表日だけ）。最後の点は今の残高の合計
        days = sorted({d for pts in levels.values() for d, _ in pts} | {first_pub})
        tot, prev = [], None
        for d in days:
            s = 0.0
            for pts in levels.values():
                v = 0.0
                for pd_, pv in pts:
                    if pd_ <= d:
                        v = pv
                    else:
                        break
                s += v
            s = round(s, 2)
            if s != prev:
                tot.append([d, s])
                prev = s
        cur_sum = round(sum(r["r"] for r in act), 2)
        if tot and tot[-1][1] != cur_sum:
            if tot[-1][0] == last_pub:
                tot[-1][1] = cur_sum
            else:
                tot.append([last_pub, cur_sum])

        out[code] = {"v": 1, "from": first_pub, "s": act + gone, "t": tot}
    return out


def write(data, out_dir=OUT_DIR):
    """変わったファイルだけ書く（中身が同じなら触らない）。戻り値 (書いた数, 変わらなかった数)"""
    out_dir.mkdir(parents=True, exist_ok=True)
    wrote = same = 0
    for code, d in data.items():
        f = out_dir / f"{code}.json"
        body = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
        try:
            if f.exists() and f.read_text(encoding="utf-8") == body:
                same += 1
                continue
        except Exception:
            pass
        f.write_text(body, encoding="utf-8")
        wrote += 1
    return wrote, same


def report(data, wrote, same, out_dir=OUT_DIR):
    if not data:
        print("  karauri_by_code: 報告の履歴が無い（何も書かない）")
        return
    n_s = sum(len(d["s"]) for d in data.values())
    sellers = {r["n"] for d in data.values() for r in d["s"]}
    first = next(iter(data.values()))["from"]
    last = max((r["p"][-1][0] for d in data.values() for r in d["s"] if r["p"]), default="-")
    size = sum((out_dir / f"{c}.json").stat().st_size for c in data if (out_dir / f"{c}.json").exists())
    print(f"OK karauri_by_code: {len(data)}銘柄・{len(sellers)}機関・{n_s}行（公表日 {first}〜{last}）"
          f" 書いた {wrote}・変わらず {same}・合計 {size / 1024 / 1024:.1f}MB・平均 {size / max(1, len(data)) / 1024:.1f}KB")


def main():
    evs = json.loads(EVENTS.read_text(encoding="utf-8")) if EVENTS.exists() else []
    try:
        positions = json.loads(STATE.read_text(encoding="utf-8")).get("positions") or {}
    except Exception as e:
        print(f"  karauri_state.json を読めない: {e}", file=sys.stderr)
        positions = {}
    try:
        stock_codes = set(json.loads(PRICES.read_text(encoding="utf-8")).get("items", {}))
    except Exception:
        stock_codes = set()
    data = build(evs, positions, load_sellers(), stock_codes)
    wrote, same = write(data)
    report(data, wrote, same)
    return 0


if __name__ == "__main__":
    sys.exit(main())
