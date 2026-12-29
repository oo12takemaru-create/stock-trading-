# -*- coding: utf-8 -*-
"""
merge_signals_log.py ― signals_log.csv の「行を絶対に失わない」和集合マージ

GitHub Actions のコミット競合対策(2026-07-13)。
リモート最新の signals_log.csv に、自分のスキャンで追記した行のうち
リモートに無いものだけを追記する(リモートの行は一切消さない)。

使い方:
  python merge_signals_log.py <自分の版(退避コピー)> <マージ先(リモート最新)>

公開側(stock-trading-)と非公開側(stock-trading-private の全列ログ)の両方で使う。

★列の形式が違うとき(2026-12-05・公開列への切り替え)★
  公開側は signal_logger.PUBLIC_FIELDS の列だけになった。切り替えの前後で
  自分の版とリモートの列がずれることがある(片方だけ旧形式=全列)。
  そのときは**公開列のほうに寄せる**: 両方を公開列に写してから和集合を取る。
  全列の行が公開側へ戻ることはない。
  列が同じときは、従来どおり行の文字列で和集合を取る(非公開側は常にこちら)。
  マージ先が無いとき(非公開側の初回)は自分の版をそのまま置く。
"""
import csv
import io
import os
import sys

from signal_logger import PUBLIC_FIELDS


def _read(path):
    """(見出しのリスト, 本文の行のリスト)。無い・空なら (None, [])"""
    if not os.path.exists(path):
        return None, []
    with open(path, encoding="utf-8-sig") as f:
        lines = f.read().splitlines()
    lines = [l for l in lines if l.strip()]
    if not lines:
        return None, []
    header = next(csv.reader([lines[0]]))
    return header, lines


def _project(lines, fields):
    """CSV の行(見出し込み)を fields の列だけの行文字列に写す(見出しは除く)"""
    out = []
    for row in csv.DictReader(io.StringIO("\n".join(lines) + "\n")):
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        w.writerow({k: row.get(k, "") or "" for k in fields})
        out.append(buf.getvalue().rstrip("\n"))
    return out


def merge(ours_path, target_path):
    h_t, remote = _read(target_path)
    h_o, ours = _read(ours_path)

    if h_t is None and h_o is None:
        print("[merge] どちらも空です。何もしません")
        return
    if h_t is None:
        merged, added = ours, len(ours) - 1
        n_remote = 0
    elif h_o is None or h_o == h_t:
        # 従来どおり: 行の文字列で和集合(リモートの行は消さない)
        seen = set(remote)
        extra = [l for l in (ours if h_o else []) if l.strip() and l not in seen]
        merged, added, n_remote = remote + extra, len(extra), len(remote)
    else:
        # 列がずれている: 公開列が片方にでもあれば公開列に寄せる。
        # (どちらも公開列でない場合はリモートの列に寄せる)
        fields = PUBLIC_FIELDS if PUBLIC_FIELDS in (h_t, h_o) else h_t
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerow(fields)
        head = buf.getvalue().rstrip("\n")
        r_rows = _project(remote, fields)
        o_rows = _project(ours, fields)
        seen = set(r_rows)
        extra = []
        for l in o_rows:
            if l not in seen:
                seen.add(l)
                extra.append(l)
        merged, added, n_remote = [head] + r_rows + extra, len(extra), len(remote)
        print(f"[merge] 列の形式が違うため {len(fields)} 列に寄せました")

    # 先頭にBOM(utf-8-sig)を維持: ダッシュボード/realtime_notifierは utf-8-sig で読む
    with open(target_path, "w", encoding="utf-8-sig", newline="") as f:
        f.write("\n".join(merged) + "\n")

    print(f"[merge] リモート{n_remote}行 + 自分の新規{added}行 = {len(merged)}行")


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: python merge_signals_log.py <ours.csv> <target.csv>")
    merge(sys.argv[1], sys.argv[2])


if __name__ == "__main__":
    main()
