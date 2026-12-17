# -*- coding: utf-8 -*-
"""一斉配信（notify_broadcast.py）のテスト。Resend は手元の偽物（本物の API は呼ばない・メールは送らない）。docs/ は一時フォルダの偽物"""
import json
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import notify_morning as N    # noqa: E402
import notify_broadcast as B  # noqa: E402

NG = 0


def eq(got, want, label):
    global NG
    if got != want:
        NG += 1
        print(f"NG {label}: {got!r} != {want!r}")


def ok(cond, label):
    eq(bool(cond), True, label)


tmp = Path(tempfile.mkdtemp())
N.DOCS = tmp


def put(name, obj):
    p = tmp / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


# 今日 2026-11-11（水）→ P1=11/10
put("jpx_listed_codes.json", {"codes": ["1111", "2222", "3333"], "names": ["甲<b>&社", "乙", "丙"]})
put("prices.json", {"trade_date": "2026-11-10", "items": {"1111": {"p": 1000, "c": 6.2}, "2222": {"p": 500, "c": 1.0}}})
put("kessan_flash.json", {"days": [{"d": "2026-11-10", "items": [{"c": "2222", "q": "2Q", "sales": 100, "verdict": "増収増益"}]}]})
put("radar.json", {"regime": "NEUTRAL", "scanner_timestamp": "2026-11-10T18:01:00"})
F = N.Facts(date(2026, 11, 11))
F.build()
T = "2026-11-11"

# ─── 差し込みの1行
l1 = B.mine_line(F, ["1111", "2222", "3333"])
ok(l1.startswith("11/11 の出来事：乙 決算の発表／"), "重い出来事の銘柄から")
ok("甲b社 大きな値動き" in l1, "社名の < > & は落とす（差し込みで HTML が逃がされなくても崩れない）")
ok(not re.search(r"[<>&\"'{}|\n]", l1), "1行に HTML の記号・改行が無い")
eq(B.mine_line(F, []), B.NO_CODES_LINE, "銘柄なしの人は案内の1行")
l3 = B.mine_line(F, ["3333"])
ok(l3.startswith("11/11：") and N.NO_EVENT_LINE in l3 and "登録 1銘柄" in l3, "出来事の無い日は日付つきの1行")
eq([B.kind_of(x) for x in (l1, l3, B.NO_CODES_LINE)], ["出来事あり", "出来事なし", "銘柄なし"], "ログの種類")
ok(len(B.clean("あ" * 500)) == B.MINE_MAX, "長い1行は切る")
ok(not re.search(r"株数|損益|\d+株", l1), "保有株数・損益は入れない")

# ─── 本文
m = B.compose_broadcast(F)
ok("{{{contact.kr_mine}}}" in m["html"] and "{{{contact.kr_mine}}}" in m["text"], "人ごとの1行は項目の差し込み")
ok("{{{RESEND_UNSUBSCRIBE_URL}}}" in m["html"] and "{{{RESEND_UNSUBSCRIBE_URL}}}" in m["text"], "解除のリンク")
ok("api/board?a=nstop&t=" not in m["html"], "サイトの token は Resend に渡さない")
ok(m["subject"].startswith("【株レーダー】11/11 の地合い｜中立"), "件名は全員に同じ（銘柄名なし）")
eq(m["html"].count("display:inline-block"), 1, "大きなボタンは1つ")
b = re.sub("売買の推奨ではありません|空売り|配当予想", "", m["text"] + m["html"] + m["subject"])
eq([w for w in ("買い", "売り", "推奨", "おすすめ", "必ず", "リアルタイム", "狙い目", "有望", "チャンス", "過熱", "警戒", "要注意", "儲か", "候補", "割安", "割高")
    if w in b], [], "使わない言葉")
G = N.Facts(date(2026, 11, 11))
eq(B.compose_broadcast(G), None, "地合いも AI朝刊も無い日は送らない")


# ─── 偽物の Resend
class Fake:
    def __init__(self, contacts=(), broadcasts=(), segs=(), fail=None):
        self.c = {x["email"]: dict(x) for x in contacts}      # email → {id, email, unsubscribed, segs:set, props}
        self.b = list(broadcasts)
        self.segs = list(segs)
        self.fail = fail or {}                                 # (method, 道の頭) → HTTP の番号（毎回）
        self.calls = []

    def __call__(self, method, path, body):
        self.calls.append((method, path, body))
        for (mm, pp), st in self.fail.items():
            if mm == method and path.startswith(pp):
                return (st[0], st[1], 0) if isinstance(st, tuple) else (st, "{}", 0)   # (番号, 本文) なら本文も返す
        p = path.split("?")[0]
        js = lambda o: (200, json.dumps(o), 0)  # noqa: E731
        if p == "/contact-properties":
            return 422, '{"message":"already exists"}', 0
        if p == "/segments" and method == "GET":
            return js({"data": self.segs, "has_more": False})
        ms = re.match(r"/segments/([^/]+)$", p)
        if ms and method == "DELETE":
            self.segs = [x for x in self.segs if x["id"] != ms.group(1)]
            for x in self.c.values():
                x.get("segs", set()).discard(ms.group(1))       # 区分を消しても連絡先は残る（公式の資料）
            return js({"object": "segment", "id": ms.group(1), "deleted": True})
        if p == "/segments" and method == "POST":
            self.segs.append({"id": "seg-" + body["name"], "name": body["name"]})
            return js({"id": "seg-" + body["name"]})
        if p == "/broadcasts" and method == "GET":
            return js({"data": self.b, "has_more": False})
        if p == "/broadcasts" and method == "POST":
            self.b.append({"id": f"b{len(self.b)}", "name": body["name"], "status": "draft", "body": body})
            return js({"id": self.b[-1]["id"]})
        mt = re.match(r"/broadcasts/([^/]+)(/send)?$", p)
        if mt:
            bb = next(x for x in self.b if x["id"] == mt.group(1))
            if method == "DELETE":
                self.b.remove(bb)
                return js({"deleted": True})
            if mt.group(2):
                bb["status"] = "queued"
            return js(bb)
        if p == "/contacts" and method == "GET":
            seg = re.search(r"segment_id=([^&]+)", path).group(1)
            return js({"data": [{"id": x["id"], "email": e, "unsubscribed": x.get("unsubscribed", False)}
                                for e, x in self.c.items() if seg in x.get("segs", set())], "has_more": False})
        if p == "/contacts" and method == "POST":
            if body["email"] in self.c:
                return 409, '{"message":"exists"}', 0
            self.c[body["email"]] = {"id": "c" + body["email"], "email": body["email"], "unsubscribed": False,
                                     "segs": {s["id"] for s in body.get("segments", [])}, "props": body.get("properties", {})}
            return js({"id": "c" + body["email"]})
        mt = re.match(r"/contacts/([^/]+)(?:/segments/([^/]+))?$", p)
        if mt:
            key = mt.group(1).replace("%2B", "+")
            x = self.c.get(key) or next((v for v in self.c.values() if v["id"] == key), None)
            if not x:
                return 404, "{}", 0
            if mt.group(2):
                (x["segs"].add if method == "POST" else x["segs"].discard)(mt.group(2))
                return js({"ok": True})
            if method == "DELETE":
                del self.c[x["email"]]
                return js({"deleted": True})
            if method == "PATCH":
                x.setdefault("props", {}).update(body.get("properties", {}))
                return js({"id": x["id"]})
            return js({"id": x["id"], "email": x["email"], "unsubscribed": x.get("unsubscribed", False)})
        return 404, "{}", 0


def api(fake):
    return B.Api("k", http=fake, sleep=lambda s: None)


SEG = "seg-kr-morning"
rows = [{"id": 1, "email": "a@example.com", "codes": ["1111"], "last_sent": None},
        {"id": 2, "email": "b@example.com", "codes": [], "last_sent": "2026-11-10T22:31:00+00:00"},   # JST 11/11 7:31＝今日もう受け取った
        {"id": 3, "email": "c@example.com", "codes": ["3333"], "last_sent": None},
        {"id": 4, "email": "d+x@example.com", "codes": [], "last_sent": None}]
contacts = [{"id": "ca", "email": "a@example.com", "segs": {SEG}},
            {"id": "cb", "email": "b@example.com", "segs": {SEG}},
            {"id": "cz", "email": "z@example.com", "segs": {SEG}},                         # サイトで止めた人
            {"id": "cc", "email": "c@example.com", "segs": {SEG}, "unsubscribed": True},   # Resend で解除した人
            {"id": "cd", "email": "d+x@example.com", "segs": set()},                       # よそで作られた連絡先
            {"id": "ce", "email": "e@example.com", "segs": set(), "unsubscribed": True}]   # 前に解除した人（サイトでまた申し込んだ）
rows = rows + [{"id": 5, "email": "e@example.com", "codes": [], "last_sent": None}]

# ─── 突き合わせ（API を呼ばない）
P = B.plan_sync(rows, [{"email": c["email"], "id": c["id"], "unsubscribed": c.get("unsubscribed", False)} for c in contacts if SEG in c["segs"]], T)
eq([r["id"] for r in P["update"]], [1], "両方にいる人は更新")
eq([r["id"] for r in P["create"]], [4, 5], "区分にいない人は足す候補")
P2 = B.plan_sync(rows, [{"email": "a@example.com", "id": "ca", "unsubscribed": False}], T, sent_ids={1})
eq(([r["id"] for r in P2["update"]], [c["email"] for c in P2["remove"]]), ([], ["a@example.com"]), "この走りで通常メールを送れた人は区分から外す")
ok(1 not in [r["id"] for r in P2["create"]], "通常メールを送れた人は足さない")
eq([(r and r["id"], c["email"]) for r, c in P["unsub"]], [(3, "c@example.com")], "解除した人")
eq(sorted(c["email"] for c in P["remove"]), ["b@example.com", "z@example.com"], "止めた人・今日もう受け取った人は外す")

# ─── on: 全部の流れ
fk = Fake(contacts, segs=[{"id": SEG, "name": "kr-morning"}])
marked, dropped, logs = [], [], []
res = B.run("on", F, rows, api(fk), T, mark=marked.extend, drop=dropped.append, log=logs.append)
eq(res, {"state": "sent", "n": 2}, "送った")
eq(sorted(marked), [1, 4], "区分に入った人だけ last_sent")
eq([r["id"] for r in dropped], [3], "Resend の解除を kr_notify に戻す（行を消す）")
ok("c@example.com" in fk.c and SEG not in fk.c["c@example.com"]["segs"] and fk.c["c@example.com"]["unsubscribed"],
   "解除した人は区分から外すだけ（チーム共通の連絡先は消さない・解除のまま）")
ok(not any(c[0] == "DELETE" and re.match(r"/contacts/[^/]+$", c[1]) for c in fk.calls), "連絡先を消す口は呼ばない")
ok(not any(isinstance(c[2], dict) and "unsubscribed" in c[2] for c in fk.calls), "unsubscribed には触らない")
ok(SEG not in fk.c["e@example.com"]["segs"] and 5 not in marked, "前に解除した人は二度と区分に足さない")
ok(SEG not in fk.c["z@example.com"]["segs"] and SEG not in fk.c["b@example.com"]["segs"], "区分から外す")
ok(SEG in fk.c["d+x@example.com"]["segs"] and fk.c["d+x@example.com"]["props"]["kr_mine"] == B.NO_CODES_LINE, "よその連絡先は区分に足して1行を入れる")
ok(fk.c["a@example.com"]["props"]["kr_mine"].startswith("11/11 の出来事：甲"), "1行を更新")
bc = [x for x in fk.b if x["name"] == "kr-morning-2026-11-11"]
ok(len(bc) == 1 and bc[0]["status"] == "queued" and bc[0]["body"]["segment_id"] == SEG and bc[0]["body"]["from"] == N.FROM, "今日の名前で1通")
ok(not any("@" in x for x in logs), "ログにメールアドレスを出さない")
ok(all(set(c[2]) <= {"email", "properties", "segments"} for c in fk.calls if c[0] == "POST" and c[1] == "/contacts"), "渡すのはメールと1行だけ")
ok(any(c[1] == "/contacts/d%2Bx@example.com/segments/" + SEG for c in fk.calls), "メールの + は符号化")

# 解除した人が次の朝もいる（区分の外・解除のまま）→ 足さない
res = B.run("on", F, rows, api(Fake(list(fk.c.values()))), "2026-11-12", mark=lambda x: None, drop=lambda r: None, log=lambda s: None)
ok(res["state"] in ("sent", "already"), "次の朝も動く")

# 走り直し: 今日の名前がもう送られている → 二重に送らない
n_b = len(fk.b)
marked = []
res = B.run("on", F, rows, api(fk), T, mark=marked.extend, drop=dropped.append, log=logs.append)
eq((res["state"], len(fk.b)), ("already", n_b), "二重に送らない")
ok(not any(c[0] == "POST" and c[1].endswith("/send") for c in fk.calls[-3:]), "送る口を呼ばない")
ok(2 not in marked, "今日もう受け取った人は書き直さない")

# 前の走りの下書きは消して作り直す
fk = Fake(contacts, broadcasts=[{"id": "old", "name": "kr-morning-2026-11-11", "status": "draft"}], segs=[{"id": SEG, "name": "kr-morning"}])
res = B.run("on", F, rows, api(fk), T, mark=lambda x: None, drop=lambda r: None, log=lambda s: None)
ok(res["state"] == "sent" and not any(x["id"] == "old" for x in fk.b), "下書きは消して作り直す")

# 区分が無ければ作る
fk = Fake()
res = B.run("on", F, rows[:1], api(fk), T, mark=lambda x: None, drop=lambda r: None, log=lambda s: None)
ok(res["state"] == "sent" and fk.segs[0]["name"] == "kr-morning", "区分が無ければ作る")

# ─── 失敗の落ち方
# 鍵の権限が無い（Sending access）→ 作る前に止まる＝通常メールに落とす
fk = Fake(contacts, segs=[{"id": SEG, "name": "kr-morning"}], fail={("POST", "/contact-properties"): 401})
eq(B.run("on", F, rows, api(fk), T, mark=lambda x: None, drop=lambda r: None, log=lambda s: None)["state"], "fallback", "401 は落とす")
ok(not any(c[1] == "/broadcasts" and c[0] == "POST" for c in fk.calls), "一斉配信は作らない")
# 一覧を読めない → 二重を防げないので作らない
fk = Fake(contacts, segs=[{"id": SEG, "name": "kr-morning"}], fail={("GET", "/broadcasts"): 500})
eq(B.run("on", F, rows, api(fk), T, mark=lambda x: None, drop=lambda r: None, log=lambda s: None)["state"], "fallback", "一覧の失敗は落とす")
eq(sum(1 for c in fk.calls if c[0] == "GET" and c[1].startswith("/broadcasts")), 4, "5xx は3回までやり直す")
# 連絡先の更新が多く失敗 → 作らない
fk = Fake(contacts, segs=[{"id": SEG, "name": "kr-morning"}], fail={("PATCH", "/contacts/"): 500, ("POST", "/contacts"): 500})
many = [{"id": 10 + i, "email": f"u{i}@example.com", "codes": [], "last_sent": None} for i in range(10)]
eq(B.run("on", F, many, api(fk), T, mark=lambda x: None, drop=lambda r: None, log=lambda s: None)["state"], "fallback", "更新の失敗が多ければ落とす")
# 作る口の失敗 → 落とす
fk = Fake(contacts, segs=[{"id": SEG, "name": "kr-morning"}], fail={("POST", "/broadcasts"): 422})
eq(B.run("on", F, rows, api(fk), T, mark=lambda x: None, drop=lambda r: None, log=lambda s: None)["state"], "fallback", "作れなければ落とす")
# 送る口が 5xx で、確かめても下書きのまま → 消して落とす
fk = Fake(contacts, segs=[{"id": SEG, "name": "kr-morning"}], fail={("POST", "/broadcasts/b0/send"): 500})
marked = []
eq(B.run("on", F, rows, api(fk), T, mark=marked.extend, drop=lambda r: None, log=lambda s: None)["state"], "fallback", "下書きのままなら落とす")
eq((marked, fk.b), ([], []), "落としたときは last_sent を書かず、下書きを消す")
# 送る口も確かめる口も通じない → 送れたか分からない（落とさない）
fk = Fake(contacts, segs=[{"id": SEG, "name": "kr-morning"}], fail={("POST", "/broadcasts/b0/send"): 0, ("GET", "/broadcasts/b0"): 0})
marked = []
eq(B.run("on", F, rows, api(fk), T, mark=marked.extend, drop=lambda r: None, log=lambda s: None)["state"], "unknown", "分からないときは落とさない")
eq(marked, [], "分からないときは last_sent を書かない")

# ─── me: 本人だけの試しの区分。kr_notify は書かない
fk = Fake(contacts)
marked, dropped = [], []
res = B.run("me", F, rows, api(fk), T, mark=marked.extend, drop=dropped.append, notify_to="a@example.com", log=lambda s: None)
eq(res["state"], "sent", "試しの1通")
ok(fk.segs[0]["name"] == "kr-morning-test" and fk.b[0]["name"] == "kr-morning-test-2026-11-11", "試しの区分・試しの名前")
eq((marked, dropped), ([], []), "試しでは kr_notify を書かない")
eq(sorted(e for e, x in fk.c.items() if "seg-kr-morning-test" in x["segs"]), ["a@example.com"], "試しの区分は本人だけ")
eq(B.run("me", F, rows, api(Fake()), T, notify_to="", log=lambda s: None)["state"], "skip", "NOTIFY_TO が無ければ送らない")

# ─── dry-run: API を呼ばない
fk = Fake()
logs = []
eq(B.run("dry-run", F, rows, api(fk), T, log=logs.append)["state"], "dry", "dry-run")
eq(fk.calls, [], "dry-run は Resend を呼ばない")
ok("出来事あり 1人" in logs[0] and not any("@" in x or "甲" in x for x in logs), "ログは種類ごとの人数だけ（1行もメールも出さない）")

# ─── 鍵（2026-12-12）: 一斉配信は RESEND_FULL_KEY（無ければ RESEND_API_KEY）。値はログに出さない
SECRET_FULL, SECRET_SEND = "re_FULL_dummy_123", "re_SEND_dummy_456"
eq(B.broadcast_key({"RESEND_FULL_KEY": SECRET_FULL, "RESEND_API_KEY": SECRET_SEND}), (SECRET_FULL, "RESEND_FULL_KEY"), "FULL があれば FULL")
eq(B.broadcast_key({"RESEND_FULL_KEY": "  ", "RESEND_API_KEY": SECRET_SEND}), (SECRET_SEND, "RESEND_API_KEY"), "FULL が空なら今までの鍵に落ちる")
eq(B.broadcast_key({}), ("", "RESEND_API_KEY"), "どちらも無ければ空")
eq(B.key_line({"RESEND_FULL_KEY": SECRET_FULL}), "RESEND_FULL_KEY: あり", "あり")
eq(B.key_line({}), "RESEND_FULL_KEY: なし", "なし")
# dry-run: API は呼ばず、鍵の有無だけを1行（値は出さない）
for env, want in (({"RESEND_FULL_KEY": SECRET_FULL}, "RESEND_FULL_KEY: あり"), ({"RESEND_API_KEY": SECRET_SEND}, "RESEND_FULL_KEY: なし")):
    fk, logs = Fake(), []
    B.run("dry-run", F, rows, B.Api(SECRET_FULL, http=fk, sleep=lambda s: None), T, log=logs.append, env=env)
    ok(want in logs and fk.calls == [], f"dry-run の鍵の1行（{want}）")
    ok(not any(SECRET_FULL in x or SECRET_SEND in x for x in logs), "dry-run のログに鍵の値が無い")
# 権限が足りない（401/403）: 最初の API で止まる → fallback・決まった1行・値は出さない
for st_ng, where in ((401, ("POST", "/contact-properties")), (403, ("POST", "/contact-properties")), (403, ("GET", "/segments"))):
    for mode_ in ("me", "on", "all"):
        fk, logs = Fake(contacts, segs=[{"id": SEG, "name": "kr-morning"}], fail={where: st_ng}), []
        res = B.run(mode_, F, rows, B.Api(SECRET_SEND, http=fk, sleep=lambda s: None), T, mark=lambda x: None, drop=lambda r: None,
                    notify_to="a@example.com", log=logs.append, env={"RESEND_API_KEY": SECRET_SEND})
        eq(res["state"], "fallback", f"{mode_}・{st_ng} {where[1]} は落とす（誰にも届いていない）")
        ok(sum(B.AUTH_MSG in x for x in logs) == 1, f"{mode_}・{st_ng}: 権限の1行")
        ok(not any(SECRET_SEND in x or SECRET_FULL in x for x in logs), f"{mode_}・{st_ng}: ログに鍵の値が無い")
        ok(not any(c[0] == "POST" and c[1].startswith("/broadcasts") for c in fk.calls), f"{mode_}・{st_ng}: 一斉配信は作らない")
# 5xx（権限の問題ではない）は権限の1行を出さない
fk, logs = Fake(contacts, segs=[{"id": SEG, "name": "kr-morning"}], fail={("GET", "/broadcasts"): 500}), []
B.run("on", F, rows, api(fk), T, mark=lambda x: None, drop=lambda r: None, log=logs.append)
ok(not any(B.AUTH_MSG in x for x in logs), "5xx では権限の1行を出さない")

# ─── 2026-12-17 区分を作れない（400）: 理由をログに出す・試しの区分を空ける・通常メールで全員に届いたら失敗にしない
# 理由の本文: name と message だけ。メールアドレス・鍵らしい文字は伏せ、長さを切る
why = B.err_text(json.dumps({"statusCode": 400, "name": "validation_error",
                             "message": "Segment limit reached for owner@example.com (key re_ABCdef123456)"}))
ok(why.startswith("validation_error: Segment limit reached"), "理由は name: message")
ok("@" not in why and "re_ABCdef" not in why and "<email>" in why and "<key>" in why, "理由のメールアドレス・鍵は伏せる")
eq(len(B.err_text("x" * 2000)), B.SEG_WHY_MAX, "理由は長さを切る")
eq(B.err_text("bad\ngateway"), "bad gateway", "JSON でない本文は改行をつぶしてそのまま")
eq(B.err_text(None), "", "本文が無ければ空")
a_ = api(Fake(fail={("GET", "/x"): (400, '{"name":"validation_error","message":"m"}')}))
a_.call("GET", "/x")
eq(a_.why(), "・理由 validation_error: m", "失敗の理由を覚える")
a_.http = Fake()
a_.call("GET", "/segments")
eq(a_.why(), "", "成功したら理由を消す")

# 本番の区分を作る口が 400 → 理由と区分の数・ヒントをログに出して落とす（誰にも届いていない）
body400 = json.dumps({"statusCode": 400, "name": "validation_error", "message": "You have reached the maximum number of segments"})
others = [{"id": "s1", "name": "General"}, {"id": "s2", "name": "rt-login"}, {"id": "s3", "name": "news"}]
fk, logs = Fake(contacts, segs=list(others), fail={("POST", "/segments"): (400, body400)}), []
res = B.run("on", F, rows, api(fk), T, mark=lambda x: None, drop=lambda r: None, log=logs.append)
eq(res["state"], "fallback", "区分を作れなければ落とす")
ln = next((x for x in logs if "区分 kr-morning を作れない（400" in x), "")
ok("validation_error: You have reached the maximum number of segments" in ln and "今ある区分 3個" in ln and B.SEG_HINT in ln,
   "400 の理由・区分の数・ヒントがログに出る")
ok(ln.startswith("::warning::") and not any(x.startswith("::error::") for x in logs), "ここでは警告（失敗の表示は呼び出し側が決める）")
ok(not any("@" in x for x in logs), "ログにメールアドレスを出さない")
eq([x["id"] for x in fk.segs], ["s1", "s2", "s3"], "よその区分は消さない")

# 本番（on）で kr-morning が無く、試しの区分がある → 試しの区分を消して1つ空けてから作る
TEST = {"id": "seg-kr-morning-test", "name": "kr-morning-test"}
fk, logs = Fake(contacts, segs=others[:2] + [dict(TEST)],
                broadcasts=[{"id": "t1", "name": "kr-morning-test-2026-12-15", "status": "sent"}]), []
res = B.run("on", F, rows, api(fk), T, mark=lambda x: None, drop=lambda r: None, log=logs.append)
eq(res["state"], "sent", "試しの区分を空けて本番の区分で送った")
eq(sorted(x["name"] for x in fk.segs), ["General", "kr-morning", "rt-login"], "試しの区分だけ消えて、本番の区分ができた")
ok(any("試しの区分 kr-morning-test を消した" in x for x in logs), "消したことをログに1行")
ok(not any(c[0] == "DELETE" and re.match(r"/contacts/[^/]+$", c[1]) for c in fk.calls), "区分を消しても連絡先は消さない")
# 2日目: もう kr-morning がある → 作らない・消さない（使い回す）
fk.calls.clear()
B.run("on", F, rows, api(fk), "2026-11-12", mark=lambda x: None, drop=lambda r: None, log=lambda s: None)
ok(not any(c[1].startswith("/segments") and c[0] in ("POST", "DELETE") for c in fk.calls), "区分があれば使い回す（作らない・消さない）")
# 試しの一斉配信が送信中 → 試しの区分は消さない
fk, logs = Fake(contacts, segs=[dict(TEST)], broadcasts=[{"id": "t1", "name": "kr-morning-test-2026-11-11", "status": "queued"}]), []
B.run("on", F, rows, api(fk), T, mark=lambda x: None, drop=lambda r: None, log=logs.append)
ok(any(x["name"] == "kr-morning-test" for x in fk.segs), "送信中の試しの区分は消さない")
# me（試し）は本番の区分に触らない・試しの区分は消さない
fk = Fake(contacts, segs=[{"id": SEG, "name": "kr-morning"}, dict(TEST)])
eq(B.run("me", F, rows, api(fk), T, notify_to="a@example.com", log=lambda s: None)["state"], "sent", "me は試しの区分を使い回す")
ok(not any(c[0] in ("POST", "DELETE") and c[1].startswith("/segments") for c in fk.calls), "me は区分を作らない・消さない")
ok(fk.b[-1]["body"]["segment_id"] == "seg-kr-morning-test", "me は本番の区分に送らない")

# ─── フラグ
eq([B.mode_of(x) for x in ("", "off", "ON", " dry-run ", "me", "all", "yes")], ["", "", "on", "dry-run", "me", "all", ""], "フラグの読み方（知らない値は今までどおり）")


# ─── on（併用）: 出来事のある人は通常メール・ほかは一斉配信（notify_morning.run_live）
class Post:
    """通常メールの偽物（/emails/batch）。送った宛先を覚える"""
    def __init__(self):
        self.to = []

    def __call__(self, key, path, body, idem=None):
        self.to += [x["to"][0] for x in (body if isinstance(body, list) else [body])]
        return 200, "{}", 0


def todo_rows(rs):
    return [(r, N.compose(F, r.get("codes") or [], "t" * 64), None) for r in rs]


H = [{"id": 1, "email": "a@example.com", "codes": ["1111"], "last_sent": None},     # 出来事あり
     {"id": 2, "email": "b@example.com", "codes": ["2222"], "last_sent": None},     # 出来事あり
     {"id": 3, "email": "c@example.com", "codes": ["3333"], "last_sent": None},     # 銘柄あり・出来事なし
     {"id": 4, "email": "d@example.com", "codes": [], "last_sent": None}]           # 銘柄なし
real_cap = N.DAILY_CAP


def live(bmode, cap, fake, post):
    N.DAILY_CAP = cap
    marked = []
    st = N.run_live(bmode, F, H, todo_rows(H), T, "k", api=api(fake), post=post, mark=marked.extend, drop=lambda r: None, sleep=lambda s: None)
    N.DAILY_CAP = real_cap
    inseg = sorted(e for e, x in fake.c.items() if SEG in x["segs"])
    return st, sorted(post.to), inseg, sorted(marked)


fk, po = Fake(), Post()
st, to, inseg, marked = live("on", 60, fk, po)
eq(st, "sent", "併用で送った")
eq(to, ["a@example.com", "b@example.com"], "出来事のある人は通常メール")
eq(inseg, ["c@example.com", "d@example.com"], "出来事なし・銘柄なしの人は一斉配信")
ok(not set(to) & set(inseg), "二重に届かない（通常メールの人は区分にいない）")
eq(marked, [1, 2, 3, 4], "全員 last_sent")
ok(N.compose(F, ["1111"], "t" * 64)["subject"].startswith("【株レーダー】甲"), "通常メールの件名は銘柄名つきのまま（#1070）")

# 上限からあふれた人は一斉配信へ（同じ区分に前日からいた人も）
fk, po = Fake([{"id": "ca", "email": "a@example.com", "segs": {SEG}}, {"id": "cb", "email": "b@example.com", "segs": {SEG}}]), Post()
st, to, inseg, marked = live("on", 1, fk, po)
eq(len(to), 1, "上限1なら通常メールは1人")
over = ({"a@example.com", "b@example.com"} - set(to)).pop()
ok(over in inseg and to[0] not in inseg, "あふれた人は一斉配信・通常メールの人は区分から外れる")
eq(sorted(inseg), sorted([over, "c@example.com", "d@example.com"]), "一斉配信は残りの全員")
# あふれる人は日によって変わる（同じ人に偏らない）
picks = {B.split_rich(todo_rows(H), f"2026-11-{d:02d}", 1)[0][0][0]["id"] for d in range(1, 31)}
eq(picks, {1, 2}, "30日のうちに両方が通常メールを受け取る")

# 通常メールが送れなかった人は一斉配信へ回る
class PostNG(Post):
    def __call__(self, key, path, body, idem=None):
        return 422, "bad", 0


fk, po = Fake(), PostNG()
st, to, inseg, marked = live("on", 60, fk, po)
eq(inseg, ["a@example.com", "b@example.com", "c@example.com", "d@example.com"], "通常メールに失敗した人も一斉配信で届く")

# all: 全員を一斉配信
fk, po = Fake(), Post()
st, to, inseg, marked = live("all", 60, fk, po)
eq((st, to, len(inseg)), ("sent", [], 4), "all は全員を一斉配信")

# 一斉配信を作る前に止まったら、まだ送っていない人を通常メールの残りの枠で（出来事のある人から）
fk, po = Fake(fail={("POST", "/contact-properties"): 401}), Post()
st, to, inseg, marked = live("on", 3, fk, po)
eq(st, "fallback", "落とした")
eq(len(to), 3, "上限3なら通常メールは合わせて3人")
ok({"a@example.com", "b@example.com"} <= set(to) and len(set(to)) == 3, "落としても二重に送らない")

# 2026-12-17 落としたあと、通常メールで残りの全員に送れた → fallback_sent（ワークフローは失敗にしない）
fk, po = Fake(fail={("POST", "/segments"): (400, body400)}), Post()
st, to, inseg, marked = live("on", 60, fk, po)
eq((st, len(to), marked), ("fallback_sent", 4, [1, 2, 3, 4]), "通常メールで全員に届いたら fallback_sent")
# 通常メールにも失敗した人がいる → fallback（失敗の表示）
fk, po = Fake(fail={("POST", "/segments"): (400, body400)}), PostNG()
st, to, inseg, marked = live("on", 60, fk, po)
eq(st, "fallback", "通常メールでも送れなかった人がいれば失敗のまま")

# run_live: 一斉配信は bkey（RESEND_FULL_KEY）、通常メールは api_key（RESEND_API_KEY）
seen_keys = []
real_api = B.Api


class KeyApi(real_api):
    def __init__(self, key, http=None, sleep=None, gap=0):
        seen_keys.append(key)
        super().__init__(key, http=Fake(), sleep=lambda s: None, gap=0)


class PostKey(Post):
    def __init__(self):
        super().__init__()
        self.keys = []

    def __call__(self, key, path, body, idem=None):
        self.keys.append(key)
        return super().__call__(key, path, body, idem)


B.Api = KeyApi
try:
    po = PostKey()
    N.DAILY_CAP = 60
    N.run_live("on", F, H, todo_rows(H), T, SECRET_SEND, post=po, mark=lambda x: None, drop=lambda r: None, sleep=lambda s: None, bkey=SECRET_FULL)
    eq(seen_keys, [SECRET_FULL], "一斉配信の API は RESEND_FULL_KEY")
    ok(po.keys and set(po.keys) == {SECRET_SEND}, "通常メールは RESEND_API_KEY のまま")
    seen_keys.clear()
    N.run_live("all", F, H, todo_rows(H), T, SECRET_SEND, post=PostKey(), mark=lambda x: None, drop=lambda r: None, sleep=lambda s: None, bkey="")
    eq(seen_keys, [SECRET_SEND], "RESEND_FULL_KEY が無ければ今までの鍵")
finally:
    B.Api = real_api
    N.DAILY_CAP = real_cap

print("OK" if not NG else f"{NG} 件 NG")
sys.exit(1 if NG else 0)
