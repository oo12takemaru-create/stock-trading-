// 実際の docs/*.json をフィクスチャにして、ネットワーク無しで全ツールを通す。
import { test, before } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { handle } from "../src/server.js";
import { clearCache } from "../src/data.js";
import { NG_WORDS, scrubText } from "../src/legal.js";

const DOCS = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../docs");

// fetch をリポジトリ内ファイル読みに差し替える
before(() => {
  clearCache();
  globalThis.fetch = async (url) => {
    const name = new URL(url).pathname.split("/").pop();
    try {
      const txt = await readFile(path.join(DOCS, name), "utf8");
      return new Response(txt, { status: 200, headers: { "content-type": "application/json" } });
    } catch {
      return new Response("not found", { status: 404 });
    }
  };
});

const rpc = async (method, params, id = 1) => {
  const res = await handle(
    new Request("https://x.test/mcp", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id, method, params }),
    }),
    {},
  );
  return { status: res.status, body: res.status === 202 ? null : await res.json() };
};

const call = async (name, args = {}) => {
  const { body } = await rpc("tools/call", { name, arguments: args });
  assert.equal(body.error, undefined, JSON.stringify(body.error));
  return body.result;
};

const hasNg = (s) => NG_WORDS.some((w) => s.toLowerCase().includes(w.toLowerCase()));

test("initialize が対応バージョンを返す", async () => {
  const { body } = await rpc("initialize", { protocolVersion: "2025-03-26", capabilities: {}, clientInfo: { name: "t", version: "1" } });
  assert.equal(body.result.protocolVersion, "2025-03-26");
  assert.ok(body.result.capabilities.tools);
  const r2 = await rpc("initialize", { protocolVersion: "1999-01-01" });
  assert.equal(r2.body.result.protocolVersion, "2025-06-18");
});

test("notifications は 202", async () => {
  const res = await handle(
    new Request("https://x.test/mcp", { method: "POST", body: JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" }) }),
    {},
  );
  assert.equal(res.status, 202);
});

test("tools/list に8本", async () => {
  const { body } = await rpc("tools/list");
  assert.deepEqual(
    body.result.tools.map((t) => t.name),
    ["get_daily_signals", "get_market_regime", "get_anomaly_summary",
    "get_candlestick_verdict", "get_event_reaction", "get_indicator_verdict",
    "get_etf_decay", "list_tools_guide"],
  );
  for (const t of body.result.tools) assert.equal(t.inputSchema.type, "object");
});

test("get_daily_signals: ★銘柄は1件だけ★ 一覧を配らない", async () => {
  // 引継ぎ §12-5「by_code はその日1件のみ」/ §19-9「銘柄名1件＋地合いラベルまで」
  // 2026-09-17 に上位3件から縮小した。銘柄リストを配る道具にしない。
  const r = await call("get_daily_signals", { strategy: "bnf" });
  const p = r.structuredContent;
  assert.equal(r.isError, false);
  assert.equal(p.strategy, "bnf");
  assert.ok(p.disclaimer);
  assert.match(p.target_date, /^\d{4}-\d{2}-\d{2}$/);

  // ★配列で銘柄を返すキーが1つも無いこと★
  assert.equal(p.items, undefined, "items（複数の銘柄）が残っている");
  for (const [k, v] of Object.entries(p)) {
    if (Array.isArray(v)) {
      assert.equal(v.some((x) => x && typeof x === "object" && x.code), false,
        `${k} に銘柄の配列が入っている`);
    }
  }

  // 返すのは top_hit の1件だけ。無い日は null と理由
  if (p.top_hit) {
    assert.equal(p.top_hit.status, "rule_hit");
    assert.equal(typeof p.top_hit.ma25_deviation_pct, "number");
    assert.equal(p.top_hit.price, undefined);
    assert.equal(p.top_hit.shares, undefined);
  }
  assert.ok(p.top_hit_note, "1件しか返さない理由が書かれていない");

  // ★全銘柄ベースの該当数は配信されていない★
  // 生成側は上位3件に絞ったあと全体の該当数を捨てている。
  // 上位3件の中での内訳を返すと「今日は何件あったか」の答えとして読まれるので返さない。
  assert.equal(p.counts, null, "上位3件の中での内訳を件数として返している");
  assert.ok(p.counts_note.includes("含まれていない"), "件数が無い理由が書かれていない");
  // 本番システムの当日件数（こちらは全銘柄ベース）は返す
  assert.ok("signal_count" in p.full_system_today);

  // 本番システム側も1件まで
  assert.ok("published_one" in p.full_system_today);
  assert.doesNotMatch(r.content[0].text, /[¥￥]\s*[\d,]+/); // 価格が漏れていない
});

test("get_market_regime: radar.json + 履歴", async () => {
  const p = (await call("get_market_regime", { history_days: 5 })).structuredContent;
  assert.ok(["BULLISH", "NEUTRAL", "BEARISH", "PANIC"].includes(p.regime));
  assert.equal(typeof p.is_halt, "boolean");
  assert.ok(p.disclaimer);
  assert.ok(Array.isArray(p.history) && p.history.length <= 5 && p.history.length > 0);
  assert.ok(p.history[0].date);
  const p0 = (await call("get_market_regime", {})).structuredContent;
  assert.equal(p0.history, undefined);
});

test("get_anomaly_summary: gauge.json + crash.json", async () => {
  const p = (await call("get_anomaly_summary", {})).structuredContent;
  assert.equal(p.precursor_gauges.items.length, 5);
  assert.equal(p.ignition_meter.flags.length, 7);
  assert.equal(typeof p.ignition_meter.historical_drop_rate_pct, "number");
  assert.equal(p.precursor_gauges.items[0].book, undefined);
  assert.equal(p.ignition_meter.stats, undefined);
  const d = (await call("get_anomaly_summary", { detail: true })).structuredContent;
  assert.ok(d.precursor_gauges.items[0].book);
  assert.ok(d.ignition_meter.stats.all);
  assert.ok(d.ignition_meter.history.length > 0);
});

test("get_anomaly_summary: ジンクス50本(anomaly_results.json)", async () => {
  const p = (await call("get_anomaly_summary", {})).structuredContent;
  const j = p.jinx_verification;
  assert.equal(j.total, 50, "50本読めていない");
  assert.equal(j.matched, 50);
  assert.equal(j.items.length, 50);
  assert.ok(j.judgment_legend["○"], "判定記号の凡例がない");
  assert.equal(Object.values(j.judgment_counts).reduce((a, b) => a + b, 0), 50);

  // 引数なし = 一覧モード(判定のみ・軽い)
  for (const it of j.items) {
    assert.ok(it.name && it.category, `欠けた項目: ${it.id}`);
    assert.ok(it.judgment in j.judgment_legend, `未知の判定記号: ${it.judgment}`);
    assert.equal(typeof it.verified, "boolean");
    assert.equal(it.metrics, undefined, "一覧モードで統計値が出ている");
    assert.equal(it.saying, undefined);
  }
  assert.ok(j.note.includes("name"), "一覧モードの案内がない");

  // 絞り込むと統計値が付く
  const one = (await call("get_anomaly_summary", { name: "セルインメイ" })).structuredContent.jinx_verification.items[0];
  assert.ok(Array.isArray(one.metrics) && one.metrics.length === 2);
  assert.equal(one.verified, true);
  assert.ok(one.definition);
  for (const m of one.metrics) {
    assert.ok(["full", "recent10"].includes(m.period));
    assert.equal(typeof m.n, "number");
    assert.ok(m.win_rate === null || typeof m.win_rate === "number");
  }

  // p値は有効数字で丸める。固定小数だと 1e-8 が 0 になり「p=0」を読ませてしまう
  const all = (await call("get_anomaly_summary", { detail: true })).structuredContent.jinx_verification.items;
  for (const it of all) {
    for (const m of it.metrics) {
      // p=0 を許すのは、元データ側でアンダーフローしていて注記を付けた場合だけ
      if (m.p === 0) assert.ok(m.p_note, `${it.name}(${m.period}) の p が注記なしで 0`);
      else assert.ok(m.p === null || (m.p > 0 && m.p <= 1), `${it.name}(${m.period}) の p が範囲外: ${m.p}`);
    }
  }
  // 生データの素通し禁止(企画書 §9)。格言本文・図のパス・年代別の内訳は出さない
  assert.equal(one.saying, undefined);
  assert.equal(one.chart, undefined);
  assert.equal(one.extra, undefined);
  assert.equal(one.metrics[0].std, undefined);

  // detail=true で年代別・対照群が付く
  const d = (await call("get_anomaly_summary", { detail: true })).structuredContent.jinx_verification;
  assert.ok(d.items.some((x) => x.extra && Object.keys(x.extra).length > 0));
  assert.ok(d.items.every((x) => Array.isArray(x.metrics)));
  assert.equal(typeof d.items[0].metrics[0].control_mean, "number");
  // 検証できなかった4本も落とさずに返す
  assert.equal(d.items.filter((x) => !x.verified).length, 4);
});

test("get_anomaly_summary: name で絞り込める", async () => {
  const one = (await call("get_anomaly_summary", { name: "セルインメイ" })).structuredContent.jinx_verification;
  assert.equal(one.matched, 1);
  assert.equal(one.items[0].name, "セルインメイ");
  assert.equal(one.total, 50);

  const cat = (await call("get_anomaly_summary", { name: "曜日" })).structuredContent.jinx_verification;
  assert.ok(cat.matched > 1, "カテゴリ部分一致が効いていない");

  const none = (await call("get_anomaly_summary", { name: "存在しないジンクス" })).structuredContent.jinx_verification;
  assert.equal(none.matched, 0);
  assert.equal(none.available_names.length, 50);
});

test("ジンクス検証データに推奨語が残らない(saying は出力しない)", async () => {
  // 元データの saying(書籍の格言本文)には「儲かる」「売れ」等が含まれる。
  // 出力に含めていないこと + 万一含めても scrub が効くことの両方を確認する。
  const raw = JSON.parse(await readFile(path.join(DOCS, "anomaly_results.json"), "utf8"));
  assert.equal(raw.length, 50);
  assert.ok(raw.some((x) => hasNg(String(x.saying || ""))), "テスト前提の変化: 元データにNG語が無い");

  for (const args of [{}, { detail: true }, { name: "ハロウィン" }]) {
    const r = await call("get_anomaly_summary", args);
    assert.equal(hasNg(r.content[0].text), false, `推奨語が残っている: ${JSON.stringify(args)}`);
    assert.ok(r.structuredContent.disclaimer.length > 20);
  }
  assert.equal(hasNg(scrubText(raw.find((x) => hasNg(String(x.saying || ""))).saying)), false);
});

// ---- v0.2: 書籍の検証結果を返す2本 -----------------------------------------
// このツールの値打ちは「効いたものを並べる」ことではなく
// 「効かなかったことも同じ重みで返す」ことにある。そこを test で固定する。

test("get_candlestick_verdict: 採用ゼロ本・測り直し中の形は数字を返さない", async () => {
  const p = (await call("get_candlestick_verdict", {})).structuredContent;
  assert.equal(p.matched, 12, "12本読めていない");
  assert.equal(p.items.length, 12);
  // ★測り直し中の知らせが先頭に来る★
  assert.equal(Object.keys(p).filter((k) => !["disclaimer", "source_site", "data_site"].includes(k))[0],
    "recheck_notice", "測り直し中の知らせが先頭に無い");
  assert.ok(p.recheck_notice.message.includes("測り直し中"), "測り直し中の知らせが無い");
  assert.equal(p.recheck_notice.date, "2026-12-20");
  const withdrawn = p.items.filter((x) => x.verdict === "under_recheck");
  const kept = p.items.filter((x) => x.verdict === "not_adopted");
  assert.equal(withdrawn.length + kept.length, 12, "verdict は not_adopted か under_recheck だけ");
  // 山と谷を使う4本（検出コードから build が決めたもの）
  assert.deepEqual(withdrawn.map((x) => x.name).sort(),
    ["三尊天井", "三山", "三川(トリプルボトム)", "逆三尊"].sort());
  assert.deepEqual(p.recheck_notice.withdrawn_patterns.slice().sort(), withdrawn.map((x) => x.name).sort());
  for (const n of p.recheck_notice.withdrawn_patterns) {
    assert.ok(p.recheck_notice.message.includes(n), `知らせに ${n} の名前が無い`);
  }
  // summary の数え方が items と合う
  assert.deepEqual(p.summary,
    { patterns_tested: 12, adopted: 0, not_adopted: kept.length, under_recheck: withdrawn.length });
  for (const it of kept) {
    assert.ok(Array.isArray(it.checks_failed) && it.checks_failed.length > 0,
      `${it.name}: どの基準で落ちたかが無い`);
  }
  // 一覧モードは軽い形(統計の全部は出さない)
  assert.equal(kept[0].primary, undefined, "一覧モードで統計値が出ている");
  assert.ok(p.items_note.includes("pattern"), "一覧モードの案内がない");
  assert.ok(p.headline.includes("1本も無かった"), "結論の1行が無い");
  assert.ok(p.criteria.min_pf, "採用基準が無い");
  assert.ok(p.verdict_values.under_recheck, "under_recheck の意味が無い");
  assert.ok(p.how_to_read.some((x) => x.startsWith("under_recheck は")), "読み方に under_recheck が無い");
});

test("get_candlestick_verdict: ★取り下げた形は detail でも数字を1つも返さない★", async () => {
  // 先読みの入った数字と、言えなくなった言い切りを返さない（2026-12-20）
  const ALLOWED = new Set(["pattern_id", "name", "aliases", "direction", "direction_note",
    "verdict", "status", "recheck_reason"]);
  for (const args of [{}, { detail: true }, { pattern: "逆三尊" }, { pattern: "逆三尊", detail: true },
    { pattern: "三山", detail: true }, { pattern: "三尊", detail: true }, { pattern: "トリプルボトム", detail: true }]) {
    const r = await call("get_candlestick_verdict", args);
    for (const it of r.structuredContent.items.filter((x) => x.verdict === "under_recheck")) {
      const extra = Object.keys(it).filter((k) => !ALLOWED.has(k));
      assert.deepEqual(extra, [], `${it.name}(${JSON.stringify(args)}) に数字の欄がある`);
      assert.equal(it.status, "under_recheck");
      assert.ok(it.recheck_reason.includes("先の値"), "取り下げの理由が無い");
    }
    const text = r.content[0].text;
    for (const w of ["正反対", "すべてで符号が変わらなかった", "別枠", "filter_candidate",
      "回避フィルター", "買わない", "ビルダー側"]) {
      assert.equal(text.includes(w), false, `取り下げた言い切り・社内向けの語が出ている: ${w}`);
    }
  }
  const g = (await call("get_candlestick_verdict", { pattern: "逆三尊", detail: true })).structuredContent;
  assert.equal(g.items.length, 1);
  assert.equal(g.items[0].verdict, "under_recheck");
});

test("get_candlestick_verdict: 高PFでも不採用の理由を要約せずに返す", async () => {
  // ★このツールで最も価値のある答え★
  // 数字を残している形で PF が最も高い三空叩き込み（山と谷を使わない形）。
  // それでも落ちている理由が全文で出ること。
  const p = (await call("get_candlestick_verdict", { pattern: "三空叩き込み" })).structuredContent;
  assert.equal(p.matched, 1);
  const it = p.items[0];
  assert.equal(it.verdict, "not_adopted");
  for (const w of ["発見期", "確認期", "符号が反転", "全期間の平均だけが良く見える"]) {
    assert.ok(it.rejection_reason.includes(w), `不採用理由から「${w}」が落ちている`);
  }
  // key_finding にも同じ趣旨が入っている(一覧だけ見る相手にも届くように)。数字は元データと同じ
  assert.ok(p.key_finding.includes(`PF ${it.primary.pf.toFixed(2)}`), "key_finding の PF が元データと違う");
  // 数字を残している形の中で最も高い
  const all = (await call("get_candlestick_verdict", {})).structuredContent.items
    .filter((x) => x.verdict === "not_adopted");
  assert.equal(Math.max(...all.map((x) => x.pf)), it.primary.pf, "三空叩き込みが最も高い PF ではない");
  // 絞り込むと統計が付く
  assert.equal(typeof it.primary.win_rate_pct, "number");
  assert.equal(typeof it.primary.p_value, "number");
  assert.equal(it.by_horizon, undefined, "detail なしで窓別が出ている");

  const d = (await call("get_candlestick_verdict", { pattern: "三空叩き込み", detail: true }))
    .structuredContent.items[0];
  assert.equal(d.by_horizon.length, 3, "5/10/20営業日の3窓が無い");
  assert.ok(d.regime.above_75ma, "相場環境別が無い");
  // 別基盤の参考値は★注記ごと★返す。数字だけ渡すと採用判定に見える
  assert.ok(d.size_reference.note.includes("採用判定には使わない"), "参考値の注記が落ちている");
});

test("get_candlestick_verdict: 日英の別名で引ける・外したときは候補を返す", async () => {
  for (const q of ["三尊", "head and shoulders", "赤三兵", "three white soldiers", "sanku"]) {
    const r = (await call("get_candlestick_verdict", { pattern: q })).structuredContent;
    assert.ok(r.matched > 0, `別名で引けない: ${q}`);
  }
  const none = (await call("get_candlestick_verdict", { pattern: "存在しない形" })).structuredContent;
  assert.equal(none.matched, 0);
  assert.equal(none.available_patterns.length, 12);
});

test("get_event_reaction: 3つの検証をまとめて引ける", async () => {
  // 引数なし＝何が引けるかの見出しだけ。中身まで返すと 26KB になる
  const p = (await call("get_event_reaction", {})).structuredContent;
  assert.equal(p.datasets.length, 3, "3つの検証が揃っていない");
  assert.deepEqual(p.datasets.map((d) => d.id),
    ["market_events", "earnings_drift", "supply_demand"]);
  assert.equal(p.matched, null, "絞り込んでいないのに matched が出ている");
  assert.ok(p.matched_note.includes("見出し"));
  // ★3つが同じ形を示している、がこのツールの答え★
  for (const w of ["初動型", "+5日", "実施日"]) {
    assert.ok(p.key_finding.includes(w), `key_finding に「${w}」が無い`);
  }
  // 中身は返さない（見出しだけ）
  assert.equal(p.earnings_drift.by_quantile, undefined, "省略時に決算の中身が出ている");
  assert.equal(p.supply_demand.events[0].measurements, undefined, "省略時に需給の中身が出ている");
  assert.ok(p.earnings_drift.headline && p.earnings_drift.key_finding);
  assert.ok(p.supply_demand.headline && p.supply_demand.key_finding);
});

test("get_event_reaction: 出来事27種(書籍36)", async () => {
  const p = (await call("get_event_reaction", {})).structuredContent.market_events;
  assert.equal(p.total, 27, "27種読めていない");
  assert.equal(p.items.length, 27);
  assert.ok(p.key_finding.includes("初動型"), "初動型の注意が無い");
  // 判定の意味は27件ぶん繰り返さず、legend に1回
  assert.equal(p.items[0].verdict_note, undefined);
  assert.ok(p.verdict_legend["初動型"], "判定の凡例が無い");
  assert.equal(Object.keys(p.verdict_legend).length, Object.keys(p.verdict_counts).length,
    "凡例に説明の無い判定がある");
  assert.equal(p.items[0].windows, undefined, "一覧モードで窓が出ている");

  const one = (await call("get_event_reaction", { event: "地震" })).structuredContent;
  assert.equal(one.matched.market_events, 1);
  const it = one.market_events.items[0];
  assert.equal(it.windows.length, 5, "当日/翌日/5日/1か月/3か月の5窓が無い");
  assert.equal(it.windows[0].market_pct, undefined, "detail なしで市場全体の値が出ている");
  const d = (await call("get_event_reaction", { event: "地震", detail: true }))
    .structuredContent.market_events.items[0];
  assert.equal(typeof d.windows[0].market_pct, "number");
  assert.equal(typeof d.samples_all, "number");
  // 英語の別名
  assert.ok((await call("get_event_reaction", { event: "earthquake" }))
    .structuredContent.matched.market_events > 0);
});

test("get_event_reaction: 決算後ドリフト(書籍31)は好反応を買っても取れない", async () => {
  const p = (await call("get_event_reaction", { event: "決算" })).structuredContent;
  assert.equal(p.matched.earnings_drift, 1, "決算で引けていない");
  const e = p.earnings_drift;
  assert.equal(e.by_quantile.length, 5);
  assert.equal(e.long_short.length, 5);

  // ★ここが消えると「好決算を買えば取れる」と読まれる★
  const q5 = e.by_quantile.find((q) => q.quantile === 5);
  const w5 = q5.windows.find((w) => w.days === 5);
  assert.equal(w5.significant, false, "分位5の+5日が有意になっている");
  assert.ok(Math.abs(w5.car_pct) < 0.2, `分位5の+5日が ${w5.car_pct}%`);
  assert.ok(e.key_finding.includes("ゼロと区別できない"), "好反応側の注意が無い");

  // +5日は有意、+20日は消える
  const ls5 = e.long_short.find((x) => x.window.startsWith("+1〜+5"));
  const ls20 = e.long_short.find((x) => x.window.startsWith("+1〜+20"));
  assert.equal(ls5.significant, true);
  assert.equal(ls20.significant, false, "+20日まで有意なら「5日で消える」が言えない");

  // 区分別とルール別は detail
  assert.equal(e.robustness, undefined, "detail なしで区分別が出ている");
  const d = (await call("get_event_reaction", { event: "決算", detail: true }))
    .structuredContent.earnings_drift;
  assert.equal(d.robustness.length, 12);
  assert.equal(d.rule_backtest.length, 9);
  // 英語でも引ける
  assert.equal((await call("get_event_reaction", { event: "PEAD" }))
    .structuredContent.matched.earnings_drift, 1);
});

test("get_event_reaction: 指数の入替(書籍29)は通過前に動く", async () => {
  const p = (await call("get_event_reaction", { event: "TOPIX" })).structuredContent;
  assert.ok(p.matched.supply_demand >= 2, "TOPIX で除外と採用の両方が引けていない");
  const sd = p.supply_demand;
  const ex = sd.events.find((e) => e.event_id === "topix_exclusion");
  const add = sd.events.find((e) => e.event_id === "topix_addition");
  assert.ok(ex.measurements.length > 0 && add.measurements.length > 0);

  // 実施日の直前は動き、通過後は動かない
  const before = ex.measurements.find((m) => m.window.includes("(-3,-1)") && m.target.includes("低減10回"));
  const after = ex.measurements.find((m) => m.window.includes("(0,+20)"));
  assert.ok(before.mean_car_pct < 0 && before.significant, "実施前の下げが出ていない");
  assert.equal(after.significant, false, "実施後が有意になっている");

  // ★自社株買いが無いことを黙って落とさない★
  assert.ok(sd.not_included.includes("自社株買い"), "自社株買いが無い理由が書かれていない");

  // 日経225 でも引ける（2026-12-06 再掲: 数字があり、取り下げ→再掲の経緯を添えている）
  const nk = (await call("get_event_reaction", { event: "日経225" })).structuredContent;
  assert.ok(nk.matched.supply_demand >= 1);
  const nkAdd = nk.supply_demand.events.find((e) => e.event_id === "nikkei225_addition");
  assert.ok(nkAdd.measurements.length > 0, "日経225 の採用の数字が空");
  assert.ok(nkAdd.correction.includes("再掲"), "日経225 の訂正の経緯が無い");
  assert.ok(nkAdd.differs_from_site, "株レーダーのページとの件数の違いが無い");
  // どれにも当たらないときは案内を返す
  const none = (await call("get_event_reaction", { event: "存在しない出来事" })).structuredContent;
  assert.deepEqual(none.matched, { market_events: 0, earnings_drift: 0, supply_demand: 0 });
  assert.ok(none.hint.includes("決算"), "引き方の案内が無い");
});

test("★法務の線★ 書籍2本の出力に銘柄コード・銘柄名が1つも無い", async () => {
  // 連想の元データには銘柄バスケット(499行・code と name)が併存している。
  // 取り違えると「出来事 → 買う銘柄」を返す道具になる。生成側で読み込んでいないが、
  // 万一混ざったらここで落とす。
  for (const [name, args] of [
    ["get_candlestick_verdict", { detail: true }],
    ["get_event_reaction", { detail: true }],
    ["get_candlestick_verdict", { pattern: "三空叩き込み", detail: true }],
    ["get_event_reaction", { event: "地震", detail: true }],
  ]) {
    const r = await call(name, args);
    // ★数値の中は見ない★ p値 0.0135 の小数部が銘柄コードに見えるため、
    // 文字列の値とキーだけを集めて調べる
    const texts = [];
    const walk = (v) => {
      if (typeof v === "string") texts.push(v);
      else if (Array.isArray(v)) v.forEach(walk);
      else if (v && typeof v === "object") {
        for (const [k, x] of Object.entries(v)) { texts.push(k); walk(x); }
      }
    };
    walk(r.structuredContent);
    const codes = (texts.join(" ").match(/(?<![\d.])\d{4}(?![\d.])/g) || [])
      .filter((c) => !(Number(c) >= 1990 && Number(c) <= 2100)); // 年号は除く
    assert.deepEqual(codes, [], `${name}: 銘柄コードらしき4桁がある`);
    assert.equal(hasNg(r.content[0].text), false, `${name} に推奨語がある`);
    assert.ok(r.structuredContent.disclaimer.length > 20, `${name} に免責が無い`);
    // 元データ側の注意。get_event_reaction は3冊ぶんを notes にまとめている
    const sc = r.structuredContent;
    assert.ok(sc.note || Object.keys(sc.notes || {}).length >= 3,
      `${name} に元データ側の注意が無い`);
  }
});

test("v0.2: 応答サイズが 1ツール 50KB を超えない", async () => {
  // 上限を超えると一部のクライアントで切り詰められ、免責ごと落ちる。
  // 一覧は軽い形、詳細は1件ずつ、という設計が効いているかを数字で見る。
  for (const [name, args] of [
    ["get_candlestick_verdict", {}],
    ["get_candlestick_verdict", { detail: true }],
    ["get_event_reaction", {}],
    ["get_event_reaction", { detail: true }],
  ]) {
    const r = await call(name, args);
    const bytes = Buffer.byteLength(r.content[0].text, "utf8");
    assert.ok(bytes <= 51200, `${name}(${JSON.stringify(args)}) が ${bytes} バイト`);
  }
});

// ---- v0.2 Step2: 指標26種 + レバレッジ・インバースETF ------------------------

test("get_indicator_verdict: 26種・2つの物差しの記号（2026-12-20 に改めた判定）", async () => {
  const MARKS = ["◎", "○", "▲", "△", "×"];
  const p = (await call("get_indicator_verdict", {})).structuredContent;
  assert.equal(p.matched, 26, "26種読めていない");
  // ★判定を改めた知らせが先頭に来る★
  assert.equal(Object.keys(p).filter((k) => !["disclaimer", "source_site", "data_site"].includes(k))[0],
    "revision_notice", "判定を改めた知らせが先頭に無い");
  assert.ok(p.revision_notice.message.startsWith("判定を改めました"), "判定を改めた知らせが無い");
  assert.equal(p.revision_notice.date, "2026-12-20");
  assert.ok(p.book_note.includes("訂正版"), "本の判定が変わったことの知らせが無い");
  // 記号と意味
  assert.deepEqual(Object.keys(p.verdict_values), MARKS);
  for (const k of MARKS) assert.ok(p.verdict_values[k].label && p.verdict_values[k].meaning, `${k} の意味が無い`);
  // ★集計が items と合う（数は手で書かない。サイトとの一致は verify_indicator_verdict.py が見る）★
  const c = Object.fromEntries(MARKS.map((k) => [k, 0]));
  for (const it of p.items) {
    assert.ok(MARKS.includes(it.verdict), `${it.indicator}: 記号でない判定 ${it.verdict}`);
    assert.equal(it.verdict_label, p.verdict_values[it.verdict].label);
    c[it.verdict] += 1;
  }
  assert.deepEqual(p.summary.by_verdict, c, "集計が items と合わない");
  assert.equal(p.summary.indicators_tested, 26);
  assert.ok(p.headline.includes(MARKS.map((k) => `${k}${c[k]}`).join("・")), "見出しの個数が集計と違う");
  // 一覧モードは軽い形
  assert.equal(p.items[0].exit_a, undefined);
  assert.equal(p.items[0].reason, undefined);
  assert.ok(p.items_note.includes("name"), "一覧モードの案内が無い");
});

test("get_indicator_verdict: 総合は出口A・Bの弱い方・出さない数字を出さない", async () => {
  const MARKS = ["◎", "○", "▲", "△", "×"];
  const d = (await call("get_indicator_verdict", { detail: true })).structuredContent;
  for (const it of d.items) {
    const weak = MARKS[Math.max(MARKS.indexOf(it.exit_a.verdict), MARKS.indexOf(it.exit_b.verdict))];
    assert.equal(it.verdict, weak, `${it.indicator}: 総合が出口A・Bの弱い方でない`);
    for (const k of ["trades", "win_rate_pct", "diff_vs_random_pct", "diff_vs_sameday_pct"]) {
      assert.equal(typeof it.exit_a[k], "number", `${it.indicator}: 出口Aの ${k} が無い`);
    }
    // 出口Bは記号だけ（サイトでも数字を出していない）
    assert.deepEqual(Object.keys(it.exit_b).sort(), ["rule", "verdict"], `${it.indicator}: 出口Bに数字がある`);
    assert.ok(Array.isArray(it.reason) && it.reason.length >= 2, `${it.indicator}: 判定の根拠が無い`);
  }
  // ★時期別・相場環境別の成績、p値、旧い版の欄を出さない★
  const text = (await call("get_indicator_verdict", { detail: true })).content[0].text;
  for (const k of ["regimes", "below_bar", "\"pf\"", "payoff", "p_value", "benchmark", "excess_expectancy_pct"]) {
    assert.equal(text.includes(k), false, `出さない欄が出ている: ${k}`);
  }

  const one = (await call("get_indicator_verdict", { name: "RSI" })).structuredContent;
  assert.ok(one.matched >= 1);
  const it = one.items.find((x) => x.indicator === "RSI");
  assert.equal(typeof it.exit_a.win_rate_pct, "number");
  assert.ok(it.reason.length >= 2);

  // ★書籍本文の「一言」を出さない★
  for (const phrase of ["新規学習", "死にかけ", "墓に眠る", "せっかちな弟"]) {
    assert.equal(text.includes(phrase), false, `書籍の一言が出ている: ${phrase}`);
  }

  // 英語の別名でも引ける
  for (const q of ["ichimoku", "bollinger", "momentum"]) {
    assert.ok((await call("get_indicator_verdict", { name: q })).structuredContent.matched > 0,
      `別名で引けない: ${q}`);
  }
  const none = (await call("get_indicator_verdict", { name: "存在しない指標" })).structuredContent;
  assert.equal(none.matched, 0);
  assert.equal(none.available_indicators.length, 26);
});

test("★旧い判定の語・取り下げた言い方を、どこにも残さない（2026-12-20）★", async () => {
  // テクニカル指標の旧い3段（使える／条件付き／捨てろ）と旧い個数、
  // 酒田五法の取り下げた言い切りが、ツール一覧・案内・説明文のどこにも無いこと
  const OLD = ["使える", "条件付き", "捨てろ", "usable", "not_usable", "conditional",
    "正反対", "すべてで符号が変わらなかった", "別枠", "filter_candidate",
    "Nine cleared", "thirteen", "All 12 candlestick patterns were rejected"];
  // 書いてはいけない言い方（時期別の言い切り・あおり）
  const BAD = ["すべて相場の戻り", "昔は効いた", "今は効かない", "勝てる", "おすすめ", "必勝", "儲か", "注目", "買え"];
  const seen = [];
  const texts = {
    indicator: (await call("get_indicator_verdict", { detail: true })).content[0].text,
    indicator_list: (await call("get_indicator_verdict", {})).content[0].text,
    candlestick: (await call("get_candlestick_verdict", { detail: true })).content[0].text,
    guide: (await call("list_tools_guide")).content[0].text,
    tools_list: JSON.stringify((await rpc("tools/list")).body.result),
    llms: await (await handle(new Request("https://x.test/llms.txt"), {})).text(),
    openapi: JSON.stringify(await (await handle(new Request("https://x.test/openapi.json"), {})).json()),
  };
  for (const [k, t] of Object.entries(texts)) {
    for (const w of [...OLD, ...BAD]) if (t.includes(w)) seen.push(`${k}: ${w}`);
  }
  assert.deepEqual(seen, [], "旧い判定の語・取り下げた言い方が残っている");
});

test("get_etf_decay: 12年の実測・戻り待ち・注意書きを必ず返す", async () => {
  const p = (await call("get_etf_decay", {})).structuredContent;
  assert.equal(p.yearly.length, 13, "年別13年ぶんが無い");
  assert.equal(p.by_holding_days.length, 6);
  assert.equal(p.wait_for_recovery.results.length, 2);
  assert.ok(p.mechanism.why_it_decays.includes("94.5"), "減価の仕組みの数字が無い");

  // ★起動文が名指しした知見★ 回数の多さと損益の大きさが釣り合わない
  assert.ok(p.key_finding.includes("99.3"), "戻り待ちの成功率が無い");
  assert.ok(p.key_finding.includes("32.5"), "戻らなかった場合の数字が無い");

  // ★注意書きを落とさない★
  // 「日経が12年で約4倍になった上昇相場のデータ」という前提が抜けると、
  // この数字はまるごと誤読される
  assert.ok(p.verification_caveats, "解釈の注意が無い");
  assert.ok(p.verification_caveats.note.includes("上昇相場"), "最重要の前提が無い");
  assert.ok(Array.isArray(p.verification_caveats.wait_for_recovery));
  // 著者の執筆メモは混ぜない（酒田の逆三尊と同じ線）
  const text = (await call("get_etf_decay", { detail: true })).content[0].text;
  assert.equal(text.includes("章立てへの示唆"), false, "著者の執筆メモが出ている");

  // 条件別は detail のときだけ
  assert.equal(p.by_condition, undefined, "detail なしで72通りが出ている");
  assert.ok(p.by_condition_note.includes("detail"));
  const d = (await call("get_etf_decay", { detail: true })).structuredContent;
  assert.equal(d.by_condition.length, 72, "条件別72通りが無い");
  assert.ok(d.by_condition.every((x) => typeof x.pf === "number"));

  // code で対象を指定できる / 未知のコードは候補を返す
  const one = (await call("get_etf_decay", { code: "1357" })).structuredContent;
  assert.equal(one.focus.code, "1357");
  const ja = (await call("get_etf_decay", { code: "ダブルインバース" })).structuredContent;
  assert.equal(ja.focus.code, "1357");
  const none = (await call("get_etf_decay", { code: "9999" })).structuredContent;
  assert.equal(none.matched, 0);
  assert.ok(none.available_products.length >= 2);
});

test("★法務の線★ Step2 の2本に個別株の銘柄情報が無い", async () => {
  // ETF のコード(1357/1570/1360)は「何を検証したか」の識別子なので許す。
  // それ以外の4桁が出たら個別株の混入。
  const ALLOWED = new Set(["1357", "1570", "1360"]);
  for (const [name, args] of [
    ["get_indicator_verdict", { detail: true }],
    ["get_indicator_verdict", { name: "RSI", detail: true }],
    ["get_etf_decay", { detail: true }],
    ["get_etf_decay", { code: "1357", detail: true }],
  ]) {
    const r = await call(name, args);
    // ★数値の中は見ない★（期待値 0.0045 の小数部が4桁コードに見える）
    const texts = [];
    const walk = (v) => {
      if (typeof v === "string") texts.push(v);
      else if (Array.isArray(v)) v.forEach(walk);
      else if (v && typeof v === "object") {
        for (const [k, x] of Object.entries(v)) { texts.push(k); walk(x); }
      }
    };
    walk(r.structuredContent);
    const codes = (texts.join(" ").match(/(?<![\d.])\d{4}(?![\d.])/g) || [])
      .filter((c) => !(Number(c) >= 1990 && Number(c) <= 2100))
      .filter((c) => !ALLOWED.has(c));
    assert.deepEqual(codes, [], `${name}: 個別株らしき4桁がある`);
    assert.equal(hasNg(r.content[0].text), false, `${name} に推奨語がある`);
    assert.ok(r.structuredContent.disclaimer.length > 20, `${name} に免責が無い`);
    assert.ok(r.structuredContent.note, `${name} に元データ側の注意が無い`);
  }
});

test("Step2: 応答サイズが 1ツール 50KB を超えない", async () => {
  for (const [name, args] of [
    ["get_indicator_verdict", {}],
    ["get_indicator_verdict", { detail: true }],
    ["get_etf_decay", {}],
    ["get_etf_decay", { detail: true }],
  ]) {
    const r = await call(name, args);
    const bytes = Buffer.byteLength(r.content[0].text, "utf8");
    assert.ok(bytes <= 51200, `${name}(${JSON.stringify(args)}) が ${bytes} バイト`);
  }
});

test("get_market_regime: 3軸スコア(トレンド・短期リスク・需給)", async () => {
  const p = (await call("get_market_regime", {})).structuredContent;
  const s = p.score3;
  assert.ok(s, "3軸スコアが無い");
  assert.equal(s.available, undefined, `score3 を取得できていない: ${s.reason || ""}`);

  // 3軸それぞれに点数と「なぜその点数か」
  assert.equal(s.axes.length, 3, "3軸そろっていない");
  assert.deepEqual(s.axes.map((a) => a.key), ["trend", "risk", "flow"]);
  for (const a of s.axes) {
    assert.equal(typeof a.score, "number");
    assert.ok(a.score >= -2 && a.score <= 2, `${a.key} の点数が範囲外: ${a.score}`);
    // ★数字だけ渡さない★ 何を見てその点数になったかを必ず添える
    assert.ok(Array.isArray(a.reasons) && a.reasons.length > 0, `${a.key} に根拠が無い`);
    assert.ok(a.label, `${a.key} に日本語の名前が無い`);
  }

  // 合計と5段階
  assert.equal(s.total, s.axes.reduce((x, a) => x + a.score, 0), "合計が軸の和と違う");
  assert.equal(s.range.min, -6);
  assert.equal(s.range.max, 6);
  assert.equal(s.stages.length, 5, "5段階そろっていない");
  assert.ok(s.stance && s.stance_label, "段階の名前が無い");
  // total がどの段階に入るか、stages の定義と合っているか
  const stage = s.stages.filter((x) => s.total >= x.min).sort((a, b) => b.min - a.min)[0];
  assert.equal(s.stance, stage.key, `total=${s.total} なのに stance=${s.stance}`);
  assert.equal(s.stance_label, stage.jp);

  assert.ok(s.note.includes("予想ではな"), "相場予想ではないことが書かれていない");
  // ★regime と食い違うことがある★ 黙っていると誤読される
  assert.ok(s.vs_regime.includes("食い違う"), "regime との関係が書かれていない");
  assert.ok(p.how_to_read.some((x) => x.includes("食い違")), "読み方に注意が無い");
  assert.ok(Array.isArray(s.events_within_5days));
  // 個別銘柄の値は入れない（市場全体の数字だけ）
  assert.equal(s.metrics, undefined, "日経の終値・移動平均の生値が出ている");
});

test("★方針★ 区分や課金を示す語を1つも書かない(2026-09-14)", async () => {
  // Stripe を閉じて有料は作らない、と決めた。"free tier" のような語は
  // 「他に区分がある」と読めるので、新しく書かない。
  const BANNED = ["有料", "プラン", "free tier", "free-tier", "無料版",
                  "paid", "premium", "upgrade", "subscription", "課金"];
  const seen = [];
  for (const name of ["get_daily_signals", "get_market_regime", "get_anomaly_summary",
                      "get_candlestick_verdict", "get_event_reaction",
                      "get_indicator_verdict", "get_etf_decay", "list_tools_guide"]) {
    const t = (await call(name)).content[0].text.toLowerCase();
    for (const w of BANNED) if (t.includes(w.toLowerCase())) seen.push(`${name}: ${w}`);
  }
  // ツールの一覧(tools/list)と、エージェント向けの2ファイルも見る
  const listed = JSON.stringify((await rpc("tools/list")).body.result).toLowerCase();
  for (const w of BANNED) if (listed.includes(w.toLowerCase())) seen.push(`tools/list: ${w}`);
  const txt = await (await handle(new Request("https://x.test/llms.txt"), {})).text();
  for (const w of BANNED) if (txt.toLowerCase().includes(w.toLowerCase())) seen.push(`llms.txt: ${w}`);
  const spec = JSON.stringify(await (await handle(new Request("https://x.test/openapi.json"), {})).json());
  for (const w of BANNED) if (spec.toLowerCase().includes(w.toLowerCase())) seen.push(`openapi: ${w}`);
  assert.deepEqual(seen, [], "区分・課金を示す語が残っている");

  // 代わりに「要らない」という事実は書く
  const g = (await call("list_tools_guide")).structuredContent;
  assert.ok(g.server.access.includes("不要"), "APIキー・登録が不要であることが書かれていない");
  assert.equal(g.server.tier, undefined, "tier が残っている");
  assert.equal(g.free_tier_limits, undefined, "free_tier_limits が残っている");
  assert.ok(g.limits.some((x) => x.includes("1件")), "1件だけ返すことが limits に無い");
});

test("list_tools_guide", async () => {
  const p = (await call("list_tools_guide")).structuredContent;
  assert.equal(p.tools.length, 8);
  assert.ok(p.legal.disclaimer);
  assert.ok(p.data_schedule_jst.get_daily_signals);
});

test("法務線: 全ツール出力に推奨語が含まれず、免責キーが常設", async () => {
  for (const [name, args] of [
    ["get_daily_signals", {}],
    ["get_market_regime", { history_days: 10 }],
    ["get_anomaly_summary", { detail: true }],
    ["get_candlestick_verdict", { detail: true }],
    ["get_event_reaction", { detail: true }],
    ["get_indicator_verdict", { detail: true }],
    ["get_etf_decay", { detail: true }],
    ["list_tools_guide", {}],
  ]) {
    const r = await call(name, args);
    assert.equal(r.structuredContent.disclaimer.length > 20, true, name);
    assert.equal(hasNg(r.content[0].text), false, `${name} に推奨語が残っている`);
  }
});

test("scrub は外部データ由来の推奨語も伏せる", () => {
  const hit = { count: 0 };
  const s = scrubText("この銘柄は買い推奨、Strong Buy です", hit);
  assert.equal(hasNg(s), false);
  assert.ok(hit.count >= 1);
});

test("不明メソッド / 不明ツール / パースエラー", async () => {
  assert.equal((await rpc("nope")).body.error.code, -32601);
  const { body } = await rpc("tools/call", { name: "nope", arguments: {} });
  assert.equal(body.error.code, -32602);
  const res = await handle(new Request("https://x.test/mcp", { method: "POST", body: "{" }), {});
  assert.equal(res.status, 400);
});

test("データ取得失敗は isError=true で返す(サーバーは落ちない)", async () => {
  const saved = globalThis.fetch;
  clearCache();
  globalThis.fetch = async () => new Response("x", { status: 500 });
  const { body } = await rpc("tools/call", { name: "get_market_regime", arguments: {} });
  assert.equal(body.result.isError, true);
  assert.ok(body.result.structuredContent.disclaimer);
  globalThis.fetch = saved;
  clearCache();
});

test("GET / と /health と /mcp(405)", async () => {
  const root = await handle(new Request("https://x.test/"), {});
  assert.equal(root.status, 200);
  // 案内する URL は常に正規URL。Vercel の rewrite 経由だと Worker から見た
  // オリジンは workers.dev のままなので、リクエストのホストを混ぜてはいけない
  const rootBody = await root.json();
  assert.equal(rootBody.endpoint, "https://ruletrade.jp/mcp");
  assert.equal(rootBody.health, "https://ruletrade.jp/mcp/health");
  assert.equal(rootBody.site, "https://ruletrade.jp/");
  const h = await handle(new Request("https://x.test/health"), {});
  assert.equal(h.status, 200);
  assert.equal((await h.json()).ok, true);
  const m = await handle(new Request("https://x.test/mcp"), {});
  assert.equal(m.status, 405);
});

test("案内する URL が正規URL(ruletrade.jp)に統一されている", async () => {
  // initialize の serverInfo
  const { body } = await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "t", version: "1" } });
  assert.equal(body.result.serverInfo.websiteUrl, "https://ruletrade.jp/");

  // list_tools_guide
  const g = (await call("list_tools_guide")).structuredContent;
  assert.equal(g.server.endpoint, "https://ruletrade.jp/mcp");
  assert.equal(g.server.homepage, "https://ruletrade.jp/");
  assert.equal(g.contact, "https://ruletrade.jp/");

  // 全ツールに source_site / data_site が付く
  for (const name of ["get_daily_signals", "get_market_regime", "get_anomaly_summary",
    "get_candlestick_verdict", "get_event_reaction", "get_indicator_verdict",
    "get_etf_decay", "list_tools_guide"]) {
    const p = (await call(name)).structuredContent;
    assert.equal(p.source_site, "https://ruletrade.jp/", name);
    assert.equal(p.data_site, "https://kaburadar.jp", name);
  }

  // workers.dev を案内していない(配信先が変わっても利用者側が壊れないようにするため)
  for (const name of ["list_tools_guide", "get_daily_signals"]) {
    const t = (await call(name)).content[0].text;
    assert.equal(t.includes("workers.dev"), false, `${name} が workers.dev を案内している`);
  }
});

test("llms.txt と openapi.json(エージェント向けの発見用)", async () => {
  const t = await handle(new Request("https://x.test/llms.txt"), {});
  assert.equal(t.status, 200);
  assert.match(t.headers.get("content-type"), /^text\/plain/);
  const txt = await t.text();
  assert.ok(txt.includes("https://ruletrade.jp/mcp"), "正規URLが書かれていない");
  assert.equal(txt.includes("workers.dev"), false, "workers.dev を案内している");
  for (const name of ["get_daily_signals", "get_market_regime", "get_anomaly_summary",
    "get_candlestick_verdict", "get_event_reaction", "get_indicator_verdict",
    "get_etf_decay", "list_tools_guide"]) {
    assert.ok(txt.includes(name), `${name} が載っていない`);
  }
  assert.ok(/not investment advice/i.test(txt), "英語の免責がない");
  // ツール一覧は英語で書く(英語圏のエージェントに読ませるためのファイルなので、
  // TOOL_DEFS の日本語 title を流用しない)
  const toolBlock = txt.split("## What you can get")[1].split("##")[0];
  assert.equal(/[ぁ-んァ-ン一-龥]/.test(toolBlock), false, "ツール一覧に日本語が混ざっている");
  for (const name of ["get_daily_signals", "get_market_regime", "get_anomaly_summary",
    "get_candlestick_verdict", "get_event_reaction", "get_indicator_verdict",
    "get_etf_decay", "list_tools_guide"]) {
    const line = toolBlock.split("\n").find((l) => l.startsWith("- " + `\`${name}\`` + " — "));
    assert.ok(line, `${name} の行がない`);
    const desc = line.split(" — ")[1] || "";
    assert.ok(desc.trim().length > 30, `${name} の英語説明が短すぎる: ${desc}`);
    assert.equal(/[ぁ-んァ-ン一-龥]/.test(desc), false, `${name} の説明に日本語`);
  }
  assert.equal(hasNg(txt), false, "llms.txt に推奨語がある");

  const o = await handle(new Request("https://x.test/openapi.json"), {});
  assert.equal(o.status, 200);
  assert.match(o.headers.get("content-type"), /^application\/json/);
  const spec = await o.json();
  assert.equal(spec.openapi, "3.1.0");
  assert.equal(spec.servers[0].url, "https://ruletrade.jp");
  assert.ok(spec.paths["/mcp"].post, "/mcp の POST が記述されていない");
  assert.equal(spec.paths["/mcp"].get.responses["405"] !== undefined, true);
  // ツール4本ぶんの引数スキーマが載っている
  for (const name of ["get_daily_signals", "get_market_regime", "get_anomaly_summary",
    "get_candlestick_verdict", "get_event_reaction", "get_indicator_verdict",
    "get_etf_decay", "list_tools_guide"]) {
    assert.ok(spec.components.schemas[`${name}_arguments`], `${name} のスキーマがない`);
  }
  assert.ok(spec.components.schemas.ToolResult.required.includes("disclaimer"));
  assert.equal(hasNg(JSON.stringify(spec)), false, "openapi.json に推奨語がある");
});

test("バッチ要求", async () => {
  const res = await handle(
    new Request("https://x.test/mcp", {
      method: "POST",
      body: JSON.stringify([
        { jsonrpc: "2.0", id: 1, method: "ping" },
        { jsonrpc: "2.0", id: 2, method: "tools/list" },
      ]),
    }),
    {},
  );
  const b = await res.json();
  assert.equal(b.length, 2);
});
