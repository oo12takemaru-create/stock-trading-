# ruletrade-cron — GitHub Actions を時間どおりに起こす Worker

## これは何のためか

GitHub Actions の `schedule` は**常時2〜5時間遅れて起動する**。
2026-09-09 に schedule で動く24本すべてを調べた結果（直近6回の中央値）:

| 分の指定 | ワークフロー | 遅れ中央値 | 最大 |
|---|---|---|---|
| :05 | cot-weekly | 30分 | 297分 |
| :47 | crash-daily | 174分 | 278分 |
| :30 | free-scanner | 192分 | 268分 |
| :00,:30 | daily-signal | 241分 | 296分 |
| :30 | precompute-daily | 277分 | 277分 |

「毎時0分・30分は混むので分をずらす」は**効かない**（`:05` でも `:47` でも同じように遅れる）。
2026-09-05 には free-scanner が丸ごと起動せず、公開JSONの対象日が4日間止まった。
GitHub は「起動しなかった」を失敗として記録しないので誰も気づけなかった。

Cloudflare の Cron Trigger は数秒〜数十秒のずれで動く。
ここから GitHub API の `workflow_dispatch` を叩けば、**狙った時刻に確実に走る**。

## GitHub 側の schedule は切替が済むまで残す

Worker が落ちたときの保険として、**並行運転の間だけ**残す。
二重に走っても各ワークフローの冪等ガード（当日ぶんが既にあればスキップ）が効くので害はない。
ザラ場の realtime-signal も `concurrency` で直列化され、
`signals_log.csv` の「同日・同銘柄・同戦略」判定で再通知されない。

3営業日安定したら `schedule:` を全部消す（起動文 Step 4）。
**残したままにしない**——遅延の原因が混ざって、どちらが起こしたのか分からなくなる。

---

## 本人にやってもらうこと（3ステップ）

### 1. GitHub の PAT を発行する

https://github.com/settings/personal-access-tokens/new

| 項目 | 値 |
|---|---|
| Token name | `ruletrade-cron-worker` |
| Expiration | 1年（切れたら作り直す。期限なしにしない） |
| Repository access | **Only select repositories** → `stock-trading-` **だけ** |
| Permissions → Repository permissions → **Actions** | **Read and write** |

Actions 以外は触らない（既定の Metadata: Read-only はそのまま残る）。

> **このトークンはチャットに貼らないでください。** 次の手順で端末に直接入力します。
> 漏れるとこのリポジトリのワークフローを誰でも起動できます。

発行すると `github_pat_...` が1度だけ表示される。**その画面を閉じる前に次へ進む。**

### 2. Cloudflare にデプロイする

このフォルダ（`cron-worker/`）で実行する。

```bash
npx wrangler login
```

ブラウザが開くので Cloudflare にログインして許可する。続けて:

```bash
npx wrangler deploy
```

### 3. 秘密を Worker に渡す（3つ）

```bash
npx wrangler secret put GH_PAT
```

`Enter a secret value:` と出たら、**1で発行した `github_pat_...` を貼って Enter**。
画面には表示されない。続けて残り2つ:

```bash
npx wrangler secret put RESEND_API_KEY
```

```bash
npx wrangler secret put NOTIFY_TO
```

```bash
npx wrangler secret put CRON_SECRET
```

| Secret | 中身 | 無いとどうなるか |
|---|---|---|
| `GH_PAT` | 1で発行した PAT | **何も起動しない**（ログとメールに残す） |
| `RESEND_API_KEY` | Resend の API キー | 起動に失敗してもメールが来ない |
| `NOTIFY_TO` | 通知を受けるメールアドレス | 同上 |
| `CRON_SECRET` | 会員アプリ（`ruletrade-app`）側と**同じ値** | 朝の会員通知が送られない |

> `CRON_SECRET` は会員アプリ側の環境変数と1文字でも違うと 401 になる。
> 値は `ruletrade-app` の設定を正とする（引継ぎ.md §19 相談⑨）。

---

## 出す前に机上で確かめる

GitHub にも Cloudflare にも触らずに、1日ぶんの起動を再現できる。

```bash
node cron-worker/test/simulate.mjs 2026-09-09
```

```
06:30  ai-analysis.yml
07:00  pipeline-morning.yml
07:30  [HTTP] POST /api/cron/morning-notify
...
18:00  pipeline-daily.yml
23:30  data-healthcheck.yml
ワークフロー起動 45 回 / 13 種類
```

その日に起動したものは**成功したことにする**ので、これが「ふつうの日」。
`fail=` を付けると失敗した日を再現でき、予備と関門の動きを確かめられる。

```bash
node cron-worker/test/simulate.mjs 2026-09-12            # 土 → pipeline-weekly だけ
node cron-worker/test/simulate.mjs 2026-09-21            # 敬老の日 → 何も起動しない
node cron-worker/test/simulate.mjs 2026-09-09 fail=pipeline-daily.yml
  # → 21:00 の予備が {"backup":"true"} 付きで走る
node cron-worker/test/simulate.mjs 2026-09-09 fail=pipeline-morning.yml
  # → 7:30 の会員通知を送らず、本人にメールが飛ぶ
```

時刻表そのものの点検（cron と食い違っていないか・重複確認の入れ忘れ）は:

```bash
cd cron-worker; npm test
```

デプロイ直前に、Cloudflare のローカル実行でも1回叩いておく:

```bash
npx wrangler dev --test-scheduled
```

別の端末から `curl "http://localhost:8787/__scheduled?cron=0,30+*+*+*+*"` を叩くと
`scheduled()` が動く。`GH_PAT` はローカルには無いので、
**「GH_PAT が設定されていません」とログに出れば配線は正しい**（実際の起動はしない）。

---

## 動いているか確かめる

デプロイ時に表示された URL（`https://ruletrade-cron.<アカウント名>.workers.dev`）を開くと、
今の JST と設定内容が JSON で返る。**開くだけでは何も起動しない。**

```json
{
  "now_jst": "2026-09-10 08:00",
  "trading_day": true,
  "holiday_table_covers_year": true,
  "secrets": { "GH_PAT": true, "RESEND_API_KEY": true, "NOTIFY_TO": true, "CRON_SECRET": true },
  "this_minute": { "why": "平日の予定", "targets": ["daily-signal.yml"] },
  "intraday": { "workflow": "realtime-signal.yml", "from": "09:00", "to": "15:45" }
}
```

`secrets` が `false` のものがあればステップ3ができていない。
`holiday_table_covers_year` が `false` なら休場日表の年が切れている（`src/holidays.js` に足す）。

実際の起動ログは Cloudflare のダッシュボード → Workers & Pages → ruletrade-cron → Logs で見る。
翌営業日の朝、GitHub の Actions 一覧で
**`workflow_dispatch` 起動のものが予定時刻ちょうどに並んでいれば成功**。

---

## 起動する時刻（JST）

### 平日

| 時刻 | 起動するもの | |
|---|---|---|
| 05:35 | **ai-morning-prep** | AI朝刊の前段（2026-10-07〜）。休場日も動かす |
| 06:00 | **quiz-daily** | 今日のチャート当ての5問（2026-11-22〜）。**土日・休場日も**動かす。GitHub の schedule は予備 |
| 06:05 | **ai-morning-prep**（予備） | 05:35 が成功していても**叩く**（push -f で上書き・routine が重複を弾く） |
| 06:30 | ai-analysis | 朝のAI分析 |
| 07:00 | **pipeline-morning** | 前営業日ぶんが無ければ**失敗させる**関門 |
| 07:30 | **会員向けの朝の通知**（HTTP） | `ruletrade-app` の `/api/cron/morning-notify` を叩く。**07:00 の関門が成功したときだけ** |
| 07:30 | karauri-daily / kessan-daily | |
| 08:00 | daily-signal | 朝 |
| 08:30 | morning-digest / kessan-react-daily | 朝の逆指値メール |
| 09:00〜15:45 | **realtime-signal** | ザラ場15分毎（1日28回） |
| 09:00〜16:00 の30分おき（12:00 を除く14回） | heatmap | 値動き（2026-10-30〜） |
| 12:00 | daily-signal | 昼 |
| 16:30 | investor-flow | **木曜だけ**（JPX の公表が木曜） |
| 18:00 | **pipeline-daily** | 夕シグナル→free-scanner→radar→派生→前計算→点検 |
| 19:00 | buyback-daily / ai-record | |
| 19:45 | **getsuji-daily** | 月次売上 × 株価（2026-12-18〜）。18:30 の決算速報が貯めた TDnet の一覧から月次の PDF を取る。:45 は2本目の cron で発火 |
| 21:00 | **pipeline-daily**（予備） | 18:00 が成功していれば起動しない |
| 21:45 | **getsuji-daily**（予備） | 19:45 が成功していれば起動しない（一覧は翌朝 07:00 まで増えないため） |
| 23:30 | data-healthcheck | 止まっていれば Issue |

### 土曜

| 時刻 | 起動するもの |
|---|---|
| 06:00 | **quiz-daily**（今日のチャート当て・2026-11-22〜） |
| 07:40 | **ai-weekly-prep**（`mode=sat`）週末版AIの前段（2026-10-07〜） |
| 08:00 | **ai-weekly-prep**（`mode=sat`・予備。成功していても叩く） |
| 09:30 | **pipeline-weekly**（cot→信用残・建玉スコア→十倍株→週次AI） |

### 日曜

| 時刻 | 起動するもの |
|---|---|
| 06:00 | **quiz-daily**（今日のチャート当て・2026-11-22〜） |
| 07:00 | **ai-weekly-ingest**（入力なし）日曜版の公開＝土曜に書いて保留してある日曜版を取り込む（2026-11-21〜） |
| 07:40 | **ai-weekly-prep**（`mode=sun`）週末版AIの前段（2026-10-07〜） |
| 08:00 | **ai-weekly-prep**（`mode=sun`・予備。成功していても叩く） |

### サイト（kaburadar.jp）の作り直し（2026-11-21〜・別のリポジトリ）

サイト側 `oo12takemaru-create/kaburadar` の `site-rebuild.yml` を**ブランチ master** で起こす。
時刻表は `src/site.js` の `SITE_PLAN`（PLAN には書かない。相手のリポジトリが違うので、重複確認も `alreadyRanToday()` も使わない）。
`scheduled()` の先頭で `ctx.waitUntil` に切り離して走らせ、例外は中で受け止める＝**ここが落ちても既存の起動は止まらない**。

| JST | 曜日 | 休場日（平日） | その前に新しくなるもの |
|---|---|---|---|
| 06:45 | 月〜金 | 動かす | AI朝刊（ai-morning-ingest 6:17〜6:20）・米国株の確定値（6:15） |
| 16:15 | 月〜金 | 動かさない | 引け後のヒートマップ・世界の地図（16:00） |
| 20:00 | 月〜金 | 動かさない | 今日の発見（19:48〜19:50）・台帳と予兆（19:30〜19:40） |
| 21:30 | 月〜金 | 動かさない | 今日の発見の「その後」（20:47）・pipeline-daily の予備（21:00〜21:18） |
| 08:30 | 土 | — | 週末版（土曜・8:11〜8:13） |
| 07:15 | 日 | — | 週末版（日曜）。**07:00 にこの Worker が `ai-weekly-ingest` を入力なしで起こして公開させる**（WEEKEND_PLAN） |

トークンは `GH_PAT_SITE` があればそれ、無ければ `GH_PAT`。
`GH_PAT` は「stock-trading- だけ」で発行してあるので、**そのままだと GitHub は 404 を返す**。
次のどちらかをする（値は画面に出さない・チャットに貼らない）:

1. `GH_PAT`（`ruletrade-cron-worker`）を GitHub の画面で Edit し、Repository access に `kaburadar` を足す（値は変わらないので Worker 側は何もしなくてよい）
2. `kaburadar` だけ・Actions: Read and write の PAT を新しく作り、`npx wrangler secret put GH_PAT_SITE` で入れる

失敗するとメール（件名「[株レーダー] サイトの作り直しを起動できませんでした」）と Worker のログ `NG   oo12takemaru-create/kaburadar site-rebuild.yml（GH_PAT）: 404 …` が出る。
404=Repository access に kaburadar が無い／403=Actions の書き込み権限が無い／401=無効・期限切れ。

### 米国株ヒートマップ（2026-10-24〜・米国東部時間で持つ）

| 米国東部（ET） | 日本時間（冬 / 夏） | 起動するもの |
|---|---|---|
| 09:45 | 23:45 / 22:45 | heatmap-us（場中の途中経過） |
| 12:30 | 2:30 / 1:30 | heatmap-us（場中の途中経過） |
| 16:15 | 6:15 / 5:15 | heatmap-us（**引け後の確定値**・日付アーカイブを積む） |
| 18:00 | 8:00 / 7:00 | heatmap-us（確定値の取り直し＝予備） |

時刻表は `src/us_market.js` の `US_PLAN`。ET の曜日と NYSE の休場日（同じファイルの `US_HOLIDAYS`。
収集側 `us_bizday.py` と同じ表・`npm test` が食い違いを止める）で判定し、**東証の休場日とは無関係に動く**。
夏時間の切替は Worker が計算する（3月第2日曜〜11月第1日曜）。cron は増やしていない（:15 :30 :45 :00 は既存の cron で発火する）。

> AI の prep（朝刊・週末版）は 3本目の cron `"5,35,40 * * * *"` で起こす（:05 :35 :40）。
> GitHub の schedule は 10/7 に 20:35 UTC → 23:59 UTC 起動と数時間遅れたため（schedule は保険として残してある）。
> mode は `DISPATCH_INPUTS`（JST の曜日 → inputs）で渡す。休場日でも止めないものは `RUN_ON_HOLIDAYS`。

休場日（土日＋JPX の休場日）は市場データを作るものを起こさない。
週末バッチ（土曜）と AI の prep（朝刊＝平日、週末版＝土日）だけは動かす。休場日表は `src/holidays.js`（年1回の手入れ）。

#### 営業日かどうかを調べる

毎朝の確認では「動いていないのは異常か、休場か」を最初に切り分ける。
そのとき `isTradingDay()` を手で呼ばないこと。**JSTの壁時計をUTCとして持つ
Date** を取る仕様なので、`new Date("2026-09-21T00:00:00+09:00")` と書くと
前日を見る。1日ずれたまま答えだけ合う日があり、気づけない
（2026-09-21 に実際に踏んだ）。

```bash
node tools/trading-day.mjs                         # 今日（JST）
node tools/trading-day.mjs 2026-09-24              # その日
node tools/trading-day.mjs 2026-09-17 2026-09-25   # 範囲
node tools/trading-day.mjs --prev                  # 直近の営業日
node tools/trading-day.mjs --next                  # 次の営業日
```

終了コードは 0=営業日 / 1=休場 / 2=エラー。`--quiet` で表示を止められる。

```bash
node tools/trading-day.mjs --quiet || echo "今日は休場"
```

**表に無い年を聞かれたら、答えずに終了コード 2 で止まる。**
`KNOWN_YEARS` には「入っていてほしい年」ではなく「実際に埋めた年」を書くこと。
申告が実態と合っていないと、この安全網が丸ごと効かない。

**翌年分は毎年10月までに足す。** 出どころは JPX の「営業時間・休業日一覧」
（ https://www.jpx.co.jp/corporate/about-jpx/calendar/index.html ）。足したら `npx wrangler deploy`
（マージだけでは Worker の表は古いまま）。11月になっても翌年分が無ければ、
`healthcheck_content.py` の「休場日の表」が週1回スマホに知らせる。

### 会員向けの朝の通知だけ、GitHub を経由しない

JST 7:30 に `https://ruletrade-app.vercel.app/api/cron/morning-notify` を
`Authorization: Bearer <CRON_SECRET>` で POST する（Vercel Pro を買わずに時刻どおり叩くため）。

**07:00 の `pipeline-morning` が成功していなければ叩かない。**
あれは「前営業日ぶんのデータが揃っているか」の関門で、落ちている日に通知を送ると
**古いデータで会員に直接届く**。判定できないとき（まだ実行中・API が答えない）も含めて
送らない側に倒し、代わりに本人へメールを出す。

> ここだけ「判定できなければ止める」向き。ワークフローの二重起動防止は逆に
> 「判定できなければ走らせる」（二重に走っても害がないため）。**会員に届くかどうか**で分けている。

### 変えたいとき

`src/index.js` の `PLAN` を直して `npx wrangler deploy` するだけ。
ただし**書ける時刻は :00 と :30**（＋3本目の cron の :05 :35 :40）だけ（それ以外を書いても発火しない）。`npm test` が止める。

1日に複数回走るものを足すときは `NO_DEDUP` にも入れる。
入れ忘れると2回目以降が**黙って消える**（失敗として記録されないので気づけない）。これも `npm test` が止める。

> Cron Trigger は2本だけ。無料プランはアカウントあたり5本まで。
> 1本目（毎時 :00 :30）で PLAN を振り分け、2本目（ザラ場の :15 :45）は
> realtime-signal を15分間隔にするための補い。

## 費用

無料枠の範囲。cron の発火が1日76回、そこから起動する dispatch が平日45回。
無料枠は10万リクエスト/日なので桁がいくつも違う。
