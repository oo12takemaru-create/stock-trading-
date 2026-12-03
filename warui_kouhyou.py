# -*- coding: utf-8 -*-
"""会社が公表した「調査委員会の設置・決算発表の延期・継続企業の前提・取引所の指定」を銘柄ごとに → docs/warui/

株レーダーの銘柄ページ・マイボードの「事実の札」の材料（2026-12-03・本人決定）。
  例: 「12/1 会社が公表: 第三者委員会の設置」。札は事実（日付・題名・PDF）だけ。良し悪し・この先のことは書かない。

■ 何を拾うか（適時開示の題名の言葉だけで決める。本文は読まない）
  a 不適切会計・不正・調査委員会の設置・過年度の決算の訂正
  b 決算発表の延期・有価証券報告書等の提出期限の延長・提出遅延
  c 継続企業の前提に関する注記・債務超過
  f 取引所の指定のうち「監理銘柄（確認中）」「特別注意銘柄」「改善報告書（改善状況報告書）」だけ
    （TOB・株式交換・自主的な上場廃止に伴う「監理銘柄（審査中）」「整理銘柄」は出さない）
  サイバー攻撃（d）・行政処分（e）は出さない（過去5年の検証で差が出なかった・被害を受けた側を並べない）。
  分け方と除く言葉は検証（kaburadar/_検証_悪い公表/classify_bad.py・2026-12-03）と同じ。
  拾いすぎより拾い漏れを許す（誤った札は会社の信用にかかわる）。打ち消しの題名（「ありません」「解消」
  「行わない旨」「…との報道について」など）は除く。

■ a の中の印（2026-12-03 統括）
  a1 = 調べが始まった・不正が分かった題名（調査委員会・第三者委員会・特別調査・不正行為・不適切な会計・疑義・判明など）
  a2 = 訂正だけの題名（過年度の有価証券報告書等の訂正報告書の提出・修正再表示など。a1 の言葉が無いもの）
       ただし同じ会社で前後90日以内に a1 があれば a1 に寄せる（同じ件の訂正）
  サイトの「過去の記録」（検証の棚）へのリンクは a1 で最初の公表の札にだけ付ける（a2・続報には付けない）。

■ 続報
  同じ会社・同じ種類で365日以内の2本目以降、または題名が「続報・第2報・経過・調査報告書・調査結果・お詫び」や
  後始末（経営責任・今後の対応・再発防止策・処分）のものは 続報=1・最初=0。
  記録（tdnet_hist）は 2026-10-30 から。最初の公表がそれより前で続報しか無い銘柄は、どの行も 最初=0 になる。

■ 材料
  docs/tdnet_hist/YYYY-MM-DD.json だけ（tdnet_list.py が1日1ファイルで残す。2026-10-30〜）。外の写しは使わない。

■ 出力
  docs/warui/index.json  {"v":2,"updated","from","to","types":{種類:名前},"subs":{印:名前},"pdf_base",
                          "items":{コード:[[日付,時刻,種類,題名,id,続報,印,最初],...]}}
     種類 = a/b/c/f、印 = a1/a2（a 以外は ""）、続報・最初 = 0/1。v1（6列）を読む側は 7・8列目が無くても動くこと
  docs/warui/{コード}.json  その銘柄の分だけ（同じ形の行）。中身が変わらないファイルは書き直さない

使い方:
  python -X utf8 warui_kouhyou.py
"""
import json
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
HIST = ROOT / "docs" / "tdnet_hist"
OUT = ROOT / "docs" / "warui"
PDF_BASE = "https://www.release.tdnet.info/inbs/"
FOLLOW_DAYS = 365

TYPES = {
    "a": "調査委員会の設置・不適切な会計・過年度の決算の訂正",
    "b": "決算発表の延期・報告書の提出期限の延長",
    "c": "継続企業の前提に関する注記・債務超過",
    "f": "取引所による指定（監理銘柄（確認中）・特別注意銘柄・改善報告書）",
}

# 種類ごとに (拾う, 除く)。検証の classify_bad.py と同じ（f だけ本番用に狭めた）
RULES = {
    "a": (
        r"不適切な?会計|不正な?会計|会計処理(に関する|の)?疑義|不適切な?(取引|処理|行為)|不正行為|不正(の|に関する)?(疑い|疑義)|"
        r"特別調査委員会|第三者委員会|外部調査委員会|社内調査委員会|調査委員会(の)?設置|"
        r"過年度(の)?(決算|有価証券報告書|決算短信|財務諸表)[^。]{0,30}訂正|過年度[^。]{0,10}訂正報告書",
        r"不正アクセス|不正利用|不正競争|調査(報告書?)?(の)?(受領|結果)|調査報告(書)?(の)?(受領|公表)|再発防止|処分|解散|終了|完了|ありません|なかった|無かった|"
        r"取締役会の実効性|特別委員会|指名|報酬|買収防衛|公開買付",
    ),
    "b": (
        r"決算(発表|短信)?[^。]{0,15}延期|延期[^。]{0,10}決算|提出期限(の)?延長|提出(の)?遅延|提出遅延|"
        r"(有価証券|四半期|半期)報告書[^。]{0,20}(延長|遅延|延期)",
        r"株主総会[^。]{0,6}延期のみ|配当|日程の決定|開催日|ありません|再延長の承認(?!申請)",
    ),
    "c": (
        r"継続企業の前提|債務超過",
        r"解消|消滅|記載(の)?削除|注記(の)?削除|解除|回避|ありません|報道について",
    ),
    "f": (
        r"監理銘柄[(（]確認中[)）]|特別注意銘柄|改善報告書|改善状況報告書",
        r"解除|ありません|公開買付|株式交換|株式併合|株式移転|合併|完全子会社|スクイーズ|審査中|整理銘柄|上場廃止申請|報道について",
    ),
}
# 修正再表示（過年度の誤りを直す）も a に入れる（6574 コンヴァノ「過年度の修正再表示及び訂正報告書の提出予定」）
RULES["a"] = (RULES["a"][0] + r"|修正再表示", RULES["a"][1])
_RX = {k: (re.compile(a), re.compile(b)) for k, (a, b) in RULES.items()}
SUBS = {"a1": "調査委員会の設置・不正や不適切な会計が分かったこと", "a2": "過年度の決算の訂正だけ"}
A1 = re.compile(r"調査委員会|第三者委員会|特別調査|調査の開始|不正|不適切|疑義|疑い|発覚|判明|着服|横領|流用|誤謬|法令違反")
A1_NEAR_DAYS = 90
FOLLOW = re.compile(r"^\(訂正\)|^\(続報\)|^\(開示事項の経過\)|第[2-9２-９]報|続報|経過|進捗|再発防止策|調査報告|調査結果|"
                    r"最終報告|中間報告|お詫び|委員の選任|委員構成|"
                    r"経営責任|今後の対応|再発防止|処分|報酬の減額|報酬の返上|辞任")


def norm(s):
    s = unicodedata.normalize("NFKC", s or "")
    return s.replace("漏洩", "漏えい").replace("（", "(").replace("）", ")")


def classify(title):
    """題名 → 当たった種類のリスト（a/b/c/f）"""
    t = norm(title)
    return [k for k, (pos, neg) in _RX.items() if pos.search(t) and not neg.search(t)]


def is_follow(title):
    return bool(FOLLOW.search(norm(title)))


def sub_a(title):
    """a の題名 → a1（調べが始まった・不正が分かった）/ a2（訂正だけ）"""
    return "a1" if A1.search(norm(title)) else "a2"


def code4(c):
    c = (c or "").strip()
    return c[:4] if len(c) == 5 else c


def load_hist(hist=HIST):
    """[(日付, 時刻, コード, 題名, id)]（古い順）"""
    rows = []
    for f in sorted(hist.glob("????-??-??.json")):
        try:
            j = json.loads(f.read_text(encoding="utf-8-sig"))
        except Exception as e:  # noqa: BLE001
            print(f"  {f.name} が読めない: {e}", file=sys.stderr)
            continue
        cols = j.get("cols") or []
        try:
            ic, it, iti, iid = cols.index("c"), cols.index("t"), cols.index("ti"), cols.index("id")
        except ValueError:
            continue
        d = j.get("d") or f.stem
        for r in j.get("rows") or []:
            rows.append((d, r[it] or "", code4(r[ic]), r[iti] or "", str(r[iid] or "")))
    rows.sort(key=lambda x: (x[0], x[1], x[4]))
    return rows


def build(rows):
    """題名の行 → {コード: [[日付,時刻,種類,題名,id,続報,印,最初]]}（新しい順）"""
    items, last, seen = {}, {}, set()
    for d, t, c, ti, i in rows:
        if not c or not ti:
            continue
        for k in classify(ti):
            key = (c, k, i)
            if key in seen:          # 同じ開示が2回入っていても1件
                continue
            seen.add(key)
            dd = date.fromisoformat(d)
            prev = last.get((c, k))
            follow = 1 if (is_follow(ti) or (prev is not None and (dd - prev).days <= FOLLOW_DAYS)) else 0
            last[(c, k)] = dd
            sub = sub_a(ti) if k == "a" else ""
            items.setdefault(c, []).append([d, t, k, ti, i, follow, sub, 0 if follow else 1])
    # 訂正だけ（a2）でも、同じ会社で前後90日以内に a1 があれば同じ件として a1 に寄せる
    for c, v in items.items():
        a1d = [date.fromisoformat(r[0]) for r in v if r[2] == "a" and r[6] == "a1"]
        for r in v:
            if r[2] == "a" and r[6] == "a2" and any(abs((date.fromisoformat(r[0]) - x).days) <= A1_NEAR_DAYS for x in a1d):
                r[6] = "a1"
    for c in items:
        items[c].sort(key=lambda r: (r[0], r[1]), reverse=True)
    return items


def write(items, rows, out=OUT, stamp=None):
    out.mkdir(parents=True, exist_ok=True)
    stamp = stamp or datetime.now(JST).strftime("%Y-%m-%dT%H:%M:%S+09:00")
    days = sorted({r[0] for r in rows})
    body = {"v": 2, "updated": stamp, "from": days[0] if days else None, "to": days[-1] if days else None,
            "note": "適時開示（TDnet）の題名の言葉だけで分けた、会社自身の公表。f=1 は続報。PDF は pdf_base＋id＋.pdf",
            "types": TYPES, "subs": SUBS, "pdf_base": PDF_BASE,
            "cols": ["日付", "時刻", "種類", "題名", "id", "続報", "印", "最初"], "items": items}
    (out / "index.json").write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n = 0
    for c, v in items.items():
        if not re.fullmatch(r"[0-9A-Z]{4}", c):
            continue
        f = out / f"{c}.json"
        txt = json.dumps({"v": 2, "code": c, "pdf_base": PDF_BASE, "items": v}, ensure_ascii=False, separators=(",", ":"))
        if f.exists() and f.read_text(encoding="utf-8") == txt:
            continue
        f.write_text(txt, encoding="utf-8")
        n += 1
    # 分け方を直して当たらなくなった銘柄のファイルは消す（古い札を残さない）
    for f in out.glob("*.json"):
        if f.stem != "index" and f.stem not in items:
            f.unlink()
            n += 1
    return n


def main():
    rows = load_hist()
    if not rows:
        print("tdnet_hist が無い・空（前回のファイルを残す）", file=sys.stderr)
        return
    items = build(rows)
    n = write(items, rows)
    cnt = {k: sum(1 for v in items.values() for r in v if r[2] == k and not r[5]) for k in TYPES}
    print(f"warui: 題名 {len(rows):,} 件（{rows[0][0]}〜{rows[-1][0]}）→ {len(items)} 銘柄・最初の公表 {cnt}・書いた {n} ファイル")


if __name__ == "__main__":
    main()
