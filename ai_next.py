# -*- coding: utf-8 -*-
"""AI朝刊の新しい形（試し・2026-12-01〜）: next_stats.json から5段の文を組み、検査して、別の公開 JSON に出す。

■ いまの朝刊とは完全に別
  読むのは next_stats.json（morning_stats.py）と、あれば ai_next_answer.json（ニュース3つの routine が ai-next/日付 に書いた段2の文。ai-next-ingest.yml が渡す）だけ。
  書くのは docs/ai_next.json・docs/ai_next/日付.json・docs/ai_next/index.json・docs/ai_next_log.json だけ。
  docs/ai_analysis.json・inputs.txt・PROMPT.txt・ai_record.json・成績のページの JSON には触らない（tests/test_ai_next.py で確かめる）。

■ 5段
  1 今日の寄り付き（先物の事実＋夜に2倍以上動いたものと、寄り付きまでの業種の記録）
  2 今朝の3つ（2026-12-01 夜〜: ニュースが入るまでは夜の動きの大きい順に3つ（何倍か）。routine のニュースが入ったら、
    夜の値動き・米国の出来事・今日の予定から相場に効いた順の3つまで。何があったかは、出どころの URL がある文だけ）
  3 寄ったあと（同じ形の朝の記録。ほぼ五分五分と正直に）
  4 2週間の見立て（5・10営業日後の終値の帯。2026-12-02〜 真ん中の5割が主役・8割は添える・−3%の下げの割合は出さない。答え合わせつき）
  5 数週間の地合い（機械の3軸の構え。当日の○×からは外す）
  2026-12-02〜 並びは 2（今朝の気になるニュース）→1→3→4→（今週・来週の風: ページが docs/kaze/日付.json から描く）→5

■ 検査（check）: 使わない言葉・言い切り・銘柄・数字が next_stats の値と合うか・URL の無いニュースの行。
  落ちた行は捨てて、その段は機械で組んだ文に戻す（いまの朝刊には何も起きない）。

使い方:
  python ai_next.py build next_stats.json --docs docs [--answer ai_next_answer.json] [--sample]
  python ai_next.py guard        # 今が日本時間の営業日の 4:30〜8:50 でなければ exit 3（遅れて走った定時で書かない）
  python ai_next.py prompt next_stats.json --out NEXT_PROMPT.txt   # ニュース3つの routine への材料
  python ai_next.py build next_stats.json --answer ai_next_answer.json --check-urls   # ingest（URL が開けるかも確かめる）
"""
import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
WD = "月火水木金土日"

BANNED = ["買い", "売り", "おすすめ", "オススメ", "狙い目", "チャンス", "必ず", "予想", "確実", "推奨", "銘柄"]
# 先のことの言い切り（文末）
ASSERT_END = re.compile(r"(上がる|下がる|上昇する|下落する|反発する|反落する|続伸する|続落する|戻す|崩れる|高くなる|安くなる|でしょう)[。！]?$")
CODE = re.compile(r"[（(]\s*\d{4}\s*[)）]|\d{4}\.T\b")
NAMES_WITH_DIGITS = ["S&P500", "米10年金利", "10年金利", "3軸"]
NUM = re.compile(r"[+−\-]?\d[\d,]*(?:\.\d+)?")


def fmt_yen(v):
    return f"{v:,.0f}円"


def sgn(v, nd=2):
    s = f"{abs(v):.{nd}f}"
    return ("+" if v > 0 else "−" if v < 0 else "±") + s


def mdj(s):
    d = date.fromisoformat(s)
    return f"{d.month}月{d.day}日（{WD[d.weekday()]}）"


def isgn(v):
    return f"+{v}" if v > 0 else (f"−{abs(v)}" if v < 0 else "0")


def nm(name):
    """文の中の名前（「香港ハンセン(前日)」→「香港ハンセン（前日）」）"""
    return name.replace("(前日)", "（前日）")


def move_text(m):
    if m["unit"] == "pt":
        return f"{sgn(m['value'])}ポイント"
    return f"{sgn(m['value'], 1)}%"


def night_sorted(st):
    """夜の動きの一覧を「ふだんの何倍か」の大きい順に（NEXT_PROMPT の番号＝ref はこの順）。
    morning_stats の movers（2倍以上・大きい順）と同じ並べ方なので、2倍以上のものは一覧の先頭に同じ番号で並ぶ
    （v の無い古い答えの ref もそのまま当たる）。night が無い古い next_stats では movers を使う"""
    n = st.get("night") or st.get("movers") or []
    return sorted(n, key=lambda x: -abs(x["ratio"]))


def related_lines(m, st=None):
    secs = m.get("sectors")
    if secs is None and st:
        secs = next((x.get("sectors") for x in st.get("movers") or [] if x["name"] == m["name"]), None)
    if abs(m["ratio"]) < 2:
        return ["ふだんの2倍に届かない動きなので、業種の記録は出しません"]
    out = [f"{s['sector']}（市場平均より{'高く' if s['dir'] > 0 else '安く'}始まった朝が{s['n']}回のうち{s['hit']}回）" for s in secs or []]
    return out or ["寄り付きまでに業種の差が出た記録はありません"]


def night_item(m, st=None):
    return {"name": m["name"], "move": f"{nm(m['name'])} {move_text(m)}", "ratio": f"ふだんの{abs(m['ratio']):.1f}倍",
            "what": None, "url": None, "urls": [], "related": related_lines(m, st)}


def night_top_line(ns, k=5):
    return "夜の動きの大きい順: " + "・".join(f"{nm(m['name'])} {move_text(m)}（{abs(m['ratio']):.1f}倍）" for m in ns[:k])


KIND_LABEL = {"night": "夜の値動き", "us": "米国の出来事", "today": "今日の予定"}
TRACE_SMALL = "値段の跡は小さい（夜の動きの一覧に、はっきり結び付く大きな動きはありません）"


def sector_line(m, s):
    up = m["value"] > 0
    verb = "大きく上がった" if up else "大きく下がった"
    side = "高く" if s["dir"] > 0 else "安く"
    return (f"{nm(m['name'])}が{verb}朝は、{s['sector']}が市場平均より{side}始まった朝が、"
            f"過去{s['n']}回のうち{s['hit']}回でした（2021年11月から・寄り付きまで）。")


# ────────────────────────── 5段を組む（機械の版）
def build_sections(st):
    miss = set(st.get("missing", []))
    secs = []

    # 段1
    s1 = {"key": "open", "title": "今日の寄り付き", "lines": [], "sectors": []}
    if "n225" in miss or "n225_prev" in miss:
        s1["missing"] = True
        s1["lines"].append("今朝は、前日の日経平均の終値が取れませんでした。寄り付きの数字は出しません。")
    elif "fut" in miss:
        s1["missing"] = True
        s1["lines"].append("今朝は、先物の値が取れませんでした（夜のうちの新しい値が無かったため。米国の祝日明けなど）。寄り付きの数字は出しません。")
    else:
        f, g = st["fut"], st["gap_stat"]
        s1["big"] = {"label": "前日の終値から", "value": f"{sgn(f['gap'])}%", "sub": f"先物 {fmt_yen(f['value'])}"}
        s1["lines"].append(f"今朝の先物は{fmt_yen(f['value'])}。前日の終値（{fmt_yen(st['prev_close'])}）より{sgn(f['gap'])}%です。")
        rng = f"{g['lo']}〜{g['hi']}%" if g["hi"] < 99 else f"{g['lo']}%以上"
        s1["lines"].append(f"先物の差がこの大きさ（{rng}）の朝は、{g['period_from']}年からの{g['n']:,}回のうち{g['same']:,}回（{g['pct']}%）で、"
                           f"その日の終値も先物と同じ向きでした。")
        # 2026-12-02〜 検証で分かった甘さ（#982 の追記）: 表は朝の時点の値でなく、先物の日足の終値で数えている
        s1["note"] = ("この「同じ向き」の割合は、朝の時点の先物の値ではなく、過去の先物の1日の終わりの値で数えた記録です。"
                      "今朝の先物は朝の時点の値なので、割合は数%の幅で動きうると見てください。")
    mv = st.get("movers", [])
    if "night" in miss:
        s1["lines"].append("夜の値動きが取れなかったので、業種の記録は出しません。")
    elif "spx" in miss:
        s1["lines"].append("米国の市場が休みだったので（祝日など）、米国の値動きはありません。業種の記録は出しません。")
    elif not mv:
        top = night_sorted(st)[:1]
        s1["lines"].append("夜に、ふだんの2倍以上動いたものはありません。業種の記録は出しません。"
                           + (f"いちばん大きかったのは{nm(top[0]['name'])} {move_text(top[0])}（ふだんの{abs(top[0]['ratio']):.1f}倍）です。" if top else ""))
    else:
        s1["lines"].append("夜に、ふだんの2倍以上動いたもの: " + "・".join(f"{nm(m['name'])} {move_text(m)}（{abs(m['ratio']):.1f}倍）" for m in mv) + "。")
        for m in mv:
            for s in m.get("sectors", [])[:1]:     # 段1は1つの動きにつき、記録の強い1業種（2つ目は段2に）
                s1["sectors"].append(sector_line(m, s))
        if not s1["sectors"]:
            s1["lines"].append("この動きでは、寄り付きまでに業種の差が出た記録はありません。")
    secs.append(s1)

    # 段2（2026-12-01 夜に変更: 「2倍以上だけ」をやめ、ニュースが入るまでは夜の動きの大きい順に3つ。
    #   ニュース（routine）が入ったら merge_answer が「相場に効いた順の3つまで」に置き換える）
    s2 = {"key": "three", "title": "今朝の気になるニュース", "items": [], "mode": "machine"}
    ns = night_sorted(st)
    if "night" in miss or not ns:
        s2["empty"] = "今朝は、夜の値動きが取れませんでした。"
    else:
        for m in ns[:3]:
            s2["items"].append(night_item(m, st))
        n2 = st.get("movers_all", 0)
        if "spx" in miss:
            s2["few"] = "米国の市場が休みだったので、夜の動きは香港・上海などだけです。"
        elif n2 == 0:
            s2["few"] = "今朝は、ふだんの2倍以上動いたものはありません。夜の動きの大きい順に3つを出しています。"
        elif n2 < 3:
            s2["few"] = f"ふだんの2倍以上動いたものは{n2}つです。残りは、その次に大きかった動きです。"
        elif n2 > 3:
            s2["more"] = f"ほかにも、ふだんの2倍以上動いたものが{n2 - 3}個ありました（倍率の大きい3つまで）。"
        s2["night_top"] = night_top_line(ns)
        s2["note"] = "「何があったか」は、出どころのリンクを付けられる文だけを書きます。ニュースが入るまでは、夜に大きく動いたものを、ふだんとの比の大きい順に出しています。"
    secs.append(s2)

    # 段3
    s3 = {"key": "after", "title": "寄ったあと", "lines": []}
    b = st.get("box")
    if not b:
        s3["missing"] = True
        s3["lines"].append("今朝は、米国株か先物の値が取れなかったので、寄ったあとの記録は出しません。")
    elif b["n"] < 30:
        s3["lines"].append(f"{b['us']}・{b['fg']}の朝は、2004年から{b['n']}回しかありません。割合は出しません。")
    else:
        if 45 <= b["pct"] <= 55:
            s3["big"] = {"label": "寄ったあと上がった朝", "value": f"{b['pct']}%", "sub": f"{b['n']:,}回のうち"}
            s3["lines"].append(f"{b['us']}・{b['fg']}の朝は、2004年から{b['n']:,}回。朝の先物の水準から引けまで上がったのは{b['up']:,}回（{b['pct']}%）、"
                               f"TOPIX連動ETFの寄り付きから引けでは{b['n_e']:,}回のうち{b['pct_e']}%でした。")
            s3["lines"].append("同じ形の朝、寄り付いたあとの向きは、過去ほぼ五分五分でした。")
        else:
            s3["big"] = {"label": "同じ形の朝", "value": f"{b['n']:,}回", "sub": "2004年から"}
            s3["lines"].append(f"{b['us']}・{b['fg']}の朝は、2004年から{b['n']:,}回。寄り付いたあとの向きの割合は五分五分から少し離れていますが、"
                               "検証では、2016年からの知らなかった期間で、寄り付いたあとの向きを当てる力は確かめられませんでした。今朝の向きの手がかりにはしません。")
    secs.append(s3)

    # 段4
    s4 = {"key": "horizon", "title": "2週間の見立て", "rows": [], "lines": []}
    hz = st.get("horizon")
    if not hz:
        s4["missing"] = True
        s4["lines"].append("今朝は、値幅の材料が取れませんでした。")
    else:
        s4["lines"].append(f"起点は{hz['start_kind'].split('（')[0]}の{fmt_yen(hz['start'])}"
                           + ("（先物が取れなかったため）" if "先物が取れなかった" in hz["start_kind"] else "") + f"。前20日の1日の値幅の平均は{hz['prng20']:.2f}%"
                           + (f"、VIX は{hz['vix']:.1f}" if hz.get("vix") is not None else "") + "。")
        # 2026-12-02〜 真ん中の5割の帯を主役に、8割の帯は添える（8割は荒れた今 ±8% 前後と広すぎるため）。
        #   「途中で−3%以上下げた割合」は下ろした（相場の風予報の検証で、確率としてほぼ読めない＝いつも2割と同じと分かったため）。
        #   控え（ai_next_log.json）の形は変えない（deep の欄も今までどおり残す・12/1 の分を壊さない）
        for h in ("5", "10"):
            x = hz[h]
            s4["rows"].append({"h": int(h), "end": mdj(x["end_date"]), "end_date": x["end_date"],
                               "band50": f"{fmt_yen(x['lo50'])}〜{fmt_yen(x['hi50'])}", "band80": f"{fmt_yen(x['lo80'])}〜{fmt_yen(x['hi80'])}",
                               "text": f"{h}営業日後の{mdj(x['end_date'])}の終値の真ん中の5割の帯は{fmt_yen(x['lo50'])}〜{fmt_yen(x['hi50'])}"
                                       f"（8割の帯は{fmt_yen(x['lo80'])}〜{fmt_yen(x['hi80'])}）。"})
        s4["lines"].append("向きは読めないので見立てにしません。帯の広さだけを出します。")
        s4["lines"].append("真ん中の5割の帯は、2016年からの知らなかった期間で、5営業日で54%・10営業日で55%が収まりました（作りは前20日の値幅×√日数）。"
                           "8割の帯（81%・82%が収まった）は、荒れた時期には広すぎるので添えるだけにしています。荒れ始めの局面では、帯の外に出やすくなります。")
        s4["lines"].append("途中で−3%以上下げた割合は、検証で当てはまりを確かめられなかった（いつも同じ割合を言うのとほぼ変わらなかった）ので、出していません。")
        s4["answer_note"] = f"答え合わせ: {mdj(hz['5']['end_date'])}と{mdj(hz['10']['end_date'])}の引けのあと（真ん中の5割の帯に入ったか・8割の帯に入ったか）。"
    secs.append(s4)

    # 段5
    s5 = {"key": "stance", "title": "数週間の地合い", "lines": []}
    sc = st.get("stance")
    if not sc:
        s5["lines"].append("今朝は、構えの材料が取れませんでした。")
    else:
        ax = sc.get("axes") or {}
        parts = [f"{lab}{isgn(ax[k])}" for k, lab in (("trend", "トレンド"), ("risk", "短期リスク"), ("flow", "需給")) if isinstance(ax.get(k), int)]
        s5["big"] = {"label": "機械の3軸の構え", "value": sc["jp"], "sub": f"合計{isgn(sc['total'])}" if isinstance(sc.get("total"), int) else ""}
        s5["lines"].append(f"機械の3軸の構えは「{sc['jp']}」" + (f"（{'・'.join(parts)}）" if parts else "") + "。")
    s5["lines"].append("数週間の地合いの目安です。今日1日の向きの見立てではないので、当日の○×には入れません。")
    s5["lines"].append("検証では、この構えで今日1日の向きを当てる力は確かめられませんでした（構えと先物の向きが逆の朝に外れが集まっていた）。")
    secs.append(s5)
    # 2026-12-02〜 並び: 今朝の気になるニュース → 今日の寄り付き → 寄ったあと → 2週間の見立て →（今週・来週の風＝ページが kaze/日付.json から描く）→ 数週間の地合い
    order = ["three", "open", "after", "horizon", "stance"]
    secs.sort(key=lambda s: order.index(s["key"]))
    return secs


# ────────────────────────── 検査
def _allowed_numbers(st, extra=()):
    vals = set()

    def walk(o):
        if isinstance(o, bool):
            return
        if isinstance(o, (int, float)):
            for v in (o, abs(o)):
                vals.add(round(float(v), 0)); vals.add(round(float(v), 1)); vals.add(round(float(v), 2))
                vals.add(float(f"{v:.1f}")); vals.add(float(f"{v:.2f}")); vals.add(float(f"{v:.0f}"))
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)
        elif isinstance(o, str):
            for m in re.findall(r"\d{4}-\d{2}-\d{2}", o):
                y, mo, d = m.split("-")
                vals.update({float(y), float(int(mo)), float(int(d))})
    walk(st)
    walk(list(extra))
    # 文の決まりで使う定数（8割・5割・2倍・−3%・5段・営業日・年・60日・20日・30回・3つ・3軸・○段目）
    vals.update(float(x) for x in (1, 2, 3, 4, 5, 8, 10, 20, 30, 45, 54, 55, 60, 80, 81, 82, 2004, 2016, 2021, 11, 0.3, 100))
    return vals


def check_text(text, allowed):
    """文1つの検査。理由（落とす理由）のリスト。空なら通る"""
    why = []
    for w in BANNED:
        if w in text:
            why.append(f"使わない言葉「{w}」")
    for sent in re.split(r"(?<=。)", text):
        if ASSERT_END.search(sent.strip()):
            why.append(f"言い切り「{sent.strip()[-12:]}」")
    if CODE.search(text):
        why.append("銘柄コード")
    plain = text
    for w in NAMES_WITH_DIGITS:
        plain = plain.replace(w, "")
    for tok in NUM.findall(plain):
        v = float(tok.replace(",", "").replace("−", "-").replace("+", ""))
        if v not in allowed and abs(v) not in allowed:
            why.append(f"next_stats に無い数字 {tok}")
    return why


def iter_texts(secs):
    for s in secs:
        for k in ("lines", "sectors"):
            for i, t in enumerate(s.get(k, [])):
                yield s, k, i, t
        for k in ("empty", "more", "few", "note", "answer_note", "night_top"):
            if s.get(k):
                yield s, k, None, s[k]
        for it in s.get("items", []):
            for k in ("move", "ratio", "what", "trace", "kind_label"):
                if it.get(k):
                    yield it, k, None, it[k]
            for i, t in enumerate(it.get("related", [])):
                yield it, "related", i, t
        for r in s.get("rows", []):
            for k in ("text", "band80", "band50", "deep_line", "end"):
                if r.get(k):
                    yield r, k, None, r[k]
            for i, t in enumerate(r.get("deep", [])):
                yield r, "deep", i, t
        if s.get("big"):
            for k in ("value", "sub"):
                if s["big"].get(k):
                    yield s["big"], k, None, s["big"][k]


def check_sections(secs, st):
    allowed = _allowed_numbers(st)
    bad = []
    for obj, k, i, t in list(iter_texts(secs)):
        why = check_text(t, allowed)
        if k == "what":
            # routine の1行は merge_answer で「月日時のほかに数字が無い」ことを確かめ済み（月日の数字は next_stats に無くてよい）
            why = [w for w in why if not w.startswith("next_stats に無い数字")]
        if why:
            bad.append({"text": t, "why": why})
    return bad


# 出どころの URL で落とすドメイン（ひと目で質の低いもの・個人の投稿・まとめ・転載の集まり）。
# 許す一覧で縛ると検索の結果が通らないので、禁止の一覧＋https＋開けること（ingest で確かめる）にした（2026-11-30）
DENY_DOMAINS = [
    # SNS の個別投稿・動画
    "twitter.com", "x.com", "t.co", "facebook.com", "fb.com", "instagram.com", "threads.net", "tiktok.com",
    "youtube.com", "youtu.be", "linkedin.com", "bsky.app", "truthsocial.com", "weibo.com", "line.me",
    # 掲示板・Q&A
    "reddit.com", "5ch.net", "2ch.net", "2ch.sc", "bakusai.com", "quora.com", "chiebukuro.yahoo.co.jp", "stocktwits.com",
    "textream.yahoo.co.jp",
    # 個人のブログ・投稿サービス・まとめ
    "note.com", "ameblo.jp", "hatenablog.com", "hatenablog.jp", "hateblo.jp", "livedoor.blog", "blog.livedoor.jp", "fc2.com",
    "medium.com", "substack.com", "seekingalpha.com", "matome.naver.jp", "togetter.com", "wordpress.com", "blogspot.com",
    # 転載・集まり（元の記事を直接リンクする）
    "news.google.com", "news.yahoo.co.jp", "msn.com", "smartnews.com", "newspicks.com", "gunosy.com", "flipboard.com",
]
DENY_WORDS = ["matome", "antenna", "affiliate"]     # ドメイン名にこの語を含むもの（まとめ・アンテナ・アフィリエイト）
DIGIT_OK = re.compile(r"[0-9０-９]{1,2}(?:月|日|時|分)")
WHAT_MAX = 70          # 1行（指示は60字以内。少し超えたものまでは通す）


def url_domain(u):
    from urllib.parse import urlparse
    try:
        return (urlparse(u).hostname or "").lower()
    except Exception:
        return ""


def denied(u):
    h = url_domain(u)
    for d in DENY_DOMAINS:
        if h == d or h.endswith("." + d):
            return d
    for w in DENY_WORDS:
        if w in h:
            return w
    return None


def check_urls(urls, timeout=12):
    """URL が開けるかを HEAD（駄目なら GET の先頭1バイト）で確かめる。本文は読まない・保存しない。
    通す: 2xx・3xx（転送の先まで）と、401/403/429（ページはあるが機械の取得を断るサイト。ロイター・日経などに多い）
    落とす: 404・410・5xx・名前が引けない・時間切れ"""
    import urllib.error
    import urllib.request
    res = {}
    for u in urls:
        ok, code = False, None
        for method in ("HEAD", "GET"):
            try:
                req = urllib.request.Request(u, method=method, headers={
                    "User-Agent": "Mozilla/5.0 (compatible; kaburadar-link-check/1.0)", "Range": "bytes=0-0"})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    code = r.status
                ok = 200 <= code < 400
            except urllib.error.HTTPError as e:
                code = e.code
                ok = code in (401, 403, 429)
            except Exception as e:
                code = type(e).__name__
            if ok:
                break
        res[u] = {"ok": ok, "code": code}
    return res


def answer_urls(ans):
    out = []
    for a in (ans or {}).get("three") or []:
        us = a.get("urls") or ([a["url"]] if a.get("url") else [])
        out += [u.strip() for u in us if isinstance(u, str) and u.strip().startswith("https://") and not denied(u.strip())][:2]
    return out


def merge_answer(secs, st, ans, reach=None):
    """routine の段2の文（「何があったか」）を、検査に通ったものだけ載せる。
    ans = {"date": "YYYY-MM-DD", "three": [{"ref": 1, "what": "自分の言葉の1行", "urls": ["https://..."]}]}
      ref = next_stats.json の movers の番号（1から）。数字（何倍・業種の記録）は routine に書かせず、next_stats から入れる
    落とす: 日付違い・番号違い・同じ番号の2つ目・URL が無い／https でない／禁止のドメイン／開けない（reach）・文が空／長すぎる・
            月日時のほかに数字がある（routine が作った数字は通さない）・使わない言葉・言い切り・銘柄コード
    reach: {url: {"ok": bool}}（ingest で check_urls を通したもの）。None なら開けるかは見ない（テスト・手元）
    返り値: (落とした答え, 注意)"""
    """2026-12-01 夜〜 答えの形は2通り:
      v2（"v": 2）: 3つまで。1つごとに kind（night=夜の値動き・us=米国の出来事・today=今日の予定）・what・urls・ref（任意）。
          ref は NEXT_PROMPT の「夜の動きの一覧」の番号（night_sorted の順・1から）。ref が無い出来事には「値段の跡は小さい」を添える。
          並べ順は ref のあるものを ref の小さい順（＝夜に大きく動いた順）、ref の無いものはそのあと routine の順。
      v なし（12/1 朝までの形）: ref は「夜にふだんの2倍以上動いたもの」の番号（一覧の先頭と同じ番号）。ref 必須。
    ニュースが1つでも通ったら、段2は「ニュースの3つまで」に置き換える（夜の動きの大きい順は night_top の1行に残す）。"""
    dropped, warn = [], []
    if not ans:
        return dropped, warn
    s2 = next(s for s in secs if s["key"] == "three")
    if ans.get("date") and ans["date"] != st.get("date"):
        dropped.append({"ref": None, "what": "", "urls": [], "why": [f"日付が違う（{ans['date']}）"]})
        return dropped, warn
    v2 = ans.get("v") == 2
    ns = night_sorted(st)
    nref = len(ns) if v2 else min(len(ns), len(st.get("movers") or []))
    allowed = _allowed_numbers(st)
    seen = set()
    news = []
    for a in (ans.get("three") or [])[:3]:
        if not isinstance(a, dict):
            continue
        ref = a.get("ref")
        has_ref = ref is not None
        m = None
        if isinstance(ref, int) and not isinstance(ref, bool) and 1 <= ref <= nref:
            m = ns[ref - 1]
        elif not has_ref and not v2 and a.get("name"):
            m = next((x for x in ns[:nref] if x["name"] == a["name"]), None)
            has_ref = m is not None
        kind = a.get("kind") if a.get("kind") in KIND_LABEL else ("night" if (m is not None or not v2) else "us")
        what = (a.get("what") or "").strip() if isinstance(a.get("what"), str) else ""
        urls = a.get("urls") or ([a["url"]] if a.get("url") else [])
        urls = [u.strip() for u in urls if isinstance(u, str) and u.strip()][:2]
        why = []
        if has_ref and m is None:
            why.append("今朝の動きの番号に無い")
        elif not v2 and m is None:
            why.append("今朝の動きの番号に無い")
        elif m is not None and m["name"] in seen:
            why.append("同じ動きの2つ目")
        good, bad_u = [], []
        for u in urls:
            if not u.startswith("https://"):
                bad_u.append(f"https でない URL {u[:60]}")
            elif denied(u):
                bad_u.append(f"使わない出どころ（{denied(u)}）")
            elif reach is not None and not (reach.get(u) or {}).get("ok"):
                bad_u.append(f"開けない URL（{(reach.get(u) or {}).get('code')}）")
            else:
                good.append(u)
        if not good:
            why.append("出どころの URL が無い")
            why += bad_u
        if not what:
            why.append("文が空")
        if len(what) > WHAT_MAX:
            why.append(f"長すぎる（{len(what)}字・{WHAT_MAX}字まで）")
        if re.search(r"[0-9０-９]", DIGIT_OK.sub("", what)):
            why.append("月日時のほかに数字がある（数字は next_stats から入れる）")
        why += [w for w in check_text(what, allowed) if not w.startswith("next_stats に無い数字")]
        if why:
            dropped.append({"ref": ref, "name": a.get("name"), "kind": kind, "what": what, "urls": urls, "why": why})
            continue
        if m is not None:
            seen.add(m["name"])
            it = night_item(m, st)
        else:
            it = {"name": None, "move": None, "ratio": None, "related": [], "trace": TRACE_SMALL}
        it.update(what=what, urls=good, url=good[0], kind=kind, kind_label=KIND_LABEL[kind],
                  ref=(ns.index(m) + 1) if m is not None else None)
        news.append(it)
        if bad_u:
            warn.append(f"{it['name'] or KIND_LABEL[kind]}: URL を{len(bad_u)}本落とした（" + "・".join(bad_u) + "）")
    doms = [url_domain(it["url"]) for it in news]
    if len(doms) >= 2 and len(set(doms)) == 1:
        warn.append(f"出どころが同じドメインばかり（{doms[0]}・{len(doms)}つ）")
    if news:
        # 値段を大きく動かした順: 夜の動きに結び付くもの（ref の小さい順）→ 結び付かない出来事（routine の順）
        news.sort(key=lambda x: (x["ref"] is None, x["ref"] or 0))
        s2["items"] = news
        s2["mode"] = "news"
        s2.pop("empty", None)
        s2.pop("more", None)
        s2.pop("few", None)
        if len(news) < 3:
            s2["few"] = f"出どころのリンクを付けられたものは{len(news)}つでした（水増ししません）。"
        if ns:
            s2["night_top"] = night_top_line(ns)
        s2["note"] = ("今朝の3つは、夜の値動き・米国の出来事・今日の予定から、値段を大きく動かした順に、出どころのリンクを付けられたものだけを選んでいます。"
                      "原因の言い切りではなく、時刻が重なった出来事です。")
    return dropped, warn


def next_prompt(st):
    """routine（ニュース3つ）に渡す今朝の材料（NEXT_PROMPT.txt）。数字は見せるが、routine には書かせない"""
    D = st["date"]
    prev = st.get("prev_date", "")
    L = [f"# AI朝刊の新しい形（試し）: 今朝のニュース3つの材料 {D}", "",
         f"- 日本の今日: {D}（前営業日 {prev}）",
         f"- 調べる時間の窓: {prev} の日本時間16時ごろ 〜 {D} の日本時間6時ごろ（米国の {prev} の取引時間を含む）",
         f"- ただし「(前日)」の付いた香港・上海は {prev} の日中（日本時間の朝〜16時ごろ）の値動き。その原因はその日中の出来事を調べる",
         "- 答えの形: v2（この材料には「## 夜の動きの一覧」の節がある。答えに \"v\": 2 を入れ、ref はその一覧の番号で指す）", ""]
    ns = night_sorted(st)
    L += ["## 夜の動きの一覧（ふだんの何倍かの大きい順・ref はこの番号）", ""]
    if not ns:
        L.append("取れませんでした（ref は使わない。米国の出来事・今日の予定から選ぶ）")
    for i, m in enumerate(ns, 1):
        L.append(f"{i}. {m['name']}: {move_text(m)}（{'上げ' if m['value'] > 0 else '下げ' if m['value'] < 0 else '変わらず'}・"
                 f"ふだんの{abs(m['ratio']):.1f}倍・{m['date']} の値）" + ("　★2倍以上" if abs(m["ratio"]) >= 2 else ""))
    if st.get("fut"):
        L.append(f"- 参考: 朝の先物（CME日経先物）は前日の終値から {sgn(st['fut']['gap'])}%（一覧の番号では指さない）")
    if "spx" in (st.get("missing") or []):
        L.append("- 参考: 米国の市場は休みだった（祝日など）。米国の値動きは一覧に無い")
    mv = st.get("movers") or []
    L += ["", "## 夜にふだんの2倍以上動いたもの（上の一覧の先頭と同じ番号）", ""]
    if not mv:
        L.append("なし（静かな朝。v2 では、下の米国の出来事・今日の予定からも選ぶ。v の無い古い形の答えでは検索しない）")
    for i, m in enumerate(mv, 1):
        L.append(f"{i}. {m['name']}: {move_text(m)}（ふだんの{abs(m['ratio']):.1f}倍・{m['date']} の値）")
    ctx = st.get("context") or {}
    ev = ctx.get("events") or {}

    def evl(xs):
        return [f"- {x['d']} {x.get('time', '')} {x['t']}" for x in xs] or ["- なし（手元の日程表にあるのは 日銀・FOMC・米CPI・米雇用統計・SQ などだけ）"]
    L += ["", "## 夜の窓の中にあった予定（手元の日程表から）", ""] + evl(ev.get("night") or [])
    L += ["", f"## 今日（{D}）の日本時間の予定（手元の日程表から）", ""] + evl(ev.get("today") or [])
    ks = ctx.get("kessan")
    if ks:
        L.append(f"- 決算の発表予定（JPX に届け出があったもの）: {ks['n']}社" + (f"（大きな会社: {'・'.join(ks['major_names'])}）" if ks.get("major_names") else ""))
    if ev.get("week"):
        L += ["", "## この先1週間の予定（参考。今日のことではない）", ""] + evl(ev["week"])
    jp = ctx.get("jp_prev")
    if jp:
        L += ["", f"## 前日（{jp['date']}）の日本株（公開の JSON から）", ""]
        if jp.get("n225") is not None:
            L.append(f"- 日経平均: 前日比 {sgn(jp['n225'])}%")
        if jp.get("topix_etf") is not None:
            L.append(f"- TOPIX連動ETF（1306）: {sgn(jp['topix_etf'])}%")
        if jp.get("up"):
            L.append("- 値上がりの業種の上位: " + "・".join(f"{x['s']} {sgn(x['v'])}%" for x in jp["up"]))
        if jp.get("down"):
            L.append("- 値下がりの業種の上位: " + "・".join(f"{x['s']} {sgn(x['v'])}%" for x in jp["down"]))
        if jp.get("stop_high") is not None:
            L.append(f"- ストップ高（終値）: {jp['stop_high']}・ストップ安（終値）: {jp.get('stop_low', 0)}")
    L += ["", "## 書くもの（ai_next_answer.json）", "",
          '{"v": 2, "date": "' + D + '", "three": [{"kind": "night", "ref": 1, "what": "自分の言葉で1行（60字以内・数字を書かない）", "urls": ["https://..."]}, '
          '{"kind": "us", "what": "…", "urls": ["https://..."]}], "searched": 0}',
          "", "- kind: night（夜の値動きの原因）・us（米国の夜の主な出来事）・today（今日の日本株に関係する出来事）",
          "- ref: 上の「夜の動きの一覧」の番号。値段の動きに結び付かない出来事は ref を書かない（機械が「値段の跡は小さい」と添える）",
          "- 数字（何%・何倍・何回・金額・年）は書かない。数字はあとで機械が next_stats.json から入れる（月・日・時・分だけは可）",
          "- 確かな出どころ（記事の日付が上の時間の窓の中だと確かめたもの）が無いものは書かない。0〜3つ。水増ししない"]
    return "\n".join(L) + "\n"


# ────────────────────────── 答え合わせ（貯めるだけ）
def update_log(log, st, sample=False):
    """今朝の見立てを足し、5・10営業日が過ぎたものに答えを付ける。n225_recent（日付・始値・高値・安値・終値）を使う"""
    items = {x["date"]: x for x in log.get("items", [])}
    hz = st.get("horizon")
    if hz:
        e = {"date": st["date"], "start": hz["start"], "start_kind": hz["start_kind"], "sample": sample,
             "fut_gap": (st.get("fut") or {}).get("gap"), "prev_close": st.get("prev_close")}
        for h in ("5", "10"):
            x = hz[h]
            e[h] = {"end_date": x["end_date"], "lo80": x["lo80"], "hi80": x["hi80"], "lo50": x["lo50"], "hi50": x["hi50"],
                    "deep_line": x["deep_line"], "deep_pct_prng": x["deep_prng"]["pct"],
                    "deep_pct_vix": (x.get("deep_vix") or {}).get("pct")}
        old = items.get(st["date"])
        if old and not old.get("sample") and sample:
            pass                      # 本番の記録を見本で上書きしない
        else:
            items[st["date"]] = e
    bars = sorted(st.get("n225_recent", []))
    for d, e in items.items():
        ses = [b for b in bars if b[0] >= d]
        if e.get("fut_gap") is not None and "day1" not in e and ses and ses[0][0] == d and e.get("prev_close"):
            same = (ses[0][4] - e["prev_close"]) * e["fut_gap"] > 0
            e["day1"] = {"close": ses[0][4], "same_dir": bool(same)}
        for h in ("5", "10"):
            x = e.get(h)
            if not x or "result" in x:
                continue
            if len(ses) >= int(h) and ses[0][0] == d:
                w = ses[:int(h)]
                c = w[-1][4]; low = min(b[3] for b in w)
                x["result"] = {"close": c, "close_date": w[-1][0], "in80": x["lo80"] <= c <= x["hi80"], "in50": x["lo50"] <= c <= x["hi50"],
                               "low": low, "deep": low <= x["deep_line"]}
    log["items"] = [items[k] for k in sorted(items)]
    done = [x for x in log["items"] if not x.get("sample")]
    summ = {}
    for h in ("5", "10"):
        r = [x[h]["result"] for x in done if x.get(h, {}).get("result")]
        summ[h] = {"n": len(r), "in50": sum(1 for y in r if y.get("in50")), "in80": sum(1 for y in r if y["in80"]),
                   "deep": sum(1 for y in r if y["deep"])}
    d1 = [x["day1"] for x in done if x.get("day1")]
    summ["day1"] = {"n": len(d1), "same": sum(1 for y in d1 if y["same_dir"])}
    log["summary"] = summ
    log["note"] = "AI朝刊の新しい形（試し）の答え合わせの控え。貯めるだけで、成績のページには出していない。sample=true は手元で作った見本で、集計に入れない"
    return log


def build(st, ans=None, sample=False, reach=None):
    secs = build_sections(st)
    dropped, warn = merge_answer(secs, st, ans, reach)
    bad = check_sections(secs, st)
    if bad:
        # 機械の文が検査に落ちるのは作りの誤り。落ちた行は消して出す（いまの朝刊とは無関係）
        texts = {b["text"] for b in bad}
        for s in secs:
            for k in ("lines", "sectors"):
                if k in s:
                    s[k] = [t for t in s[k] if t not in texts]
            for it in s.get("items", []):
                if it.get("what") in texts:
                    it["what"] = it["url"] = None
                    it["urls"] = []
            if s.get("mode") == "news":
                s["items"] = [it for it in s["items"] if it.get("what")]
    out = {"date": st["date"], "made_at": st.get("made_at"), "sample": sample,
           "kind": "routine+machine" if any(it.get("what") for s in secs for it in s.get("items", [])) else "machine",
           "live": st.get("live"), "prev_date": st.get("prev_date"), "missing": st.get("missing", []),
           "sections": secs, "checks": {"dropped_answer": dropped, "dropped_lines": bad, "warn": warn},
           "news_hints": st.get("news_hints"), "tables_made": st.get("tables_made")}
    if sample:
        out["sample_note"] = "手元で作った見本（その朝より前の日足だけで作り直したもの。先物・米国は日足の最後の値）"
    return out


def write_docs(out, st, docs, sample=False):
    docs = Path(docs)
    (docs / "ai_next").mkdir(parents=True, exist_ok=True)
    js = json.dumps(out, ensure_ascii=False, indent=1)
    (docs / "ai_next" / f"{out['date']}.json").write_text(js, encoding="utf-8")
    latest = docs / "ai_next.json"
    cur = None
    if latest.exists():
        try:
            cur = json.loads(latest.read_text(encoding="utf-8"))
        except Exception:
            cur = None
    if cur is None or cur.get("date", "") <= out["date"] or cur.get("sample"):
        latest.write_text(js, encoding="utf-8")
    idx_p = docs / "ai_next" / "index.json"
    idx = json.loads(idx_p.read_text(encoding="utf-8")) if idx_p.exists() else {"items": []}
    items = {x["date"]: x for x in idx["items"]}
    if not (sample and items.get(out["date"]) and not items[out["date"]].get("sample")):
        items[out["date"]] = {"date": out["date"], "sample": sample, "kind": out["kind"], "made_at": out["made_at"]}
    idx["items"] = sorted(items.values(), key=lambda x: x["date"], reverse=True)
    idx_p.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    log_p = docs / "ai_next_log.json"
    log = json.loads(log_p.read_text(encoding="utf-8")) if log_p.exists() else {}
    log_p.write_text(json.dumps(update_log(log, st, sample), ensure_ascii=False, indent=1), encoding="utf-8")


def guard(now=None):
    from jp_bizday import is_bizday
    now = now or datetime.now(JST)
    t = now.hour * 60 + now.minute
    return is_bizday(now.date()) and 4 * 60 + 30 <= t <= 8 * 60 + 50


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "guard", "prompt"])
    ap.add_argument("stats", nargs="?")
    ap.add_argument("--docs", default="docs")
    ap.add_argument("--answer")
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--check-urls", action="store_true", help="ingest: 出どころの URL が開けるかを確かめる")
    ap.add_argument("--out", default="NEXT_PROMPT.txt")
    ap.add_argument("--keep-routine", action="store_true", help="prep: その日の分に routine の文がもう入っていれば書き直さない")
    a = ap.parse_args()
    if a.cmd == "guard":
        ok = guard()
        print("guard:", "OK（朝の時間内）" if ok else "時間外か休場日（新しい形は書かない）")
        sys.exit(0 if ok else 3)
    st = json.loads(Path(a.stats).read_text(encoding="utf-8"))
    if a.cmd == "prompt":
        Path(a.out).write_text(next_prompt(st), encoding="utf-8")
        print(f"{a.out}: 動き{len(st.get('movers') or [])}個")
        return
    if "n225" in st.get("missing", []):
        print("::warning::日経平均の日足が取れなかった（新しい形は書かない）")
        sys.exit(1)
    ans = None
    sha = None
    if a.answer and Path(a.answer).exists():
        import hashlib
        sha = hashlib.sha256(Path(a.answer).read_bytes()).hexdigest()[:16]
        try:
            ans = json.loads(Path(a.answer).read_text(encoding="utf-8"))
            if not isinstance(ans, dict):
                raise ValueError("JSON の形が違う（{...} でない）")
        except Exception as e:
            ans = None
            print(f"::warning::ai_next_answer.json が読めない（{e}）。機械の版で出す")
    day = Path(a.docs) / "ai_next" / f"{st['date']}.json"
    if ans is not None and day.exists():
        # 二重に取り込んでも同じ結果に（routine の push の起動と、7:00 の拾い直しの両方が走る朝）
        try:
            if json.loads(day.read_text(encoding="utf-8")).get("answer_sha") == sha:
                print(f"{st['date']} は同じ答えをもう取り込んでいるので、書き直さない（answer_sha={sha}）")
                return
        except Exception:
            pass
    if a.keep_routine and day.exists():
        try:
            if json.loads(day.read_text(encoding="utf-8")).get("kind", "").startswith("routine"):
                print(f"{st['date']} は routine の文が入った版がもうあるので、書き直さない")
                return
        except Exception:
            pass
    reach = None
    if ans and a.check_urls:
        reach = check_urls(answer_urls(ans))
        for u, r in reach.items():
            print(f"  URL {r['code']} {'通す' if r['ok'] else '落とす'} {u}")
    out = build(st, ans, sample=a.sample, reach=reach)
    if ans is not None:
        out["answer_at"] = datetime.now(JST).strftime("%Y-%m-%d %H:%M")
        out["answer_searched"] = ans.get("searched")
        out["answer_sha"] = sha
    write_docs(out, st, a.docs, sample=a.sample)
    ck = out["checks"]
    print(f"ai_next: {out['date']} kind={out['kind']} 欠け={out['missing']} 落とした行={len(ck['dropped_lines'])} 落とした答え={len(ck['dropped_answer'])}")
    for d in ck["dropped_answer"]:
        print(f"  落とした: ref={d.get('ref')} kind={d.get('kind')} {d.get('what')} → {'・'.join(d['why'])}")
    s2 = next((s for s in out["sections"] if s["key"] == "three"), {})
    for it in s2.get("items", []):
        if it.get("what"):
            print(f"  載せた: kind={it.get('kind')} ref={it.get('ref')} {it['what']}")
    for w in ck.get("warn", []):
        print(f"::warning::{w}")


if __name__ == "__main__":
    main()
