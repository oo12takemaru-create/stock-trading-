/**
 * GitHub Actions の schedule を Cloudflare の Cron Trigger で置き換える。
 *
 * ■ なぜ要るか（引継ぎ.md §19-8 / 2026-09-09 Fable 相談⑧）
 * GitHub Actions の schedule は**常時2〜5時間遅れて起動する**。
 * schedule で動く24本すべてで観測し、中央値は free-scanner 192分・
 * precompute-daily 277分・daily-signal 241分。
 * 「毎時0分・30分は混むので分をずらす」は効かない（:05 でも :47 でも同じ）。
 * 2026-09-05 には free-scanner が丸ごと起動せず、公開JSONの対象日が
 * 4日間止まった。GitHub は「起動しなかった」を失敗として記録しないので
 * 誰も気づけなかった。
 *
 * Cloudflare の Cron Trigger は数秒〜数十秒のずれで動く。ここから
 * GitHub API の workflow_dispatch を叩けば、狙った時刻に確実に走る。
 *
 * ■ Cron Trigger は2本だけ（重要）
 * Cloudflare の Cron Trigger は**アカウントあたり5本**まで（無料枠）。
 * 時間帯ごとに1本ずつ割り当てると足りない（実際の時間帯は9系統ある）。
 * そこで「毎時 0分・30分」の1本で起こし、**何を起動するかは下の PLAN**
 * で決める。時刻を足したいときは PLAN に1行足すだけで、wrangler.toml は触らない。
 *   ※ PLAN に書ける時刻は :00 と :30 だけ。それ以外を書いても発火しない。
 *     例外は3本目の cron（:05 :35 :40）で起こす AI朝刊・週末版の prep
 *     （2026-10-07 追加。下の PLAN の 05:35 / 06:05 と WEEKEND_PLAN の 07:40）。
 * 2本目はザラ場の :15/:45 だけ。realtime-signal を 15分間隔で回すための補いで、
 * INTRADAY で扱う（PLAN には書かない――1日に何度も走るのが正常な唯一の例外）。
 *
 * ■ GitHub 側の schedule は当面残す
 * この Worker が落ちたときの保険。二重に走っても各ワークフローの冪等ガード
 * （当日ぶんが既にあればスキップ）が効くので害はない。
 * 切り替えが3営業日安定してから schedule を消す（起動文 Step 4）。
 */

import { isTradingDay, isKnownYear, ymd } from "./holidays.js";
// 米国株ヒートマップ（2026-10-24）。ET の時刻表・NYSE の休場日で別に判定する（PLAN には書かない）
import { usTargetsFor, US_PLAN, US_KNOWN_YEARS } from "./us_market.js";
// 世界の値動きの地図（2026-10-30）。JST の曜日だけで判定し、東証の休場日とは無関係に動かす（PLAN には書かない）
import { worldTargetsFor, WORLD_PLAN } from "./world.js";
// サイト（kaburadar.jp）の作り直し（2026-11-21）。相手のリポジトリが違うので別の表（PLAN には書かない）
import { siteTargetsFor, SITE_PLAN, SITE_REPO, SITE_REF, SITE_WORKFLOW } from "./site.js";

const REPO = "oo12takemaru-create/stock-trading-";
const REF = "main"; // workflow_dispatch は既定ブランチのものしか動かない

/**
 * JST の "HH:MM" → その時刻に起こすワークフロー（配列の順に叩く）。
 *
 * ★ここに書くのは「実際に走ってほしい時刻」★
 * GitHub の schedule 側は遅延を見越して前倒ししてあるが、こちらは遅れないので
 * 素直に狙いの時刻を書く。
 *
 * ★:00 と :30 しか書けない★（cron が毎時0分・30分のため）
 */
const PLAN = {
  // ── ザラ場（平日）──
  // ヒートマップは場中30分おき・1日14回（2026-10-30）。GitHub Pages を Actions で公開する方式に
  //   切り替えて「1時間10回」の目安が外れたので増やした。12:00（昼休み）は置かない。
  //   heatmap.yml の GitHub の schedule（保険）は増やさない。
  "09:00": ["heatmap.yml"],
  "09:30": ["heatmap.yml"],
  "10:00": ["heatmap.yml"],
  "10:30": ["heatmap.yml"],
  "11:00": ["heatmap.yml"],
  "11:30": ["heatmap.yml"],
  "12:00": ["daily-signal.yml"], // 昼の回
  "12:30": ["heatmap.yml", "board.yml"],
  "13:00": ["heatmap.yml"],
  "13:30": ["heatmap.yml"],
  "14:00": ["heatmap.yml"],
  "14:30": ["heatmap.yml"],
  "15:00": ["heatmap.yml"],
  // ※ JST 15:00 に daily-signal を置かない。slot 判定は JST 15時以降を
  //   一律に「夕」とするので、18:00 の回と**同じタイトルの Issue が
  //   2本立つ**。夕は 18:00（pipeline-daily の先頭）が担当する。

  // ── 引け後（平日）。この順序が公開JSONの鮮度を決める ──
  // ★2026-10-08 積上①-b★ 日次で本番に出るデータを作るものは全部ここから起こす。
  //   GitHub の schedule は 3〜7時間遅れるのが実測で確定（10/6 の値動きは深夜に走って中身が古かった）。
  //   各ワークフローの schedule は保険として残してある（二重に走っても各自の冪等ガードが効く）。
  // 決算速報（TDnet）。15:30・16:30・18:30 と朝 07:00 の4回が正常（NO_DEDUP）
  "15:30": ["kessan-flash.yml", "heatmap.yml"],
  "16:00": ["heatmap.yml"],
  "16:30": ["kessan-flash.yml", "board.yml"],
  // 銘柄別の信用残（JPX の日次公表・16:00目安）。17:30 は予備＝17:00 が成功していたら起こさない
  "17:00": ["shinyo-weekly.yml"],
  "17:30": ["shinyo-weekly.yml"],
  "18:00": ["pipeline-daily.yml"], // 夕シグナル→free-scanner→radar→派生→前計算→点検
  // 全銘柄の値動き（prices.json・銘柄ページの株価の元）。GitHub の schedule だけだと
  // 10/6 は7時間遅れて深夜に走り、Yahoo の日足が揃う前で前々日のままになった（2026-10-07）
  "18:30": ["movers-daily.yml", "kessan-flash.yml"],
  // 宝探し（積上⑦）は 18:30 の値動きの後・19:30 の台帳の前（台帳が treasure_hist/ を読む）
  "19:00": ["buyback-daily.yml", "ai-record.yml", "kessan-react-hist.yml", "treasure-daily.yml"], // 決算反応カルテは 18:30 の決算速報の後
  // シグナル台帳（記録→採点）。18:00 のパイプラインと 18:30 の値動きの後（起動文 積上① 2026-10-07）
  // 掲示板の予想の採点（起動文 掲示板 2026-10-11）。終値が確定した後なら何時でもよいので台帳と同じ枠
  // カルテの読み上げ（層2）の前段＝その日に出来事があった銘柄（2026-11-04）。決算速報 18:30・ストップ高の集計の後
  "19:30": ["ledger-daily.yml", "board-score.yml", "karte-ai-prep.yml"],
  // 月次売上 × 株価（2026-12-18）。決算速報 18:30 が貯めた TDnet の一覧（docs/tdnet_hist/）から月次の PDF を取る。
  //   GitHub の schedule（19:43）は 12/18 に1時間以上起きなかった。サイトの作り直し 20:00 に間に合わせる。
  //   ※ :45 は2本目の cron（"15,45 * * * *"）で発火する（cron は増やさない）
  "19:45": ["getsuji-daily.yml"],
  "20:00": ["board.yml"],

  // ── 予備（冪等ガードが効くので二重でも害はない）──
  "21:00": ["pipeline-daily.yml"],
  // 月次売上の予備（2026-12-18）。19:45 が成功していたら起こさない（DEDUP_ANYWAY）。サイトの作り直し 21:30 の前
  "21:45": ["getsuji-daily.yml"],

  // ── 深夜〜早朝 ──
  "23:00": ["board.yml"],   // 点検（23:30）の前に、鮮度表（freshness）を作り直しておく
  "23:30": ["data-healthcheck.yml"],
  // AI朝刊の前段（2026-10-07〜）。GitHub の schedule は数時間遅れる
  // （10/7: 20:35 UTC の cron が 23:59 UTC、21:05 が 00:37 に起動）ので、ここから起こす。
  // 06:05 は予備だが、05:35 が成功していても**もう一度叩く**（NO_DEDUP）。
  // prep は ai-prompt/<日付> を push -f で上書きし、routine 側が重複を弾くので害はない。
  // ※ :05 / :35 は3本目の cron（"5,35,40 * * * *"）で発火する。
  "05:35": ["ai-morning-prep.yml"],
  // 今日のチャート当て（2026-11-22）。画面に「毎朝6時ごろに新しい5問」とあるが、GitHub の schedule（21:00 UTC）は
  //   11/22 に 9:53 JST まで遅れた。土日（WEEKEND_PLAN）・休場日（RUN_ON_HOLIDAYS）も出す。
  //   schedule は予備として残す（その日のファイルがあれば書き換えない＝2回走っても同じ）
  "06:00": ["quiz-daily.yml"],
  "06:05": ["ai-morning-prep.yml"],
  // 06:30 ai-analysis.yml（旧・API課金版のAI朝刊）は 2026-10-28 に停止。朝刊は Claude Code routine（ai-morning-prep→routine→ingest）で作る。
  // 前営業日ぶんが無ければ失敗させる関門（pipeline-morning）を先に叩く。
  // 決算速報の朝の回（2026-12-14）: 前の営業日の 18:30 より後の適時開示を寄り付き前に取り込み、
  //   サイトのヒートマップの「朝の地図」用の docs/morning_marks.json を作る（kessan-flash.yml・朝の 7:30 の1通より前）
  "07:00": ["pipeline-morning.yml", "kessan-flash.yml"],
  // 関門（07:00）の後・会員通知（07:30）の前に置く（§23 相談⑫(3)）。
  // cron-job.org の Morning Digest を止めるための受け皿。
  "07:15": ["morning-digest.yml"],
  // edinet-daily: 積上③ 大量保有報告書（前日ぶん＋直近1年の遡及を40分ずつ）
  // notify-morning: 株レーダーの保有銘柄の「朝の1通」（2026-11-10）。前の晩までの公開 JSON から作るので、同じ枠の3本を待たない。
  //   最後に叩く（朝の流れの最後）。大量保有は 7:30 の取り込みの前なので前々営業日の提出分まで（notify_morning.py）
  "07:30": ["karauri-daily.yml", "kessan-daily.yml", "edinet-daily.yml", "notify-morning.yml"],
  "08:00": ["daily-signal.yml"],
  "08:30": ["kessan-react-daily.yml", "board.yml"],
};

/**
 * 土日に動かすもの（JSTの曜日 → 時刻 → ワークフロー）
 * ★ここに書いたものは RUN_ON_HOLIDAYS にも入れる★ 土日は isTradingDay が false なので、
 *   入っていないと runnableFor() で外されて黙って起動されない（2026-12-14: jukyu-events が 10/10 から毎週これだった）。
 *   入っていなければ plan.test.mjs が落ちる。
 */
export const WEEKEND_PLAN = {
  // 土: 週末版AI（答え合わせ）の前段 07:40＋予備 08:00、週末バッチ 09:30
  6: {
    "06:00": ["quiz-daily.yml"], // 今日のチャート当て（2026-11-22・PLAN の 06:00 と同じ）
    "07:40": ["ai-weekly-prep.yml"],
    "08:00": ["ai-weekly-prep.yml"],
    "09:30": ["pipeline-weekly.yml"],
    "11:00": ["jukyu-events.yml"],   // 信用残・需給の検証（進化③）。週末バッチ（信用残・空売りの答え合わせ）の後
  },
  // 日: 週末版AI（来週の想定）の前段 07:40＋予備 08:00
  0: {
    "06:00": ["quiz-daily.yml"], // 今日のチャート当て（2026-11-22・PLAN の 06:00 と同じ）
    // 日曜版（来週の地図）の公開（2026-11-21）。日曜版は土曜に書かれ、ai-weekly-ingest が日曜 7:00 JST まで保留する。
    //   保留を解くのは GitHub の schedule（7:00/8:00/9:00/12:00）だけで、数時間遅れるので、ここから起こす。
    //   入力なしの起動＝「待っている今日の日曜版」を取り込む。無ければ何もしない（取り込み済み・未着）。
    //   07:15 のサイトの作り直し（site.js）がこれを焼く
    "07:00": ["ai-weekly-ingest.yml"],
    "07:40": ["ai-weekly-prep.yml"],
    "08:00": ["ai-weekly-prep.yml"],
    // カルテの読み上げ（層2）の週1回＝売買代金の上位150を3バッチ（2026-11-04）。週末版の 8:10 と離す
    "13:00": ["karte-ai-prep.yml"],
  },
};

/**
 * 起動時に渡す入力（ワークフロー → JST の曜日 → inputs）。
 * ai-weekly-prep は mode で「土=答え合わせ / 日=来週の想定」を切り替える。
 * ※ REST 経由の workflow_dispatch は入力を文字列で受け取る。
 */
const DISPATCH_INPUTS = {
  "ai-weekly-prep.yml": { 6: { mode: "sat" }, 0: { mode: "sun" } },
};

/**
 * 休場日（土日・JPX の休場日）でも起こすもの。
 * pipeline-weekly は土曜の週末バッチ。AI朝刊・週末版の prep は
 * GitHub の schedule と同じく曜日だけで動かす（祝日でも止めない）。
 */
export const RUN_ON_HOLIDAYS = new Set([
  "pipeline-weekly.yml",
  "ai-morning-prep.yml",
  "ai-weekly-prep.yml",
  // カルテの読み上げの前段（2026-11-04）。日曜の上位150の回を動かすため。平日の休場日は
  // 「その日の出来事」が0件になり、ブランチを作らずに終わる（karte_ai_prep.py が exit 3）
  "karte-ai-prep.yml",
  // 日曜版の公開（2026-11-21）。日曜は休場日なので、ここに入れないと起こされない
  "ai-weekly-ingest.yml",
  // 今日のチャート当て（2026-11-22）。株価を取りに行かず在庫から選ぶだけなので、休場日も毎朝出す
  "quiz-daily.yml",
  // 信用残・需給の検証（2026-12-14）。WEEKEND_PLAN の土曜 11:00 に書いてあったが、ここに無かったので
  // 10/10 の追加から毎週外されていた（GitHub の schedule の遅れた回だけで動いていた）
  "jukyu-events.yml",
]);

/** 特定の曜日だけ動かすもの（平日）。JST の曜日で判定 */
// 信用残(shinyo)・建玉(cot)・十倍株・週次AIは pipeline-weekly.yml にまとめたので
// ここには書かない（書くと土曜と二重に走る）
const WEEKDAY_ONLY_PLAN = {
  4: { "16:30": ["investor-flow.yml"] }, // 木: 投資部門別（JPX の公表が木曜）
};

/**
 * ザラ場中に15分間隔で回すもの（PLAN とは別枠）。
 *
 * ★PLAN に書かない理由★
 * PLAN のものは「1日に1回走ればよい」もので、二重起動を防ぐために
 * alreadyRanToday() で弾く。realtime-signal は**1日に28回走るのが正常**なので、
 * 同じ仕組みに乗せると 2回目以降が全部スキップされる。
 *
 * JST 09:00〜15:45 の :00 :15 :30 :45。:00/:30 は1本目の cron、
 * :15/:45 は2本目の cron が担当する（合わせて 15分間隔）。
 * 市場時間外の通知抑制は realtime-signal 側のゲートに任せる。
 */
const INTRADAY = {
  workflow: "realtime-signal.yml",
  from: "09:00",
  // 大引け（15:00）のあと、終値が出そろう時間帯まで見る。
  // 2026-09-10: 15:45 → 16:15 に延長（引継ぎ.md §23 相談⑪(2)）。
  //   cron-job.org の Realtime Scan は実測で JST 16:45 まで叩いていた（手順書は 15:45）。
  //   それを Worker へ寄せるにあたり、**16:00 と 16:15 は引き継ぎ、16:30・16:45 は捨てる**
  //   という判断（Fable）。捨てる2回は引け後のパイプライン（18:00）が拾う。
  to: "16:15",
};

/**
 * ヒートマップを15分おきにするための :15 / :45 の回（2026-12-04）。
 *
 * PLAN（:00/:30）の14回に、ザラ場の :15/:45 を足して場中は15分おきにする。
 * cron は増やさない（:15/:45 は2本目の cron "15,45 * * * *" で既に発火している）。
 * 昼休み（11:30〜12:30）の 12:15 は置かない（値は動かない。12:00 を PLAN に置いていないのと同じ考え）。
 * 15:45 は大引け（15:30）の約20分遅れの値がまだ届き切らない時刻。確定値は 16:00（PLAN）の回。
 * heatmap.yml は NO_DEDUP に入っているので、ここに足した回も毎回起きる。
 * heatmap.yml の側は、場中の回は「今の値と前日比だけ」を軽く取る（heatmap_fetch.py の light）。
 */
export const HEATMAP_QUARTER = new Set([
  "09:15", "09:45", "10:15", "10:45", "11:15", "11:45",
  "12:45", "13:15", "13:45", "14:15", "14:45", "15:15", "15:45",
]);

/**
 * 一日に何度も走るのが**正常**なもの（二重起動の確認をしない）。
 *
 * ★ここに入れ忘れると黙って2回目以降が全部消える★
 * alreadyRanToday() は「当日に success があれば起動しない」という仕組み。
 * 1日複数回走るものをこの仕組みに乗せると、朝の1回目以外が
 * すべて SKIP され、**失敗としては記録されない**（気づけない）。
 * PLAN に複数の時刻で書いたものは、ここか DEDUP_ANYWAY のどちらかに
 * 入れること。入っていなければ plan.test.mjs が落ちる。
 */
export const NO_DEDUP = new Set([
  INTRADAY.workflow,  // ザラ場15分毎（1日約28回）
  "heatmap.yml",      // ザラ場の値動き（1日14回・場中30分おき）
  "daily-signal.yml", // 朝・昼・夕の3回が正常（夕は pipeline-daily の中）
  // AI の prep は本命＋予備の2回とも叩く（push -f で上書き・routine 側で重複を弾く）。
  // 1回目が成功していても2回目を止めない（Fable 判断 2026-10-07）。
  "ai-morning-prep.yml",
  "ai-weekly-prep.yml",
  // 積上①-b（2026-10-08）
  "kessan-flash.yml", // 決算速報は 15:30/16:30/18:30 の3回が正常
  "board.yml",        // トップの要約は各データの更新に合わせて1日5回作り直すのが正常
  // 米国株ヒートマップ（2026-10-24）。ET の 9:45/12:30/16:15/18:00 の4回が正常（us_market.js）
  "heatmap-us.yml",
  // 世界の値動きの地図（2026-10-30）。JST 7:00/16:00/23:00 の3回が正常（world.js）
  "world.yml",
  // カルテの読み上げの前段（2026-11-04）。平日 19:30 と日曜 13:00 の別の曜日に置いただけ（1日1回）。
  // 手で先に回した日でも 19:30 の回は「その日の出来事」を取り直したいので、重複確認をしない
  // （prep は push -f で上書き、routine は取り込み済みのバッチを飛ばす）
  "karte-ai-prep.yml",
  // 日曜版の公開（2026-11-21）。1日1回だが、土曜の routine の push で起きた run（保留して success で終わる）が
  // 「今日もう成功した」に数えられると、日曜 7:00 の本命を起こさなくなる（保留が解けない）。重複確認をしない。
  // 入力なしで起こすので、取り込み済み（ブランチが消えている）なら何もしない＝二重に走っても害はない
  "ai-weekly-ingest.yml",
]);

/**
 * PLAN に複数の時刻で置いているが、**意図的に**重複確認をするもの。
 * （二本目は予備＝一本目が成功していたら走らせない）
 */
const DEDUP_ANYWAY = new Set([
  "pipeline-daily.yml", // 21:00 は予備。18:00 が成功していたら SKIP してよい
  "shinyo-weekly.yml",  // 17:30 は予備。17:00 が成功していたら SKIP してよい
  // 今日のチャート当て（2026-11-22）。平日・土・日の 06:00 に1回ずつ（別の曜日に書いただけ）。
  // 手で先に流した日は起こさなくてよい（schedule の遅れた回は数えない＝今日の本命は止まらない）
  "quiz-daily.yml",
  // 月次売上（2026-12-18）。21:45 は予備。19:45 が成功していたら SKIP してよい。
  //   TDnet の一覧は 18:30 の決算速報の後は翌朝 07:00 まで増えないので、19:45 が済んでいれば 21:45 に拾うものは無い。
  //   18:30 より後の開示は 07:00 の決算速報が一覧に入れ、その日の 19:45 が拾う（直近40日を見る）
  "getsuji-daily.yml",
]);

/**
 * 予備の回として起動するもの（JST 時刻 → ワークフロー名）。
 *
 * ★なぜ入力で伝える必要があるか★
 * 呼ばれる側の workflow から見た github.event_name は**呼び出し元のイベント**に
 * なるため、daily-signal の「予備の回は Issue を出さない」ガードが
 * パイプライン経由だと効かない。本命（18:00）で daily-signal は成功したが
 * 下流で落ちた日に予備を回すと、同じシグナル Issue が2本立つ。
 * 「二重通知は欠落より悪い」（引継ぎ.md §19-7）のため、ここで明示する。
 * データ（JSON・CSV）は予備でも欠かさず作る。
 */
const BACKUP_AT = {
  "21:00": new Set(["pipeline-daily.yml"]),
};

/**
 * 会員向けの「朝の通知」を ruletrade-app に叩かせる（引継ぎ.md §19 相談⑨）。
 *
 * ■ GitHub のワークフローではなく HTTP を叩く
 * 送信の中身は会員アプリ（Next.js）側にある。Vercel Pro を買わずに
 * 時刻どおり叩くため、この Worker から呼ぶ（Fable 決定・選択肢③）。
 *
 * ■ gate が**成功していなければ叩かない**
 * pipeline-morning（07:00）は「前営業日ぶんのデータが揃っているか」の関門。
 * これが落ちている日に通知を送ると、**古いデータで会員に直接届く**。
 * 2026-09-06 の事故（^GSPC が取れないまま別物の数字を公開）と同じ形なので、
 * 判定できないときも含めて**送らない側に倒す**（人にはメールで知らせる）。
 *   ※ alreadyRanToday() は逆に「判定できなければ走らせる」。
 *     あちらは二重に走っても害がないが、こちらは会員に届くので逆向きにする。
 */
const MORNING_NOTIFY = {
  at: "07:30", // ※ :00 か :30 だけ（cron の発火時刻）
  url: "https://ruletrade-app.vercel.app/api/cron/morning-notify",
  gate: "pipeline-morning.yml", // 07:00 の関門。これが success のときだけ叩く
};

/** now(UTC) を JST の壁時計に直す */
function toJst(now) {
  return new Date(now.getTime() + 9 * 60 * 60 * 1000);
}

function hhmm(jst) {
  const h = String(jst.getUTCHours()).padStart(2, "0");
  const m = String(jst.getUTCMinutes()).padStart(2, "0");
  return `${h}:${m}`;
}

function ghHeaders(env) {
  return {
    // User-Agent が無いと GitHub API は 403 を返す
    "User-Agent": "ruletrade-cron-worker",
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    Authorization: `Bearer ${env.GH_PAT}`,
    "Content-Type": "application/json",
  };
}

/**
 * 同じ日に、そのワークフローが既に走っている（or 走り終わった）か。
 *
 * ★二重起動防止★（起動文 Step 2）
 * Worker が二重に発火した場合や、GitHub 側の schedule が先に走った場合に、
 * 同じものをもう一度起こさないため。各ワークフローの冪等ガードでも守られるが、
 * 無駄な実行を減らすほうが観測が読みやすい。
 *
 * 判定できないとき（API 失敗など）は **false を返して起動させる**。
 * 「走らない」より「二重に走る」ほうが安全側だから。
 */
async function alreadyRanToday(workflow, jstToday, env) {
  const url =
    `https://api.github.com/repos/${REPO}/actions/workflows/${workflow}/runs?per_page=20`;
  try {
    const res = await fetch(url, { headers: ghHeaders(env) });
    if (!res.ok) return false;
    const data = await res.json();
    for (const run of data.workflow_runs || []) {
      // ★GitHub の schedule で起きた run は数えない（2026-10-08）★
      //   schedule は3〜7時間遅れて走るので、前日の夕方の回が**日付をまたいで深夜に**走る
      //   （ai-record の 17:53 の回が 0:49、movers の 18:07 の回が 2:31 など）。
      //   それを「今日もう成功した」と数えると、今日の本命（この Worker の回）を起こさなくなり、
      //   10/8 は ai-record・movers-daily・shinyo-weekly・buyback-daily が起動されなかった。
      //   数えるのは Worker（workflow_dispatch）と、他のワークフローからの連鎖・手動だけ。
      if (run.event === "schedule") continue;
      // created_at は UTC。JST の日付に直して比べる
      const runJst = toJst(new Date(run.created_at));
      if (ymd(runJst) !== jstToday) continue;
      if (run.status === "in_progress" || run.status === "queued") return true;
      if (run.conclusion === "success") return true;
    }
    return false;
  } catch {
    return false;
  }
}

/**
 * そのワークフローの「当日の結果」を返す。
 *   "success" / "failure" / "running"（実行中・順待ち）/ "none"（当日の run が無い）
 *   "unknown"（API が答えない）
 * 直近の run を新しいものから見て、最初に見つかった当日のものを採る。
 */
async function todaysResult(workflow, jstToday, env) {
  const url =
    `https://api.github.com/repos/${REPO}/actions/workflows/${workflow}/runs?per_page=10`;
  try {
    const res = await fetch(url, { headers: ghHeaders(env) });
    if (!res.ok) return "unknown";
    const data = await res.json();
    for (const run of data.workflow_runs || []) {
      if (ymd(toJst(new Date(run.created_at))) !== jstToday) continue;
      if (run.status === "in_progress" || run.status === "queued") return "running";
      return run.conclusion === "success" ? "success" : "failure";
    }
    return "none";
  } catch {
    return "unknown";
  }
}

/**
 * 会員向けの朝の通知を叩く。gate が success のときだけ。
 * 送らなかったときは必ずメールで知らせる（黙って止めない）。
 */
async function morningNotify(jstToday, env) {
  const { url, gate } = MORNING_NOTIFY;
  const why = {
    failure: `${gate} が失敗しています（前営業日ぶんのデータが揃っていない）`,
    running: `${gate} がまだ終わっていません（07:00 の回が30分以上かかっている）`,
    none: `${gate} が今日まだ起動していません`,
    unknown: `${gate} の結果を GitHub API から確認できません`,
  };

  const r = await todaysResult(gate, jstToday, env);
  if (r !== "success") {
    console.error(`朝の通知を送りません: ${why[r]}`);
    await notify(
      "[ルールトレード] 朝の通知を送りませんでした",
      `${why[r]}。\n\n` +
        "古いデータで会員に届くのを避けるため、送信を見合わせました。\n" +
        `GitHub Actions: https://github.com/${REPO}/actions\n` +
        "直したあと、アプリ側の手動実行で送れます。",
      env,
    );
    return { ok: false, skipped: true, reason: r };
  }

  if (!env.CRON_SECRET) {
    console.error("CRON_SECRET が未設定のため朝の通知を叩けません");
    await notify(
      "[ルールトレード] cron Worker に CRON_SECRET がありません",
      `朝の通知（${url}）を叩こうとしましたが、\n` +
        "CRON_SECRET が未設定のため何もできませんでした。\n" +
        "npx wrangler secret put CRON_SECRET で登録してください。",
      env,
    );
    return { ok: false, reason: "no-secret" };
  }

  try {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.CRON_SECRET}`,
        "Content-Type": "application/json",
        "User-Agent": "ruletrade-cron-worker",
      },
      body: JSON.stringify({ date: jstToday }),
    });
    const body = (await res.text()).slice(0, 300);
    if (!res.ok) {
      console.error(`朝の通知に失敗: ${res.status} ${body}`);
      await notify(
        "[ルールトレード] 朝の通知の呼び出しが失敗しました",
        `${url}\n${res.status}\n${body}\n\n` +
          "401 なら CRON_SECRET がアプリ側と食い違っています。",
        env,
      );
      return { ok: false, status: res.status };
    }
    console.log(`朝の通知を叩きました: ${res.status} ${body}`);
    return { ok: true, status: res.status };
  } catch (e) {
    const msg = String(e).slice(0, 200);
    console.error("朝の通知で例外:", msg);
    await notify("[ルールトレード] 朝の通知で例外", `${url}\n${msg}`, env);
    return { ok: false, reason: "exception" };
  }
}

async function dispatch(workflow, env, inputs) {
  const url = `https://api.github.com/repos/${REPO}/actions/workflows/${workflow}/dispatches`;
  const body = { ref: REF };
  // ※ REST 経由の workflow_dispatch は入力を**文字列**で受け取る。
  //   yml 側も type: string で揃えてある（boolean だと取り違える）。
  if (inputs) body.inputs = inputs;
  const res = await fetch(url, {
    method: "POST",
    headers: ghHeaders(env),
    body: JSON.stringify(body),
  });
  // 成功は 204。本文は空
  const ok = res.status === 204;
  const detail = ok ? "" : ` ${res.status} ${(await res.text()).slice(0, 200)}`;
  console.log(`${ok ? "OK  " : "NG  "} ${workflow}${detail}`);
  return { workflow, ok, detail };
}

/**
 * サイト（kaburadar.jp）の作り直しを起こす（2026-11-21・site.js）。
 *
 * ★既存の起動とは切り離してある★
 *   scheduled() の先頭で ctx.waitUntil に渡し、例外はここで受け止める。
 *   ここが落ちても、遅くても、収集側の起動・会員の朝の通知は今までどおり動く。
 *   重複確認はしない（作り直しは何度走っても同じ中身。重なれば site-rebuild.yml の concurrency で順番待ち）。
 */
export async function runSiteRebuild(nowUtc, env) {
  const site = siteTargetsFor(nowUtc, isTradingDay);
  if (!site.run) {
    if (site.why) console.log(`JST ${site.jst}: ${site.why}`);
    return { ran: false, why: site.why };
  }
  // kaburadar を起動できるトークン。GH_PAT_SITE を優先し、無ければ GH_PAT（Repository access に kaburadar を足した場合）
  const token = env.GH_PAT_SITE || env.GH_PAT;
  const which = env.GH_PAT_SITE ? "GH_PAT_SITE" : "GH_PAT";
  if (!token) {
    console.error("サイトの作り直し: GH_PAT_SITE も GH_PAT も設定されていません。起動できません");
    await notify(
      "[株レーダー] サイトの作り直しを起動できません（トークンなし）",
      `JST ${site.jst} に ${SITE_REPO} の ${SITE_WORKFLOW} を起動しようとしましたが、\n` +
        "GH_PAT_SITE も GH_PAT も未設定でした。",
      env,
    );
    return { ran: false, why: "no-token" };
  }
  const url = `https://api.github.com/repos/${SITE_REPO}/actions/workflows/${SITE_WORKFLOW}/dispatches`;
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { ...ghHeaders(env), Authorization: `Bearer ${token}` },
      body: JSON.stringify({ ref: SITE_REF }),
    });
    if (res.status === 204) {
      console.log(`OK   ${SITE_REPO} ${SITE_WORKFLOW}（JST ${site.jst}・${which}）`);
      return { ran: true, ok: true };
    }
    const detail = `${res.status} ${(await res.text()).slice(0, 200)}`;
    console.error(`NG   ${SITE_REPO} ${SITE_WORKFLOW}（${which}）: ${detail}`);
    // 404 = トークンが kaburadar を見られない（Repository access に入っていない）
    // 403 = 見えるが Actions の書き込み権限が無い／期限切れ直前の制限 / 401 = トークンが無効・期限切れ
    const hint =
      res.status === 404 ? `${which} の Repository access に kaburadar が入っていません（GitHub は権限が無いと 404 を返します）。` :
      res.status === 403 ? `${which} に kaburadar の Actions: Read and write がありません。` :
      res.status === 401 ? `${which} が無効か期限切れです。` :
      res.status === 422 ? `ブランチ ${SITE_REF} か workflow_dispatch の設定が合っていません。` : "";
    await notify(
      `[株レーダー] サイトの作り直しを起動できませんでした（JST ${site.jst}）`,
      `${SITE_REPO} の ${SITE_WORKFLOW}\n${detail}\n\n${hint}\n` +
        `手で流すとき: gh workflow run ${SITE_WORKFLOW} -R ${SITE_REPO}\n` +
        `GitHub Actions: https://github.com/${SITE_REPO}/actions`,
      env,
    );
    return { ran: true, ok: false, status: res.status };
  } catch (e) {
    const msg = String(e).slice(0, 200);
    console.error("サイトの作り直しで例外:", msg);
    await notify("[株レーダー] サイトの作り直しで例外", `${SITE_REPO} ${SITE_WORKFLOW}\n${msg}`, env);
    return { ran: true, ok: false, reason: "exception" };
  }
}

/**
 * 失敗をメールで知らせる（Resend）。
 * ここが落ちても本処理は止めない（通知は補助）。
 */
async function notify(subject, text, env) {
  if (!env.RESEND_API_KEY || !env.NOTIFY_TO) {
    console.error("通知先が未設定のためメールを送れません:", subject);
    return;
  }
  try {
    const res = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.RESEND_API_KEY}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        from: "ルールトレード <noreply@ruletrade.jp>",
        to: [env.NOTIFY_TO],
        subject,
        text,
      }),
    });
    if (!res.ok) {
      console.error("メール送信に失敗:", res.status, (await res.text()).slice(0, 200));
    }
  } catch (e) {
    console.error("メール送信で例外:", String(e).slice(0, 200));
  }
}

/**
 * 実際に起こすもの。東証が閉まっている日（土日・休場日）は RUN_ON_HOLIDAYS に入っているものだけ。
 * extra（米国株・世界の地図）は休場の判定を各自で済ませてあるので、そのまま足す（重複は除く）。
 */
export function runnableFor(targets, marketOpen, extra = []) {
  return (marketOpen ? targets : targets.filter((w) => RUN_ON_HOLIDAYS.has(w)))
    .concat(extra.filter((w, i) => !targets.includes(w) && extra.indexOf(w) === i));
}

/** ザラ場の時間帯か（"HH:MM" は辞書順がそのまま時刻順） */
export function inIntraday(key) {
  // :00 :15 :30 :45 だけ。3本目の cron（:05 :35 :40）で realtime-signal を
  // 余計に起こさないため、分も見る。
  if (!["00", "15", "30", "45"].includes(key.slice(3))) return false;
  return key >= INTRADAY.from && key <= INTRADAY.to;
}

/** その曜日（JST）に渡す入力。無ければ null */
export function inputsFor(workflow, dow) {
  return (DISPATCH_INPUTS[workflow] || {})[dow] || null;
}

/** この時刻に起こすワークフローを決める */
export function targetsFor(jst) {
  const key = hhmm(jst);
  const dow = jst.getUTCDay();

  if (dow === 0 || dow === 6) {
    return { targets: (WEEKEND_PLAN[dow] || {})[key] || [], why: "週末の予定" };
  }

  const weekly = (WEEKDAY_ONLY_PLAN[dow] || {})[key];
  // ★曜日だけの予定は「足す」（上書きしない）★ 2026-10-08
  //   以前は weekly || PLAN だったので、同じ時刻に平日の予定があると曜日の側で消えていた。
  //   木曜 16:30 の investor-flow と、毎日 16:30 の kessan-flash・board がぶつかる。
  const base = [...(PLAN[key] || []), ...(weekly || [])];
  const why = weekly ? `${dow}曜だけの予定` : "平日の予定";

  // ヒートマップの :15/:45（2026-12-04）。:00/:30 は PLAN が起こすので、ここでは足すだけ
  if (HEATMAP_QUARTER.has(key) && !base.includes("heatmap.yml")) base.push("heatmap.yml");

  // ザラ場中は realtime-signal を上乗せする（:00 :15 :30 :45 の15分間隔）。
  // :15/:45 は base が空なので realtime-signal だけになる（ヒートマップの枠を除く）。
  if (!inIntraday(key)) return { targets: base, why };
  return {
    targets: [...base, INTRADAY.workflow],
    why: base.length ? `${why}＋ザラ場` : "ザラ場の15分間隔",
  };
}

export default {
  async scheduled(event, env, ctx) {
    // サイト（kaburadar.jp）の作り直し（2026-11-21）。下の早い return（予定なし・休場日）に巻き込まれないよう
    // 先頭で切り離して走らせる。失敗しても下の既存の処理は止めない（中で受け止める＋念のため catch）
    ctx.waitUntil(
      runSiteRebuild(new Date(event.scheduledTime), env).catch((e) =>
        console.error("サイトの作り直しで想定外の例外:", String(e).slice(0, 200)),
      ),
    );

    const jst = toJst(new Date(event.scheduledTime));
    const key = hhmm(jst);
    const today = ymd(jst);
    const { targets, why } = targetsFor(jst);
    // 米国株ヒートマップ（ET の時刻表・NYSE の休場日。東証の休場日とは無関係に動かす）
    const us = usTargetsFor(new Date(event.scheduledTime));
    if (us.why && !us.targets.length) console.log(`ET ${us.et}: ${us.why}なので米国の分は起こさない`);
    // 世界の値動きの地図（JST の曜日だけ。東証の休場日でも起こす）
    const world = worldTargetsFor(new Date(event.scheduledTime));
    const extra = [...us.targets, ...world.targets];

    // 会員向けの朝の通知（HTTP）。ワークフローの起動とは別枠なので、
    // PLAN が空でも動くように targets の判定より前に置く。
    // 休場日は送らない（gate も走っていない）。
    const isMorningNotify = MORNING_NOTIFY.at === key && isTradingDay(jst);

    if (targets.length === 0 && !isMorningNotify && extra.length === 0) {
      console.log(`JST ${key}: 予定なし`);
      return;
    }
    if (!env.GH_PAT) {
      // 黙って何もしないと「動いているつもり」になる。必ず記録に残す
      console.error("GH_PAT が設定されていません。何も起動できません");
      ctx.waitUntil(
        notify(
          "[ルールトレード] cron Worker に GH_PAT がありません",
          `JST ${key} に ${[...targets, ...extra].join(", ")} を起動しようとしましたが、\n` +
            "GH_PAT が未設定のため何もできませんでした。\n" +
            "npx wrangler secret put GH_PAT で登録してください。",
          env,
        ),
      );
      return;
    }

    // 東証が閉まっている日は、市場データを作るものを起こさない。
    // 週末バッチ（pipeline-weekly）と AI の prep だけは動かす（RUN_ON_HOLIDAYS）。
    const marketOpen = isTradingDay(jst);

    // 朝の通知は gate（pipeline-morning）の結果を見てから叩く。
    // 送らなかった場合も中で必ずメールを出すので、ここでは結果を見るだけ。
    if (isMorningNotify) {
      const r = await morningNotify(today, env);
      console.log(`JST ${key}: 朝の通知 → ${r.ok ? "送信" : "見送り"}`);
    }
    // 米国の分は東証の休場日でも起こす（休場は us_market.js が NYSE の表で判定済み）。世界の地図も同じ（world.js）
    const runnable = runnableFor(targets, marketOpen, extra);

    if (runnable.length === 0) {
      console.log(`JST ${key}: 休場日（${today}）なので何もしない`);
      return;
    }
    if (!isKnownYear(today)) {
      // 休場日表の範囲外。動く側に倒すが、気づけるようにログに残す
      console.warn(`休場日表に ${today.slice(0, 4)} 年が無い。祝日でも動きます`);
    }

    console.log(`JST ${key}（${[why, us.why, world.why].filter(Boolean).join("＋")}）: ${runnable.length} 本を起動します`);

    const backupHere = BACKUP_AT[key] || new Set();
    const results = [];
    for (const wf of runnable) {
      // 順に叩く（並列にしない＝順序を保つ）
      // realtime-signal は1日に何度も走るのが正常なので重複確認をしない
      if (!NO_DEDUP.has(wf) && (await alreadyRanToday(wf, today, env))) {
        console.log(`SKIP ${wf}（${today} に既に実行済み/実行中）`);
        results.push({ workflow: wf, ok: true, skipped: true });
        continue;
      }
      // 予備の回は「データは作るが人に届く通知は出さない」
      const backup = backupHere.has(wf) ? { backup: "true" } : null;
      if (backup) console.log(`${wf} は予備の回として起動します（通知なし）`);
      const extra = inputsFor(wf, jst.getUTCDay());
      const inputs = backup || extra ? { ...extra, ...backup } : null;
      results.push(await dispatch(wf, env, inputs));
    }

    const failed = results.filter((r) => !r.ok);
    if (failed.length > 0) {
      ctx.waitUntil(
        notify(
          `[ルールトレード] ワークフローを起動できませんでした（JST ${key}）`,
          "起動に失敗したもの:\n" +
            failed.map((f) => `  - ${f.workflow}${f.detail || ""}`).join("\n") +
            `\n\nGitHub Actions: https://github.com/${REPO}/actions\n` +
            "PAT の期限切れ・権限不足がよくある原因です。",
          env,
        ),
      );
    }
  },

  /**
   * 動作確認用。ブラウザで開くと今の JST と、次に何が起きるかを返す。
   * 起動はしない（GET で副作用を起こさない）。
   */
  async fetch(request, env) {
    const jst = toJst(new Date());
    const today = ymd(jst);
    const { targets, why } = targetsFor(jst);
    const body = {
      now_jst: jst.toISOString().replace("T", " ").slice(0, 16),
      trading_day: isTradingDay(jst),
      holiday_table_covers_year: isKnownYear(today),
      secrets: {
        GH_PAT: Boolean(env.GH_PAT),
        RESEND_API_KEY: Boolean(env.RESEND_API_KEY),
        NOTIFY_TO: Boolean(env.NOTIFY_TO),
        CRON_SECRET: Boolean(env.CRON_SECRET),
        // サイトの作り直し用（2026-11-21）。false でも GH_PAT の Repository access に kaburadar があれば動く
        GH_PAT_SITE: Boolean(env.GH_PAT_SITE),
      },
      repo: REPO,
      this_minute: { why, targets },
      intraday: { ...INTRADAY, now_in_range: inIntraday(hhmm(jst)) },
      morning_notify: MORNING_NOTIFY,
      backup_at: Object.fromEntries(
        Object.entries(BACKUP_AT).map(([k, v]) => [k, [...v]]),
      ),
      plan: PLAN,
      weekend_plan: WEEKEND_PLAN,
      weekday_only_plan: WEEKDAY_ONLY_PLAN,
      dispatch_inputs: DISPATCH_INPUTS,
      run_on_holidays: [...RUN_ON_HOLIDAYS],
      us: { this_minute: usTargetsFor(new Date()), plan_et: US_PLAN, known_years: US_KNOWN_YEARS },
      world: { this_minute: worldTargetsFor(new Date()), plan_jst: WORLD_PLAN },
      site: {
        repo: SITE_REPO, ref: SITE_REF, workflow: SITE_WORKFLOW,
        this_minute: siteTargetsFor(new Date(), isTradingDay), plan_jst: SITE_PLAN,
      },
    };
    return new Response(JSON.stringify(body, null, 2), {
      headers: { "Content-Type": "application/json; charset=utf-8" },
    });
  },
};
