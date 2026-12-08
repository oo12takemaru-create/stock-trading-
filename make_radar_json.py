"""signal.json から株レーダー(kaburadar.jp)公開用の docs/radar.json を生成する。

- 銘柄名・個別シグナルの中身は含めない(投資助言リスク回避のため件数のみ)
- 使い方: python make_radar_json.py signal.json docs/radar.json
"""
import json
import sys
from datetime import datetime, timezone, timedelta

from stale_guard import keep_newest

# 温度計の判定ルールの印（2026-10-24 検証エンジンと同じに統一・PR #716）。
# ルールを変えたらここを変え、radar_history.json の過去分の扱いを決める（消さずに _published_vN で残す）。
RULE = "bt-2026-10-24"


def main() -> None:
    src, dst = sys.argv[1], sys.argv[2]
    with open(src, encoding="utf-8") as f:
        d = json.load(f)

    jst = timezone(timedelta(hours=9))

    def _num(v):
        try:
            return round(float(v), 2)
        except (TypeError, ValueError):
            return None

    out = {
        "updated": datetime.now(jst).isoformat(timespec="seconds"),
        "scanner_timestamp": d.get("timestamp"),
        "regime": d.get("regime"),          # BULLISH / NEUTRAL / BEARISH / PANIC
        "is_halt": bool(d.get("is_halt")),
        # 理由の文(下落率・VIX の境界の数値を含む)は公開しない(2026-12-05 本人指示)。
        #   HALT 中かどうかだけを決まった文で出す。scanner_free.HALT_REASON_TEXT と同じ文。
        "halt_reason": "相場環境の悪化" if d.get("is_halt") else "",
        "vix": _num(d.get("vix")),
        "n225": _num(d.get("n225")),
        "signal_count": len(d.get("signals") or []),
        "rule": RULE,
    }

    # スキャナーが走らなかった日に古い signal.json を読み、2週間前の地合いを
    # publish したことがある。既に出ているものより古ければ書かない（stale_guard 参照）。
    if not keep_newest(dst, out, "scanner_timestamp", "地合い", indent=1):
        return
    print(f"radar.json 生成: {out}")

    # ★地合い履歴の蓄積(docs/radar_history.json・1日1エントリ=その日の最後の実行で上書き)
    try:
        hist_path = "docs/radar_history.json"
        try:
            with open(hist_path, encoding="utf-8") as f:
                hist = json.load(f)
        except Exception:
            hist = {"items": []}
        today = out["updated"][:10]
        entry = {"d": today, "regime": out["regime"], "vix": out["vix"],
                 "n225": out["n225"], "sig": out["signal_count"],
                 "halt": out["is_halt"], "rule": RULE}
        items = [x for x in hist.get("items", []) if x.get("d") != today]
        items.append(entry)
        # ★2026-12-07★ 400日の上限を外した（出した判定は消さない）。1日1行・1年で約2.5万字
        items = sorted(items, key=lambda x: x["d"])
        with open(hist_path, "w", encoding="utf-8") as f:
            # items 以外の欄（rule・rule_note など、差し替えの記録）はそのまま残す
            json.dump({**{k: v for k, v in hist.items() if k != "items"}, "items": items},
                      f, ensure_ascii=False, separators=(",", ":"))
        print(f"radar_history.json 更新: {len(items)}日分")
    except Exception as e:
        print(f"履歴更新スキップ: {e}")


if __name__ == "__main__":
    main()
