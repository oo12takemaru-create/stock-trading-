# -*- coding: utf-8 -*-
"""有報の業績・配当を5期から10期へ（2021年ごろ提出の有報を1社1本足す）→ docs/yuho/y10.json・y10_summary.json

「有料級4機能」（長期業績グラフ・PER/利回りの推移・連続増配ランキングほか）の共通の基盤。
事前調査: kaburadar\\_調査_有料級4機能_確認事項_2026-12-10.md §2
先にある仕組み: edinet_yuho.py（直近の有報の5期 → docs/yuho/latest.json）。読み取りは edinet_yuho.parse_xbrl をそのまま使う。

■ やり方
  1) 書類一覧（--lists）: 今の有報の提出日の「5年前 ±120日」の書類一覧を EDINET API で1日1回ずつ見て、
     銘柄ごとの有報（府令 010・docTypeCode 120・XBRL あり・取下げなし）を docs/yuho10/_state.json の oldc に貯める。
     見た日は scanned に残すので、途中で止まっても続きから。毎晩は窓が1日ずつ進むぶん（1〜2回）だけ見る。
  2) 読む（--read）: 銘柄ごとに「今の有報の一番古い期の、1つ前の期」で終わる有報を1本選んで読む（1社1本）。
     書類ごとに1.5秒あける（edinet_yuho.py と同じ行儀）。読んだ結果は docs/yuho10/old.json。
     株式分割の補正で配当の株数をたしかめるため、今の有報のうち分割をまたぐ銘柄だけ、単体の EPS・純利益・
     配当性向を読み足す（docs/yuho10/extra.json）。書類一覧が窓の全部そろってから読む。
  3) まとめる（--build）: API を使わない。latest.json（新）と old.json（古）を期の末日で並べ、10期にする。

■ 決まり
  - 期が重なったら新しい有報の値（訂正・遡及修正のため）。重なり＝期の始まり〜末日が少しでも重なること
  - 取れなかった値は書かない（空欄）。推定・補完で埋めない
  - 会計基準が前の期と変わった期に std_chg: true。12か月でない期（335〜375日の外）に mon: 月数
  - 連結の有無が今の有報と違う期に cons（真偽）
  - 株式分割・併合（docs/splits.json・2016年〜・edinet_eps.load_splits と同じもの）:
      eps / div は有報の記載のまま（latest.json と同じ意味）。今の株数に直した値を eps_a / div_a に足す
      EPS: 純利益÷EPS の株数を、その有報の直近期の株数と比べ、会社が直してある期か当時の株数かを決める
           （edinet_eps.py と同じ考え方。どちらとも言えなければ eps_a を書かず ng に "eps"）
      配当: 有報の配当は「当時の実際の額」のまま載せる会社が多い（EPS だけ直す）。配当÷（配当性向×単体の EPS）が
           1 なら単体の EPS と同じ株数、分割比なら当時の株数、と決める。決められなければ div_a を書かず ng に "div"
           期の途中に分割があった期（中間配当が分割前の額のことがある）も同じ確かめをする
      提出日が権利落ち日〜基準日の間の分割は「書類の後の分割」に入れる（書類は分割前の株数。shares_now.after_ratio・2026-12-25）
  - 営業利益（op）は会社が主要な経営指標に載せているときだけ（edinet_yuho.py と同じ）。IFRS・米国基準は経常利益が無いので pbt

■ 出力
  docs/yuho/y10.json         公開用。latest.json と同じ形（codes: 銘柄 → {doc, sub, name, pe, std, cons, rev_l, fy:[期…古い順]}）
                             に old_doc・old_sub（足した古い有報）を足した。期の項目は
                             s, e, std, rev, rev_l?, op?, ord?, pbt?, ni?, eps?, div?（ここまで latest.json と同じ名前・意味）
                             ＋ doc（その期を採った有報）, eps_a?, div_a?, std_chg?, mon?, cons?, ng?
  docs/yuho/y10_summary.json 何社が何期まで揃ったか・遡及の進み・読めた項目の割合・古い有報で見慣れないタグ
  docs/yuho10/_state.json    書類一覧を見た日・銘柄ごとの有報の候補・読めなかった書類・タグの数
  docs/yuho10/old.json       読んだ古い有報（銘柄ごとに新しい2本まで）
  docs/yuho10/extra.json     今の有報の単体 EPS・純利益・配当性向（分割をまたぐ銘柄だけ）
  公共データ利用規約（PDL1.0）＝出典（EDINET）を書けば加工・商用可。

使い方:
  python -X utf8 edinet_yuho10.py --lists --read --build --max-minutes 60   # 遡及（手動の workflow edinet-yuho10.yml）
  python -X utf8 edinet_yuho10.py --lists --read --build --max-minutes 5    # 毎晩（edinet-eps.yml に相乗り）
  python -X utf8 edinet_yuho10.py --build                                   # API を使わず作り直すだけ
  python -X utf8 edinet_yuho10.py --read --code 7203                        # この銘柄の古い有報だけ読む（確認用）
"""
import argparse
import io
import json
import math
import os
import re
import sys
import time
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from edinet_daily import API, api_key, get, load_json, write_json, log   # noqa: E402
import edinet_yuho as Y                                                   # noqa: E402
from edinet_eps import load_splits, prod_ratio                            # noqa: E402
from shares_now import after_ratio, before_ratio                          # noqa: E402

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
CAND = DOCS / "eps" / "_state.json"      # edinet_eps.py が作る（銘柄ごとの直近の有報）
LATEST = DOCS / "yuho" / "latest.json"   # edinet_yuho.py が作る（直近の有報の5期）
DIR = DOCS / "yuho10"
STATE = DIR / "_state.json"
OLD = DIR / "old.json"
EXTRA = DIR / "extra.json"
OUT = DOCS / "yuho" / "y10.json"
SUMMARY = DOCS / "yuho" / "y10_summary.json"

WAIT = 1.5             # 書類ごとの間隔（秒）。edinet_yuho.py と同じ
LIST_WAIT = 0.5        # 書類一覧の間隔。edinet_eps.py と同じ
YEARS_BACK = 5         # 今の有報の提出日の何年前を見るか
MARGIN = 120           # その前後の日数
EDINET_YEARS = 10      # EDINET の書類一覧は10年を過ぎた日を指定できない
MAX_FY = 10            # まとめる期の数
FULL_DAYS = (335, 375)  # この日数の外の期に mon（月数）を付ける
KEEP = ("s", "e", "std", "rev", "rev_l", "op", "ord", "pbt", "ni", "eps", "div")
OLD_PER_CODE = 2       # 銘柄ごとに持っておく古い有報の数
MAX_FAIL = 3           # 取得に失敗した書類をあきらめる回数

XI = "{http://www.xbrl.org/2003/instance}"
CTX = re.compile(r"^(Current|Prior([1-4]))YearDuration(_NonConsolidatedMember)?$")


# ─────────────────────────────────────────────
#  日付
# ─────────────────────────────────────────────
def d(s):
    return date.fromisoformat(s[:10])


def shift_years(x, n):
    try:
        return x.replace(year=x.year + n)
    except ValueError:        # 2/29
        return x.replace(year=x.year + n, day=28)


def window(cand, today, lo=None, hi=None):
    """書類一覧を見る窓。今の有報の提出日（最古〜最新）の5年前 ±120日。EDINET の10年の線より後・昨日まで"""
    subs = sorted(v[1] for v in cand.values() if v and len(v) > 1 and v[1])
    if not subs:
        return None
    a = shift_years(d(subs[0]), -YEARS_BACK) - timedelta(days=MARGIN)
    b = shift_years(d(subs[-1]), -YEARS_BACK) + timedelta(days=MARGIN)
    floor = shift_years(today, -EDINET_YEARS) + timedelta(days=7)
    a = max(a, floor)
    b = min(b, today - timedelta(days=1))
    if lo:
        a = d(lo)
    if hi:
        b = d(hi)
    return (a, b) if a <= b else None


def days_of(win):
    a, b = win
    return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]


# ─────────────────────────────────────────────
#  書類一覧 → 銘柄ごとの有報の候補（窓の中の全部）
# ─────────────────────────────────────────────
def add_from_list(results, oldc, day):
    n = 0
    for r in results or []:
        if (r.get("ordinanceCode") != "010" or r.get("docTypeCode") != "120"
                or r.get("withdrawalStatus") != "0" or r.get("xbrlFlag") != "1"):
            continue
        c = Y.code4(r.get("secCode"))
        if not c:
            continue
        xs = oldc.setdefault(c, [])
        if any(x[0] == r["docID"] for x in xs):
            continue
        xs.append([r["docID"], (r.get("submitDateTime") or day)[:10], r.get("filerName") or "",
                   r.get("periodEnd") or ""])
        xs.sort(key=lambda x: (x[3], x[1]))
        n += 1
    return n


def scan_day(day, key, oldc):
    lst = json.loads(get(f"{API}/documents.json?date={day}&type=2", key))
    if str(lst.get("metadata", {}).get("status")) != "200":
        raise RuntimeError(f"書類一覧 {day}: {lst.get('metadata')}")
    return add_from_list(lst.get("results"), oldc, day)


def choose_old(new, cand_one, cands):
    """足す古い有報を1本選ぶ → [docID, 提出日, 社名, 決算期末] か None
    new: latest.json の1銘柄（無ければ None）／cand_one: eps/_state.json の cand の1銘柄
    目当て＝今の有報の一番古い期の始まりの前日で終わる期。それ以前で一番新しい有報。
    無ければ（上場して間もない等）今の有報より古い期末のうち一番古いもの（重なる期は新しい有報が勝つ）"""
    new_doc = (new or {}).get("doc") or (cand_one or [None])[0]
    new_pe = (new or {}).get("pe") or ((cand_one or [None] * 4)[3] if cand_one and len(cand_one) > 3 else "")
    fy = (new or {}).get("fy") or []
    if fy:
        target = d(fy[0]["s"]) - timedelta(days=1)
    elif new_pe:
        target = shift_years(d(new_pe), -YEARS_BACK)
    else:
        return None
    xs = [x for x in cands or [] if x[0] != new_doc and x[3] and (not new_pe or x[3] < new_pe)]
    le = [x for x in xs if d(x[3]) <= target + timedelta(days=20)]
    if le:
        return max(le, key=lambda x: (x[3], x[1]))
    return min(xs, key=lambda x: (x[3], x[1])) if xs else None


# ─────────────────────────────────────────────
#  XBRL の読み取り（期の値は edinet_yuho.parse_xbrl。ここでは単体の EPS・純利益・配当性向とタグの数だけ）
# ─────────────────────────────────────────────
def extras(xb):
    """→ ({期末日: {eps_s, ni_s, pay}}, Counter(主要な経営指標のうち edinet_yuho が知らない要素名))"""
    root = ET.fromstring(xb)
    ctx = {}
    for c in root.iter(XI + "context"):
        cid = c.get("id") or ""
        if not CTX.match(cid):
            continue
        en = c.find(".//" + XI + "endDate")
        if en is not None and en.text:
            ctx[cid] = en.text.strip()
    vals = {}      # (項目, 単体の文脈か, 期末日) -> 値
    tags = Counter()
    for el in root.iter():
        tag = el.tag
        if not isinstance(tag, str) or "}" not in tag:
            continue
        ns, name = tag[1:].split("}", 1)
        if not ns.endswith("/jpcrp_cor") or not name.endswith("SummaryOfBusinessResults"):
            continue
        base = name[: -len("SummaryOfBusinessResults")]
        if base not in Y._STD and base not in Y._SOLO_NI:
            tags[base] += 1
        cref = el.get("contextRef") or ""
        m = CTX.match(cref)
        if not m or cref not in ctx or el.get(Y.XSI_NIL) == "true" or not (el.text or "").strip():
            continue
        try:
            v = float(el.text.strip())
        except ValueError:
            continue
        solo = bool(m.group(3))
        f = {"BasicEarningsLossPerShare": "eps_s", "NetIncomeLoss": "ni_s", "ProfitLoss": "ni_s",
             "PayoutRatio": "pay"}.get(base)
        if f:
            vals.setdefault((f, solo, ctx[cref]), v)
    out = {}
    ends = sorted({k[2] for k in vals})
    solo_any = any(k[1] for k in vals)
    for e in ends:
        row = {}
        for f in ("eps_s", "ni_s", "pay"):
            # 提出会社（単体）の文脈の値。単体の文脈が1つも無い書類（単体だけの会社で印が無い）だけ印なしの値
            v = vals.get((f, True, e)) if solo_any else vals.get((f, False, e))
            if v is not None:
                row[f] = v
        if row:
            out[e] = row
    return out, tags


def fetch(doc_id, key):
    """→ (parse_xbrl の結果か None, extras, tags)"""
    raw = get(f"{API}/documents/{doc_id}?type=1", key)
    zf = zipfile.ZipFile(io.BytesIO(raw))
    pub = [n for n in zf.namelist() if n.startswith("XBRL/PublicDoc/")]
    xb = sorted([n for n in pub if n.endswith(".xbrl")], key=lambda n: ("jpcrp" not in n, n))
    if not xb or "jpcrp" not in xb[0]:
        return None, {}, Counter()
    lab = next((n for n in pub if n.endswith("_lab.xml")), None)
    pre = next((n for n in pub if n.endswith("_pre.xml")), None)
    body = zf.read(xb[0])
    p = Y.parse_xbrl(body, zf.read(lab) if lab else None, zf.read(pre) if pre else None)
    x, tags = extras(body)
    return p, x, tags


def trim(p):
    """parse_xbrl の結果 → 要る項目だけ（rev_l は期に書いてないときは有報の呼び名）"""
    fy = []
    for r in p["fy"]:
        fy.append({k: r[k] for k in KEEP if k in r and r[k] is not None})
    return {"std": p["std"], "cons": p["cons"], "rev_l": p.get("rev_l"), "fy": fy}


# ─────────────────────────────────────────────
#  株式分割の補正
# ─────────────────────────────────────────────
def shares(ni, eps):
    if ni is None or not eps:
        return None
    s = ni / eps
    return s if s > 0 else None


def decide(sh, sh_ref, r):
    """その期の株数 sh と有報の直近期の株数 sh_ref、その期末〜提出日の分割比 r
    → "same"（直してある）/ "raw"（当時の株数）/ None（決められない）"""
    if not sh or not sh_ref or r == 1.0:
        return None
    q = math.log(sh_ref / sh)
    a, b = abs(q), abs(q - math.log(r))
    if min(a, b) > 0.25 or abs(a - b) < abs(math.log(r)) / 3:
        return None
    return "same" if a < b else "raw"


def div_basis(div, xp, x_last, r, split_in, is_last):
    """配当を「有報の提出日の株数」に直す割り数 → 数か None（決められない）"""
    if r == 1.0 and not split_in:
        return 1.0
    if not xp:
        return None
    pay, eps_s = xp.get("pay"), xp.get("eps_s")
    if not pay or pay <= 0 or not eps_s or eps_s <= 0 or not div or div <= 0:
        return None
    if r == 1.0 or is_last:
        es_d = 1.0            # 単体の EPS はその有報の株数（期中・期末後の分割は期首に行ったとして計算する決まり）
    else:
        m = decide(shares(xp.get("ni_s"), eps_s), shares((x_last or {}).get("ni_s"), (x_last or {}).get("eps_s")), r)
        if m is None:
            return None
        es_d = 1.0 if m == "same" else r
    k = math.log(div / (pay * eps_s))
    tol = 0.05 if r == 1.0 else min(0.05, abs(math.log(r)) / 3)
    if abs(k) <= tol:
        return es_d                           # 配当は単体の EPS と同じ株数
    if r != 1.0 and es_d == 1.0 and abs(k - math.log(r)) <= tol:
        return r                              # EPS は直してあるが、配当は当時の額
    if r != 1.0 and es_d == r and abs(k + math.log(r)) <= tol:
        return 1.0                            # EPS は当時のままだが、配当は直してある
    return None


def adjust_filing(f, x, spl, today):
    """1本の有報の期 → eps_a・div_a・ng を足した期の並び（今の株数）"""
    fy = f.get("fy") or []
    if not fy:
        return []
    sub = f["sub"]
    after = after_ratio(spl, sub, today)                # この書類に入っていない分割 → 今の株数へ
    gap = after / prod_ratio(spl, sub, today)           # うち、提出日が権利落ち日〜基準日の間の分割
    last = fy[-1]
    sh_last = shares(last.get("ni"), last.get("eps"))
    x_last = (x or {}).get(last["e"])
    out = []
    for p in fy:
        q = {k: p[k] for k in KEEP if k in p and p[k] is not None}
        r = before_ratio(spl, p["e"], sub)              # その期の末日〜提出日に効力が出ていた分割
        is_last = p is last
        ng = []
        if q.get("eps") is not None:
            if is_last or (r == 1.0 and gap == 1.0):
                dv = 1.0
            elif r == 1.0:
                # この書類の中で株数がそろっている期だけ（456A の上場前の期は、記録に無い別の分割の前の株数で書いてある）
                dv = 1.0 if decide(shares(p.get("ni"), p["eps"]), sh_last, gap) == "same" else None
            else:
                m = decide(shares(p.get("ni"), p["eps"]), sh_last, r)
                dv = None if m is None else (1.0 if m == "same" else r)
            if dv is None:
                ng.append("eps")
            else:
                q["eps_a"] = round(q["eps"] / dv / after, 2)
        if q.get("div") is not None:
            split_in = prod_ratio(spl, (d(p["s"]) - timedelta(days=1)).isoformat(), p["e"]) != 1.0
            dv = div_basis(q["div"], (x or {}).get(p["e"]), x_last, r, split_in, is_last)
            if dv is None:
                ng.append("div")
            else:
                q["div_a"] = round(q["div"] / dv / after, 2)
        if ng:
            q["ng"] = ng
        out.append(q)
    return out


# ─────────────────────────────────────────────
#  まとめる
# ─────────────────────────────────────────────
def overlap(a, b):
    return a["s"] <= b["e"] and b["s"] <= a["e"]


def merge(new, olds, x_new, spl, today):
    """latest.json の1銘柄 new と、古い有報 olds（新しい順）→ y10.json の1銘柄"""
    filings = [(new, x_new or {})] + [(o, o.get("x") or {}) for o in sorted(olds or [], key=lambda o: o["sub"],
                                                                         reverse=True)]
    got = []
    for f, x in filings:
        for q in adjust_filing(f, x, spl, today):
            if any(overlap(q, z) for z in got):
                continue           # 重なる期は新しい有報の値
            q["doc"] = f["doc"]
            q["_rl"] = q.pop("rev_l", None) or f.get("rev_l")
            q["_cons"] = f.get("cons")
            got.append(q)
    got.sort(key=lambda q: q["e"])
    got = got[-MAX_FY:]
    top_rl = new.get("rev_l")
    prev = None
    fy = []
    for q in got:
        rl, cons = q.pop("_rl"), q.pop("_cons")
        row = {k: q[k] for k in ("s", "e", "std", "rev") if k in q}
        if q.get("rev") is not None and rl and rl != top_rl:
            row["rev_l"] = rl
        for k in ("op", "ord", "pbt", "ni", "eps", "div", "eps_a", "div_a", "doc"):
            if k in q:
                row[k] = q[k]
        n = (d(q["e"]) - d(q["s"])).days + 1
        if not FULL_DAYS[0] <= n <= FULL_DAYS[1]:
            row["mon"] = round(n / 30.4)
        if prev is not None and q.get("std") != prev:
            row["std_chg"] = True
        prev = q.get("std")
        if cons is not None and cons != new.get("cons"):
            row["cons"] = cons
        if q.get("ng"):
            row["ng"] = q["ng"]
        fy.append(row)
    o = {k: new[k] for k in ("doc", "sub", "name", "pe", "std", "cons", "rev_l") if k in new}
    used = [f for f, _ in filings[1:] if any(r.get("doc") == f["doc"] for r in fy)]
    if used:
        o["old_doc"] = used[0]["doc"]
        o["old_sub"] = used[0]["sub"]
    o["fy"] = fy
    return o


def needs_extra(new, spl):
    """今の有報に、分割をまたぐ（または期の途中に分割がある）配当の期があるか"""
    for p in new.get("fy") or []:
        if p.get("div") is None:
            continue
        if before_ratio(spl, p["e"], new["sub"]) != 1.0:
            return True
        if prod_ratio(spl, (d(p["s"]) - timedelta(days=1)).isoformat(), p["e"]) != 1.0:
            return True
    return False


def build(today, st, olds, extra, latest, cand):
    spl_all = load_splits()
    new_codes = latest.get("codes") or {}
    codes = {}
    for c, new in new_codes.items():
        if not new.get("fy"):
            continue
        codes[c] = merge(new, olds.get(c) or [], extra.get(new.get("doc")) or {}, spl_all.get(c, []), today)
    out = {
        "updated": datetime.now(JST).isoformat(timespec="seconds"),
        "source": "EDINET（金融庁）有価証券報告書の「主要な経営指標等の推移」（直近の有報＋5年ほど前の有報）",
        "note": ("直近の有価証券報告書の5期に、5年ほど前に出た有価証券報告書の5期を足して最大10期にした（期が重なれば新しい有報の値）。"
                 "値は書類のまま（金額は円）。取れなかった値は書いていない。営業利益は会社が主要な経営指標に載せたときだけ op。"
                 "IFRS・米国基準は経常利益の行が無いので税引前利益を pbt。div は1株当たり配当額（年間）。"
                 "eps・div は有報の記載のまま。eps_a・div_a は株式分割・併合を今の株数に直した値（決められない期は書かず ng に印）。"
                 "std_chg は前の期と会計基準が変わった期、mon は12か月でない期の月数。"
                 "出典：EDINET（https://disclosure2.edinet-fsa.go.jp/）を加工して作成"),
        "count": len(codes),
        "codes": codes,
    }
    Y.dump(out, OUT)
    summ = summarize(codes, st, olds, extra, new_codes, cand, today, spl_all)
    write_json(SUMMARY, summ)
    return summ


def summarize(codes, st, olds, extra, new_codes, cand, today, spl_all):
    by_n, by_old = Counter(), Counter()
    flags = Counter()
    cov = {"new": Counter(), "old": Counter()}
    nper = Counter()
    for c, o in codes.items():
        fy = o["fy"]
        full = [p for p in fy if "mon" not in p]
        by_n[len(fy)] += 1
        if fy:
            by_old[fy[0]["e"][:4]] += 1
        if len(full) >= 10:
            flags["full_10"] += 1
        if any(p.get("std_chg") for p in fy):
            flags["std_chg_codes"] += 1
        if any("mon" in p for p in fy):
            flags["mon_codes"] += 1
        if o.get("old_doc"):
            flags["with_old"] += 1
        for p in fy:
            side = "new" if p.get("doc") == o.get("doc") else "old"
            nper[side] += 1
            for k in ("rev", "op", "ord", "pbt", "ni", "eps", "div", "eps_a", "div_a"):
                if k in p:
                    cov[side][k] += 1
            for k in p.get("ng") or []:
                flags[f"ng_{k}_periods"] += 1
    win = window(cand, d(today))
    days = days_of(win) if win else []
    scanned = set(st.get("scanned") or [])
    bad = st.get("bad") or {}
    q_old, q_extra = queues(st, olds, extra, new_codes, cand, spl_all)
    lists_done = bool(days) and all(x in scanned for x in days)
    # 窓の書類一覧がそろうまでは数えない（null）。そろった後は「足せる古い有報が無い銘柄」（2021年より後の上場など）
    no_cand = (sum(1 for c, v in new_codes.items() if v.get("fy")
                   and not choose_old(v, cand.get(c), (st.get("oldc") or {}).get(c)))
               if lists_done else None)
    return {
        "updated": datetime.now(JST).isoformat(timespec="seconds"),
        "codes": len(codes),
        "periods_10_or_more": sum(v for k, v in by_n.items() if k >= 10),
        "full_year_10": flags["full_10"],
        "by_periods": {str(k): by_n[k] for k in sorted(by_n)},
        "by_oldest_year": {k: by_old[k] for k in sorted(by_old)},
        "with_old_filing": flags["with_old"],
        "std_change_codes": flags["std_chg_codes"],
        "not_12m_codes": flags["mon_codes"],
        "eps_a_undecided_periods": flags["ng_eps_periods"],
        "div_a_undecided_periods": flags["ng_div_periods"],
        "coverage": {side: {"periods": nper[side], **{k: round(cov[side][k] / nper[side], 3) for k in sorted(cov[side])}}
                     for side in ("new", "old") if nper[side]},
        "backfill": {
            "window": [win[0].isoformat(), win[1].isoformat()] if win else None,
            "list_days": len(days),
            "list_days_scanned": sum(1 for x in days if x in scanned),
            "old_to_read": len(q_old),
            "extra_to_read": len(q_extra),
            "no_old_filing_in_window": no_cand,
            "unreadable_docs": sum(1 for v in bad.values() if v == "none"),
            "failed_docs": sum(1 for v in bad.values() if str(v).startswith("fail")),
        },
        "unknown_tags_in_old": dict(Counter(st.get("tags") or {}).most_common(30)),
    }


# ─────────────────────────────────────────────
#  読む順番
# ─────────────────────────────────────────────
def skip_doc(bad, doc):
    v = bad.get(doc)
    if v == "none":
        return True
    if v and str(v).startswith("fail:"):
        return int(str(v)[5:]) >= MAX_FAIL
    return False


def queues(st, olds, extra, new_codes, cand, spl_all):
    oldc = st.get("oldc") or {}
    bad = st.get("bad") or {}
    q_old, q_extra = [], []
    for c, new in new_codes.items():
        if not new.get("fy"):
            continue
        pick = choose_old(new, cand.get(c), oldc.get(c))
        if pick and not skip_doc(bad, pick[0]) and not any(o["doc"] == pick[0] for o in olds.get(c) or []):
            q_old.append((c, pick))
        if new.get("doc") and new["doc"] not in extra and not skip_doc(bad, new["doc"]) \
                and needs_extra(new, spl_all.get(c, [])):
            q_extra.append((c, new["doc"]))
    q_old.sort(key=lambda t: (new_codes[t[0]].get("sub") or ""), reverse=True)
    return q_old, q_extra


def save_state(st, olds, extra):
    write_json(STATE, {"scanned": sorted(set(st.get("scanned") or [])), "oldc": dict(sorted((st.get("oldc") or {}).items())),
                       "bad": st.get("bad") or {}, "tags": st.get("tags") or {}})
    write_json(OLD, dict(sorted(olds.items())))
    write_json(EXTRA, extra)


def step_summary(s):
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if not p or not s:
        return
    b = s["backfill"]
    lines = ["### 有報の10期（y10_summary.json）", "",
             f"- 銘柄 {s['codes']}社／10期以上 {s['periods_10_or_more']}社（12か月の期だけで10期 {s['full_year_10']}社）",
             f"- 古い有報を足せた {s['with_old_filing']}社／窓に古い有報が無い "
             + (f"{b['no_old_filing_in_window']}社" if b['no_old_filing_in_window'] is not None else "（一覧がそろってから数える）"),
             f"- 書類一覧 {b['list_days_scanned']}/{b['list_days']}日／これから読む 古い有報 {b['old_to_read']}本・単体の値 {b['extra_to_read']}本",
             f"- 読めなかった書類 {b['unreadable_docs']}本・失敗 {b['failed_docs']}本",
             f"- 期の数: {s['by_periods']}"]
    with open(p, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


# ─────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lists", action="store_true", help="書類一覧（5年ほど前）を続きから見る")
    ap.add_argument("--read", action="store_true", help="古い有報を続きから読む（書類一覧が窓の全部そろってから）")
    ap.add_argument("--build", action="store_true", help="y10.json・y10_summary.json を作る（API を使わない）")
    ap.add_argument("--max-minutes", type=float, default=0, help="一覧と読み込みをこの分数で打ち切る")
    ap.add_argument("--code", action="append", help="この銘柄だけ読む（確認用）")
    ap.add_argument("--from", dest="lo", help="書類一覧の窓の始まり（既定は自動）")
    ap.add_argument("--to", dest="hi", help="書類一覧の窓の終わり（既定は自動）")
    args = ap.parse_args()
    t0 = time.time()
    today = datetime.now(JST).date()

    def over():
        return args.max_minutes and (time.time() - t0) / 60 > args.max_minutes

    cand = (load_json(CAND, {}) or {}).get("cand") or {}
    latest = load_json(LATEST, {}) or {}
    new_codes = latest.get("codes") or {}
    st = load_json(STATE, {}) or {}
    st.setdefault("scanned", [])
    st.setdefault("oldc", {})
    st.setdefault("bad", {})
    st.setdefault("tags", {})
    olds = load_json(OLD, {}) or {}
    extra = load_json(EXTRA, {}) or {}
    spl_all = load_splits()

    if args.lists or args.read:
        if not cand or not new_codes:
            log("::warning::docs/eps/_state.json の cand か docs/yuho/latest.json が空（edinet_eps.py・edinet_yuho.py が先）")
        else:
            key = api_key()
            win = window(cand, today, args.lo, args.hi)
            todo_days = [x for x in days_of(win) if x not in set(st["scanned"])] if win else []
            if args.lists and todo_days:
                todo_days.sort(reverse=True)            # 毎晩は新しく窓に入った日から
                scanned = set(st["scanned"])
                n_new = done = 0
                for x in todo_days:
                    if over():
                        log(f"  {args.max_minutes}分に達したので一覧を打ち切り（残り {len(todo_days) - done}日）")
                        break
                    try:
                        n_new += scan_day(x, key, st["oldc"])
                    except Exception as e:
                        log(f"  一覧 {x} 失敗: {e}")
                        done += 1
                        continue
                    scanned.add(x)
                    done += 1
                    st["scanned"] = sorted(scanned)
                    time.sleep(LIST_WAIT)
                    if done % 50 == 0:
                        save_state(st, olds, extra)
                save_state(st, olds, extra)
                todo_days = [x for x in days_of(win) if x not in scanned]
                log(f"書類一覧: 窓 {win[0]}〜{win[1]}・{done}日見た（有報 {n_new}件）／残り {len(todo_days)}日")

            if args.read:
                if todo_days and not args.code:
                    log(f"書類一覧が窓の全部そろっていない（残り {len(todo_days)}日）ので、古い有報はまだ読まない")
                else:
                    q_old, q_extra = queues(st, olds, extra, new_codes, cand, spl_all)
                    if args.code:
                        q_old = [t for t in q_old if t[0] in args.code]
                        q_extra = [t for t in q_extra if t[0] in args.code]
                    log(f"これから読む: 古い有報 {len(q_old)}本・今の有報の単体の値 {len(q_extra)}本")
                    tags = Counter(st["tags"])
                    got = none = fail = 0
                    for kind, (c, item) in [("old", t) for t in q_old] + [("extra", t) for t in q_extra]:
                        if over():
                            log(f"  {args.max_minutes}分に達したので読み込みを打ち切り")
                            break
                        doc = item[0] if kind == "old" else item
                        try:
                            p, x, tg = fetch(doc, key)
                        except Exception as e:
                            log(f"  {c} {doc} 失敗: {e}")
                            n = int(str(st["bad"].get(doc, "fail:0"))[5:] or 0) + 1
                            st["bad"][doc] = f"fail:{n}"
                            fail += 1
                            time.sleep(WAIT)
                            continue
                        time.sleep(WAIT)
                        st["bad"].pop(doc, None)
                        if kind == "extra":
                            extra[doc] = x
                        elif not p:
                            st["bad"][doc] = "none"
                            none += 1
                        else:
                            tags.update(tg)
                            _, sub, nm, pe = item
                            rec = {"doc": doc, "sub": sub, "name": nm, "pe": pe, **trim(p)}
                            if x:
                                rec["x"] = x
                            xs = [o for o in olds.get(c) or [] if o["doc"] != doc] + [rec]
                            olds[c] = sorted(xs, key=lambda o: o["sub"], reverse=True)[:OLD_PER_CODE]
                        got += 1
                        if got % 50 == 0:
                            st["tags"] = dict(tags)
                            save_state(st, olds, extra)
                    st["tags"] = dict(tags)
                    # 今の有報が新しくなって使わなくなった extra は捨てる
                    live = {v.get("doc") for v in new_codes.values()}
                    for k in [k for k in extra if k not in live]:
                        extra.pop(k)
                    save_state(st, olds, extra)
                    log(f"読んだ {got}本（数字なし {none}・失敗 {fail}）")

    if args.build:
        if not new_codes:
            log("::warning::docs/yuho/latest.json が空なので y10.json は作らない")
            return
        s = build(today.isoformat(), st, olds, extra, latest, cand)
        log(f"y10.json: {s['codes']}社／10期以上 {s['periods_10_or_more']}社／古い有報あり {s['with_old_filing']}社"
            f"／期の数 {s['by_periods']}／所要 {time.time() - t0:.0f}秒")
        step_summary(s)


if __name__ == "__main__":
    main()
