# -*- coding: utf-8 -*-
"""今の発行済株式数と、株式分割の「書類の後か前か」の決まり（2026-12-25）

■ 何のため
  tenbagger_shares.csv は 2026-08-03 に一度取ったままで（新しく上場した銘柄だけ追記）、その後の分割が入っていない。
  終値は分割の後の値になるので、時価総額が分割の比のぶん小さく出ていた（東京海上 8766 は15分割で、約16.5兆円が1.1兆円）。

■ やり方（新しい取得はしない。どれも docs/ にすでにあるもの）
  CSV は「取った日の値」のまま触らず、**読むたびに**今の株数へ直す。週次の作り直しの後も古い値に戻らない。
    1) docs/splits.json の分割のうち、CSV の値を取った日より後に権利落ちしたものを掛ける（権利落ち日の当日から効く）
    2) 会社の開示の2つの株数が互いに10%以内で一致し、1) の値だけが整数倍（2倍以上・±6%）ずれているときは、その倍率で直す
         有報の純資産÷1株当たり純資産（docs/yuho/latest.json） と 短信の予想純利益÷予想EPS（docs/kessan_flash.json）
       取った時点で yfinance が分割を反映していなかった 456A・6837 がこれ。整数倍でないずれ（増資・自社株買い・優先株）は触らない
  使う側: heatmap_fetch・heatmap_all・movers_daily（prices_ma.json の sh）・sector_moves・cost_dist。
  ★tenbagger_rank.py は使わない★ 小型株の点が変わり、十倍株スキャナーに載る銘柄と、その後の成績の記録が変わるため
  （変えるかどうかは別に決める）。

■ 有報の1株の値と分割（after_ratio・before_ratio）
  書類の提出日が「権利落ち日〜基準日」の間にあるとき、分割の効力はまだ出ていない（効力発生日は基準日の翌日）ので、
  書類の1株の値は分割前の株数で書いてある（456A: 権利落ち日も提出日も 2026-04-28・基準日 4/30）。
  よって「書類の後の分割」は 権利落ち日 > 提出日 だけでなく、提出日 <= 基準日 のものも含める。

確認用: python -X utf8 shares_now.py [--asof YYYY-MM-DD]   # 直る銘柄を並べる（書き込みなし）
"""
import argparse
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
CSV_ASOF = "2026-08-03"      # asof 列が空の行を取った日
REF_TOL = 0.10               # 開示の2つの株数が、互いにこの中なら「一致」
INT_TOL = 0.06               # 整数倍とみなす幅


# ─────────────────────────────────────────────
#  分割の比（spl = [(権利落ち日, 比) か (権利落ち日, 比, 基準日), ...]）
# ─────────────────────────────────────────────
def _is_after(s, sub):
    ex, rec = s[0], (s[2] if len(s) > 2 and s[2] else s[0])
    return ex > sub or sub <= rec


def after_ratio(spl, sub, today):
    """提出日 sub の書類に入っていない分割（today までに権利落ち）の比の積"""
    p = 1.0
    for s in spl:
        if s[0] <= today and _is_after(s, sub):
            p *= s[1]
    return p


def before_ratio(spl, end, sub):
    """期末 end より後に権利落ちし、提出日 sub の時点で効力が出ていた分割の比の積"""
    p = 1.0
    for s in spl:
        if end < s[0] and not _is_after(s, sub):
            p *= s[1]
    return p


def split_list(splits_doc):
    """splits.json → {code: [(権利落ち日, 比, 基準日)]}（中止は除く）"""
    out = {}
    for c, xs in ((splits_doc or {}).get("by_code") or {}).items():
        for x in xs or []:
            ex = x.get("ex") or x.get("ex_jpx")
            try:
                r = float(x.get("ratio") or 0)
            except (TypeError, ValueError):
                continue
            if ex and r > 0 and x.get("status") != "中止":
                out.setdefault(c, []).append((ex, r, x.get("record") or ex))
    return out


# ─────────────────────────────────────────────
#  今の株数
# ─────────────────────────────────────────────
def _json(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return {}


def read_csv(root=ROOT):
    """{code: (株数, 取った日)}"""
    out = {}
    with open(Path(root) / "tenbagger_shares.csv", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            c = (r.get("ticker") or r.get("code") or "").strip().replace(".T", "")
            try:
                n = float(r.get("shares") or 0)
            except ValueError:
                continue
            if c and n > 0:                                # nan もここで落ちる
                out[c] = (n, (r.get("asof") or "").strip() or CSV_ASOF)
    return out


def disclosed(yuho, flash, spl, asof):
    """開示から出した今の株数 (有報の純資産÷BPS, 短信の予想純利益÷予想EPS)。出せないものは None"""
    a = b = None
    f = ((yuho or {}).get("fy") or [{}])[-1]
    if (f.get("na") or 0) > 0 and (f.get("bps") or 0) > 0:
        a = f["na"] / f["bps"] * after_ratio(spl, (yuho or {}).get("sub") or "0000", asof)
    np_, eps, day = (flash or {}).get("fc_np"), (flash or {}).get("fc_eps"), (flash or {}).get("d") or ""
    # 短信の後に権利落ちがある会社は、予想 EPS が分割の前か後か分からないので使わない
    if np_ and eps and np_ / eps > 0 and day and not any(day <= s[0] <= asof for s in spl):
        b = np_ * 1e6 / eps
    return a, b


def fix(v, got, spl, a, b, asof):
    """CSV の値 v（got に取った）→ (今の株数, 直した理由か None)"""
    k = 1.0
    for s in spl:
        if got < s[0] <= asof:
            k *= s[1]
    n, why = v * k, (f"分割×{k:g}" if k != 1 else None)
    if a and b and abs(a / b - 1) <= REF_TOL:
        q = b / n
        m = round(q) if q >= 1 else round(1 / q)
        if m >= 2 and abs((q if q >= 1 else 1 / q) / m - 1) <= INT_TOL:
            n = n * m if q >= 1 else n / m
            why = (why + "・" if why else "") + f"開示と一致{'×' if q >= 1 else '÷'}{m}"
    return n, why


def load(asof=None, root=ROOT):
    """→ ({code: 今の株数}, {code: (CSV の値, 直した理由)})。asof（使う終値の日・既定は今日）までに権利落ちした分割を入れる"""
    root = Path(root)
    asof = asof or datetime.now(JST).date().isoformat()
    spl = split_list(_json(root / "docs" / "splits.json"))
    yuho = _json(root / "docs" / "yuho" / "latest.json").get("codes") or {}
    flash = {}
    for d in sorted(_json(root / "docs" / "kessan_flash.json").get("days") or [], key=lambda x: x.get("d") or ""):
        for i in d.get("items") or []:
            if i.get("fc_np") and i.get("fc_eps"):
                flash[i.get("c")] = {**i, "d": d.get("d")}
    out, fixed = {}, {}
    for c, (v, got) in read_csv(root).items():
        a, b = disclosed(yuho.get(c), flash.get(c), spl.get(c, []), asof)
        out[c], why = fix(v, got, spl.get(c, []), a, b, asof)
        if why:
            fixed[c] = (v, why)
    return out, fixed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof")
    args = ap.parse_args()
    sh, fixed = load(args.asof)
    for c, (v, why) in sorted(fixed.items()):
        print(f"{c}  {v:,.0f} → {sh[c]:,.0f}  {why}")
    print(f"株数 {len(sh)}社・直した {len(fixed)}社")


if __name__ == "__main__":
    main()
