// node --test "test/*.test.mjs"
import test from "node:test";
import assert from "node:assert/strict";
import { build, buildOne, cadence, tzOffset, sig, rnd, groups, ITEMS } from "../src/build.js";

const J = (s) => Date.parse(s);   // "2026-11-20T10:00:00+09:00" など
function spark(symbol, tsList, closes, meta) {
  return { symbol, response: [{ meta: { symbol, ...meta }, timestamp: tsList.map((x) => x / 1000), indicators: { quote: [{ close: closes }] } }] };
}
function series(fromMs, n, ivMin, start, step) {
  const t = [], c = [];
  for (let i = 0; i < n; i++) { t.push(fromMs + i * ivMin * 60000); c.push(start + i * step); }
  return { t, c };
}

test("間隔: 平日の日本の取引時間は5分・夜は15分・週末は60分", () => {
  assert.equal(cadence(J("2026-11-20T08:44:00+09:00")), 15);
  assert.equal(cadence(J("2026-11-20T08:45:00+09:00")), 5);
  assert.equal(cadence(J("2026-11-20T15:44:00+09:00")), 5);
  assert.equal(cadence(J("2026-11-20T15:45:00+09:00")), 15);
  assert.equal(cadence(J("2026-11-21T06:30:00+09:00")), 15);   // 土曜の朝（米国の金曜の引けまで）
  assert.equal(cadence(J("2026-11-21T07:00:00+09:00")), 60);
  assert.equal(cadence(J("2026-11-22T12:00:00+09:00")), 60);
  assert.equal(cadence(J("2026-11-23T08:44:00+09:00")), 60);   // 月曜の朝
});

test("夏時間", () => {
  assert.equal(tzOffset("America/New_York", J("2026-07-01T00:00:00Z")), -240);
  assert.equal(tzOffset("America/New_York", J("2026-11-20T00:00:00Z")), -300);
  assert.equal(tzOffset("Europe/London", J("2026-07-01T00:00:00Z")), 60);
  assert.equal(tzOffset("Europe/Berlin", J("2026-11-20T00:00:00Z")), 60);
});

test("丸めは market_board_1d.py と同じ", () => {
  assert.equal(sig(56436.6484375), 56437);
  assert.equal(sig(1.098234), 1.0982);
  assert.equal(rnd(159.2345, "fx"), 159.23);
  assert.equal(rnd(5.0523, "rate"), 5.052);
});

test("日経平均: 取引の途中は fin=0・時刻は取得元の値の時刻・前日終値は収集側のファイルを正に", () => {
  const now = J("2026-11-20T10:31:00+09:00");
  const s = series(J("2026-11-20T09:00:00+09:00"), 18, 5, 100, 1);   // 9:00〜10:25
  const res = spark("^N225", s.t, s.c, { regularMarketPrice: 118.5, regularMarketTime: J("2026-11-20T10:27:00+09:00") / 1000, chartPreviousClose: 90, regularMarketDayHigh: 119, regularMarketDayLow: 99 });
  const base = { n225: { id: "n225", ok: 1, d: "2026-11-19", fin: 1, pc: 95, last: 100 } };
  const r = buildOne(ITEMS[0], { t: s.t.map((x) => x / 1000), c: s.c, meta: res.response[0].meta }, 5, now, base);
  assert.equal(r.ok, 1);
  assert.equal(r.fin, 0);
  assert.equal(r.d, "2026-11-20");
  assert.equal(r.tj, "2026-11-20T10:27+09:00");
  assert.equal(r.pc, 100);                // 前の取引日の引けまでの last
  assert.equal(r.last, 118.5);
  assert.equal(r.pct, 18.5);
  assert.equal(r.c.length, 18);           // 今の足の中なので置きかえ（点は増えない）
  assert.equal(r.c[17], 118.5);
});

test("日経平均: 引け後は fin=1・「15:30まで」", () => {
  const now = J("2026-11-20T16:00:00+09:00");
  const s = series(J("2026-11-20T09:00:00+09:00"), 78, 5, 100, 0.1);   // 9:00〜15:25 と 15:30 の足
  const meta = { regularMarketPrice: 108, regularMarketTime: J("2026-11-20T15:45:00+09:00") / 1000, chartPreviousClose: 101 };
  const r = buildOne(ITEMS[0], { t: s.t.map((x) => x / 1000), c: s.c, meta }, 5, now, null);
  assert.equal(r.fin, 1);
  assert.equal(r.te, "15:30");
  assert.equal(r.last, 108);
  assert.equal(r.pc, 101);
});

test("ドル円: 直近24時間・基準は24時間前", () => {
  const now = J("2026-11-20T22:00:00+09:00");
  const s = series(J("2026-11-19T09:00:00+09:00"), 150, 15, 150, 0.05);
  const meta = { regularMarketPrice: 157.5, regularMarketTime: J("2026-11-20T21:58:00+09:00") / 1000 };
  const r = buildOne(ITEMS[15], { t: s.t.map((x) => x / 1000), c: s.c, meta }, 15, now, { usdjpy: { ok: 1, d: "2026-11-20", pc: 1 } });
  assert.equal(r.ok, 1);
  assert.equal(r.roll, 24);
  assert.equal(r.fin, 0);
  assert.ok(r.c.length <= 97);
  assert.notEqual(r.pc, 1);               // roll は収集側の値で上書きしない
});

test("全体: 取れない本は ok=0 で残す・2つの呼び方に全部の記号が入る", () => {
  const g = groups();
  assert.equal(g[0].symbols.length + g[1].symbols.length, ITEMS.length);
  const out = build([{ spark: { result: [] } }, { err: 429 }], J("2026-11-20T10:00:00+09:00"), null);
  assert.equal(out.ok, 0);
  assert.equal(out.items.length, ITEMS.length);
  assert.equal(out.every, 5);
});

test("米国株の先物3本（2026-12-19）: 2日分の15分足の呼び方に入る・先の並びの番号は変えない", () => {
  const g = groups();
  for (const t of ["YM=F", "ES=F", "NQ=F"]) {
    assert.ok(g[1].symbols.includes(t));
    assert.ok(!g[0].symbols.includes(t));
  }
  assert.equal(ITEMS[0][0], "n225");
  assert.equal(ITEMS[3][0], "nkf");
  assert.equal(ITEMS[15][0], "usdjpy");
  assert.equal(ITEMS[22][0], "btc");
  assert.deepEqual(ITEMS.slice(-3).map((x) => x[0]), ["ymf", "esf", "nqf"]);
  assert.ok(g[1].symbols.length <= 20);   // 1回の spark の記号数を増やしすぎない（目安 20 以下）
});

test("S&P500先物: 米東部 18:00 からが翌日の取引日・前日終値は清算値・夜の途中は fin=0", () => {
  const spec = ITEMS.find((x) => x[0] === "esf");
  const now = J("2026-12-17T23:10:00+09:00");                       // 米東部 12/17 9:10（冬）
  const s = series(J("2026-12-16T07:00:00+09:00"), 160, 15, 7000, 0.5); // 12/16 17:00 ET 〜 12/17 22:45 JST
  const meta = { regularMarketPrice: 7080.25, regularMarketTime: J("2026-12-17T23:05:00+09:00") / 1000, previousClose: 7010.5 };
  const r = buildOne(spec, { t: s.t.map((x) => x / 1000), c: s.c, meta }, 15, now, null);
  assert.equal(r.ok, 1);
  assert.equal(r.id, "esf");
  assert.equal(r.tz, "America/New_York");
  assert.equal(r.d, "2026-12-17");
  assert.equal(r.t0, "18:00");
  assert.equal(r.fin, 0);
  assert.equal(r.pc, 7010.5);
  assert.equal(r.last, 7080.25);
  assert.equal(r.pct, Math.round((7080.25 / 7010.5 - 1) * 10000) / 100);
  assert.equal(r.tj, "2026-12-17T23:05+09:00");
});

test("先物3本が取れない（spark に無い）ときは ok=0 で残し、ほかの本は壊れない", () => {
  const now = J("2026-12-17T23:10:00+09:00");
  const s = series(J("2026-12-16T07:00:00+09:00"), 160, 15, 60000, 5);
  const nk = spark("NIY=F", s.t, s.c, { regularMarketPrice: 60800, regularMarketTime: J("2026-12-17T23:05:00+09:00") / 1000, previousClose: 60500 });
  const out = build([{ spark: { result: [] } }, { spark: { result: [nk] } }], now, null);
  assert.equal(out.items.length, ITEMS.length);
  assert.equal(out.items.find((x) => x.id === "nkf").ok, 1);
  for (const id of ["ymf", "esf", "nqf"]) assert.equal(out.items.find((x) => x.id === id).ok, 0);
  assert.equal(out.ok, 1);
});
