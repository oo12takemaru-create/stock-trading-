# -*- coding: utf-8 -*-
"""AI朝刊・地合い判定の成績表 → docs/ai_record.json（株レーダー kaburadar.jp）

「予想の成績を機械採点で公開しているサイトは他にない」を実現する。

■ 採点ルール（AIは採点に一切関与しない。すべて機械照合）
  ・AI朝刊のスタンス（attack/neutral/defense）は朝6:30＝寄り付き前に書かれる
    → その日の日経平均の騰落率（当日終値÷前営業日終値）と照合する
  ・地合い判定（BULLISH等）は日中〜引けにかけて更新される
    → 先読みを避けるため「翌営業日」の騰落率と照合する
  ・方向一致: attack/BULLISH→上昇なら一致、defense/BEARISH→下落なら一致。
    neutral/NEUTRALは方向を持たないので一致率の分母に入れない（平均騰落率のみ示す）

■ スタンスの復元
  公開JSONは直近7日しか持たないが、gitのコミット履歴に全バージョンが残っている。
  git log → git show で ai_analysis.json の全日付ぶんを復元する（このスクリプトは
  リポジトリ内・full checkout で動かす前提）。

■ サンプルが少ないうちは「蓄積中」と明示する
  10日やそこらの平均に意味はない。件数を必ず出し、30日未満は参考値と表示させる。
"""
import json
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

JST = timezone(timedelta(hours=9))
HERE = Path(__file__).parent
OUT = HERE / "docs" / "ai_record.json"
AI_PATH = "docs/ai_analysis.json"
# 日経平均の日足を取り始める日。AI朝刊の公開（2026-08-03）・地合い判定の記録（2026-08-02）より前
PRICE_FROM = "2026-07-01"


def git(*args):
    r = subprocess.run(["git"] + list(args), capture_output=True, cwd=HERE)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:300])
    return r.stdout.decode("utf-8", "replace")


def collect_ai_stances():
    """日付→スタンス。git履歴の全バージョン＋現行ファイルのhistoryから復元"""
    stances = {}

    def eat(doc):
        for entry in [doc.get("latest")] + list(doc.get("history") or []):
            if entry and entry.get("date") and entry.get("stance"):
                stances.setdefault(entry["date"], {
                    "stance": entry["stance"],
                    # 機械単独の判定。2026-09-05に記録を始めたので、それ以前の日には無い
                    "machine": entry.get("machine_stance"),
                    "headline": entry.get("headline", "")[:60],
                    # 2026-12-09〜 アーサーの今日の予想・今週の予想（無い日は None）
                    "call": entry.get("today_call") if isinstance(entry.get("today_call"), dict) else None,
                    "wq": entry.get("week_question") if isinstance(entry.get("week_question"), dict) else None,
                })

    try:
        eat(json.loads((HERE / AI_PATH).read_text(encoding="utf-8")))
    except Exception as e:
        print(f"現行ai_analysis.json読めず: {e}", file=sys.stderr)

    try:
        hashes = git("log", "--format=%H", "--", AI_PATH).split()
    except Exception as e:
        print(f"git log失敗: {e}", file=sys.stderr)
        hashes = []
    for h in hashes:
        try:
            eat(json.loads(git("show", f"{h}:{AI_PATH}")))
        except Exception:
            continue
    return stances


def open_days(by_date):
    """日付をキーに持つ辞書から、東証の休場日を落とす"""
    from kyujo import is_closed
    return {d: v for d, v in by_date.items() if not is_closed(d)}


def n225_prices():
    """日付 → {Close, Open}。始値が要るのは資産曲線のため（下の build_curve のコメント参照）

    ★2026-11-17★ 終値は yf_latest.fill_latest を通す。夜中〜早朝（GitHub の schedule が遅れて走る時刻）は
    Yahoo の最新日の終値が空欄で返ることがあり、空欄の足を捨てていたので**前営業日の採点の行が落ちていた**
    （11/16 19:01 の版にあった 11/16 の行が、11/17 03:57 の版で消え、11/17 の朝刊のスコアボードが
    「前日=11/13・4連敗」になった）。始値が空欄の日は終値だけ持つ（資産曲線ではその日を飛ばす）"""
    import yfinance as yf
    from jp_close import cut
    import pandas as pd
    from yf_latest import fill_latest
    # ★2026-12-07★ 期間は「公開を始めた日の前」から。以前は period="6mo" で、2027年2月ごろから
    # 古い日の騰落が取れなくなり、採点の日数が減る（shrink_reason で書き込みが止まる）ところだった
    df = cut(yf.download("^N225", start=PRICE_FROM, progress=False,
                     auto_adjust=False, threads=False))
    out = {}
    for i, v in fill_latest("^N225", df["Close"]).items():
        out[i.strftime("%Y-%m-%d")] = {"Close": float(v)}
    d = df["Open"]
    if isinstance(d, pd.DataFrame):
        d = d.iloc[:, 0]
    for i, v in d.dropna().items():
        k = pd.Timestamp(i).strftime("%Y-%m-%d")
        if k in out:
            out[k]["Open"] = float(v)
    return out


def n225_closes_from(prices):
    return {k: v["Close"] for k, v in prices.items()}


# スタンス → その日どれだけ持つか。攻め=全部、中立=半分、守り=現金
EXPOSURE = {"attack": 1.0, "lean_attack": 0.75, "neutral": 0.5,
            "lean_defense": 0.25, "defense": 0.0}


def build_curve(stances, prices):
    """スタンスに従った場合の資産曲線。

    ■ なぜ「寄り→引け」なのか
      スタンスは寄り付き前に公開される。だから実際に取れるのは寄り付き以降だけで、
      前日終値→当日始値の窓（オーバーナイトのギャップ）は取りようがない。
      成績表の○×は終値→終値で見ているが、資産曲線でそれを使うと
      「取れなかった値動き」を成績に含めることになるので、ここは寄り→引けで計算する。

    ■ 比較相手も同じ土俵にそろえる
      日経側も「毎日寄りに買って引けに売る」で計算する。買って持ちっぱなしの
      日経と比べると、除いたギャップの分だけ不公平になるため。

    ■ 売買コスト・スリッページは含めていない（ページにも明記する）
    """
    ai, base, rows = 100.0, 100.0, []
    for d in sorted(stances):
        px = prices.get(d)
        if not px or "Open" not in px:
            continue
        intraday = px["Close"] / px["Open"] - 1
        ex = EXPOSURE.get(stances[d]["stance"])
        if ex is None:
            continue
        ai *= 1 + ex * intraday
        base *= 1 + intraday
        rows.append({"d": d, "ai": round(ai, 2), "n225": round(base, 2),
                     "ex": ex, "id": round(intraday * 100, 2)})
    return rows


def build_returns(closes):
    """日付→(当日リターン%, 翌営業日リターン%)"""
    days = sorted(closes)
    same, nxt = {}, {}
    for i in range(1, len(days)):
        same[days[i]] = (closes[days[i]] / closes[days[i - 1]] - 1) * 100
    for i in range(len(days) - 1):
        nxt[days[i]] = (closes[days[i + 1]] / closes[days[i]] - 1) * 100
    return same, nxt


def aggregate(rows, up_keys, down_keys):
    """スタンス別の 件数・平均リターン・方向一致率"""
    out = {}
    for r in rows:
        s = r["s"]
        g = out.setdefault(s, {"n": 0, "sum": 0.0, "hit": 0, "judged": 0})
        g["n"] += 1
        g["sum"] += r["ret"]
        if s in up_keys or s in down_keys:
            g["judged"] += 1
            if (s in up_keys and r["ret"] > 0) or (s in down_keys and r["ret"] < 0):
                g["hit"] += 1
    for s, g in out.items():
        g["avg"] = round(g["sum"] / g["n"], 3) if g["n"] else None
        g["win"] = round(g["hit"] / g["judged"] * 100, 1) if g["judged"] else None
        del g["sum"]
    return out


def call_hit(side, ret):
    """アーサーの今日の予想・先物の向きの採点（構えと同じ物差し・騰落0は外れ）"""
    if ret is None or side not in ("up", "down"):
        return None
    return ret > 0 if side == "up" else ret < 0


def build_calls(stances, same):
    """アーサーの今日の予想の成績。基準＝先物の向きにそのまま乗った場合（同じ日だけで比べる）。
    構え（stance）の成績とは別に数える（2026-12-09〜）"""
    rows = []
    for d in sorted(stances):
        c = stances[d].get("call")
        if not c or c.get("side") not in ("up", "down") or d not in same:
            continue
        rows.append({"d": d, "a": c["side"], "f": c.get("fut_side"), "s": stances[d]["stance"],
                     "vs": bool(c.get("vs_stance")), "vf": bool(c.get("vs_futures")), "fst": bool(c.get("fut_stale")),
                     "line": c.get("line"), "ret": round(same[d], 2)})

    def wl(rs, key):
        hs = [call_hit(r.get(key), r["ret"]) for r in rs]
        w, l_ = sum(1 for h in hs if h is True), sum(1 for h in hs if h is False)
        return {"win": w, "lose": l_, "rate": round(w / (w + l_) * 100, 1) if w + l_ else None}
    vf = [r for r in rows if r["vf"]]
    return {"n": len(rows), "arthur": wl(rows, "a"), "futures": wl(rows, "f"),
            "against_futures": {"n": len(vf), **wl(vf, "a")},
            "against_stance": {"n": sum(1 for r in rows if r["vs"]), **wl([r for r in rows if r["vs"]], "a")},
            "rows": rows}


def build_week_calls(stances, closes):
    """アーサーの今週の予想（週の最初の号の week_question に side があるもの）を、その週の最後の営業日の終値で採点"""
    try:
        import ai_morning_extra as X
        from datetime import date
    except Exception as e:
        print(f"今週の予想を採点できず: {e}", file=sys.stderr)
        return {"n": 0, "rows": []}
    series = sorted(closes.items())
    rows = []
    seen = set()
    for d in sorted(stances):
        wq = stances[d].get("wq")
        if not wq or wq.get("side") not in ("yes", "no"):
            continue
        first, last = X.week_days(date.fromisoformat(d))
        if not last or first.isoformat() in seen:
            continue
        seen.add(first.isoformat())
        ser = [x for x in series if x[0] <= last.isoformat()]
        j = X.judge(wq, ser) if ser and ser[-1][0] == last.isoformat() else None
        r = {"set_on": d, "q": wq.get("q", ""), "id": wq.get("id"), "side": wq["side"],
             "judge_on": last.isoformat()}
        if j:
            r.update({"close": j["close"], "level": j["level"], "hit": j["hit"],
                      "a_hit": j["hit"] == (wq["side"] == "yes")})
        rows.append(r)
    done = [r for r in rows if "a_hit" in r]
    w = sum(1 for r in done if r["a_hit"])
    return {"n": len(done), "win": w, "lose": len(done) - w, "rows": rows}


def _last(part):
    rows = (part or {}).get("rows") or []
    return (rows[-1].get("d") or "") if rows else ""


def shrink_reason(old, new):
    """前の版より採点が減る・最新の採点済みの日が古くなるなら、その理由（書かない）。問題なければ None。
    Yahoo の取りこぼしで正しい版を古い版で上書きしないための守り（採点のしかたは変えない）"""
    if not isinstance(old, dict):
        return None
    for key, name in (("ai", "AI朝刊"), ("regime", "地合い判定")):
        o, n = old.get(key) or {}, new.get(key) or {}
        if int(n.get("n") or 0) < int(o.get("n") or 0):
            return f"{name}の採点が {o.get('n')}日 → {n.get('n')}日 に減る"
        if _last(n) < _last(o):
            return f"{name}の最新の採点済みの日が {_last(o)} → {_last(n)} に古くなる"
    return None


def main():
    prices = n225_prices()
    closes = n225_closes_from(prices)
    same, nxt = build_returns(closes)

    # ── AI朝刊（当日リターンで採点）──
    # 休場日の号は採点しない（2026-12-31〜）。Yahoo が休場日の行を返しても成績に入らないようにここで落とす
    stances = open_days(collect_ai_stances())
    ai_rows = []
    for d in sorted(stances):
        if d in same:
            ai_rows.append({"d": d, "s": stances[d]["stance"],
                            "h": stances[d]["headline"], "ret": round(same[d], 2)})
    UP = {"attack", "lean_attack"}
    DN = {"defense", "lean_defense"}
    ai_stats = aggregate(ai_rows, up_keys=UP, down_keys=DN)

    # ── 二重採点: 機械単独 vs AI修正後 ──
    # AIを挟む意味があるのかを数字で見るため。両方が揃っている日だけを対象にする
    dual_rows = []
    for d in sorted(stances):
        m = stances[d].get("machine")
        if m and d in same:
            dual_rows.append({"d": d, "m": m, "a": stances[d]["stance"],
                              "ret": round(same[d], 2)})
    dual = {
        "n": len(dual_rows),
        "since": dual_rows[0]["d"] if dual_rows else None,
        "changed": sum(1 for r in dual_rows if r["m"] != r["a"]),
        "machine": aggregate([{"s": r["m"], "ret": r["ret"]} for r in dual_rows], UP, DN),
        "ai": aggregate([{"s": r["a"], "ret": r["ret"]} for r in dual_rows], UP, DN),
        "rows": dual_rows,   # 全部の日（2026-12-07〜。以前は直近40日）
    }

    curve = build_curve(stances, prices)

    # ── 地合い判定（翌営業日リターンで採点。当日だと先読みになるため）──
    reg_rows = []
    try:
        # 採点するのは当時サイトに出した判定。2026-10-24 に radar_history.json の過去分を
        # 新ルールの再計算に差し替えたので、当時の判定は published_v1 から読む（radar_published.py）
        from radar_published import published_items
        items = published_items(HERE / "docs")
        for it in items:
            d = it.get("d")
            if d and it.get("regime") and d in nxt:
                reg_rows.append({"d": d, "s": it["regime"], "ret": round(nxt[d], 2)})
    except Exception as e:
        print(f"radar_history読めず: {e}", file=sys.stderr)
    reg_stats = aggregate(reg_rows, up_keys={"BULLISH"}, down_keys={"BEARISH", "PANIC"})

    data = {
        "updated": datetime.now(JST).isoformat(timespec="seconds"),
        "method": {
            "ai": "AI朝刊は寄り付き前（6:30）に公開されるため、その日の日経平均の騰落率（終値÷前営業日終値）と機械照合。採点にAIは関与しません。",
            "regime": "地合い判定は日中に更新されるため、先読みを避けて翌営業日の騰落率と照合。",
            "win": "方向一致率＝強気寄り（attack/lean_attack/BULLISH）の日に上昇、守り寄り（defense/lean_defense/BEARISH/PANIC）の日に下落した割合。中立は方向を持たないため一致率の対象外。",
            "min_n": 30,
        },
        # ★2026-12-07★ rows は全部の日（公開を始めた日から）。以前は直近40日に切っていたので、
        # サイトの台帳から古い日と外れた日が消えていた。verify.py の比べっこは直近40日のまま（verify 側で切る）
        "ai": {"n": len(ai_rows), "stats": ai_stats, "rows": ai_rows},
        "regime": {"n": len(reg_rows), "stats": reg_stats, "rows": reg_rows},
        "dual": dual,
        # 2026-12-09〜 アーサーの今日の予想（構えとは別の成績）と基準（先物の向きに乗った場合）・今週の予想
        "call": build_calls(stances, same),
        "week_call": build_week_calls(stances, closes),
        "curve": {
            "exposure": EXPOSURE,
            "note": ("スタンスは寄り付き前に出るので、実際に取れるのは寄り→引けだけです。"
                     "前日終値→当日始値のギャップは取りようがないため、資産曲線からは除いています。"
                     "比較する日経も同じ「毎日寄りに買って引けに売る」で計算しています。"
                     "売買コスト・スリッページ・税は含んでいません。"),
            "rows": curve,
        },
    }
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:
        old = None
    why = shrink_reason(old, data)
    if why and "--force" not in sys.argv:
        print(f"::warning::ai_record.json を書かない（前の版を残す）: {why}。"
              f"Yahoo の最新日の取りこぼしの可能性。正しいと分かっているなら --force で書く", file=sys.stderr)
        return
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"OK ai_record.json: AI {len(ai_rows)}日 / 地合い {len(reg_rows)}日 / "
          f"二重採点 {dual['n']}日（うちAIが変更 {dual['changed']}日）/ 曲線 {len(curve)}点")
    if curve:
        print(f"  資産曲線: スタンス追随 {curve[-1]['ai']} vs 日経(日中) {curve[-1]['n225']}（開始=100）")
    for name, st in (("AI", ai_stats), ("地合い", reg_stats)):
        for s, g in sorted(st.items()):
            print(f"  {name} {s:8s} n={g['n']:>3} 平均{g['avg']:+.2f}% 一致率{g['win'] if g['win'] is not None else '—'}")


if __name__ == "__main__":
    main()
