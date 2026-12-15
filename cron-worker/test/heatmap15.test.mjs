/**
 * ヒートマップの15分おき（2026-12-04）
 *
 *   1. :15/:45 の回（HEATMAP_QUARTER）が月〜金に cron で発火すること（cron の本数は増やさない）
 *   2. 場中は :00 :15 :30 :45 に heatmap.yml が入り、昼休み・時間外・週末には入らないこと
 *   3. :15/:45 に realtime-signal が今までどおり入っていること（足しても消さない）
 *   4. heatmap.yml が NO_DEDUP に入っていること（入っていないと2回目以降が黙って消える）
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import { targetsFor, HEATMAP_QUARTER, NO_DEDUP } from "../src/index.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const TOML = readFileSync(join(HERE, "../wrangler.toml"), "utf8");

function crons() {
  const m = TOML.match(/crons\s*=\s*\[([\s\S]*?)\]/);
  return [...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]);
}

/** JST "HH:MM"（dow: 0=日〜6=土）にどれかの cron が発火するか。Cloudflare の曜日は 1=日曜（plan.test.mjs と同じ） */
function fires(key, dow) {
  const [h, mi] = key.split(":").map(Number);
  const utcH = (h - 9 + 24) % 24;
  const cfDow = (h < 9 ? (dow + 6) % 7 : dow) + 1;
  const inField = (field, v) =>
    field === "*" ||
    field.split(",").some((part) => {
      const r = part.match(/^(\d+)-(\d+)$/);
      return r ? v >= +r[1] && v <= +r[2] : +part === v;
    });
  return crons().some((c) => {
    const [fm, fh, , , fd] = c.split(/\s+/);
    return inField(fm, mi) && inField(fh, utcH) && inField(fd, cfDow);
  });
}

/** 2026-12-02（水）を基準に、曜日 dow の JST "HH:MM" の targets */
function at(key, dow = 3) {
  const [h, mi] = key.split(":").map(Number);
  const d = new Date(Date.UTC(2026, 11, 2, h, mi)); // targetsFor は JST の壁時計を UTC の欄で受け取る
  d.setUTCDate(d.getUTCDate() + (dow - 3));
  return targetsFor(d).targets;
}

test("cron の本数は3本のまま（増やしていない）", () => {
  assert.equal(crons().length, 3);
});

test(":15/:45 の回は月〜金すべてで発火する", () => {
  for (const k of HEATMAP_QUARTER) {
    assert.match(k, /^\d{2}:(15|45)$/, `${k} は :15/:45 ではない`);
    for (let dow = 1; dow <= 5; dow++) assert.ok(fires(k, dow), `${k} が曜日 ${dow} に発火しない`);
  }
});

test("場中は15分おきに heatmap.yml が入る（昼休みと時間外は入らない）", () => {
  const got = [];
  for (let h = 8; h <= 17; h++) {
    for (const mi of [0, 15, 30, 45]) {
      const k = `${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}`;
      if (at(k).includes("heatmap.yml")) got.push(k);
    }
  }
  assert.deepEqual(got, [
    "09:00", "09:15", "09:30", "09:45", "10:00", "10:15", "10:30", "10:45",
    "11:00", "11:15", "11:30", "11:45",
    "12:30", "12:45", "13:00", "13:15", "13:30", "13:45", "14:00", "14:15", "14:30", "14:45",
    "15:00", "15:15", "15:30", "15:45", "16:00",
  ]);
});

test("週末は :15/:45 でも起こさない", () => {
  for (const dow of [0, 6]) {
    for (const k of ["09:15", "10:45", "15:45"]) assert.ok(!at(k, dow).includes("heatmap.yml"), `${k} 曜日${dow}`);
  }
});

test(":15/:45 でも realtime-signal は今までどおり入る・heatmap.yml は1回だけ", () => {
  for (const k of HEATMAP_QUARTER) {
    const t = at(k);
    assert.ok(t.includes("realtime-signal.yml"), `${k} に realtime-signal が無い`);
    assert.equal(t.filter((w) => w === "heatmap.yml").length, 1, `${k} に heatmap.yml が ${t.length} 本`);
  }
  for (const k of ["09:00", "12:30", "16:00"]) {
    assert.equal(at(k).filter((w) => w === "heatmap.yml").length, 1, `${k} の heatmap.yml が二重`);
  }
});

test("targetsFor を何度呼んでも PLAN を書き換えない（base に push しても共有の配列を汚さない）", () => {
  const before = at("09:00").join(",");
  for (let i = 0; i < 3; i++) at("09:15");
  assert.equal(at("09:00").join(","), before);
  assert.ok(!at("12:00").includes("heatmap.yml"), "12:00 に heatmap.yml が混ざった");
});

test("heatmap.yml は NO_DEDUP に入っている（1日に何度も走るのが正常）", () => {
  assert.ok(NO_DEDUP.has("heatmap.yml"));
});
