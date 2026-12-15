# -*- coding: utf-8 -*-
"""上場廃止の予定を毎営業日に取り直す → docs/delisted.json（jukyu_events.py と同じファイル・同じキー）

■ なぜ（2026-12-05）
  サイトに「上場廃止の予定一覧」（kaburadar.jp/delist.html）を出す。delisted.json は jukyu_events.py が
  週1回（土曜）しか更新しないため、月曜に整理銘柄に指定された会社が最長6日載らない。予定の一覧としては遅い。
  この小さなスクリプトだけを平日に回す（jukyu_events.py の週1回の集計はそのまま）。

■ やること（最小）
  1) JPX「上場廃止銘柄一覧」を読む（パーサーは jukyu_events.jpx_delisted_page をそのまま使う）。
     廃止日・理由・status（scheduled/delisted）・廃止日を過ぎた行の最終終値は jukyu_events.update_delisted と同じ書き方。
  2) JPX「監理・整理銘柄一覧」の指定履歴（01.html）から「上場廃止の決定・整理銘柄指定」の日付を読み、seiri_d に入れる。
  3) seiri_d がある行だけ last_trade_d（最終売買日）を入れる。
     規則の出どころ: JPX の通知「上場廃止等の決定について」は整理銘柄の指定期間を「◯日から（上場廃止日の前日）まで」と書き
     （2026-12-05 に整理銘柄12社の通知 PDF で全件確認）、JPX 用語集「整理銘柄」は指定期間中に整理売買ができると書く。
     → 最終売買日＝上場廃止日の前の営業日。整理銘柄に指定されないまま廃止になる場合があるので（同じ用語集）、
       seiri_d が無い行には入れない。
  4) 廃止日・理由が前回と変わった行は changes に残す（例: さいか屋 2026-11-27 の「上場廃止理由及び上場廃止日の変更」）。

  上場一覧（月次）から消えた銘柄の検出・jpx_listed_codes.json は jukyu_events.py（週1回）に任せて触らない。
  jukyu_events.py は既存の item を setdefault→update で書き直すので、ここで足したキー（seiri_d など）は残る。

■ 壊れ方の守り（shinmei_fetch.py の「成功のまま止まっていた」事故の教訓）
  見出しが「上場廃止日・銘柄名・コード・市場区分・上場廃止理由」でない／行が30未満／整理銘柄の表が読めない
  → 何も書かずに終了コード1で止める。

使い方: python -X utf8 delist_daily.py            # 本番（docs/delisted.json を書く）
        python -X utf8 delist_daily.py --dry-run  # 書かずに差分だけ表示
"""
import html as _html
import json
import re
import sys
from datetime import date, datetime, timedelta

from jp_bizday import is_bizday
import jukyu_events as J

SEIRI_HIST = "https://www.jpx.co.jp/listing/market-alerts/supervision/01.html"
HEAD = ["上場廃止日", "銘柄名", "コード", "市場区分", "上場廃止理由"]
MIN_ROWS = 30          # JPX の一覧は約1年分（2026-12-05 は151行）。これを下回ったら壊れたとみなす


def prev_bizday(iso):
    d = date.fromisoformat(iso)
    for _ in range(30):
        d -= timedelta(days=1)
        if is_bizday(d):
            return d.isoformat()
    raise ValueError(f"{iso} の前営業日が30日以内に見つからない")


def check_delisted_head():
    s = J.http(J.JPX_DELISTED).decode("utf-8", "replace")
    ths = [_html.unescape(re.sub(r"<[^>]+>", "", t)).strip() for t in re.findall(r"<th[^>]*>(.*?)</th>", s, re.S)]
    if ths[:5] != HEAD:
        raise SystemExit(f"JPX 上場廃止銘柄一覧の見出しが変わった: {ths[:6]}")


def seiri_dates():
    """指定履歴（01.html）→ {code: 整理銘柄の指定日}（同じ銘柄が何度か載っていたら新しい方）"""
    s = J.http(SEIRI_HIST).decode("utf-8", "replace")
    out, n = {}, 0
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", s, re.S):
        c = [_html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(c) < 6 or not re.match(r"\d{4}/\d{2}/\d{2}$", c[0]):
            continue
        n += 1
        if "整理銘柄指定" not in " ".join(c[4:]):
            continue
        d = c[0].replace("/", "-")
        if d > out.get(c[2], ""):
            out[c[2]] = d
    if n < 10:
        raise SystemExit(f"JPX 監理・整理銘柄の指定履歴が読めない（行 {n}）")
    return out


def main():
    dry = "--dry-run" in sys.argv
    now = datetime.now(J.JST)
    today = now.date().isoformat()
    check_delisted_head()
    page = J.jpx_delisted_page()
    if len(page) < MIN_ROWS:
        raise SystemExit(f"JPX 上場廃止銘柄一覧の行が少なすぎる（{len(page)}行）。書き込まない")
    seiri = seiri_dates()
    cur = J.jload(J.DELISTED, {}) or {}
    items = cur.get("items", {})
    prices = J.jload(J.DOCS / "prices.json", {}) or {}
    log = []
    for r in page:
        it = items.setdefault(r["code"], {"code": r["code"], "n": r["n"], "m": r["m"]})
        old = (it.get("d"), it.get("reason"))
        if old[0] and old != (r["d"], r["reason"]):
            it.setdefault("changes", []).append({"on": today, "d": old[0], "reason": old[1]})
            log.append(f"変更 {r['code']} {r['n']}: {old[0]}→{r['d']} / {old[1]}→{r['reason']}")
        elif not old[0]:
            log.append(f"新規 {r['code']} {r['n']} {r['d']} {r['reason']}")
        it.update({"d": r["d"], "reason": r["reason"], "source": "JPX 上場廃止銘柄一覧",
                   "status": "delisted" if r["d"] <= today else "scheduled"})
        sd = seiri.get(r["code"])
        # 指定日は廃止日より前で、400日以内のものだけ（コードの使い回し・古い指定を拾わない）
        if sd and sd <= r["d"] and (date.fromisoformat(r["d"]) - date.fromisoformat(sd)).days <= 400:
            it["seiri_d"] = sd
            it["last_trade_d"] = prev_bizday(r["d"])
        if it["status"] == "delisted" and it.get("last_close") is None:
            p = (prices.get("items") or {}).get(r["code"]) or {}
            if p.get("p") is not None:
                it["last_close"] = p["p"]
                it["last_close_date"] = prices.get("trade_date")
    out = {"updated": now.isoformat(timespec="seconds"),
           "note": cur.get("note") or ("今日から先の上場廃止を取りこぼさないための記録。廃止後の集計は最終終値で打ち切る。"),
           "items": dict(sorted(items.items()))}
    n_s = sum(1 for x in items.values() if x.get("status") == "scheduled")
    n_seiri = sum(1 for x in items.values() if x.get("status") == "scheduled" and x.get("seiri_d"))
    print(f"上場廃止: JPX {len(page)}行・予定 {n_s}件（うち整理銘柄の指定日あり {n_seiri}）・整理銘柄の指定履歴 {len(seiri)}社", file=sys.stderr)
    for x in log[:50]:
        print("  " + x, file=sys.stderr)
    if dry:
        print("（--dry-run なので書き込まない）", file=sys.stderr)
        return
    J.DELISTED.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
