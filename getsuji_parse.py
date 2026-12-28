# -*- coding: utf-8 -*-
"""月次売上の PDF を読む（2026-12-17）

会社ごとに書式が違うので、読み方は getsuji_targets.json の会社ごとの "read" に書く。ここは共通の道具だけ。

■ 読み方の型
  "grid"  : 月が横に並ぶ表（列＝月）。見出しの行（月が3つ以上並ぶ行）を探し、その下の行のうち
            ラベルが合う n 番目の行から、対象月の列の数字を取る。
            fields: {"kizon_sales": {"label": "売上高", "nth": 1, "block": 0}, ...}
              label … 行の左側の文字（空白を除いて）に含まれる文字（正規表現）
              nth   … その表の中で label に合う行の何番目か（0 から）
              block … 対象月を見出しに持つ表のうち何番目か（0 から。全店の表と既存店の表が別にある会社用）
  "rows"  : 月が縦に並ぶ表（行＝月）。対象月で始まる行の数字を左から数えて cols の番号で取る。
            fields: {"kizon_sales": 2, ...}
  "seq"   : 表の見出しの月が文字として取れない会社用（"26/3月" "Nov." など）。全文（空白は1つに）で label の直後に続く
            数字の並びを取り、"order"（決算期の月と小計の並び。例 [3,4,5,6,7,8,"H",9,10,11,12,1,2,"H","Y"]）での
            対象月の位置の数字を取る。並びが対象月の位置まで届かなければ読まない（2026-12-22）。
            決算期を変えた会社は "order_if": [{"re": "16/4月", "order": [4, 5, …]}] で、本文に re が見つかる年だけ別の並びを使う。
            fields: {"kizon_sales": "既存店売上高"}
  "text"  : 文の中から正規表現で取る（表が画像・崩れる会社の予備）。
            fields: {"kizon_sales": "既存店[^。]{0,30}?(\\d{2,3}\\.\\d)\\s*[%％]"}
  "grid" で同じ月が見出しに2つある表（前年の同じ月から13か月並べる会社）は "month_col": "last" で右側（今年）の列を読む。
  どの型も "delta": true なら「増減率（+12.0%）」なので 100 を足して前年比（112.0%）にする。
  "page_has" / "page_not" でページを絞る（業態別のページがある会社用）。

■ 数字を作らない
  読めなければ None を返す。検査（前年比 30〜300% の外・対象月の食い違い）で外れたら捨てて理由を残す。
"""
import re
import unicodedata

FIELDS = ("kizon_sales", "kizon_cust", "kizon_price", "zen_sales", "zen_cust", "zen_price", "stores")
RATIO_FIELDS = ("kizon_sales", "kizon_cust", "kizon_price", "zen_sales", "zen_cust", "zen_price")
RATIO_MIN, RATIO_MAX = 30.0, 300.0

EN_MON = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def nz(s):
    """全角→半角・空白を消す"""
    s = unicodedata.normalize("NFKC", s or "")
    return s.replace("％", "%")


def num_of(tok):
    """'105.4%' '+12.0%' '▲1.2' '1,389' → float。数字でなければ None"""
    t = nz(tok).strip().replace(",", "").replace("%", "")
    m = re.fullmatch(r"[\u3040-\u30ff\u4e00-\u9fff]{1,3}([+\-▲△]?[\d.]+)", t)
    if m:
        t = m.group(1)                     # 「上116.3」のようにラベルの字と数字がくっついた語
    neg = False
    if t[:1] in ("▲", "△", "-", "−", "‐", "ー") and len(t) > 1:
        neg, t = True, t[1:]
    elif t[:1] == "+":
        t = t[1:]
    t = t.strip("()（）")
    if not re.fullmatch(r"\d+(\.\d+)?", t):
        return None
    v = float(t)
    return -v if neg else v


def lines_of(words, ytol=2.6):
    """単語 → 行（y の中心が近いものをまとめ、x 順）"""
    ws = sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    out = []
    for w in ws:
        yc = (w[1] + w[3]) / 2
        if out and abs(out[-1]["y"] - yc) <= ytol:
            out[-1]["w"].append(w)
            out[-1]["y"] = (out[-1]["y"] * (len(out[-1]["w"]) - 1) + yc) / len(out[-1]["w"])
        else:
            out.append({"y": yc, "w": [w]})
    for ln in out:
        ln["w"].sort(key=lambda w: w[0])
    return out


def month_cols(line):
    """行の中の「◯月」の位置 → [(月, x中心, x0, x1)]。'11' '月' のように割れていてもつなぐ"""
    ws = line["w"]
    out = []
    i = 0
    while i < len(ws):
        t = nz(ws[i][4])
        m = re.fullmatch(r"(?:\d{4}年)?(\d{1,2})月(?:度)?", t)
        if m:
            out.append((int(m.group(1)), (ws[i][0] + ws[i][2]) / 2, ws[i][0], ws[i][2]))
            i += 1
            continue
        if re.fullmatch(r"\d{1,2}", t) and i + 1 < len(ws) and re.fullmatch(r"月(度)?", nz(ws[i + 1][4])) \
                and ws[i + 1][0] - ws[i][2] < 12:
            x0, x1 = ws[i][0], ws[i + 1][2]
            out.append((int(t), (x0 + x1) / 2, x0, x1))
            i += 2
            continue
        i += 1
    return [c for c in out if 1 <= c[0] <= 12]


def header_blocks(pages_words):
    """見出しの行（月が3つ以上）ごとに、その下の行（次の見出しまで）をまとめる"""
    blocks = []
    for pi, words in enumerate(pages_words):
        lns = lines_of(words)
        heads = []
        for li, ln in enumerate(lns):
            mc = month_cols(ln)
            if len({c[0] for c in mc}) >= 3:
                heads.append((li, mc))
        for k, (li, mc) in enumerate(heads):
            end = heads[k + 1][0] if k + 1 < len(heads) else len(lns)
            # 見出し行の月以外の語（平均・累計・上期 など）も列として持つ（数字を月に誤って寄せないため）
            others = []
            mx = [c[2] for c in mc]
            for w in lns[li]["w"]:
                xc = (w[0] + w[2]) / 2
                if xc > min(mx) - 5 and not any(c[2] - 1 <= xc <= c[3] + 1 for c in mc) \
                        and not re.fullmatch(r"\d{1,2}|月|度", nz(w[4])):
                    others.append(("x", xc, w[0], w[2]))
            blocks.append({"page": pi, "cols": mc, "others": others, "rows": lns[li + 1:end],
                           "head_y": lns[li]["y"]})
    return blocks


def row_label(row, first_x):
    return re.sub(r"\s+", "", nz("".join(w[4] for w in row["w"] if (w[0] + w[2]) / 2 < first_x)))


def grid_value(block, row, month, last=False):
    cols = block["cols"] + block["others"]
    tgt = [c for c in block["cols"] if c[0] == month]
    if not tgt:
        return None
    xs = sorted(c[1] for c in cols)
    gaps = [b - a for a, b in zip(xs, xs[1:]) if b - a > 3]
    sp = min(gaps) if gaps else 40
    tx = (tgt[-1] if last else tgt[0])[1]
    best = None
    for w in row["w"]:
        v = num_of(w[4])
        if v is None:
            continue
        xc = (w[0] + w[2]) / 2
        near = min(cols, key=lambda c: abs(c[1] - xc))
        if near[0] == month and abs(near[1] - tx) < 1e-6 and abs(xc - tx) <= sp * 0.62:
            if best is None or abs(xc - tx) < best[0]:
                best = (abs(xc - tx), v)
    return None if best is None else best[1]


def pick_pages(pages_words, texts, spec):
    keep = []
    for i, t in enumerate(texts):
        tt = nz(t)
        if spec.get("page_has") and not re.search(spec["page_has"], tt):
            continue
        if spec.get("page_not") and re.search(spec["page_not"], tt):
            continue
        keep.append(i)
    return [pages_words[i] if i in keep else [] for i in range(len(pages_words))], keep


def read_grid(pages_words, month, spec):
    blocks = [b for b in header_blocks(pages_words) if any(c[0] == month for c in b["cols"])]
    last = spec.get("month_col") == "last"
    out = {}
    for f, rule in spec["fields"].items():
        bi = rule.get("block", 0)
        if bi >= len(blocks):
            continue
        b = blocks[bi]
        first_x = min(c[2] for c in b["cols"]) - 3
        if rule.get("label_x"):
            first_x = rule["label_x"]
        n = -1
        rows = b["rows"]
        for ri, row in enumerate(rows):
            lab = row_label(row, first_x)
            if lab and re.search(rule["label"], lab):
                n += 1
                if n == rule.get("nth", 0):
                    v = grid_value(b, row, month, last)
                    # ラベルの行に数字が無く、次の行（ラベルが空か「前年比」の類）に数字が来る書式
                    k = ri + 1
                    while v is None and k < len(rows) and k <= ri + rule.get("next", 2):
                        lab2 = row_label(rows[k], first_x)
                        if lab2 and not re.fullmatch(r"(前年同月比|昨対増減率|前年比|前期比|%|\(%\))", lab2):
                            break
                        v = grid_value(b, rows[k], month, last)
                        k += 1
                    out[f] = v
                    break
    return out


def read_rows(pages_words, month, spec):
    """月が縦に並ぶ表: 行の先頭が対象月"""
    pat = re.compile(spec.get("month_re", r"^(\d{4}[/年])?{m}月(度)?$").replace("{m}", str(month)))
    off = spec.get("offset", 0)
    for words in pages_words:
        lns = lines_of(words)
        for li, ln in enumerate(lns):
            ws = ln["w"]
            # 先頭の語（'11' '月' に割れている場合はつなぐ）
            head = nz(ws[0][4])
            k = 1
            if re.fullmatch(r"(\d{4}[/年])?\d{1,2}", head) and len(ws) > 1 and re.fullmatch(r"月(度)?", nz(ws[1][4])):
                head += nz(ws[1][4])
                k = 2
            if not pat.search(head):
                continue
            rest = ws[k:]
            if off:
                if not (0 <= li + off < len(lns)):
                    continue
                rest = lns[li + off]["w"]
            if spec.get("skip_words"):
                rest = [w for w in rest if not re.fullmatch(spec["skip_words"], nz(w[4]))]
            nums = [num_of(w[4]) for w in rest]
            nums = [v for v in nums if v is not None]
            need = max(spec["fields"].values())
            if len(nums) <= need:
                continue
            return {f: nums[i] for f, i in spec["fields"].items()}
    return {}


def read_text(texts, month, spec):
    t = re.sub(r"\s+", "", nz("\n".join(texts)))
    out = {}
    for f, rx in spec["fields"].items():
        m = re.search(rx.replace("{m}", str(month)), t)
        if m:
            v = num_of(m.group(1))
            # 2つ目の組があれば「増」「減」の字で向きを決める（「7.8％増」「3.2％の減少」の書き方）
            if v is not None and m.lastindex and m.lastindex >= 2 and m.group(2) and re.search(r"減|マイナス", m.group(2)):
                v = -abs(v)
            out[f] = v
    return out


def read_seq(texts, month, spec):
    """label の直後の数字の並びから、order での対象月の位置の数字（最初に見つかった並び）"""
    t = re.sub(r"\s+", " ", nz(" ".join(texts)))
    order = spec["order"]
    for alt in spec.get("order_if", []):
        if re.search(alt["re"], t):
            order = alt["order"]
            break
    if month not in order:
        return {}
    k = order.index(month)
    out = {}
    for f, label in spec["fields"].items():
        for m in re.finditer(label, t):
            toks = t[m.end():].split(" ")
            nums = []
            for tok in toks:
                if not tok:
                    continue
                if not re.fullmatch(r"[+\-▲△−]?[\d,]+(\.\d+)?%?", nz(tok)):
                    break                          # 「・5」のような注の番号は数字に数えない
                v = num_of(tok)
                if v is None:
                    break
                nums.append(v)
            if len(nums) > k:
                out[f] = nums[k]
                break
    return out


def read_one(pages_words, texts, month, spec):
    pw, _ = pick_pages(pages_words, texts, spec)
    kind = spec["type"]
    if kind == "grid":
        got = read_grid(pw, month, spec)
    elif kind == "rows":
        got = read_rows(pw, month, spec)
    elif kind == "text":
        got = read_text([texts[i] for i in range(len(texts)) if pw[i]], month, spec)
    elif kind == "seq":
        got = read_seq([texts[i] for i in range(len(texts)) if pw[i]], month, spec)
    else:
        raise ValueError(kind)
    if spec.get("delta"):
        got = {f: (None if v is None else (round(100 + v, 1) if f in RATIO_FIELDS else v)) for f, v in got.items()}
    return {f: v for f, v in got.items() if v is not None}


def check(vals):
    """前年比が 30〜300% の外なら捨てる。捨てたものは理由に残す"""
    ok, bad = {}, []
    for f, v in vals.items():
        if f in RATIO_FIELDS and not (RATIO_MIN <= v <= RATIO_MAX):
            bad.append(f"{f}={v} が 30〜300% の外")
            continue
        if f == "stores" and not (1 <= v <= 20000):
            bad.append(f"stores={v} がおかしい")
            continue
        ok[f] = v
    return ok, bad


# ---- 対象月 ----
def target_month(title, disclosed):
    """表題の「◯月」から対象月（YYYY-MM）。表題に無ければ None（呼び元で開示日の前月を仮に置く）"""
    t = nz(title)
    y0, m0 = int(disclosed[:4]), int(disclosed[5:7])
    m = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月", t)
    if m and abs(int(m.group(1)) - y0) > 1:
        m = None                           # 「20024年」のような表題の打ち間違いは年を使わない
    if m and 1 <= int(m.group(2)) <= 12:
        y, mo = int(m.group(1)), int(m.group(2))
        # 「2027年3月期11月度」の 2027年3月 は決算期。後ろに「◯月度」があればそちらを優先
        # 「2027年2月期売上高前年比速報（12月度）」「2027年3月期 月次動向（11月度）」のように間に語が入る書き方も（2026-12-22）
        m2 = re.search(r"期\D{0,20}?(?:\d{4}\s*[年.]\s*)?(\d{1,2})\s*月", t)
        if m2:
            mo = int(m2.group(1))
            y = y0 if mo <= m0 else y0 - 1
        return f"{y:04d}-{mo:02d}"
    m = re.search(r"(\d{1,2})月(度|の|分|\s|月次|売上|速報|$)", t)
    if m and 1 <= int(m.group(1)) <= 12:
        mo = int(m.group(1))
        y = y0 if mo <= m0 else y0 - 1
        return f"{y:04d}-{mo:02d}"
    return None


def prev_month(disclosed):
    y, m = int(disclosed[:4]), int(disclosed[5:7])
    return f"{y - 1}-12" if m == 1 else f"{y:04d}-{m - 1:02d}"


def month_ok(ym, disclosed):
    """対象月が開示日の前月か当月か"""
    return ym in (disclosed[:7], prev_month(disclosed))


# ---- 「なぜ」の材料: 会社自身のコメントから1文（40字まで） ----
WHY_TAGS = [
    ("価格改定", r"価格改定|値上げ|価格の改定|価格を改定|値下げ"),
    ("天候", r"天候|気温|猛暑|残暑|暖冬|寒波|降雪|大雪|台風|雨の日|降雨|梅雨|暑さ|寒さ"),
    ("日並び", r"休日|土日|日並び|曜日|営業日|祝日"),
    ("前年の反動", r"反動|前年.{0,12}(高い|高ベース|大きく伸|急伸|特殊)"),
    ("商品・フェア", r"フェア|限定|新商品|新メニュー|キャンペーン|販促|コラボ|福袋|メニュー|商品"),
    ("メディア", r"テレビ|TV|メディア|YouTube|SNS|番組|CM"),
    ("インバウンド", r"インバウンド|訪日"),
    ("季節の品", r"冬物|夏物|季節|スタッドレス|年末|クリスマス"),
]
BANNED = r"買い|売り|推奨|おすすめ|必ず|狙い目|有望|チャンス|過熱|(?<!徹)底|天井|警戒|候補|割安|割高|好調|勝て"
CAUSE = r"こともあり|ものの|結果|伴い|ため|により|による|影響|効果|寄与|好評|反動|牽引|けん引|伸長|堅調|進んだ|奏功|上回|下回"
SKIP_SENT = r"注\d|^[（(]?注|※|監査|速報値|小数|四捨五入|算出|定義|としております|お知らせいたします|ご報告|問合|TEL|代表者|店舗名|オープン予定|出店状況|除外|含まれ"


def why_line(texts, limit=40):
    """月次コメント欄から、売上の動きの理由に当たる1文を40字以内で切り出す（原文の抜き出し。要約の自動化は次の段）"""
    t = nz("".join(texts))
    t = re.sub(r"[ \t\u3000]+", "", t).replace("\n", "")
    sents = [x for x in re.split(r"(?<=。)", t) if x]
    best = None
    for k, x in enumerate(sents):
        if len(x) > 260 or re.search(SKIP_SENT, x):
            continue
        if not re.search(CAUSE, x) or not re.search(r"売上|客数|客単価|既存店|前年|来店|販売", x):
            continue
        tags = [name for name, rx in WHY_TAGS if re.search(rx, x)]
        if not tags:
            continue
        m = None
        for name, rx in WHY_TAGS:
            if name in tags:
                m = re.search(rx, x)
                break
        st = 0 if len(x) <= limit else max(0, m.start() - 8)
        frag = x[st:st + limit]
        if re.search(BANNED, frag):
            continue                     # サイトの文に使わない言葉が入る抜き出しは出さない
        score = len(tags) * 2 + (1 if re.search(r"既存店|客数", x) else 0) - k * 0.01
        if best is None or score > best[0]:
            best = (score, frag, tags)
    if not best:
        return None
    return {"quote": best[1], "tags": best[2]}


def spec_fits(spec, disclosed):
    """読み方に "since" / "until"（開示日 YYYY-MM-DD）があれば、その間の開示だけに使う（書式が年で変わる会社用）"""
    if not disclosed:
        return True
    if spec.get("since") and disclosed < spec["since"]:
        return False
    if spec.get("until") and disclosed > spec["until"]:
        return False
    return True


def read_company(pages_words, texts, month, reads, disclosed=None):
    """読み方を順に試し、既存店売上が取れた最初の読み方の結果。どれも取れなければ一番多く取れたもの"""
    best = {}
    for i, spec in enumerate(reads):
        if not spec_fits(spec, disclosed):
            continue
        try:
            got = read_one(pages_words, texts, month, spec)
        except Exception:
            got = {}
        okv, _ = check(got)
        if "kizon_sales" in okv:
            return got, i
        if len(got) > len(best):
            best = got
    return best, None
