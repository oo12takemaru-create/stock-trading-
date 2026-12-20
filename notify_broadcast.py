# -*- coding: utf-8 -*-
"""株レーダー「朝の1通」を Resend の一斉配信（Broadcasts）で送る（2026-12-12・本人了承「A で進めていいよ」）

■ なぜ
  今は Resend の通常メール（無料枠 1日100通・月3,000通・ルールトレードのログインメールと共用）で1人ずつ送るので、
  受付の上限が50人（api/board.js の NOTIFY.max）。一斉配信は通常メールの枠と別で、無料は連絡先1,000人まで・通数で数えない
  （https://resend.com/pricing ・2026-12-12 に確認）。これで費用ゼロのまま上限を外す

■ 切り替えのフラグ（リポジトリ変数 vars.MAIL_BROADCAST → 環境変数 MAIL_BROADCAST）
  空・off  … 今までどおり（通常メールで1人ずつ）。ここは何もしない
  dry-run  … 今までどおり送る。そのうえで、一斉配信なら何を送るか（件名・差し込み文の種類ごとの人数）をログに出すだけ。Resend の API は呼ばない
  me       … 今までどおり全員に送る。そのうえで、本人（Secrets の NOTIFY_TO）だけを入れた試しの区分（kr-morning-test）に一斉配信を1通
  on       … 併用（統括 2026-12-12・既定の本番の形）。その朝、登録銘柄に出来事がある人は今までどおり通常メール（#1070 の中身の濃い1通・
             DAILY_CAP まで）。それ以外の人（銘柄なし・出来事なし）と上限からあふれた人は一斉配信（区分 kr-morning・kr_mine の1行つき）。
             順番は 通常メール → 区分の突き合わせ（通常メールで送れた人は今日だけ区分から外す）→ 一斉配信。
             あふれる人は毎日同じ人に偏らないよう、日付と行の番号のハッシュの順（rot_key）で選ぶ
  all      … 全員を一斉配信に（区分 kr-morning）。通常メールは使わない
  on・all とも、一斉配信を作る前に失敗したら、まだ送っていない人を通常メール（DAILY_CAP の残りまで）に落とす

■ 人ごとに違う部分
  一斉配信は全員に同じ件名・同じ本文。人ごとに変えられるのは連絡先の項目（contact properties）の差し込みだけ
  （{{{contact.項目}}}・本文の HTML と text のみ。件名の差し込みは公式に書かれていない）。
  項目の長さの上限と、差し込みで HTML が逃がされるかは公式に書かれていないので、項目 kr_mine には「その朝の1行」の
  プレーンテキストだけを入れる（< > & " ' { } | と改行を落とし、MINE_MAX 字まで）。銘柄ごとの細かい行はマイボード（hold.html）で見る
  1行の頭にその朝の日付を入れる（更新に失敗した人に前の日の1行が出ても、何日の話かが分かる）

■ 毎朝の流れ（on・all・me）
  1. 項目 kr_mine と区分（segment）を用意（無ければ作る）
  2. 今日の名前（kr-morning-YYYY-MM-DD）の一斉配信がもう送られていたら何もしない（二重送信の印。下書きが残っていたら消して作り直す）
  3. 区分の連絡先を読み、kr_notify の確認済みの人と突き合わせる
       区分にいて解除済み（Resend の解除リンクを押した人）→ kr_notify の行を消す（サイトの「配信を止める」と同じ）＋区分から外す
         連絡先そのものは消さない（チーム共通の連絡先で、ルールトレードも使っているかもしれない・統括 2026-12-12）
       区分にいて kr_notify に無い（サイトで止めた人）→ 区分から外す
       kr_notify にいて区分に無い → 連絡先を作る（もう有れば区分に足す）。解除済み（unsubscribed=true）の連絡先は二度と区分に足さない。
         こちらから unsubscribed を false に戻すことはしない
       両方にいる → kr_mine を今朝の1行に更新
       今日もう通常メールで受け取った人（last_sent が今日）→ 今日は区分から外す（明日また足す）
  4. 一斉配信を作って送る → 送れたら、区分に入った人の last_sent を書く
  失敗の扱い: 作る前（用意・突き合わせ・作成）の失敗＝誰にも届いていないので通常メールに落とす（on のときだけ）。
             送る口の失敗で、送れたか分からないときは落とさない（exit 1・走り直せば 2 の印で二重にならない）

■ 鍵（2026-12-12）
  連絡先・区分・Broadcasts の API は「Full access」の鍵が要る。今の RESEND_API_KEY は「Sending access」（通常メールだけ）なので、
  一斉配信は別の secret RESEND_FULL_KEY を使う（無ければ RESEND_API_KEY に落ちる）。通常メールは RESEND_API_KEY のまま。
  鍵が無い・権限が足りない（401/403）ときは作る前に止まる＝誰にも届いていない扱いで通常メールに落とす。鍵の値はログに出さない

■ 区分の数（2026-12-17）
  Resend の無料は区分（segment）が3つまで（https://resend.com/pricing）。12/16・12/17 の朝、試しの区分 kr-morning-test は
  ある状態で本番の区分 kr-morning を作る口（POST /segments）が 400 で断られ、一斉配信に入れなかった（理由の本文はログに出していなかった）。
  - 失敗のときは Resend が返した理由（name・message）をログに出す（err_text: メールアドレス・鍵らしい文字は伏せて SEG_WHY_MAX 字まで）
  - 区分は「あれば使い回す・無ければ作る」。本番（on・all）で kr-morning が無いときは、作る前に試しの区分 kr-morning-test を消して
    1つ空ける（区分を消しても連絡先は消えない＝公式の資料 https://resend.com/docs/dashboard/segments/introduction ）。
    試しの区分を本番と同じにしないのは、me の朝に区分の全員へ一斉配信が出てしまうため。
    試しの一斉配信が送信中（queued・scheduled・sending）のあいだは消さない
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import notify_morning as N

PROP = "kr_mine"
MINE_MAX = 160
SEG_ALL = "kr-morning"
SEG_TEST = "kr-morning-test"
GAP = 0.25               # 1回ごとの待ち（Resend は1チーム10リクエスト/秒・ルールトレードと共用なので4回/秒に抑える）
FAIL_RATE = 0.1          # 連絡先の更新の失敗がこの割合（かつ3人）を超えたら、一斉配信を作らずに落とす
NO_CODES_LINE = "マイボードに銘柄を入れて「通知の銘柄を更新」を押すと、その銘柄の出来事がここに1行で入ります"
MODES = ("dry-run", "me", "on", "all")
LIVE = ("on", "all")
FULL_KEY = "RESEND_FULL_KEY"
SEND_KEY = "RESEND_API_KEY"
AUTH_MSG = "一斉配信用の鍵（RESEND_FULL_KEY）が無いか、権限が足りません"
SEG_WHY_MAX = 200        # ログに出す Resend の理由の長さ
SEG_HINT = "Resend の無料は区分3つまで。Resend の画面の Audience → Segments で、使っていない区分を消すと作れる"
BUSY = ("queued", "scheduled", "sending")
MAIL_RE = re.compile(r"[^\s\"'<>@]+@[^\s\"'<>@]+")
KEY_RE = re.compile(r"\bre_[A-Za-z0-9_]{6,}|Bearer\s+\S+")


def err_text(t):
    """Resend の失敗の本文 → ログに出してよい短い理由（"name: message"）。JSON でなければ本文そのもの。
    メールアドレス・鍵らしい文字列は伏せ、改行をつぶして SEG_WHY_MAX 字まで（公開リポジトリの Actions のログに出るため）"""
    t = t if isinstance(t, str) else ""
    try:
        d = json.loads(t) if t.strip() else None
    except ValueError:
        d = None
    if isinstance(d, dict):
        e = d.get("error") if isinstance(d.get("error"), dict) else d
        t = ": ".join(str(e.get(k)) for k in ("name", "message") if e.get(k))
    t = KEY_RE.sub("<key>", MAIL_RE.sub("<email>", t))
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= SEG_WHY_MAX else t[:SEG_WHY_MAX - 1] + "…"


def broadcast_key(env=None):
    """一斉配信（連絡先・区分・Broadcasts）に使う鍵と、その secret の名前。RESEND_FULL_KEY が無ければ RESEND_API_KEY（どちらも無ければ空）"""
    env = os.environ if env is None else env
    full = (env.get(FULL_KEY) or "").strip()
    if full:
        return full, FULL_KEY
    return (env.get(SEND_KEY) or "").strip(), SEND_KEY


def key_line(env=None):
    """ログに出す1行（あり／なしだけ。値は出さない）"""
    env = os.environ if env is None else env
    return f"{FULL_KEY}: " + ("あり" if (env.get(FULL_KEY) or "").strip() else "なし")


def mode_of(v):
    v = (v or "").strip().lower()
    return v if v in MODES else ""


def rot_key(tstr, row_id):
    """通常メールの枠からあふれる人を選ぶ順（日付と行の番号のハッシュ）。表に列を足さずに、毎日違う並びになる＝同じ人に偏らない"""
    return hashlib.sha256(f"{tstr}-{row_id}".encode()).hexdigest()


def split_rich(todo, tstr, cap):
    """on（併用）の振り分け。todo は notify_morning の (行, 文面, 案内)。
    戻り値 (通常メールで送る組, それ以外)。通常メール＝銘柄があってその朝に出来事がある人を rot_key の順に cap 人まで"""
    rich = sorted((x for x in todo if x[0].get("codes") and x[1].get("n")), key=lambda x: rot_key(tstr, x[0]["id"]))
    pick = rich[:max(cap, 0)]
    ids = {x[0]["id"] for x in pick}
    return pick, [x for x in todo if x[0]["id"] not in ids]


# ─────────────────────────────── 差し込みの1行・本文
def clean(s):
    s = re.sub(r"[<>&\"'{}|\r\n\t]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= MINE_MAX else s[:MINE_MAX - 1] + "…"


def mine_line(F, codes):
    """その朝の「あなたの銘柄」の1行（項目 kr_mine に入れる・プレーンテキスト）。保有の株数・損益は入れない（kr_notify にも無い）"""
    if not codes:
        return NO_CODES_LINE
    for c in codes:
        F.ensure(c)
    blocks = [(c, F.names.get(c) or c) for c in codes if F.lines(c)]
    blocks.sort(key=lambda b: F.weight(b[0]))
    d = N.md(F.today.isoformat())
    if not blocks:
        return clean(f"{d}：{N.NO_EVENT_LINE}（登録 {len(codes)}銘柄）")
    parts = [f"{N.short_name(n)} {N.subject_label(F, c)}" for c, n in blocks[:3]]
    s = f"{d} の出来事：" + "／".join(parts) + (f" ほか{len(blocks) - 3}銘柄" if len(blocks) > 3 else "")
    return clean(s) if not N.BANNED.search(s) else clean(f"{d} の出来事：{len(blocks)}銘柄（マイボードで）")


def kind_of(line):
    """ログに出す種類（公開ログなので1行そのものは出さない）"""
    if line == NO_CODES_LINE:
        return "銘柄なし"
    return "出来事なし" if N.NO_EVENT_LINE in line else "出来事あり"


def compose_broadcast(F):
    """一斉配信の件名・本文（全員に同じ。人ごとの1行は {{{contact.kr_mine}}}）。地合いも AI朝刊も無い日は None"""
    rows = N.market_rows(F)
    if not rows:
        return None
    today = F.today.isoformat()
    U = N.UTM
    head = f"{N.mdw(today)} の朝の、今日の地合いと AI朝刊の結論、登録銘柄の出来事です。"
    var = "{{{contact.%s}}}" % PROP
    unsub = "{{{RESEND_UNSUBSCRIBE_URL}}}"
    sec_note = "銘柄ごとの出来事・決算までの日数・損益は、マイボード（この銘柄を登録したブラウザ）で見られます。"
    tail = [("AI朝刊", "今朝の相場の読み", f"{N.SITE}/ai.html?{U}")]
    if F.hakken:
        tail.append(("今日の発見", f"アーサーが気になった3銘柄（{N.md(F.hakken)}）", f"{N.SITE}/hakken/{F.hakken}.html?{U}"))
    note = "事実と AI による一般的な市況の要約で、売買の推奨ではありません。"
    stop_txt = "配信を止める（押すと Resend の画面で止まります。翌朝までに登録も消します。マイボードの「朝の1通」の欄からも止められます）"

    text = [head, "", "■■ あなたの銘柄", var, sec_note, f"マイボードで見る → {N.HOLD_URL}", ""]
    text += N.rows_text(rows)
    text.append("―――")
    text += [f"{a}：{b}  {u}" for a, b, u in tail]
    text += ["", note, "このメールは株レーダーの「朝の1通」を申し込んだ方に送っています。",
             f"通知の銘柄を変える（マイボードで「通知の銘柄を更新」）：{N.HOLD_URL}",
             f"{stop_txt}：{unsub}"] + N.sender_text()

    h = ['<div style="max-width:600px;margin:0 auto;padding:0 16px;font-size:15px;line-height:1.7;color:#1f2933">',
         f'<p style="margin:16px 0 10px">{N.escape(head)}</p>',
         '<div style="margin:8px 0 8px;font-size:17px;font-weight:bold">あなたの銘柄</div>',
         f'<div style="{N.BOX}"><div style="font-size:16px">{var}</div>'
         f'<div style="margin-top:6px;color:#4a5560;font-size:14px">{N.escape(sec_note)}</div></div>',
         N.button_html("マイボードで出来事を見る →", N.HOLD_URL),
         '<div style="margin:22px 0 4px;font-size:15px;font-weight:bold;color:#4a5560">今日の地合い</div>']
    h += N.rows_html(rows)
    h.append('<hr style="border:none;border-top:1px solid #dde3ea;margin:16px 0">')
    h += [f'<div style="margin:4px 0;font-size:14px">{N.escape(a)}：{N.escape(b)} <a href="{u}" {N.A}>開く</a></div>' for a, b, u in tail]
    h.append(f'<p style="color:#666;font-size:13px;margin-top:16px">{N.escape(note)}<br>このメールは株レーダーの「朝の1通」を申し込んだ方に送っています。<br>'
             f'<a href="{N.HOLD_URL}" style="color:#666">通知の銘柄を変える</a>（マイボードで「通知の銘柄を更新」）<br>'
             f'<a href="{unsub}" style="color:#666">配信を止める</a>（押すと Resend の画面で止まります。翌朝までに登録も消します。マイボードの「朝の1通」の欄からも止められます）</p>'
             + N.sender_html() + '</div>')
    # 件名は全員に同じ（一斉配信は件名に人ごとの差し込みができると公式に書かれていない）。銘柄名は入れない
    hook = N.subject_hook(F)
    parts = ([N.REGIME_JP.get(F.regime[0], F.regime[0])] if F.regime else []) + ([f"AI朝刊 {N.AI_JP[F.ai[0]]}"] if F.ai else [])
    subject = (f"【株レーダー】{hook}｜{N.md(today)} 朝の1通" if hook
               else f"【株レーダー】{N.md(today)} の地合い｜" + "・".join(parts) if parts
               else f"【株レーダー】{N.md(today)} 朝の1通")
    return {"subject": subject, "text": "\n".join(text), "html": "\n".join(h)}


# ─────────────────────────────── Resend
class Api:
    """Resend の API。429・5xx・通信の失敗は3回までやり直す。戻り値 (HTTP の番号, JSON か None)。0＝通信できなかった。
    http はテストで偽物に差し替える（本物は呼ばない）。秘密の値はログに出さない"""

    def __init__(self, key, http=None, sleep=time.sleep, gap=GAP):
        self.key, self.http, self.sleep, self.gap = key, http or self._http, sleep, gap
        self.last_why = ""          # 直近の失敗で Resend が返した理由（err_text 済み）。成功したら空

    def _http(self, method, path, body):
        h = {"Authorization": "Bearer " + self.key, "Content-Type": "application/json", "User-Agent": "kaburadar-notify"}
        req = urllib.request.Request("https://api.resend.com" + path, method=method, headers=h,
                                     data=json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read().decode("utf-8"), 0
        except urllib.error.HTTPError as e:
            ra = e.headers.get("retry-after") if e.headers else None
            try:
                wait = float(ra) if ra else 0
            except ValueError:
                wait = 0
            return e.code, e.read().decode("utf-8")[:500], wait
        except Exception as e:
            return 0, str(e)[:200], 0

    def call(self, method, path, body=None):
        st, t = 0, ""
        for tr in range(4):
            st, t, wait = self.http(method, path, body)
            self.sleep(self.gap)
            if st and st != 429 and st < 500:
                break
            if tr < 3:
                self.sleep(max(wait, 1.0 * (tr + 1)))
        try:
            data = json.loads(t) if t and t.strip() else None
        except ValueError:
            data = None
        self.last_why = "" if ok(st) else err_text(t)
        return st, data

    def why(self):
        """ログに足す「・理由 …」（理由が無ければ空）"""
        return f"・理由 {self.last_why}" if getattr(self, "last_why", "") else ""


def q(email):
    return urllib.parse.quote(email, safe="@")


def ok(st):
    return 200 <= st < 300


class Stop(Exception):
    """一斉配信を作る前に止まった（誰にも届いていない）。auth＝鍵の権限が足りない（401/403）"""

    def __init__(self, msg, auth=False):
        super().__init__(msg)
        self.auth = auth


def auth_ng(st):
    return st in (401, 403)


def list_all(api, path):
    out, after = [], None
    for _ in range(1000):
        st, d = api.call("GET", path + ("&" if "?" in path else "?") + "limit=100" + (f"&after={after}" if after else ""))
        if not ok(st) or not isinstance(d, dict):
            raise Stop(f"GET {path.split('?')[0]} {st}{api.why()}", auth_ng(st))
        data = d.get("data") or []
        out += data
        if not d.get("has_more") or not data:
            return out
        after = data[-1].get("id")
    raise Stop("読み込みが終わらない")


def free_test_segment(api, segs, log=print):
    """本番の区分を作る前に、試しの区分（SEG_TEST）を消して1つ空ける。消したら True。
    試しの一斉配信が送信中なら消さない。区分を消しても連絡先は消えない（公式の資料）"""
    t = next((s for s in segs if s.get("name") == SEG_TEST and s.get("id")), None)
    if not t:
        return False
    st, d = api.call("GET", "/broadcasts?limit=100")
    if not ok(st) or not isinstance(d, dict):
        log(f"::warning::一斉配信の一覧を読めないので、試しの区分 {SEG_TEST} は消さない（{st}{api.why()}）")
        return False
    if any(str(b.get("name") or "").startswith(SEG_TEST + "-") and b.get("status") in BUSY for b in d.get("data") or []):
        log(f"::warning::試しの一斉配信が送信中なので、試しの区分 {SEG_TEST} は消さない")
        return False
    st, _ = api.call("DELETE", f"/segments/{t['id']}")
    if not ok(st):
        log(f"::warning::試しの区分 {SEG_TEST} を消せない（{st}{api.why()}）")
        return False
    log(f"区分 {SEG_ALL} を作る前に、試しの区分 {SEG_TEST} を消した（連絡先は消えない・無料は区分3つまで）")
    return True


def ensure_setup(api, seg_name, log=print):
    """項目 kr_mine と区分を用意して区分の id を返す（あれば使い回す・無ければ作る）。権限が無い（401/403）・通信できない・作れないときは Stop
    本番の区分（SEG_ALL）を作るときは、先に試しの区分を消して1つ空ける（free_test_segment）"""
    st, _ = api.call("POST", "/contact-properties", {"key": PROP, "type": "string", "fallback_value": NO_CODES_LINE})
    if st in (0, 401, 403) or st >= 500:
        raise Stop(f"項目 {PROP} を用意できない（{st}{api.why()}）。Resend の鍵が「Sending access」だと連絡先・一斉配信は使えない", auth_ng(st))
    # 2xx＝作った／4xx＝もうある（その他の 4xx は次の連絡先の更新で分かる）
    segs = list_all(api, "/segments")
    for s in segs:
        if s.get("name") == seg_name:
            return s["id"]
    if seg_name == SEG_ALL:
        free_test_segment(api, segs, log)
    st, d = api.call("POST", "/segments", {"name": seg_name})
    if not ok(st) or not isinstance(d, dict) or not d.get("id"):
        hint = f"。{SEG_HINT}" if 400 <= st < 500 and not auth_ng(st) else ""
        raise Stop(f"区分 {seg_name} を作れない（{st}{api.why()}・今ある区分 {len(segs)}個）{hint}", auth_ng(st))
    return d["id"]


def sent_today(r, tstr, sent_ids=()):
    """今日もう通常メールで受け取った人か（last_sent が今日、またはこの走りで通常メールを送れた人）"""
    return r["id"] in sent_ids or bool(r.get("last_sent") and N._jst_date(r["last_sent"]).isoformat() == tstr)


def plan_sync(rows, contacts, tstr, sent_ids=()):
    """kr_notify の確認済みの行（rows）と区分の連絡先（contacts）の突き合わせ。API を呼ばない（テストできる形）
    sent_ids: この走りで通常メールを送れた行の番号（on の併用。今日だけ区分から外す）
    戻り値: dict(update=[row], create=[row], unsub=[(row|None, contact)], remove=[contact])"""
    by_mail = {}
    for r in rows:
        by_mail.setdefault((r.get("email") or "").strip().lower(), r)
    today = {m for m, r in by_mail.items() if sent_today(r, tstr, sent_ids)}
    seen, P = set(), {"update": [], "create": [], "unsub": [], "remove": []}
    for c in contacts:
        m = (c.get("email") or "").strip().lower()
        seen.add(m)
        r = by_mail.get(m)
        if c.get("unsubscribed"):
            P["unsub"].append((r, c))                  # Resend の解除リンクを押した人（区分から外す。行があれば消す）
        elif r is None or m in today:
            P["remove"].append(c)                      # サイトで止めた人・今日もう受け取った人は区分から外す
        else:
            P["update"].append(r)
    P["create"] = [r for m, r in by_mail.items() if m and m not in seen and m not in today]
    return P


def find_today(api, name):
    """今日の名前の一斉配信（無ければ None）。一覧を読めなければ Stop（二重送信を防げないので作らない）"""
    st, d = api.call("GET", "/broadcasts?limit=100")
    if not ok(st) or not isinstance(d, dict):
        raise Stop(f"一斉配信の一覧を読めない（{st}{api.why()}）", auth_ng(st))
    for b in d.get("data") or []:
        if b.get("name") == name:
            return b
    return None


def run(mode, F, rows, api, tstr, mark=None, drop=None, notify_to="", log=print, sent_ids=(), env=None):
    """一斉配信の本体。戻り値 dict(state=..., n=...)
    state: dry（dry-run）/ skip（送る中身が無い・対象が無い）/ already（今日はもう送った）/ sent / fallback（作る前に止まった＝誰にも届いていない）
           / unknown（送る口で失敗し、送れたか分からない）
    mark(ids) は last_sent を書く・drop(row) は kr_notify の行を消す（on・all のときだけ使う）
    sent_ids: この走りで通常メールを送れた行の番号（on の併用。その人は今日の区分から外す）
    env: 鍵の有無を見る環境変数（テスト用。既定は os.environ）"""
    live = mode in LIVE
    lines = {r["id"]: mine_line(F, r.get("codes") or []) for r in rows}
    m = compose_broadcast(F)
    kinds = {}
    for v in lines.values():
        kinds[kind_of(v)] = kinds.get(kind_of(v), 0) + 1
    log(f"一斉配信（{mode}）: 件名「{m['subject'] if m else '（送らない日）'}」・差し込みの1行 " + "・".join(f"{k} {n}人" for k, n in sorted(kinds.items())))
    if mode == "dry-run":
        log(key_line(env))                                      # API は呼ばない。鍵があるかだけ（値は出さない）
        return {"state": "dry", "n": len(rows)}
    if not m:
        return {"state": "skip", "n": 0}
    if mode == "me":
        rows = [r for r in rows if notify_to and r["email"] == notify_to.strip().lower()]
        if not rows:
            log("::warning::一斉配信の試し: NOTIFY_TO が確認済みの登録に無い")
            return {"state": "skip", "n": 0}
    seg_name = SEG_ALL if live else SEG_TEST
    name = ("kr-morning-" if live else "kr-morning-test-") + tstr
    try:
        seg = ensure_setup(api, seg_name, log)
        b = find_today(api, name)
        if b and b.get("status") in ("draft",):
            api.call("DELETE", f"/broadcasts/{b['id']}")          # 前の走りの下書き（送られていない）は消して作り直す
            b = None
        if b:
            log(f"今日の一斉配信はもう {b.get('status')}（二重に送らない）")
            if live and mark:
                ids = [r["id"] for r in rows if not sent_today(r, tstr, sent_ids)]
                if ids:
                    mark(ids)
            return {"state": "already", "n": 0}
        contacts = list_all(api, f"/contacts?segment_id={seg}")
    except Stop as e:
        # 2026-12-17 ここでは ::warning::。通常メールで全員に送れたかは呼び出し側（notify_morning.run_live）が決める
        log(f"::warning::一斉配信の用意で止まった: {e}")
        if e.auth:
            log(f"::warning::{AUTH_MSG}（{key_line(env)}）。誰にも届いていないので、今までどおりの通常メールに落とす")
        return {"state": "fallback", "n": 0}

    P = plan_sync(rows, contacts, tstr, sent_ids)
    log(f"突き合わせ: 更新 {len(P['update'])}・新しく足す {len(P['create'])}・解除の戻し {len(P['unsub'])}・区分から外す {len(P['remove'])}")
    for r, c in P["unsub"]:
        if r is not None and live and drop:
            drop(r)                                             # サイトの「配信を止める」と同じ（行を消す）
            log(f"解除を戻した {N.who(r)}")
    # 区分から外すだけ。連絡先は消さない（チーム共通・ルールトレードも使っているかもしれない）。unsubscribed にも触らない
    for c in [c for _, c in P["unsub"]] + P["remove"]:
        api.call("DELETE", f"/contacts/{c.get('id') or c.get('email')}/segments/{seg}")
    got, fail = [], 0
    for r in P["update"]:
        st, _ = api.call("PATCH", f"/contacts/{q(r['email'])}", {"properties": {PROP: lines[r["id"]]}})
        if ok(st):
            got.append(r["id"])
        else:
            fail += 1
    for r in P["create"]:
        # 先に連絡先があるかを見る（作成の口が既にある連絡先をどう扱うかは公式に書かれていないので、解除済みの人に触れないように）
        st, d = api.call("GET", f"/contacts/{q(r['email'])}")
        if st == 404:
            s2, _ = api.call("POST", "/contacts", {"email": r["email"], "properties": {PROP: lines[r["id"]]}, "segments": [{"id": seg}]})
            if ok(s2):
                got.append(r["id"])
                continue
        elif ok(st) and isinstance(d, dict) and d.get("unsubscribed") is False:
            # もう連絡先がある（よそで作られた・区分から外した人）: 区分に足して1行を入れる
            s3, _ = api.call("POST", f"/contacts/{q(r['email'])}/segments/{seg}")
            s4, _ = api.call("PATCH", f"/contacts/{q(r['email'])}", {"properties": {PROP: lines[r["id"]]}})
            if ok(s3) and ok(s4):
                got.append(r["id"])
                continue
        elif ok(st) and isinstance(d, dict) and d.get("unsubscribed"):
            # 解除済みの人は二度と区分に足さない（unsubscribed を false に戻すこともしない）
            log(f"::warning::{N.who(r)} は Resend で解除済みの連絡先なので一斉配信には足さない")
            continue
        fail += 1
        log(f"::warning::{N.who(r)} を連絡先に足せない（{st}{api.why()}）")
    n_try = len(P["update"]) + len(P["create"])
    if fail and fail > max(3, FAIL_RATE * n_try):
        log(f"::error::連絡先の更新の失敗が多い（{fail}/{n_try}）。一斉配信は作らない")
        return {"state": "fallback", "n": 0}
    if not got:
        return {"state": "skip", "n": 0}

    st, d = api.call("POST", "/broadcasts", {"segment_id": seg, "from": N.FROM, "subject": m["subject"],
                                              "html": m["html"], "text": m["text"], "name": name})
    if not ok(st) or not isinstance(d, dict) or not d.get("id"):
        log(f"::warning::一斉配信を作れない（{st}{api.why()}）")
        return {"state": "fallback", "n": 0}
    bid = d["id"]
    st, _ = api.call("POST", f"/broadcasts/{bid}/send", {})
    if not ok(st):
        why = api.why()
        s2, d2 = api.call("GET", f"/broadcasts/{bid}")
        status = d2.get("status") if ok(s2) and isinstance(d2, dict) else None
        if status == "draft" or (st and 400 <= st < 500 and st != 429 and status is None):
            api.call("DELETE", f"/broadcasts/{bid}")
            log(f"::warning::一斉配信を送れない（{st}{why}）。下書きを消した（誰にも届いていない）")
            return {"state": "fallback", "n": 0}
        if status not in ("queued", "sent", "scheduled"):
            log(f"::error::一斉配信の送信の結果が分からない（{st}・{status}{why}）。走り直せば今日の名前の印で二重にならない")
            return {"state": "unknown", "n": 0}
    if live and mark:
        for k in range(0, len(got), 200):
            mark(got[k:k + 200])
    log(f"一斉配信を送った（{seg_name}・{len(got)}人・失敗 {fail}人）")
    return {"state": "sent", "n": len(got)}
