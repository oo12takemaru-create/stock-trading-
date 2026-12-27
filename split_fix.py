# -*- coding: utf-8 -*-
"""株式分割の「権利落ち後20日」の訂正（2026-12-26 作成）

■ 何を直すか（材料は data/corrections/20261226c_split_post20.json。前の値も全部そこに残る）
  権利落ち日に配当の権利落ちも重なった分割で、取り込んだ時点の Yahoo は配当の額を分割後の株数に直していなかった。
  Adj Close（分割・配当調整済み）が権利落ちの前だけ下がりすぎ、権利落ち後20日の騰落（post20・post20x）が
  実際より大きくなっていた。Yahoo の側はその後に直ったが、窓がそろった控えは取り直さないので古い値が残っていた。
  42件の内訳: 2026-09-29 権利落ちの40件、同じ原因の 2983（2026-01-29）、窓の途中の配当の額が後で変わった 2814（2026-09-14）。
  取引時間中の株価が混ざった件（fix_intraday.py・fix_after.py）とは別の原因。

■ 動き方
  split_score.py が控え（docs/splits_hist/_returns.json）を書く直前に呼ぶ。まとめ（split_stats.json）は訂正後の控えから作られる。
  値は「前の値と一致するときだけ」入れ替える。何度動かしても同じ。
  直した日は docs/splits_hist/_fix_post20.json に1回だけ書く（サイトの「訂正の記録」が読む）。
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
JST = timezone(timedelta(hours=9))
SRC = HERE / "data" / "corrections" / "20261226c_split_post20.json"
KEYS = ("post20", "post20x")


def apply(cache, mark, src=SRC, now=None):
    """cache をその場で直し、(直した, 済み, 触らない) の件数を返す。残りが無ければ mark に日時を1回だけ書く"""
    if not Path(src).exists():
        return 0, 0, 0
    doc = json.loads(Path(src).read_text(encoding="utf-8"))
    hit = same = left = 0
    for key, old, new in doc["items"]:
        r = cache.get(key) or {}
        cur = [r.get(k) for k in KEYS]
        if cur == old:
            r.update(zip(KEYS, new))
            hit += 1
        elif cur == new:
            same += 1
        else:
            left += 1          # 計算し直したあとなど。触らない
    mark = Path(mark)
    if hit + same and not mark.exists():
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(json.dumps({"id": doc["id"], "at": (now or datetime.now(JST)).isoformat(timespec="seconds")}),
                        encoding="utf-8")
    return hit, same, left
