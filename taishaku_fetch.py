# -*- coding: utf-8 -*-
"""制度信用・貸借銘柄の区分 → docs/taishaku.json（2026-12-20）

■ なぜ
  株レーダーの銘柄ページで「制度信用では空売りできない銘柄（制度信用銘柄のうち貸借銘柄でないもの）」にだけ
  事実の1行を出すため。収集側にもサイト側にも貸借銘柄かどうかの区分が無かった。
  J-Quants は使っていない（収集側に鍵が無い・無料プランは12週遅れ）ので、JPX の公開一覧から作る。

■ 取得元（1回の実行で各1回だけ・間に2秒あける）
  index … https://www.jpx.co.jp/listing/others/margin/index.html
          「制度信用・貸借銘柄一覧（YYYY年M月D日現在）」の Excel へのリンク（毎月第1営業日の16:00を目安に掲載）と、
          その後に選定された「制度信用選定銘柄」「貸借選定銘柄」の表（選定日・銘柄名・コード・市場区分/商品区分）
  xlsx  … 上の Excel（1行目「YYYY年M月D日現在」・2行目 見出し 銘柄コード/銘柄名/市場区分/商品区分/信用区分）。
          信用区分は「貸借銘柄」「制度信用銘柄」「非制度信用銘柄」
  cancel… https://www.jpx.co.jp/listing/others/margin/01.html
          「制度信用選定取消銘柄」「貸借選定取消銘柄」の表（選定取消日・銘柄名・コード・上場廃止日（予定））
  JPX のサイトのご利用上の注意: 許諾なしの二次利用・再配信は不可、高頻度・高負荷の自動取得は控える。
  → 1日3回の取得・2秒間隔（ledger-daily.yml の中・新しい定時起動は作らない）。
    公開するのは銘柄コード→区分だけ（銘柄名・市場区分・選定日は出さない）。

■ 区分の作り方
  1) 月初の Excel の信用区分（基準日 = Excel の「◯年◯月◯日現在」）
  2) 基準日より後で、今日までに選定日・選定取消日が来た行を日付の順に当てる
     制度信用選定 → 制度信用（すでに貸借ならそのまま）／貸借選定 → 貸借
     貸借選定取消 → 制度信用（貸借だったときだけ）／制度信用選定取消 → 一覧から外す（区分なし）
     同じ日に両方あるときは 選定 → 貸借選定 → 貸借取消 → 制度信用取消 の順（取消が後に勝つ）
  選定日が先の日付（予定）の行はまだ当てない。

■ 出力（docs/taishaku.json）
  {"updated": 作った時刻(JST), "asof": Excel の基準日, "through": 当てた選定・取消の最後の日（無ければ asof）,
   "pages_updated": 選定・取消のページの更新日, "source": {...}, "note": ...,
   "counts": {"貸借": n, "制度信用": n, "非制度信用": n},
   "items": {銘柄コード: "貸借" | "制度信用" | "非制度信用"}}
  「制度信用」= 制度信用の買いはできるが、制度信用での空売りはできない銘柄（貸借銘柄ではない）。
  一覧に無いコード＝区分が分からない（サイトは何も出さない）。

■ 決まり
  - 表の見出し・列・Excel の見出しが想定と違う、Excel の行が少なすぎる（MIN_ROWS 未満）→ 書かない（前のファイルを残す）
  - 中身が前と同じなら書き換えない（updated だけの差でコミットを増やさない）

使い方:
  python -X utf8 taishaku_fetch.py                         # 毎営業日（ledger-daily.yml）
  python -X utf8 taishaku_fetch.py --out <file>            # 試験（本番の場所に書かない）
  python -X utf8 taishaku_fetch.py --src-dir <dir>         # 保存済みの index.html・01.html・list.xlsx から（試験・取得しない）
"""
import argparse
import html as _html
import io
import json
import re
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs" / "taishaku.json"
BASE = "https://www.jpx.co.jp"
INDEX = "/listing/others/margin/index.html"
CANCEL = "/listing/others/margin/01.html"
UA = {"User-Agent": "Mozilla/5.0 (compatible; kaburadar.jp/1.0; +https://kaburadar.jp)"}
GAP_SEC = 2.0
MIN_ROWS = 3000            # 2026-12-01 版は 4,253 行。これより大きく減っていたら様式の変化とみて書かない

KUBUN = {"貸借銘柄": "貸借", "制度信用銘柄": "制度信用", "非制度信用銘柄": "非制度信用"}
XLSX_HEAD = ["銘柄コード", "銘柄名", "市場区分/商品区分", "信用区分"]
SEL_COLS = ["選定日", "銘柄名（注）", "コード", "市場区分/商品区分"]
CAN_COLS = ["選定取消日", "銘柄名（注）", "コード", "上場廃止日（予定）"]
# (見出しの頭, 期待する列, 種類)。見出しは「制度信用選定銘柄（165銘柄）」のように件数つき
INDEX_TABLES = (("制度信用選定銘柄", SEL_COLS, "sel_seido"), ("貸借選定銘柄", SEL_COLS, "sel_taishaku"))
CANCEL_TABLES = (("制度信用選定取消銘柄", CAN_COLS, "can_seido"), ("貸借選定取消銘柄", CAN_COLS, "can_taishaku"))
ORDER = {"sel_seido": 0, "sel_taishaku": 1, "can_taishaku": 2, "can_seido": 3}
CODE_RE = re.compile(r"[0-9][0-9A-Z]{3}[0-9]?")    # 5桁は優先株（例 25935 伊藤園第１種優先株式）


def log(*a):
    print(*a, flush=True)


def http(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:
            last = e
            time.sleep(5 * (i + 1))
    raise last


def _text(s):
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")).strip()


def _ymd(s):
    m = re.fullmatch(r"(\d{4})/(\d{2})/(\d{2})", s)
    if not m:
        raise ValueError(f"日付の形が違う {s!r}")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def page_updated(html):
    m = re.search(r"(\d{4})/(\d{2})/(\d{2})\s*更新", html)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def parse_tables(html, specs):
    """見出し（h2〜h4）の直後の表 → [{"kind","date","code"}]。見出しや列が想定と違えば ValueError"""
    parts = []
    for mm in re.finditer(r"<h[2-4][^>]*>(.*?)</h[2-4]>|<table.*?</table>", html, flags=re.S):
        if mm.group(0).startswith("<h"):
            parts.append(("h", _text(mm.group(1))))
        else:
            rows = [[_text(td) for td in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S)]
                    for tr in re.findall(r"<tr.*?</tr>", mm.group(0), flags=re.S)]
            parts.append(("t", rows))
    out = []
    for head, cols, kind in specs:
        tbl = None
        for i, (k, v) in enumerate(parts):
            if k == "h" and re.fullmatch(re.escape(head) + r"（[\d,]+銘柄）", v):
                tbl = next((w for k2, w in parts[i + 1:] if k2 == "t"), None)
                break
        if tbl is None:
            raise ValueError(f"見出し「{head}」の表が見つからない（様式変更の可能性）")
        if not tbl or tbl[0] != cols:
            raise ValueError(f"「{head}」の列が想定と違う {tbl[0] if tbl else None} ≠ {cols}")
        for r in tbl[1:]:
            if all(x in ("-", "－", "") for x in r):
                continue
            if len(r) != len(cols):
                raise ValueError(f"「{head}」の行の列数が違う {r}")
            code = r[2]
            if not CODE_RE.fullmatch(code):
                raise ValueError(f"「{head}」のコードの形が違う {r}")
            out.append({"kind": kind, "date": _ymd(r[0]), "code": code})
    return out


def xlsx_url(index_html):
    hs = re.findall(r'href="(/listing/others/margin/[^"]+?/(\d{8})_list\.xlsx)"', index_html)
    if not hs:
        raise ValueError("制度信用・貸借銘柄一覧の Excel へのリンクが見つからない")
    return BASE + max(hs, key=lambda h: h[1])[0]


def parse_xlsx(body):
    """Excel → (基準日 YYYY-MM-DD, {コード: 区分})"""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    if len(rows) < 2:
        raise ValueError("Excel の行が足りない")
    m = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日現在", str(rows[0][0] or "").strip())
    if not m:
        raise ValueError(f"Excel の1行目が「◯年◯月◯日現在」でない {rows[0][:2]}")
    asof = date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    head = [str(x or "").strip() for x in rows[1][:4]]
    if head != XLSX_HEAD:
        raise ValueError(f"Excel の見出しが想定と違う {head} ≠ {XLSX_HEAD}")
    items = {}
    for r in rows[2:]:
        if not r or r[0] is None:
            continue
        code = str(r[0]).strip()
        kb = str(r[3] or "").strip()
        if not CODE_RE.fullmatch(code):
            raise ValueError(f"Excel のコードの形が違う {r[:4]}")
        if kb not in KUBUN:
            raise ValueError(f"Excel の信用区分が想定と違う {r[:4]}")
        items[code] = KUBUN[kb]
    if len(items) < MIN_ROWS:
        raise ValueError(f"Excel の銘柄が少なすぎる（{len(items)} < {MIN_ROWS}）")
    return asof, items


def apply_changes(items, asof, changes, today):
    """基準日より後・今日までの選定・取消を日付の順に当てる → (新しい items, 当てた最後の日)"""
    out = dict(items)
    through = asof
    for c in sorted(changes, key=lambda c: (c["date"], ORDER[c["kind"]], c["code"])):
        if not (asof < c["date"] <= today):
            continue
        code, k = c["code"], c["kind"]
        if k == "sel_seido":
            if out.get(code) != "貸借":
                out[code] = "制度信用"
        elif k == "sel_taishaku":
            out[code] = "貸借"
        elif k == "can_taishaku":
            if out.get(code) == "貸借":
                out[code] = "制度信用"
        elif k == "can_seido":
            out.pop(code, None)
        through = max(through, c["date"])
    return out, through


def build(index_html, cancel_html, xlsx_body, xurl, now):
    asof, base = parse_xlsx(xlsx_body)
    changes = parse_tables(index_html, INDEX_TABLES) + parse_tables(cancel_html, CANCEL_TABLES)
    items, through = apply_changes(base, asof, changes, now.date().isoformat())
    items = dict(sorted(items.items()))
    counts = {k: sum(1 for v in items.values() if v == k) for k in ("貸借", "制度信用", "非制度信用")}
    return {
        "updated": now.isoformat(timespec="seconds"),
        "asof": asof,
        "through": through,
        "pages_updated": {"index": page_updated(index_html), "cancel": page_updated(cancel_html)},
        "source": {"list": xurl, "index": BASE + INDEX, "cancel": BASE + CANCEL,
                   "name": "JPX 制度信用・貸借銘柄一覧（選定銘柄・選定取消銘柄）"},
        "note": ("区分は月初の一覧（asof 現在）に、その後 through までの選定・選定取消を当てたもの。"
                 "制度信用＝制度信用銘柄のうち貸借銘柄でないもの（制度信用の買いはできるが、制度信用での空売りはできない）。"
                 "一覧に無いコードは区分が分からない"),
        "counts": counts,
        "items": items,
    }


def same_content(path, rec):
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    keys = ("asof", "through", "items")
    return all(old.get(k) == rec.get(k) for k in keys)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--src-dir", help="保存済みの index.html・01.html・list.xlsx から作る（取得しない）")
    ap.add_argument("--now", help="今の時刻を差し替える（試験用・ISO 形式・JST）")
    a = ap.parse_args()
    out = Path(a.out)
    now = datetime.fromisoformat(a.now).replace(tzinfo=JST) if a.now else datetime.now(JST)
    try:
        if a.src_dir:
            d = Path(a.src_dir)
            index_html = (d / "index.html").read_text(encoding="utf-8")
            cancel_html = (d / "01.html").read_text(encoding="utf-8")
            xurl = xlsx_url(index_html)
            xbody = (d / "list.xlsx").read_bytes()
        else:
            index_html = http(BASE + INDEX).decode("utf-8", errors="replace")
            xurl = xlsx_url(index_html)
            time.sleep(GAP_SEC)
            xbody = http(xurl)
            time.sleep(GAP_SEC)
            cancel_html = http(BASE + CANCEL).decode("utf-8", errors="replace")
        rec = build(index_html, cancel_html, xbody, xurl, now)
    except Exception as e:
        log(f"::error::制度信用・貸借の区分を作れない（前のファイルを残す）: {type(e).__name__}: {e}")
        return 1
    if same_content(out, rec):
        log(f"区分は前と同じ（基準日 {rec['asof']}・{rec['through']} まで反映）。書き換えない")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    c = rec["counts"]
    log(f"{out} を保存: 基準日 {rec['asof']}・{rec['through']} まで反映 "
        f"貸借 {c['貸借']}・制度信用 {c['制度信用']}・非制度信用 {c['非制度信用']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
