// 鍵なしで Issue から買値などを補う処理(docs/index.html の ISSUE-PRICES の範囲)の確認。通信なし。
//   node tests/test_issue_prices.mjs
import fs from 'node:fs';
import assert from 'node:assert/strict';
const html = fs.readFileSync(new URL('../docs/index.html', import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const src = html.split('// ==== ISSUE-PRICES:BEGIN')[1].split('// ==== ISSUE-PRICES:END')[0].replace(/^.*\n/, '');
const { parseSignalIssue, fillFromIssues } = new Function(src + '\nreturn { parseSignalIssue, fillFromIssues };')();

const bot = { login: 'github-actions[bot]' };
const issue = (title, body, user = bot) => ({ title, body, user, number: 1 });
const FRESH = `# 📊 トレードシグナル 2026-12-22 23:01 (火)
- VIX: 17.35
- 日経平均: ¥61,014
## 🎯 新規シグナル (2 件)
### 📉 BNF-LITE (1 件)
| 銘柄 | セクター | 買値 | 損切り | 目標 | 株数 | 必要資金 | 備考 |
|---|---|---|---|---|---|---|---|
| テストA (1111) | ゲーム | ¥98 | ¥93 | ¥114 | 2000株 | ¥196,000 | 乖離率-14.1%(閾値-11.5%) |
### 🚀 MOMENTUM (1 件)
| 銘柄 | セクター | 買値 | 損切り | 目標 | 株数 | 必要資金 | 備考 |
|---|---|---|---|---|---|---|---|
| テスト(B) (285A) | 半導体 | ¥1,234 | ¥1,100 | ¥1,500 | 100株 | ¥123,400 | メモ |
## 📱 SBI証券 発注用メモ（新規のみ）
\`\`\`
【1】テストA (1111)
   買い指値: ¥98
   保有期限: 14日

【2】テスト(B) (285A)
   買い指値: ¥1,234
   保有期限: 20日
\`\`\``;
const CONT = `# 📊 トレードシグナル 2026-12-23 12:01 (水)
## 🔁 継続中 (1 件) ― 前営業日から条件が続いているもの
| 銘柄 | 戦略 | 連続 | 買値 | 損切り |
|---|---|---|---|---|
| テストA (1111) | BNF-LITE | 2日目 | ¥97 | ¥92 |`;
const a = parseSignalIssue(issue('📊 シグナル 2026-12-23 🌅 朝', FRESH));
const b = parseSignalIssue(issue('📊 シグナル 2026-12-23 ☀️ 昼', CONT.replace(/\n/g, '\r\n')));
const row = (ts, day, slot, tk, st, x = {}) => ({ scan_timestamp: ts, scan_date: day, scan_slot: slot, ticker: tk, strategy: st, ...x });

// 1. 同じ時刻の回は、全項目が入る(題名の日付と記録の日付がUTCでずれていても)
let r = row('2026-12-22T23:01:47.1', '2026-12-22', '夕', '1111.T', 'BNF-LITE');
assert.equal(fillFromIssues([r], [a, b]), 1);
assert.deepEqual([r.entry_price, r.stop_price, r.target_price, r.shares, r.cost, r.hold_days, r.vix, r.n225, r._priceFrom],
  ['98', '93', '114', '2000', '196000', '14', '17.35', '61014', '']);
// 2. 英字入りコード・桁区切り・銘柄名のかっこ
r = row('2026-12-22T23:01:47.1', '2026-12-22', '夕', '285A.T', 'MOMENTUM');
fillFromIssues([r], [a]); assert.deepEqual([r.entry_price, r.hold_days], ['1234', '20']);
// 3. 継続中は買値と損切りだけ。目標を他の回から混ぜない
r = row('2026-12-23T12:01:01', '2026-12-23', '昼', '1111.T', 'BNF-LITE');
fillFromIssues([r], [a, b]); assert.deepEqual([r.entry_price, r.stop_price, r.target_price], ['97', '92', undefined]);
//    ザラ場の行は、時刻が同じでも同じ回とみなさない(UTC の 09:01=夕 と JST の 09:01=朝 の取り違え)
const eve = parseSignalIssue(issue('📊 シグナル 2026-12-23 🌙 夕', CONT.replace('12:01', '09:01').replace('¥97', '¥90')));
r = row('2026-12-23T09:01:55', '2026-12-23', 'ザラ場', '1111.T', 'BNF-LITE');
fillFromIssues([r], [a, b, eve]); assert.deepEqual([r.entry_price, r._priceFrom], ['98', '12-23 朝の回']);
//    同じ日に継続中しか無ければ、買値と損切りだけ入れて回を添える
r = row('2026-12-23T09:01:55', '2026-12-23', 'ザラ場', '1111.T', 'BNF-LITE');
fillFromIssues([r], [b]); assert.deepEqual([r.entry_price, r.target_price, r._priceFrom], ['97', undefined, '12-23 昼の回']);
// 4. ザラ場は同じ日の数字を使い、どの回かを添える。違う日・違う戦略なら空のまま
r = row('2026-12-23T09:01:55', '2026-12-23', 'ザラ場', '1111.T', 'BNF-LITE');
fillFromIssues([r], [a, b]); assert.deepEqual([r.entry_price, r._priceFrom], ['98', '12-23 朝の回']);
for (const x of [row('2026-12-24T09:01:55', '2026-12-24', 'ザラ場', '1111.T', 'BNF-LITE'),
                 row('2026-12-23T09:01:55', '2026-12-23', 'ザラ場', '1111.T', 'MINERVINI')]) {
  assert.equal(fillFromIssues([x], [a, b]), 0); assert.equal(x.entry_price, undefined);
}
// 5. もともと入っている数字は変えない
r = row('2026-12-22T23:01:47.1', '2026-12-22', '夕', '1111.T', 'BNF-LITE', { entry_price: '50' });
assert.equal(fillFromIssues([r], [a]), 0); assert.equal(r.entry_price, '50');
// 6. 他人が書いた Issue・形の違う Issue は使わない
assert.equal(parseSignalIssue(issue('📊 シグナル 2026-12-23 🌅 朝', FRESH, { login: 'someone' })), null);
assert.equal(parseSignalIssue(issue('別の話', FRESH)), null);
// 7. 乖離率・閾値は拾わない
assert.ok(!JSON.stringify([...a.rows]).includes('乖離'));
console.log('OK: issue prices');
