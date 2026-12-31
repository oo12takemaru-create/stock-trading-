# -*- coding: utf-8 -*-
"""月次売上（getsuji）の取得の部品: TDnet と JPX 上場会社情報サービスから開示の一覧・PDF を取る（2026-12-17）

■ 取り方の約束（本人決定 2026-12-17）
  - 1本ごとに間隔を空ける（WAIT 秒・2秒以上）。
  - 同じ PDF を二度取らない（取った一覧 data/getsuji/fetched.json に id を控え、手元の .cache にあればそれを使う）。
  - User-Agent はサイト名だけ（個人名・メールは入れない）。
  - PDF は .cache/getsuji_pdf/ に置くだけで、リポジトリにも公開にも入れない（再配布しない。公開するのは URL と読んだ数字だけ）。

■ JPX 上場会社情報サービス（www2.jpx.co.jp/tseHpFront/）
  robots.txt は無い（404・2026-12-17 確認）。検索の画面（JJK020010）にコードを入れて「基本情報」（JJK020030）を開くと、
  その会社の適時開示が 2016年ごろから日付・表題・PDF の URL（/disc/コード5桁/ID.pdf）つきで並ぶ。1社につき2回の取得。
"""
import html as _html
import http.cookiejar
import json
import re
import sys
import time
import urllib.parse
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".cache" / "getsuji_pdf"
UA = "Mozilla/5.0 (compatible; kaburadar.jp/1.0; +https://kaburadar.jp)"
WAIT = 2.5                      # 1本ごとの間隔（秒）。本人決定は「2秒以上」
TDNET = "https://www.release.tdnet.info/inbs/"
JPX = "https://www2.jpx.co.jp"

_last = [0.0]


def _wait():
    d = time.time() - _last[0]
    if d < WAIT:
        time.sleep(WAIT - d)
    _last[0] = time.time()


def _opener():
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders = [("User-Agent", UA)]
    return op


def http_get(url, data=None, opener=None, tries=3):
    op = opener or _opener()
    for i in range(tries):
        _wait()
        try:
            body = urllib.parse.urlencode(data).encode() if data else None
            with op.open(url, data=body, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410) or i == tries - 1:
                raise                      # 無いものは取り直さない
            print(f"  再試行 {i + 1}: {url} {e}", file=sys.stderr)
            time.sleep(5 * (i + 1))
        except Exception as e:
            if i == tries - 1:
                raise
            print(f"  再試行 {i + 1}: {url} {e}", file=sys.stderr)
            time.sleep(5 * (i + 1))


def jpx_list(code4):
    """JPX 上場会社情報サービスの「基本情報」に並ぶ適時開示 → [{date, title, url, id}]（新しい順）"""
    op = _opener()
    c5 = code4 if len(code4) == 5 else code4 + "0"
    http_get(f"{JPX}/tseHpFront/JJK020010Action.do?Show=Show", opener=op)
    http_get(f"{JPX}/tseHpFront/JJK020010Action.do", opener=op, data={
        "ListShow": "ListShow", "sniMtGmnId": "", "dspSsuPd": "10",
        "dspSsuPdMapOut": "10>10<50>50<", "mgrMiTxtBx": "", "eqMgrCd": code4})
    h = http_get(f"{JPX}/tseHpFront/JJK020030Action.do", opener=op, data={
        "BaseJh": "BaseJh", "mgrCd": c5, "jjHisiFlg": "1", "sniMtGmnId": "JJK020010"}).decode("utf-8", "replace")
    out, seen = [], set()
    for m in re.finditer(r'<td align="center">(\d{4}/\d{2}/\d{2})</td>\s*<td\s*>[\s\S]*?<a href="(/disc/\d+/(\d+)\.pdf)"[^>]*>([\s\S]*?)</a>', h):
        d, path, pid, title = m.groups()
        if pid in seen:
            continue
        seen.add(pid)
        out.append({"date": d.replace("/", "-"), "title": _html.unescape(re.sub(r"\s+", " ", title)).strip(),
                    "url": JPX + path, "id": pid})
    return out


def jpx_pdf_url(code4, pid):
    """TDnet と同じ ID の PDF が JPX 上場会社情報サービスにも置かれる（TDnet は約1か月で消える）"""
    c5 = code4 if len(code4) == 5 else code4 + "0"
    return f"{JPX}/disc/{c5}/{pid}.pdf"


def pdf_bytes(pid, url, code4=None):
    """PDF を1本。手元にあればそれを使う（同じ PDF を二度取らない）。TDnet で消えていれば JPX の写しを1回だけ"""
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"{pid}.pdf"
    if p.exists() and p.stat().st_size > 0:
        return p.read_bytes(), False
    try:
        b = http_get(url)
    except urllib.error.HTTPError as e:
        if e.code != 404 or not code4 or "jpx.co.jp" in url:
            raise
        b = http_get(jpx_pdf_url(code4, pid))
    if not b.startswith(b"%PDF"):
        raise ValueError("PDF ではない応答")
    p.write_bytes(b)
    return b, True


def pdf_words(b):
    """PDF → ページごとの単語（x0, y0, x1, y1, 文字）と全文"""
    import pymupdf
    doc = pymupdf.open(stream=b, filetype="pdf")
    pages, texts = [], []
    for pg in doc:
        pages.append([(w[0], w[1], w[2], w[3], w[4]) for w in pg.get_text("words")])
        texts.append(pg.get_text())
    return pages, texts


if __name__ == "__main__":
    for c in sys.argv[1:]:
        rows = jpx_list(c)
        print(json.dumps(rows, ensure_ascii=False))
