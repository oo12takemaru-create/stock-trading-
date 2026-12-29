/**
 * 休場日の表（src/holidays.js）の試験（2026-12-29）。
 *   node --test cron-worker/test/holidays.test.mjs
 *
 * 2027年分が元日しか無いまま年末になり、1/11（成人の日）を営業日として動くところだった。
 * 祝日法どおりの計算との突き合わせは tests/test_holiday_table.py（Python 側）。
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.js";
import { HOLIDAYS, KNOWN_YEARS, isKnownYear, isTradingDay } from "../src/holidays.js";

const day = (s) => new Date(`${s}T00:00:00Z`);

test("申告した年は全部うまっている（年始・年末・10件以上）。申告していない年の日付は無い", () => {
  for (const y of KNOWN_YEARS) {
    const n = [...HOLIDAYS].filter((d) => d.startsWith(`${y}-`)).length;
    assert.ok(n >= 10, `${y} 年が ${n} 件しか無い`);
    for (const md of ["01-01", "01-02", "01-03", "12-31"]) {
      assert.equal(isTradingDay(day(`${y}-${md}`)), false, `${y}-${md} は年末年始の休場`);
    }
  }
  const stray = [...HOLIDAYS].filter((d) => !isKnownYear(d));
  assert.deepEqual(stray, [], "表にあるのに KNOWN_YEARS に無い年");
});

test("土日は表に書かない・実在する日付だけ", () => {
  for (const d of HOLIDAYS) {
    assert.equal(day(d).toISOString().slice(0, 10), d);
    assert.ok(![0, 6].includes(day(d).getUTCDay()), `${d} は土日`);
  }
});

/** その日の 00:00〜23:45（JST）に Worker が起こすワークフロー（通信は差し替え） */
async function firedOn(ymd) {
  const fired = new Set();
  const keep = { fetch: globalThis.fetch, log: console.log, warn: console.warn, error: console.error };
  console.log = console.warn = console.error = () => {};
  globalThis.fetch = async (url) => {
    const m = String(url).match(/repos\/[^/]+\/([^/]+)\/actions\/workflows\/([\w.-]+)\/(runs|dispatches)/);
    if (m && m[3] === "dispatches") {
      fired.add(m[1] === "kaburadar" ? `kaburadar:${m[2]}` : m[2]);
      return { status: 204, text: async () => "" };
    }
    return { ok: true, status: 200, json: async () => ({ workflow_runs: [] }), text: async () => "" };
  };
  try {
    const pending = [];
    for (let h = 0; h < 24; h++) {
      for (const mi of [0, 5, 15, 30, 35, 40, 45]) {
        const scheduledTime = day(ymd).getTime() + ((h - 9) * 60 + mi) * 60000;
        await worker.scheduled({ scheduledTime }, { GH_PAT: "x" }, { waitUntil: (p) => pending.push(p) });
      }
    }
    await Promise.all(pending);
  } finally {
    globalThis.fetch = keep.fetch;
    Object.assign(console, { log: keep.log, warn: keep.warn, error: keep.error });
  }
  return fired;
}

test("年末年始と2027年の祝日: 相場のワークフローを起こす日・起こさない日", async () => {
  const want = {
    "2026-12-30": true, "2026-12-31": false, "2027-01-01": false,
    "2027-01-04": true, "2027-01-08": true, "2027-01-11": false, "2027-01-12": true,
    "2027-02-11": false, "2027-02-23": false, "2027-03-22": false, "2027-03-23": true,
    "2027-05-06": true, "2027-09-20": false, "2027-09-21": true, "2027-09-22": true, "2027-09-23": false,
    "2027-12-30": true, "2027-12-31": false,
  };
  for (const [d, open] of Object.entries(want)) {
    const f = await firedOn(d);
    for (const w of ["pipeline-morning.yml", "daily-signal.yml", "realtime-signal.yml", "heatmap.yml", "pipeline-daily.yml", "notify-morning.yml"]) {
      assert.equal(f.has(w), open, `${d} の ${w}`);
    }
    assert.ok(f.has("quiz-daily.yml") && f.has("ai-morning-prep.yml"), `${d}: 休場日も動くもの`);
  }
});
