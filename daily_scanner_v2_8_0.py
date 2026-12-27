"""
================================================================================
 デイリースキャナー v2.8.1 (341銘柄・セクター重み付け・米国フィルタ統合版)
 BNF + Minervini + MOMENTUM 統合戦略 - 実運用シグナル生成ツール

 ★v2.8.1 (2026-08-13): MOMENTUMに新高値型フィルタ追加(書籍24『ロケット投資』検証より)
   終値が52週高値の95%以上のときのみシグナル。10年BTで勝率48.8→51.9% /
   PF 2.05→2.25 / 最大DD -25.6→-18.9%。詳細 = v2_10_rocket_verification_report.md
================================================================================

機能:
  - マーケット環境判定 (BULLISH / NEUTRAL / BEARISH / PANIC)
  - サーキットブレーカー判定 (VIX>35 / 日経-15% / 5連敗)
  - v2.7.3 実証閾値 × 地合い倍率でBNF-LITEシグナル生成
  - Minervini (Trend Template + VCP + MA50押し目) シグナル生成
  - MOMENTUM (20日高値ブレイク) シグナル生成
  - Markdown形式レポート出力 (GitHub Issues / Actions Summary対応)

実行:
  python daily_scanner_v2_7_3.py
  python daily_scanner_v2_7_3.py --capital 1000000 --output signal.md
  python daily_scanner_v2_7_3.py --output signal.md --concise

GitHub Actions自動実行:
  朝  8:00 JST, 昼 12:00 JST, 晩 18:00 JST
  出力は GitHub Issue として自動投稿 (メール通知される)

資金計算:
  推奨株数 = (capital * risk_pct/100) / (entry_price - stop_price)
  PANIC時のBNF-LITEは panic_risk_mult(デフォルト0.5) でリスク半減

================================================================================
"""

from __future__ import annotations

import argparse
import os
import sys
import json
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import yfinance as yf
    import pandas as pd
    import numpy as np
except ImportError:
    print("エラー: yfinance pandas numpy が必要です")
    print("  pip install yfinance pandas numpy")
    sys.exit(1)

warnings.filterwarnings("ignore")

# ============================================================================
# 銘柄リスト (v2.7.3と同期)
# ============================================================================

STOCKS = {
    # 半導体・精密
    "8035.T": ("東京エレクトロン", "半導体製造装置"),
    "6857.T": ("アドバンテスト", "半導体製造装置"),
    "6146.T": ("ディスコ", "半導体製造装置"),
    "6920.T": ("レーザーテック", "半導体製造装置"),
    "7735.T": ("SCREEN HD", "半導体製造装置"),
    "6728.T": ("アルバック", "半導体製造装置"),
    "6323.T": ("ローツェ", "半導体製造装置"),
    "6758.T": ("ソニー", "電機"),
    "6861.T": ("キーエンス", "FAセンサー"),
    "6273.T": ("SMC", "空圧制御"),
    "6981.T": ("村田製作所", "電子部品"),
    "6762.T": ("TDK", "電子部品"),
    "6971.T": ("京セラ", "電子部品"),
    "6954.T": ("ファナック", "産業用ロボット"),
    "7011.T": ("三菱重工", "重工業"),
    "7012.T": ("川崎重工", "重工業"),
    "7013.T": ("IHI", "重工業"),
    "6301.T": ("コマツ", "建機"),
    "6326.T": ("クボタ", "農機"),
    "6367.T": ("ダイキン", "空調"),
    "6594.T": ("ニデック", "モーター"),
    "6501.T": ("日立製作所", "総合電機"),
    "6503.T": ("三菱電機", "総合電機"),
    "6506.T": ("安川電機", "モーター"),
    "6902.T": ("デンソー", "自動車部品"),

    # ゲーム・エンタメ
    "7974.T": ("任天堂", "ゲーム"),
    "9684.T": ("スクウェア・エニックス", "ゲーム"),
    "9697.T": ("カプコン", "ゲーム"),
    "9766.T": ("コナミ", "ゲーム"),
    "3659.T": ("ネクソン", "ゲーム"),
    "6460.T": ("セガサミーHD", "ゲーム"),

    # IT・グロース
    "4307.T": ("野村総研", "ITサービス"),
    "4063.T": ("信越化学", "化学"),
    "4568.T": ("第一三共", "医薬品"),
    "4519.T": ("中外製薬", "医薬品"),
    "4523.T": ("エーザイ", "医薬品"),
    "4578.T": ("大塚HD", "医薬品"),
    "2413.T": ("エムスリー", "医療IT"),
    "4751.T": ("サイバーエージェント", "広告IT"),
    "4385.T": ("メルカリ", "フリマEC"),
    "4478.T": ("フリー", "SaaS"),
    "4704.T": ("トレンドマイクロ", "セキュリティ"),

    # 小売
    "9843.T": ("ニトリHD", "小売"),
    "3382.T": ("セブン&アイ", "小売"),
    "9983.T": ("ファーストリテイリング", "小売"),
    "7532.T": ("パンパシHD", "小売"),
    "8227.T": ("しまむら", "小売"),
    "2670.T": ("ABCマート", "小売"),
    "3092.T": ("ZOZO", "ECファッション"),
    "3088.T": ("マツキヨココカラ", "ドラッグ"),
    "9832.T": ("オートバックス", "カー用品"),
    "3048.T": ("ビックカメラ", "家電量販"),

    # インバウンド・旅行
    "9201.T": ("日本航空", "空運"),
    "9202.T": ("ANA", "空運"),
    "9020.T": ("JR東日本", "鉄道"),
    "9021.T": ("JR西日本", "鉄道"),
    "9022.T": ("JR東海", "鉄道"),
    "4661.T": ("オリエンタルランド", "レジャー"),
    "9602.T": ("東宝", "映画"),

    # 通信・商社
    "9432.T": ("NTT", "通信"),
    "9433.T": ("KDDI", "通信"),
    "9434.T": ("ソフトバンク", "通信"),
    "9984.T": ("ソフトバンクG", "投資会社"),
    "8058.T": ("三菱商事", "商社"),
    "8031.T": ("三井物産", "商社"),
    "8001.T": ("伊藤忠商事", "商社"),
    "8002.T": ("丸紅", "商社"),
    "8053.T": ("住友商事", "商社"),
    "2768.T": ("双日", "商社"),

    # 自動車
    "7203.T": ("トヨタ自動車", "自動車"),
    "7267.T": ("ホンダ", "自動車"),
    "7201.T": ("日産自動車", "自動車"),
    "7269.T": ("スズキ", "自動車"),
    "7261.T": ("マツダ", "自動車"),
    "7270.T": ("SUBARU", "自動車"),

    # 素材・化学
    "4005.T": ("住友化学", "化学"),
    "4188.T": ("三菱ケミカル", "化学"),
    "4042.T": ("東ソー", "化学"),
    "4452.T": ("花王", "化学"),
    "4901.T": ("富士フイルム", "化学"),
    "3402.T": ("東レ", "化学"),
    "4183.T": ("三井化学", "化学"),
    "4204.T": ("積水化学", "化学"),
    "5019.T": ("出光興産", "石油"),
    "5020.T": ("ENEOS", "石油"),
    "5411.T": ("JFE", "鉄鋼"),
    "5401.T": ("日本製鉄", "鉄鋼"),
    "5713.T": ("住友金属鉱山", "非鉄"),
    "5802.T": ("住友電工", "電線"),

    # 食品
    "2502.T": ("アサヒGHD", "飲料"),
    "2503.T": ("キリンHD", "飲料"),
    "2802.T": ("味の素", "食品"),
    "2914.T": ("JT", "たばこ"),
    "2897.T": ("日清食品HD", "食品"),
    "2801.T": ("キッコーマン", "食品"),
    "2269.T": ("明治HD", "食品"),

    # 海運・不動産
    "9101.T": ("日本郵船", "海運"),
    "9104.T": ("商船三井", "海運"),
    "9107.T": ("川崎汽船", "海運"),
    "8802.T": ("三菱地所", "不動産"),
    "8801.T": ("三井不動産", "不動産"),
    "8830.T": ("住友不動産", "不動産"),
    "3003.T": ("ヒューリック", "不動産"),

    # 銀行・証券・保険
    "8306.T": ("三菱UFJ", "銀行"),
    "8316.T": ("三井住友FG", "銀行"),
    "8411.T": ("みずほFG", "銀行"),
    "8591.T": ("オリックス", "リース"),
    "8473.T": ("SBIホールディングス", "証券"),
    "8604.T": ("野村HD", "証券"),
    "8766.T": ("東京海上", "保険"),
    "8750.T": ("第一生命HD", "保険"),

    # 追加の主要銘柄
    "8267.T": ("イオン", "小売"),
    "8113.T": ("ユニ・チャーム", "日用品"),
    "4502.T": ("武田薬品", "医薬品"),
    "4503.T": ("アステラス製薬", "医薬品"),
    "6976.T": ("太陽誘電", "電子部品"),
    "6701.T": ("NEC", "電機"),
    "6702.T": ("富士通", "電機"),
    "6098.T": ("リクルートHD", "人材"),
    "4755.T": ("楽天グループ", "IT"),
    "9735.T": ("セコム", "警備"),
    "9064.T": ("ヤマトHD", "物流"),
    "9503.T": ("関西電力", "電力"),
    "9501.T": ("東京電力HD", "電力"),
    "9531.T": ("東京ガス", "ガス"),
    "1605.T": ("INPEX", "石油"),
    "5108.T": ("ブリヂストン", "タイヤ"),

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # ★v2.7.4: 新規追加35本(ticker_verifier.pyで疎通確認・流動性5億円/日以上)
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    # SaaS系(6本)
    "3923.T": ("ラクス", "SaaS"),
    "4776.T": ("サイボウズ", "SaaS"),
    "3994.T": ("マネーフォワード", "SaaS"),
    "4443.T": ("Sansan", "SaaS"),
    "4194.T": ("ビジョナル", "SaaS"),

    # バイオ・医療機器(5本)
    "4587.T": ("ペプチドリーム", "バイオ"),
    # 2026-06-26 除外: サンバイオ(4592)は"落ちるナイフ"でBNFが繰り返し負ける銘柄。
    #   監視対象から外す(管理外扱い)。戻したくなったら下行の # を削除するだけ。
    # "4592.T": ("サンバイオ", "バイオ"),
    "2160.T": ("GNI", "バイオ"),
    "6869.T": ("シスメックス", "医療機器"),
    "4543.T": ("テルモ", "医療機器"),

    # 半導体関連(3本) ※ディスコ/SCREEN HD/アルバックは既存のため除外
    "4186.T": ("東京応化工業", "半導体"),
    "6723.T": ("ルネサスエレクトロニクス", "半導体"),
    "6525.T": ("KOKUSAI ELECTRIC", "半導体製造装置"),

    # IT・コンサル(4本)
    "4689.T": ("LINEヤフー", "IT"),
    "9449.T": ("GMOインターネット", "IT"),
    "6532.T": ("ベイカレント", "コンサル"),
    "4324.T": ("電通グループ", "広告"),

    # 機械・電子部品(3本)
    "6324.T": ("ハーモニックドライブ", "産業用ロボット"),
    "6481.T": ("THK", "機械"),
    "6479.T": ("ミネベアミツミ", "電子部品"),

    # エンタメ・ゲーム(5本)
    "7832.T": ("バンダイナムコHD", "エンタメ"),
    "8136.T": ("サンリオ", "エンタメ"),
    "4816.T": ("東映アニメーション", "エンタメ"),
    "3635.T": ("コーエーテクモ", "ゲーム"),
    "2121.T": ("MIXI", "ゲーム"),

    # 金融(4本)
    "8593.T": ("三菱HCキャピタル", "リース"),
    "8698.T": ("マネックスG", "証券"),
    "7186.T": ("コンコルディアFG", "銀行"),
    "8572.T": ("アコム", "消費者金融"),

    # 不動産・小売・その他(3本)
    "3038.T": ("神戸物産", "食品小売"),
    "8804.T": ("東京建物", "不動産"),
    "8876.T": ("リログループ", "不動産サービス"),

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # ★v2.7.5: AI / ロボット / 防衛 / DCインフラ 40本追加
    # (ticker_verifier_ai.py で疎通確認・流動性5億円/日以上)
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    # AI半導体・AIサービス(5本)
    "6526.T": ("ソシオネクスト", "AI半導体"),
    "3993.T": ("PKSHA Technology", "AIサービス"),
    "4180.T": ("Appier Group", "AIサービス"),
    "4259.T": ("エクサウィザーズ", "AIサービス"),
    "5246.T": ("ELEMENTS", "AIサービス"),

    # 半導体・電子部品(7本)
    "6963.T": ("ローム", "半導体"),
    "3436.T": ("SUMCO", "半導体シリコン"),
    "6855.T": ("日本電子材料", "半導体"),
    "6890.T": ("フェローテックHD", "半導体"),
    "6770.T": ("アルプスアルパイン", "電子部品"),
    "6951.T": ("日本電子", "電子機器"),
    "6724.T": ("セイコーエプソン", "電機"),

    # データセンター・電線(2本)
    "5803.T": ("フジクラ", "電線"),
    "5805.T": ("SWCC", "電線"),

    # ロボット・FA・計測(6本)
    "6383.T": ("ダイフク", "産業用ロボット"),
    "6457.T": ("グローリー", "産業用ロボット"),
    "6645.T": ("オムロン", "FAセンサー"),
    "7779.T": ("サイバーダイン", "産業用ロボット"),
    "6841.T": ("横河電機", "制御機器"),
    "6754.T": ("アンリツ", "計測機器"),

    # 宇宙・防衛(3本)
    "9412.T": ("スカパーJSAT", "宇宙"),
    "7259.T": ("アイシン", "宇宙"),  # 業種はルールの区分（2026-05 からの値のまま。変えると基準が変わる）。表示は heatmap_fetch.DISPLAY_SECTOR
    "5631.T": ("日本製鋼所", "防衛"),

    # EV・自動車(2本)
    "7211.T": ("三菱自動車", "自動車"),
    "6473.T": ("ジェイテクト", "自動車部品"),

    # AI×医療(4本)
    "4480.T": ("メドレー", "医療IT"),
    "6849.T": ("日本光電", "医療機器"),
    "4151.T": ("協和キリン", "医薬品"),
    "4565.T": ("ネクセラファーマ", "バイオ"),

    # 新興SaaS/IT(3本)
    "3697.T": ("SHIFT", "ITサービス"),
    "4413.T": ("ボードルア", "ITサービス"),
    "9719.T": ("SCSK", "ITサービス"),

    # エンタメ・ゲーム(3本)
    "5253.T": ("カバー", "エンタメ"),
    "9468.T": ("KADOKAWA", "エンタメ"),
    "3656.T": ("KLab", "ゲーム"),

    # 電機・光学・再エネ・バイオ(5本)
    "7741.T": ("HOYA", "光学"),
    "6504.T": ("富士電機", "総合電機"),
    "3105.T": ("日清紡HD", "電機"),
    "9519.T": ("レノバ", "再エネ"),
    "4974.T": ("タカラバイオ", "バイオ"),

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # ★v2.7.7: REIT / 外食 / 化粧品 / 私鉄 等 29本追加(セクター多様化)
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    "8951.T": ("日本ビルファンド投資法人", "REIT"),
    "8954.T": ("オリックス不動産投資法人", "REIT"),
    "8960.T": ("ユナイテッド・アーバン", "REIT"),
    "3281.T": ("GLP投資法人", "REIT"),
    "3269.T": ("アドバンス・レジ", "REIT"),
    "7550.T": ("ゼンショーHD", "外食"),
    "3197.T": ("すかいらーくHD", "外食"),
    "9861.T": ("吉野家HD", "外食"),
    "2702.T": ("日本マクドナルドHD", "外食"),
    "4922.T": ("コーセー", "化粧品"),
    "4927.T": ("ポーラ・オルビスHD", "化粧品"),
    "4912.T": ("ライオン", "日用品"),
    "9005.T": ("東急", "私鉄"),
    "9007.T": ("小田急電鉄", "私鉄"),
    "9143.T": ("SGホールディングス", "物流"),
    "9301.T": ("三菱倉庫", "倉庫"),
    "7309.T": ("シマノ", "スポーツ"),
    "7936.T": ("アシックス", "スポーツ"),
    "7747.T": ("朝日インテック", "医療機器"),
    "3288.T": ("オープンハウスG", "不動産仲介"),
    "2433.T": ("博報堂DYHD", "広告"),
    "7951.T": ("ヤマハ", "楽器"),
    "7867.T": ("タカラトミー", "玩具"),
    "1878.T": ("大東建託", "賃貸住宅"),
    "9616.T": ("共立メンテナンス", "ホテル"),
    "9831.T": ("ヤマダHD", "家電量販"),
    "2168.T": ("パソナG", "人材"),
    "6995.T": ("東海理化", "自動車部品"),
    "3661.T": ("エムアップHD", "ITサービス"),

    # ★v2.8.0: 半導体周辺・計測・素材 10本追加
    "6856.T": ("堀場製作所", "計測機器"),
    "6845.T": ("アズビル", "制御機器"),
    "5333.T": ("日本ガイシ", "セラミックス"),
    "5301.T": ("東海カーボン", "炭素素材"),
    "4023.T": ("クレハ", "化学"),
    "6113.T": ("アマダ", "工作機械"),
    "6135.T": ("牧野フライス製作所", "工作機械"),
    "6925.T": ("ウシオ電機", "光学"),
    "6727.T": ("ワコム", "電子機器"),
    "7752.T": ("リコー", "OA機器"),

    # ★2026-06 銘柄拡大(検証合格75本・流動性5億円以上・バックテストで品質確認済み)
    "1801.T": ("大成建設", "建設"), "1802.T": ("大林組", "建設"),
    "1803.T": ("清水建設", "建設"), "1808.T": ("長谷工コーポレーション", "建設"),
    "1812.T": ("鹿島建設", "建設"), "1925.T": ("大和ハウス工業", "住宅"),
    "1928.T": ("積水ハウス", "住宅"), "2002.T": ("日清製粉グループ", "食品"),
    "2229.T": ("カルビー", "食品"), "2267.T": ("ヤクルト本社", "食品"),
    "2282.T": ("日本ハム", "食品"), "2327.T": ("日鉄ソリューションズ", "ITサービス"),
    "2371.T": ("カカクコム", "ITサービス"), "2432.T": ("ディー・エヌ・エー", "ゲーム"),
    "2587.T": ("サントリー食品", "飲料"), "2730.T": ("エディオン", "家電量販"),
    "2871.T": ("ニチレイ", "食品"), "3086.T": ("J.フロント リテイリング", "小売"),
    "3099.T": ("三越伊勢丹HD", "小売"), "3289.T": ("東急不動産HD", "不動産"),
    "3349.T": ("コスモス薬品", "小売"), "3405.T": ("クラレ", "化学"),
    "3407.T": ("旭化成", "化学"), "3765.T": ("ガンホー", "ゲーム"),
    "3774.T": ("インターネットイニシアティブ", "ITサービス"), "4021.T": ("日産化学", "化学"),
    "4506.T": ("住友ファーマ", "医薬品"), "4528.T": ("小野薬品工業", "医薬品"),
    "4540.T": ("ツムラ", "医薬品"), "4612.T": ("日本ペイントHD", "化学"),
    "4631.T": ("DIC", "化学"), "4684.T": ("オービック", "ITサービス"),
    "4902.T": ("コニカミノルタ", "電機"), "4911.T": ("資生堂", "化粧品"),
    "5101.T": ("横浜ゴム", "化学"), "5201.T": ("AGC", "化学"),
    "5406.T": ("神戸製鋼所", "鉄鋼"), "5711.T": ("三菱マテリアル", "非鉄金属"),
    "5714.T": ("DOWAHD", "非鉄金属"), "6201.T": ("豊田自動織機", "自動車部品"),
    "6305.T": ("日立建機", "機械"), "6471.T": ("日本精工", "自動車部品"),
    "6472.T": ("NTN", "自動車部品"), "6586.T": ("マキタ", "機械"),
    "6752.T": ("パナソニックHD", "電機"), "7182.T": ("ゆうちょ銀行", "銀行"),
    "7202.T": ("いすゞ自動車", "自動車"), "7272.T": ("ヤマハ発動機", "自動車"),
    "7276.T": ("小糸製作所", "自動車部品"), "7453.T": ("良品計画", "小売"),
    "7649.T": ("スギHD", "小売"), "7729.T": ("東京精密", "半導体製造装置"),
    "7731.T": ("ニコン", "精密機器"), "7733.T": ("オリンパス", "医療機器"),
    "7751.T": ("キヤノン", "精密機器"), "7762.T": ("シチズン時計", "精密機器"),
    "7911.T": ("TOPPANHD", "印刷"), "7912.T": ("大日本印刷", "印刷"),
    "8015.T": ("豊田通商", "商社"), "8233.T": ("高島屋", "小売"),
    "8252.T": ("丸井グループ", "小売"), "8308.T": ("りそなHD", "銀行"),
    "8309.T": ("三井住友トラストHD", "銀行"), "8331.T": ("千葉銀行", "銀行"),
    "8354.T": ("ふくおかFG", "銀行"), "8630.T": ("SOMPOHD", "保険"),
    "8697.T": ("日本取引所グループ", "その他金融"), "8725.T": ("MS&AD", "保険"),
    "8795.T": ("T&DHD", "保険"), "9009.T": ("京成電鉄", "鉄道"),
    "9042.T": ("阪急阪神HD", "鉄道"), "9147.T": ("NIPPON EXPRESSHD", "物流"),
    "9502.T": ("中部電力", "電力"), "9508.T": ("九州電力", "電力"),
    "9532.T": ("大阪ガス", "ガス"),

    # ★2026-06 銘柄拡大・第2弾(強セクター中心28本・バックテストで全項目改善を確認)
    "1662.T": ("石油資源開発", "石油"), "1963.T": ("日揮HD", "プラント"),
    "2784.T": ("アルフレッサHD", "医薬品卸"), "3116.T": ("トヨタ紡織", "自動車部品"),
    "3401.T": ("帝人", "化学"), "4045.T": ("東亞合成", "化学"),
    "4061.T": ("デンカ", "化学"), "4118.T": ("カネカ", "化学"),
    "4203.T": ("住友ベークライト", "化学"), "4205.T": ("日本ゼオン", "化学"),
    "4208.T": ("UBE", "化学"), "4272.T": ("日本化薬", "化学"),
    "4768.T": ("大塚商会", "ITサービス"), "5021.T": ("コスモエネルギーHD", "石油"),
    "5471.T": ("大同特殊鋼", "鉄鋼"), "5801.T": ("古河電気工業", "電線"),
    "6101.T": ("ツガミ", "工作機械"), "6103.T": ("オークマ", "工作機械"),
    "6104.T": ("芝浦機械", "工作機械"), "6361.T": ("荏原製作所", "機械"),
    "6395.T": ("タダノ", "機械"), "7003.T": ("三井E&S", "重工業"),
    "7240.T": ("NOK", "自動車部品"), "7282.T": ("豊田合成", "自動車部品"),
    "8088.T": ("岩谷産業", "商社"), "8601.T": ("大和証券グループ本社", "証券"),
    "8628.T": ("松井証券", "証券"), "9744.T": ("メイテック", "ITサービス"),
}

GLOBAL_TICKERS = {
    "^N225":  "日経225",
    "^GSPC":  "S&P500",
    "^VIX":   "VIX恐怖指数",
}

# ============================================================================
# v2.7.3 実証最適閾値
# ============================================================================

SECTOR_BNF_THRESHOLDS = {
    "ITサービス":  -8.0,  "カー用品": -8.0,  "タイヤ": -8.0,
    "レジャー": -8.0,  "保険": -8.0,  "家電量販": -8.0,
    "映画": -8.0,  "空圧制御": -8.0,  "空調": -8.0,  "重工業": -8.0,
    "ゲーム": -10.0,  "モーター": -10.0,  "リース": -10.0,
    "広告IT": -10.0,  "物流": -10.0,  "空運": -10.0,
    "自動車部品": -10.0,  "通信": -10.0,  "食品": -10.0,
    "飲料": -10.0,  "たばこ": -10.0,  "日用品": -10.0,
    "ECファッション": -12.0,  "IT": -12.0,  "ドラッグ": -12.0,
    "化学": -12.0,  "産業用ロボット": -12.0,  "石油": -12.0,
    "小売": -12.0,  "鉄道": -12.0,  "警備": -12.0,
    "医薬品": -15.0,  "SaaS": -15.0,  "医療IT": -15.0,
    "総合電機": -15.0,  "建機": -15.0,
    "フリマEC": -18.0,  "人材": -18.0,
    "投資会社": -18.0,  "電機": -18.0,
    "半導体製造装置": -22.0,  "商社": -22.0,  "銀行": -22.0,
    "電子部品": -22.0,  "自動車": -22.0,
    "半導体": -15.0,  "セキュリティ": -15.0,  "証券": -12.0,
    "鉄鋼": -15.0,  "非鉄": -15.0,  "電線": -15.0,
    "電力": -12.0,  "ガス": -12.0,  "不動産": -15.0,
    "農機": -15.0,  "海運": -18.0,  "半導体シリコン": -15.0,
    # ★v2.7.4: 新規セクター
    "エンタメ": -10.0,       # ゲームと類似
    "コンサル": -8.0,        # ITサービスと類似
    "医療機器": -12.0,       # 医薬より浅め、安定性高
    "広告": -10.0,           # 広告ITと同じ
    "食品小売": -12.0,       # 小売と同じ
    "機械": -12.0,           # 産業用ロボットと同じ
    "バイオ": -18.0,         # 高変動グロース
    "不動産サービス": -15.0,
    "消費者金融": -12.0,
    # ★v2.7.5: AI/ロボット/防衛系の新規セクター
    "AIサービス": -15.0,     # 中小型グロース、半導体類似
    "AI半導体": -15.0,       # 半導体と同じ
    "FAセンサー": -12.0,     # 産業用ロボットと同じ
    "計測機器": -12.0,       # 産業用ロボットと同じ
    "制御機器": -12.0,       # 産業用ロボットと同じ
    "防衛": -8.0,            # 重工業と同じ、政策連動で安定
    "宇宙": -18.0,           # 高ボラ・新興テーマ
    "光学": -15.0,           # 半導体類似(HOYAなど)
    "再エネ": -15.0,         # 中ボラ、政策連動
    "電子機器": -15.0,       # 電子部品より分散
    # ★v2.7.7: REIT/外食/化粧品/私鉄系の新規セクター
    "REIT": -8.0,            # 防御的、変動小さい
    "外食": -10.0,           # インバウンド連動、中ボラ
    "化粧品": -12.0,         # 消費財、グロース性あり
    "私鉄": -8.0,            # 鉄道と同じ、安定的
    "倉庫": -10.0,           # 物流と同じ
    "スポーツ": -12.0,       # 消費財、ブランド株
    "不動産仲介": -15.0,     # 不動産と同じ
    "楽器": -12.0,           # 趣味消費、中ボラ
    "玩具": -12.0,           # キャラクター連動、中ボラ
    "賃貸住宅": -10.0,       # 安定収益型
    "ホテル": -12.0,         # インバウンド連動
    "教育": -12.0,           # 安定収益型
    "default": -15.0,
}

# v2.7.3 適正化済み地合い倍率
REGIME_BNF_MULTIPLIER = {
    "BULLISH": 0.8,
    "NEUTRAL": 1.0,
    "BEARISH": 1.15,
    "PANIC":   1.3,
}


def get_bnf_threshold(sector, regime):
    base = SECTOR_BNF_THRESHOLDS.get(sector, SECTOR_BNF_THRESHOLDS["default"])
    mult = REGIME_BNF_MULTIPLIER.get(regime, 1.0)
    return base * mult


# ============================================================================
# ★v2.8.0: セクター別リスク重み付け(v2.7.8 バックテスト診断結果に基づく)
# 強セクター: 1.5倍 / 弱セクター: 0.5倍 / 除外: 0倍
# ============================================================================

SECTOR_RISK_MULTIPLIER = {
    # 🟢 強セクター(勝率60%以上 & 平均損益+5%以上)
    "人材":            1.5,
    "ホテル":          1.5,
    "投資会社":        1.5,
    "リース":          1.5,
    "証券":            1.5,
    "半導体シリコン":  1.5,
    "半導体製造装置":  1.5,
    "建機":            1.5,
    "モーター":        1.5,

    # 🔴 除外セクター(明確に勝率45%以下 or 平均損益マイナス)
    "フリマEC":        0.0,
    "スポーツ":        0.0,
    "カー用品":        0.0,
    "不動産サービス":  0.0,
    "消費者金融":      0.0,

    # 🟡 リスク半減(勝率44-47%の微妙ライン)
    "日用品":          0.5,
    "バイオ":          0.5,
    "半導体":          0.5,
    "SaaS":            0.5,
    "産業用ロボット":  0.5,

    "default":         1.0,
}


def get_sector_risk_mult(sector):
    return SECTOR_RISK_MULTIPLIER.get(sector, SECTOR_RISK_MULTIPLIER["default"])


# ============================================================================
# テクニカル指標
# ============================================================================

def prepare_indicators(df):
    df = df.copy()
    df["MA25"] = df["Close"].rolling(25).mean()
    df["MA50"] = df["Close"].rolling(50).mean()
    df["MA150"] = df["Close"].rolling(150).mean()
    df["MA200"] = df["Close"].rolling(200).mean()
    df["EMA50"] = df["Close"].ewm(span=50, adjust=False).mean()
    df["Vol20"] = df["Volume"].rolling(20).mean()
    df["BB_mid"] = df["Close"].rolling(20).mean()
    df["BB_std"] = df["Close"].rolling(20).std()
    df["BB_lower_1_5"] = df["BB_mid"] - 1.5 * df["BB_std"]
    # ATR
    high_low = df["High"] - df["Low"]
    high_close = (df["High"] - df["Close"].shift()).abs()
    low_close = (df["Low"] - df["Close"].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    df["ATR20"] = tr.rolling(20).mean()
    return df


# ============================================================================
# マーケット環境判定 (v2.7.3 と同じ)
# ============================================================================

def detect_market_regime(global_data, date):
    """BULLISH / NEUTRAL / BEARISH / PANIC の4環境判定

    ★2026-10-24 検証エンジン(integrated_backtest_v2_8_0.py)と同じルールに統一(本人決定)★
      これまでの勝率・PF・最大DDはすべて検証エンジンのルールで出した数字。
      本番だけ BULLISH の条件が緩く(日経50日線・1ヶ月騰落を見ていなかった)、
      2016〜2026/10 の 2,640営業日のうち 468日で「本番BULLISH／検証NEUTRAL」と食い違っていた。
      → 本番は検証済みの仕組みと別の戦略の組み合わせで動いていた。

      PANIC   : VIX>30 かつ 日経の1ヶ月騰落<-10%
      BEARISH : 日経<200日線 または VIX>25
      BULLISH : 日経>200日線 かつ 日経>50日線 かつ S&P500>200日線 かつ VIX<20 かつ 日経の1ヶ月騰落>0
      それ以外: NEUTRAL

      1ヶ月騰落は「22営業日前の終値比」(検証エンジンと同じ。以前の本番は30暦日前で、ここもずれていた)。
      データが足りないときの扱いも検証エンジンと同じ(BEARISHは「200日線の上」とみなし、BULLISHは成立させない)。
      tests/test_regime_parity.py が検証エンジンとの全日一致を確かめる。どちらかを変えたら必ず両方を直すこと。

    ★2026-10-24 終値が空(NaN)の行は読み飛ばす★
      yfinance は寄り付き前・取得の途中で、その日の行を終値が空のまま付けてくることがある
      (signals_log.csv で n225 が空欄の回=朝66回・夕49回)。空の行が最後にあると、
      200日線との比較が「割っている」側に倒れて、強気の相場を BEARISH と答えてしまう。
      検証エンジンの過去データには空の行が無いので、ここで落とせば答えが揃う。
    """
    try:
        ts = pd.Timestamp(date)
        sig = {}

        n225 = global_data.get("^N225")
        if n225 is not None and len(n225):
            sub = n225[n225.index <= ts]
            sub = sub[sub["Close"].notna()]
            if len(sub) >= 200:
                c = sub["Close"]
                close = float(c.iloc[-1])
                ma200 = float(c.rolling(200).mean().iloc[-1])
                ma50 = float(c.rolling(50).mean().iloc[-1])
                sig["n225_above_200ma"] = close > ma200
                sig["n225_above_50ma"] = close > ma50
                if len(sub) >= 22:
                    sig["n225_1m_change"] = (close / float(c.iloc[-22]) - 1) * 100

        sp500 = global_data.get("^GSPC")
        if sp500 is not None and len(sp500):
            sub = sp500[sp500.index <= ts]
            sub = sub[sub["Close"].notna()]
            if len(sub) >= 200:
                c = sub["Close"]
                sig["sp500_above_200ma"] = float(c.iloc[-1]) > float(c.rolling(200).mean().iloc[-1])

        vix_df = global_data.get("^VIX")
        if vix_df is not None and len(vix_df):
            sub = vix_df[vix_df.index <= ts]
            sub = sub[sub["Close"].notna()]
            if not sub.empty:
                sig["vix"] = float(sub["Close"].iloc[-1])

        vix = sig.get("vix", 20)
        chg = sig.get("n225_1m_change", 0)
        missing = [name for name, key in (("日経", "n225_above_200ma"), ("S&P500", "sp500_above_200ma"),
                                          ("VIX", "vix")) if key not in sig]
        note = f"（データ不足: {'・'.join(missing)}）" if missing else ""

        if vix > 30 and chg < -10:
            return "PANIC", f"VIX={vix:.1f} & 日経1ヶ月{chg:+.1f}%{note}"

        if not sig.get("n225_above_200ma", True) or vix > 25:
            return "BEARISH", f"日経<200MA or VIX={vix:.1f}{note}"

        if (sig.get("n225_above_200ma", False) and sig.get("n225_above_50ma", False)
                and sig.get("sp500_above_200ma", False) and vix < 20 and chg > 0):
            return "BULLISH", f"日経>200MA・>50MA・1ヶ月{chg:+.1f}%, S&P>200MA, VIX={vix:.1f}"

        # 中立の理由: BULLISH のどの条件が欠けたかを書く(表示と検証の手がかり)
        why = []
        if not sig.get("n225_above_50ma", False):
            why.append("日経<50MA")
        if chg <= 0:
            why.append(f"日経1ヶ月{chg:+.1f}%")
        if not sig.get("sp500_above_200ma", False):
            why.append("S&P<200MA")
        if vix >= 20:
            why.append(f"VIX={vix:.1f}")
        return "NEUTRAL", ("中立（" + "・".join(why) + "）" if why else "中立") + note

    except Exception as e:
        return "NEUTRAL", f"判定エラー: {e}"


# ============================================================================
# サーキットブレーカー判定
# ============================================================================

def check_halt_conditions(global_data, date, halt_vix=35.0, halt_n225_drop=15.0):
    """HALT発動判定 (VIX>35 or 日経1ヶ月-15%)"""
    try:
        vix = global_data.get("^VIX")
        n225 = global_data.get("^N225")
        if vix is None or n225 is None:
            return False, None

        vix_idx = vix.index.searchsorted(pd.Timestamp(date))
        if vix_idx >= len(vix):
            vix_idx = len(vix) - 1
        vix_close = float(vix["Close"].iloc[vix_idx])

        if vix_close > halt_vix:
            return True, f"VIX={vix_close:.1f} > {halt_vix}(極度のパニック)"

        # 日経1ヶ月変化率
        n225_idx = n225.index.searchsorted(pd.Timestamp(date))
        if n225_idx >= len(n225):
            n225_idx = len(n225) - 1
        n225_today = float(n225["Close"].iloc[n225_idx])

        n225_1m_idx = n225.index.searchsorted(pd.Timestamp(date) - timedelta(days=30))
        if n225_1m_idx < len(n225):
            n225_1m_ago = float(n225["Close"].iloc[n225_1m_idx])
            change = (n225_today - n225_1m_ago) / n225_1m_ago * 100
            if change < -halt_n225_drop:
                return True, f"日経1ヶ月{change:+.1f}%下落(急落)"

        return False, None
    except Exception:
        return False, None


# ============================================================================
# BNF-LITE シグナル検出 (v2.7.3 実証閾値)
# ============================================================================

def check_bnf_signal(df, sector, regime):
    if len(df) < 25:
        return False, None

    idx = len(df) - 1
    close = float(df["Close"].iloc[idx])
    ma25 = df["MA25"].iloc[idx]
    vol = df["Volume"].iloc[idx]
    vol_avg = df["Vol20"].iloc[idx]

    if pd.isna(ma25) or pd.isna(vol_avg):
        return False, None

    deviation = (close - ma25) / ma25 * 100
    threshold = get_bnf_threshold(sector, regime)
    if deviation > threshold:
        return False, None

    if vol < vol_avg * 1.1:
        return False, None

    bb_check = df["BB_lower_1_5"].iloc[idx]
    if pd.isna(bb_check) or close > bb_check:
        return False, None

    # ★落ちるナイフ・ガード(2026-06): サンバイオ型の崩壊を弾く。
    #   極端な乖離(-25%超の深さ)かつ200日線割れ=構造的下落 → シグナル見送り。
    #   健全な押し目(浅め・上昇トレンド中)は通す。
    KNIFE_DEPTH = -25.0
    ma200 = df["MA200"].iloc[idx]
    if not pd.isna(ma200) and deviation < KNIFE_DEPTH and close < ma200:
        return False, None

    return True, {
        "entry": close,
        "stop": close * 0.95,  # -5%
        "target": ma25,  # 25日MA復帰
        "hold_days": 14,
        "deviation": deviation,
        "threshold": threshold,
    }


# ============================================================================
# MOMENTUM シグナル検出
# ============================================================================

# ============================================================
# ★相場フィルタ用: 売りシグナル本数のカウント (2026-09-12 追加)
# ------------------------------------------------------------
# 「BEARISH/PANIC の日に 20日安値ブレイクが1本でも点灯していたら新規買いを見送る」
# という相場フィルタを10年検証したところ、最大DDが -37.3% → -18.9% と半減した
# (相場フィルタ検証/判定_相場フィルタ_2026-09-12.md)。
#
# 2026-09-12〜12-11 は「数えるだけ」で観察していた。
# ★2026-12-12 本人決定: フィルタとして効かせる(apply_market_filter)★
#   本番と同じ340銘柄で回し直して再現した(相場フィルタ検証/340銘柄再検証_2026-12/):
#     フィルタなし 1,218件 PF1.69 最大DD-37.7% 負け年1 → あり 992件 PF2.01 最大DD-18.7% 負け年0
#     同数を無作為に見送る200回のうち、勝率・PF・総損益・最大DDでフィルタを上回った回は0
#     検証で見ていない 2026-09-05〜12-03 でも なし-96,179円 → あり+87,615円
#   is_short_signal() は今も「数えるだけ」。採否を決めるのは apply_market_filter() の1か所。
#
# 定義は 空売り検証/backtest_short_v1.py の momentum_short_mask(use_new_low=False)
# を1日分に写したもの。買い側 MOMENTUM の鏡写しになっている:
#   MA200/MA50 の上→下 / 20日高値更新→20日安値更新 / 出来高1.5倍は同じ
#   5日+12%・前日+8% の過熱除外 → 符号反転
#   S&P500 前日-1%・3日-3% で停止 → 前日+1%・3日+3% で停止(踏み上げ回避)
#
# ⚠ **定義がズレると観察値が検証と対応しなくなる**。片方を直したらもう片方も直すこと。
#   乱数株価2,400日で検証コードと判定が100%一致することを確認済み(2026-09-12)。
#
# ⚠ ユニバースに1銘柄の差がある:
#     検証側(エンジン JAPAN_STOCKS) = 341銘柄(4592 サンバイオを含む)
#     本番側(このファイルの STOCKS) = 340銘柄(サンバイオは2026-06-27に恒久除外)
#   本数は本番ユニバース340銘柄で数える(実際に運用する対象と揃えるため)。
#   340銘柄で数え直した本数と341銘柄の本数が違うのは10年で10日、見送りの判定が変わる日は0日
#   (2026-12-07 確認済み)。
# ============================================================

def sp500_changes(global_data):
    """S&P500 の前日変化率 / 3日変化率を返す。取得できなければ (0.0, 0.0)。

    買い側の米国フィルタと、売りシグナル本数のカウントで**同じ値を使う**ために
    共通化した(元は scan() 内にインラインで書かれていた処理をそのまま切り出したもの)。
    """
    ch1 = ch3 = 0.0
    try:
        sp500 = global_data.get("^GSPC") if global_data else None
        if sp500 is not None and len(sp500) >= 4:
            sp_today = float(sp500["Close"].iloc[-1])
            sp_yesterday = float(sp500["Close"].iloc[-2])
            sp_3d_ago = float(sp500["Close"].iloc[-4])
            if sp_yesterday > 0:
                ch1 = (sp_today / sp_yesterday - 1) * 100
            if sp_3d_ago > 0:
                ch3 = (sp_today / sp_3d_ago - 1) * 100
    except Exception:
        pass
    return ch1, ch3


SHORT_SIG_BREAK_MARGIN = 0.001     # 20日安値を0.1%以上明確に割る
SHORT_SIG_VOL_MULT = 1.5           # 出来高20日平均の1.5倍
SHORT_SIG_OVERHEAT_5D = -12.0      # 5日で-12%超の下落は過熱として除外
SHORT_SIG_OVERHEAT_1D = -8.0       # 前日比-8%超の下落は過熱として除外
SHORT_SIG_PRICE_REG_DROP = -10.0   # 価格規制の再現(前日比-10%以下は対象外)
SHORT_SIG_MIN_TURNOVER = 5e8       # 20日平均売買代金 5億円未満は除外


def is_short_signal(df, sp500_change_1d=0.0, sp500_change_3d=0.0):
    """最新の足が「売りシグナル(20日安値ブレイク)」かを返す。

    相場フィルタの本数カウント専用。**買いシグナルの判定には使わない**。
    df は prepare_indicators() を通したもの(MA50/MA200/Vol20 を使う)。
    """
    if df is None or len(df) < 200:
        return False

    # 米国が急騰した翌日は売り方が踏まれるので対象外(買い側フィルタの符号反転)
    if sp500_change_1d > 1.0:
        return False
    if sp500_change_3d > 3.0:
        return False

    idx = len(df) - 1
    try:
        close = float(df["Close"].iloc[idx])
        low = float(df["Low"].iloc[idx])
        vol = float(df["Volume"].iloc[idx])
    except Exception:
        return False
    ma50 = df["MA50"].iloc[idx]
    ma200 = df["MA200"].iloc[idx]
    vol20 = df["Vol20"].iloc[idx]
    if pd.isna(ma50) or pd.isna(ma200) or pd.isna(vol20) or vol20 <= 0:
        return False

    # 下降トレンド(買い側の「MA50/MA200の上」の鏡)
    if close > ma200 or close > ma50:
        return False

    # 当日を除く過去20日の安値(買い側 High[idx-20:idx].max() の鏡)
    low20 = df["Low"].iloc[max(0, idx - 20):idx].min()
    if pd.isna(low20) or low20 == 0:
        return False
    if low > low20 * (1 - SHORT_SIG_BREAK_MARGIN):
        return False

    # 出来高
    if vol < vol20 * SHORT_SIG_VOL_MULT:
        return False

    # 下げ過熱の除外(買い側の上げ過熱除外の鏡)
    if idx >= 5:
        c5 = float(df["Close"].iloc[idx - 5])
        if c5 > 0:
            ret5 = (close / c5 - 1) * 100
            if ret5 < SHORT_SIG_OVERHEAT_5D:
                return False
    if idx >= 1:
        c1 = float(df["Close"].iloc[idx - 1])
        if c1 > 0:
            ret1 = (close / c1 - 1) * 100
            if ret1 < SHORT_SIG_OVERHEAT_1D:
                return False
            if ret1 <= SHORT_SIG_PRICE_REG_DROP:
                return False

    # 流動性
    turn20 = (df["Close"] * df["Volume"]).rolling(20).mean().iloc[idx]
    if pd.isna(turn20) or turn20 < SHORT_SIG_MIN_TURNOVER:
        return False

    return True


# ------------------------------------------------------------
# ★相場フィルタ本体 (2026-12-12 本番ON)
#   地合いが BEARISH/PANIC で、売りシグナルが MARKET_FILTER_MIN_COUNT 本以上出ている回は、
#   新規買いを見送る。検証エンジンの --short-signal-max 0 --ssf-regimes BEARISH,PANIC と同じ意味。
#   見送った分は捨てずに result["filtered_signals"] に残す(あとで実測するため)。
#   止めたいときは環境変数 MARKET_FILTER=off (コードを戻さずに無効化できる)。
#
#   ⚠ PANIC の日の見送りは、検証では利益を減らしていた(見送った玉 51件 +494,860円)。
#     ただし PANIC は10年で29日・ほぼ2020年3月の1局面だけなので、事前に決めた
#     「BEARISH と PANIC の両方」のまま入れた(最大DDは両方 -18.7% / BEARISHのみ -21.5%)。
#     実測がたまったら MARKET_FILTER_REGIMES を見直す。
#   ⚠ 本数は「その回の最新の足」で数える。検証は終値で数えているので、対応するのは夕方の回。
#     ザラ場の回は出来高1.5倍の条件がまだ満たされにくく、本数は少なめに出る(=見送りは弱めに働く)。
# ------------------------------------------------------------
MARKET_FILTER_REGIMES = ("BEARISH", "PANIC")
MARKET_FILTER_MIN_COUNT = 1


def market_filter_enabled():
    return os.environ.get("MARKET_FILTER", "on").strip().lower() not in ("off", "0", "false", "no")


def apply_market_filter(signals, regime, short_count, enabled=True):
    """相場フィルタをかける。戻り値: (残すシグナル, 見送ったシグナル, 発動したか)

    発動 = enabled かつ 地合いが対象 かつ 本数が閾値以上。
    発動した回は新規買いをすべて見送る(BEARISH/PANIC で出るのは BNF-LITE だけ)。
    本数が取れなかったとき(None)は発動しない=今までどおり出す(欠落より過剰の側に倒す)。
    """
    if not enabled or short_count is None:
        return list(signals), [], False
    if regime not in MARKET_FILTER_REGIMES or short_count < MARKET_FILTER_MIN_COUNT:
        return list(signals), [], False
    return [], list(signals), True


def check_momentum_signal(df, sp500_change_1d=0.0, sp500_change_3d=0.0):
    """MOMENTUM シグナル検出 (v2.8.0: 米国フィルタ + ボラ過熱フィルタ強化)"""
    if len(df) < 200:
        return False, None

    # ★v2.7.6 継承: 米国市場フィルタ
    if sp500_change_1d < -1.0:
        return False, None
    if sp500_change_3d < -3.0:
        return False, None

    idx = len(df) - 1
    close = float(df["Close"].iloc[idx])
    high = float(df["High"].iloc[idx])
    ma50 = df["MA50"].iloc[idx]
    ma200 = df["MA200"].iloc[idx]
    vol = df["Volume"].iloc[idx]
    vol_avg = df["Vol20"].iloc[idx]

    if pd.isna(ma50) or pd.isna(ma200) or pd.isna(vol_avg):
        return False, None

    if close < ma200 or close < ma50:
        return False, None

    prev_high = df["High"].iloc[max(0, idx-20):idx].max()
    if pd.isna(prev_high) or prev_high == 0:
        return False, None

    if high < prev_high:
        return False, None

    if vol < vol_avg * 1.5:
        return False, None

    # ★v2.8.0: ボラ過熱フィルタ強化(決算サプライズ等を除外)
    if idx >= 5:
        ret_5d = (close / float(df["Close"].iloc[idx-5]) - 1) * 100
        if ret_5d > 12:
            return False, None
    if idx >= 1:
        prev_close = float(df["Close"].iloc[idx-1])
        if prev_close > 0:
            day_change = (close / prev_close - 1) * 100
            if day_change > 8:
                return False, None

    # ★v2.8.1: 新高値型フィルタ(書籍24『ロケット投資』検証で採用)
    #   52週高値の近くから飛ぶ機体は押しが浅く、-5%損切りに掛かりにくい
    high_52w = df["High"].iloc[max(0, idx-252):idx+1].max()
    if pd.isna(high_52w) or high_52w <= 0 or close < high_52w * 0.95:
        return False, None

    return True, {
        "entry": prev_high,
        "stop": prev_high * 0.95,
        "target": prev_high * 1.10,
        "hold_days": 10,
        "pivot": prev_high,
    }


# ============================================================================
# MINERVINI Trend Template + VCP/MA50押し目
# ============================================================================

def check_trend_template(df):
    if len(df) < 200:
        return False
    idx = len(df) - 1
    close = float(df["Close"].iloc[idx])
    ma50 = df["MA50"].iloc[idx]
    ma150 = df["MA150"].iloc[idx]
    ma200 = df["MA200"].iloc[idx]

    if pd.isna(ma50) or pd.isna(ma150) or pd.isna(ma200):
        return False
    if not (close > ma150 and close > ma200):
        return False
    if not (ma150 > ma200):
        return False
    # MA200上昇
    if idx >= 20:
        ma200_20ago = df["MA200"].iloc[idx-20]
        if pd.isna(ma200_20ago) or ma200 <= ma200_20ago:
            return False
    if not (ma50 > ma150 > ma200):
        return False
    if close <= ma50:
        return False
    low_52w = df["Low"].iloc[max(0, idx-252):idx+1].min()
    if close < low_52w * 1.25:
        return False
    high_52w = df["High"].iloc[max(0, idx-252):idx+1].max()
    if close < high_52w * 0.75:
        return False
    if idx >= 126:
        ret_6m = (close / float(df["Close"].iloc[idx-126]) - 1) * 100
        if ret_6m < 15:
            return False
    return True


def detect_vcp(df, lookback=60):
    idx = len(df) - 1
    if idx < lookback:
        return False, None

    window = df.iloc[idx-lookback:idx+1].copy()
    atr_recent = window["ATR20"].iloc[-5:].mean()
    atr_past = window["ATR20"].iloc[:10].mean()

    if pd.isna(atr_recent) or pd.isna(atr_past) or atr_past == 0:
        return False, None

    if atr_recent > atr_past * 0.90:  # v2.5+ 緩和
        return False, None

    pivot = window["High"].iloc[:-1].max()
    current_close = window["Close"].iloc[-1]

    if current_close < pivot * 0.93 or current_close > pivot * 1.10:
        return False, None

    ranges = []
    for i in range(0, lookback - 10, 10):
        high = window["High"].iloc[i:i+10].max()
        low = window["Low"].iloc[i:i+10].min()
        if high > 0:
            ranges.append((high - low) / high * 100)

    if len(ranges) < 3:
        return False, None

    last_range = ranges[-1]
    if last_range > 15:
        return False, None

    first_half_avg = sum(ranges[:len(ranges)//2]) / max(1, len(ranges)//2)
    if last_range >= first_half_avg * 0.85:
        return False, None

    return True, pivot


def detect_ma_pullback(df):
    idx = len(df) - 1
    if idx < 200:
        return False, None

    close = float(df["Close"].iloc[idx])
    low = float(df["Low"].iloc[idx])
    ma50 = df["MA50"].iloc[idx]

    if pd.isna(ma50):
        return False, None

    recent_high = df["High"].iloc[max(0, idx-20):idx].max()

    if abs(close - ma50) / ma50 > 0.03:
        return False, None

    recent_low = df["Low"].iloc[max(0, idx-10):idx+1].min()
    if recent_low > ma50 * 1.02:
        return False, None

    open_p = float(df["Open"].iloc[idx])
    if close <= open_p:
        if idx > 0 and close <= float(df["Close"].iloc[idx-1]):
            return False, None

    return True, recent_high


def check_minervini_signal(df):
    if not check_trend_template(df):
        return False, None

    idx = len(df) - 1
    high = float(df["High"].iloc[idx])
    vol = float(df["Volume"].iloc[idx])
    vol20 = df["Vol20"].iloc[idx]

    if pd.isna(vol20) or vol < vol20 * 1.3:
        return False, None

    # Route 1: VCP
    vcp_ok, pivot_v = detect_vcp(df)
    if vcp_ok and high >= pivot_v:
        return True, {
            "entry": pivot_v,
            "stop": pivot_v * 0.91,  # -9%
            "half_target": pivot_v * 1.25,
            "hold_days": 90,
            "route": "VCP",
            "pivot": pivot_v,
        }

    # Route 2: MA50 pullback
    ma_ok, pivot_ma = detect_ma_pullback(df)
    if ma_ok and high >= pivot_ma:
        return True, {
            "entry": pivot_ma,
            "stop": pivot_ma * 0.91,
            "half_target": pivot_ma * 1.25,
            "hold_days": 90,
            "route": "MA50押し目",
            "pivot": pivot_ma,
        }

    return False, None


# ============================================================================
# ポジションサイズ計算
# ============================================================================

def calc_shares(capital, risk_pct, entry, stop, strategy, regime, panic_risk_mult=0.5, sector=None):
    risk_per_share = entry - stop
    if risk_per_share <= 0:
        return 0, 0
    risk_amount = capital * (risk_pct / 100)

    # v2.7 改善①: PANIC時のBNFリスク半減
    if strategy == "BNF-LITE" and regime == "PANIC":
        risk_amount *= panic_risk_mult

    # ★v2.8.0: セクター別リスク重み付け
    if sector is not None:
        sector_mult = get_sector_risk_mult(sector)
        if sector_mult == 0.0:
            # 除外セクターは0株推奨(=シグナル無視)
            return 0, 0
        risk_amount *= sector_mult

    shares = int(risk_amount / risk_per_share)
    # 100株単位に丸め
    shares = (shares // 100) * 100
    return shares, shares * entry


# ============================================================================
# データ取得
# ============================================================================

def fetch_global_data(days_back=400):
    end = datetime.now()
    start = end - timedelta(days=days_back)
    result = {}
    for ticker in GLOBAL_TICKERS:
        try:
            df = yf.download(ticker, start=start, end=end, progress=False, auto_adjust=False)
            if df is not None and len(df) > 0:
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)
                result[ticker] = df
        except Exception:
            pass
    return result


def fetch_stock_data(ticker, days_back=400):
    end = datetime.now()
    start = end - timedelta(days=days_back)
    try:
        df = yf.download(ticker, start=start, end=end, progress=False, auto_adjust=False)
        if df is None or len(df) == 0:
            return None
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        return df
    except Exception:
        return None


def load_delisted_last_days():
    """上場廃止した銘柄の最終売買日 {ticker: date}。(表, 読めなかった理由 or None) を返す。

    ★2026-10-24（Fable 判断）★ 上場廃止した銘柄（株式移転・TOB など）は、最終売買日より後に
    値が無い。今までは「取得失敗」に数えていて、本当の失敗と見分けられなかった。
    表は docs/delisted.json、最終売買日の決め方は precompute/delisting.py の1か所
    （前計算・バックテストと同じ答えを使う）。
    読めなくてもスキャンは止めない（今までどおり「取得失敗」に入るだけ）。理由はレポートに出す。
    """
    try:
        pre = str(Path(__file__).resolve().parent / "precompute")
        if pre not in sys.path:
            sys.path.append(pre)          # 末尾に足す（このフォルダの同名モジュールを隠さない）
        import delisting
        return {t: d.date() for t, d in delisting.last_trading_days(list(STOCKS)).items()}, None
    except Exception as e:
        return {}, "%s: %s" % (type(e).__name__, e)


# ============================================================================
# メインスキャン
# ============================================================================

def jst_now():
    """今の日本時間（タイムゾーン印なし）。

    ★2026-12-23★ 記録の時刻は、動かす場所の時計に関係なく必ず日本時間にする。
    朝昼夕の回(GitHub Actions)は UTC の時計で動いていて、記録が9時間ずれていた。
    ・朝8時の回が「前日の夕」、昼12時と夕18時の回が「朝」と記録される
    ・ダッシュボードが「データ 9時間前」と出す／最新の回を取り違える
    ザラ場の回は TZ=Asia/Tokyo で動くので、この関数でも値は変わらない。
    """
    return datetime.now(timezone(timedelta(hours=9))).replace(tzinfo=None)


def scan(capital=1_000_000, risk_pct=1.0, progress_callback=None, balance_linked=True):
    """全銘柄スキャン。

    balance_linked=False は「残高に連動できていない＝初期資金のまま計算している」
    という縮退の合図（realtime_notifier が private/trades.json を読めなかったとき）。
    このとき **単元（100株）の足切りを外す**。

    ★理由: 縮退するなら過剰の方向に倒す（引継ぎ.md §23 相談⑬ Fable 決定）★
    資金が本来より小さく見積もられていると shares が小さく出て、
    本来出るはずのシグナルが「単元未満」で**黙って消える**。
    欠落は気づけないが、過剰は見れば分かる。だから欠落ではなく過剰に倒す。
    縮退していることは呼び出し側が必ず印字し、出力にも balance_linked で残す。
    """
    now = datetime.now()      # 地合い・HALT 判定に渡す日付（今までどおり。株価の取得範囲も変えない）
    stamp = jst_now().isoformat()   # 記録・報告に書く時刻（日本時間）
    # 足切りの下限。縮退時は 0 にして「資金が足りない」を理由に落とさない
    min_shares = 100 if balance_linked else 0

    # Global data取得
    global_data = fetch_global_data()
    if not global_data:
        return {
            "error": "グローバルデータ取得失敗",
            "timestamp": stamp,
        }

    # マーケット環境判定
    regime, regime_reason = detect_market_regime(global_data, now.date())

    # HALT判定
    is_halt, halt_reason = check_halt_conditions(global_data, now.date())

    # VIX と日経の現在値
    vix_now = None
    n225_now = None
    try:
        vix = global_data.get("^VIX")
        if vix is not None and len(vix) > 0:
            v = float(vix["Close"].iloc[-1])
            # 🛡 v2.7.5: NaN を None に変換(CSVに "nan" 文字列を残さない)
            vix_now = v if not (v != v) else None  # NaN check: NaN != NaN is True
        n225 = global_data.get("^N225")
        if n225 is not None and len(n225) > 0:
            n = float(n225["Close"].iloc[-1])
            n225_now = n if not (n != n) else None
    except Exception:
        pass

    # ★v2.8.0: 米国市場(S&P500)の前日変化率 / 3日変化率(MOMENTUM フィルタ用)
    sp500_change_1d, sp500_change_3d = sp500_changes(global_data)

    # 各銘柄スキャン
    signals = []
    scanned = 0
    failed = 0
    total = len(STOCKS)
    # ★上場廃止した銘柄は対象から外す（「取得失敗」に数えない）★（2026-10-24）
    #   取得失敗は本当の失敗だけを数える。外した銘柄は ended に名前と最終売買日を残す
    last_days, delisted_error = load_delisted_last_days()
    ended = []
    # ★相場フィルタ用: この回の売りシグナル(20日安値ブレイク)の本数
    short_sig_count = 0
    short_sig_names = []

    for ticker, (name, sector) in STOCKS.items():
        if progress_callback:
            progress_callback(scanned, total, name)

        last_day = last_days.get(ticker)
        if last_day is not None and last_day < now.date():
            ended.append({"ticker": ticker, "name": name, "last_trade": last_day.isoformat()})
            continue

        df = fetch_stock_data(ticker)
        if df is None or len(df) < 200:
            failed += 1
            continue

        df = prepare_indicators(df)
        scanned += 1

        # ★相場フィルタ用の本数(買いの判定より前に・全銘柄で数える)
        try:
            if is_short_signal(df, sp500_change_1d, sp500_change_3d):
                short_sig_count += 1
                if len(short_sig_names) < 8:
                    short_sig_names.append(f"{name}({ticker.replace('.T', '')})")
        except Exception:
            pass

        # BNF-LITE (PANIC/BEARISH/NEUTRAL のみ、HALT中でもBNFは発動)
        if regime in ("PANIC", "BEARISH", "NEUTRAL"):
            ok, info = check_bnf_signal(df, sector, regime)
            if ok:
                shares, cost = calc_shares(capital, risk_pct, info["entry"],
                                           info["stop"], "BNF-LITE", regime,
                                           sector=sector)
                if shares >= min_shares:
                    signals.append({
                        "strategy": "BNF-LITE",
                        "ticker": ticker,
                        "name": name,
                        "sector": sector,
                        "entry_price": info["entry"],
                        "stop_price": info["stop"],
                        "target_price": info["target"],
                        "hold_days": info["hold_days"],
                        "shares": shares,
                        "cost": cost,
                        "info": f"乖離率{info['deviation']:.1f}%(閾値{info['threshold']:.1f}%)",
                        "regime": regime,
                    })
                    continue

        # HALT中はBNF以外は停止
        if is_halt:
            continue

        # MOMENTUM (BULLISH のみ、★v2.8.0: 米国フィルタ付き)
        if regime == "BULLISH":
            ok, info = check_momentum_signal(df, sp500_change_1d=sp500_change_1d,
                                             sp500_change_3d=sp500_change_3d)
            if ok:
                shares, cost = calc_shares(capital, risk_pct, info["entry"],
                                           info["stop"], "MOMENTUM", regime,
                                           sector=sector)
                if shares >= min_shares:
                    signals.append({
                        "strategy": "MOMENTUM",
                        "ticker": ticker,
                        "name": name,
                        "sector": sector,
                        "entry_price": info["entry"],
                        "stop_price": info["stop"],
                        "target_price": info["target"],
                        "hold_days": info["hold_days"],
                        "shares": shares,
                        "cost": cost,
                        "info": f"20日高値ブレイク ¥{info['pivot']:.0f}",
                        "regime": regime,
                    })
                    continue

        # MINERVINI (BULLISH/NEUTRAL)
        if regime in ("BULLISH", "NEUTRAL"):
            ok, info = check_minervini_signal(df)
            if ok:
                shares, cost = calc_shares(capital, risk_pct, info["entry"],
                                           info["stop"], "MINERVINI", regime,
                                           sector=sector)
                if shares >= min_shares:
                    signals.append({
                        "strategy": "MINERVINI",
                        "ticker": ticker,
                        "name": name,
                        "sector": sector,
                        "entry_price": info["entry"],
                        "stop_price": info["stop"],
                        "target_price": info["half_target"],
                        "hold_days": info["hold_days"],
                        "shares": shares,
                        "cost": cost,
                        "info": f"{info['route']} ピボット¥{info['pivot']:.0f}",
                        "regime": regime,
                    })

    # ★相場フィルタ(2026-12-12 本番ON): BEARISH/PANIC で売りシグナルが出ている回は新規買いを見送る
    mf_enabled = market_filter_enabled()
    signals, filtered_signals, mf_active = apply_market_filter(
        signals, regime, short_sig_count, enabled=mf_enabled)

    return {
        "timestamp": stamp,
        "regime": regime,
        "regime_reason": regime_reason,
        "is_halt": is_halt,
        "halt_reason": halt_reason,
        "vix": vix_now,
        "n225": n225_now,
        "scanned": scanned,
        "failed": failed,
        "ended": ended,
        "delisted_error": delisted_error,
        "total_stocks": total,
        "signals": signals,
        "short_signals": short_sig_count,
        "short_signal_names": short_sig_names,
        "market_filter_enabled": mf_enabled,
        "market_filter_active": mf_active,
        "filtered_signals": filtered_signals,
        "capital": capital,
        "risk_pct": risk_pct,
    }


# ============================================================================
# Markdown レポート生成
# ============================================================================

# ============================================================
# ★継続シグナルの判定 (2026-09-30 追加)
# ------------------------------------------------------------
# 同じ銘柄×同じ戦略のシグナルが、前営業日にも出ていたら「継続」とみなす。
# 例: ニデック(6594) MOMENTUM が 9/18〜9/25 に6日連続、価格まで同じ指示で出ていた。
#
# バックテストは建玉中の同じ銘柄に再エントリーしないので、継続日には何もしない。
# 一方これまでの通知は、継続日も「新規」の顔で届けていた＝買い増し・入り直しを誘う。
# → 通知は新規だけにし、継続は「継続中」枠にまとめて見せる。
#
# ただし継続を**消しはしない**。MOMENTUM は翌朝の寄りがピボット以上でないと約定しないので、
# 初日に買えなかった人にとって2日目はまだ有効な機会だから。
#
# ⚠ 判定は signals_log.csv を読むときに行い、**ログには列を足さない**。
#   このCSVは遵守率レポート・サイトの履歴ページ・マージ処理・相場フィルタ検証が読んでいて、
#   列を増やすと全部に波及するため。ログ自体から毎回計算でき、過去分にも遡って効く。
#   ダッシュボード(docs/index.html の computeContinuation)も同じ定義。片方を直したら両方直す。
#
# 定義:
#   前営業日 = ログに現れる scan_date のうち、今日より前で最も新しい日
#              (シグナル無しのスキャンも "(no signal)" 行として記録されるので、平日は必ず現れる)
#   継続     = (銘柄, 戦略) が前営業日のログにもある。1日でも途切れたら次は新規。
#   run_day  = 今日を含めて何営業日連続か(新規は1)
# ============================================================

def load_signal_runs(csv_path, today):
    """signals_log.csv から、前営業日に出ていた (銘柄, 戦略) → 連続日数 を返す。

    today: 'YYYY-MM-DD'。これより前の日付だけを見る(当日分は無視)。
    戻り値: {(ticker, strategy): 前営業日までの連続日数}。読めなければ空。
    """
    import csv as _csv
    if not csv_path or not os.path.exists(csv_path):
        return {}
    by_date = {}
    try:
        with open(csv_path, encoding="utf-8-sig", newline="") as f:
            for row in _csv.DictReader(f):
                d = (row.get("scan_date") or "").strip()
                if not d or d >= today:
                    continue
                keys = by_date.setdefault(d, set())
                tk = (row.get("ticker") or "").strip()
                st = (row.get("strategy") or "").strip()
                if tk and st and not st.startswith("("):
                    keys.add((tk, st))
    except Exception as e:
        print(f"  ⚠ signals_log.csv の読込に失敗(継続判定をスキップ): {e}", flush=True)
        return {}

    dates = sorted(by_date)          # 過去の営業日(古い順)
    if not dates:
        return {}
    runs = {}
    for key in by_date[dates[-1]]:   # 前営業日に出ていたものだけが継続候補
        n = 0
        for d in reversed(dates):
            if key in by_date[d]:
                n += 1
            else:
                break
        runs[key] = n
    return runs


def annotate_continuation(signals, csv_path, today):
    """各シグナルに continuing(bool) と run_day(今日で何営業日目か) を付ける。

    ログが無い・読めないときは全部を新規扱いにする(通知を止める側には倒さない)。
    """
    runs = load_signal_runs(csv_path, today)
    for s in signals:
        prev = runs.get((s.get("ticker", ""), s.get("strategy", "")), 0)
        s["continuing"] = prev > 0
        s["run_day"] = prev + 1
    return signals


def generate_markdown_report(result, concise=False):
    now = datetime.fromisoformat(result["timestamp"])
    weekday_jp = ["月", "火", "水", "木", "金", "土", "日"][now.weekday()]

    lines = []
    lines.append(f"# 📊 トレードシグナル {now.strftime('%Y-%m-%d %H:%M')} ({weekday_jp})")
    lines.append("")

    # エラー処理
    if "error" in result:
        lines.append(f"⚠️ **エラー**: {result['error']}")
        return "\n".join(lines)

    # マーケット環境
    regime_emoji = {"BULLISH": "🚀", "NEUTRAL": "⚖️", "BEARISH": "⚠️", "PANIC": "🚨"}
    emoji = regime_emoji.get(result["regime"], "❓")
    lines.append(f"## {emoji} マーケット環境: **{result['regime']}**")
    lines.append(f"- 判定理由: {result['regime_reason']}")
    if result["vix"]:
        lines.append(f"- VIX: {result['vix']:.2f}")
    if result["n225"]:
        lines.append(f"- 日経平均: ¥{result['n225']:,.0f}")
    lines.append("")

    # サーキットブレーカー
    if result["is_halt"]:
        lines.append(f"## 🔴 サーキットブレーカー: **HALT**")
        lines.append(f"- 発動理由: {result['halt_reason']}")
        lines.append(f"- **BNF-LITE のみ発動可、MOMENTUM/MINERVINI は停止**")
    else:
        lines.append(f"## 🟢 サーキットブレーカー: NORMAL")
    lines.append("")

    # ★相場フィルタ(2026-12-12〜)
    ss = result.get("short_signals")
    if ss is not None:
        if result.get("market_filter_active"):
            skipped = result.get("filtered_signals") or []
            lines.append("## 🛑 相場フィルタ: **発動(新規買いを見送り)**")
            lines.append(f"- 地合い {result['regime']} で、売りシグナル(20日安値ブレイク)が {ss} 本出ています")
            if skipped:
                lines.append(f"- 見送った買い候補: {len(skipped)} 件（"
                             + "、".join(f"{s['name']}({s['ticker'].replace('.T', '')})" for s in skipped[:12])
                             + ("…" if len(skipped) > 12 else "") + "）")
            else:
                lines.append("- 見送った買い候補: 0 件")
        elif not result.get("market_filter_enabled", True):
            lines.append(f"## ⚪ 相場フィルタ: 停止中(MARKET_FILTER=off) / 売りシグナル {ss} 本")
        else:
            lines.append(f"## 🟢 相場フィルタ: 発動なし / 売りシグナル {ss} 本")
        lines.append("")

    # スキャン状況
    lines.append(f"## 📋 スキャン結果")
    lines.append(f"- 検証銘柄: {result['total_stocks']} 銘柄")
    lines.append(f"- 取得成功: {result['scanned']} 銘柄")
    lines.append(f"- 取得失敗: {result['failed']} 銘柄")
    ended = result.get("ended") or []
    if ended:
        lines.append(f"- 上場廃止で対象外: {len(ended)} 銘柄（"
                     + "、".join(f"{e['name']}({e['ticker'].replace('.T', '')}) 最終売買日{e['last_trade']}"
                                for e in ended) + "）")
    if result.get("delisted_error"):
        lines.append(f"- ⚠️ 上場廃止の表（docs/delisted.json）を読めませんでした: {result['delisted_error']}")
    lines.append(f"- 運用資金: ¥{result['capital']:,.0f}")
    lines.append(f"- 1トレードリスク: {result['risk_pct']}%")
    lines.append("")

    # シグナル
    signals = result["signals"]
    if not signals:
        lines.append("## ❌ 本日のシグナル: **なし**")
        lines.append("")
        if result.get("market_filter_active") and result.get("filtered_signals"):
            lines.append("> 相場フィルタが発動したため、新規買いを見送りました。")
            lines.append("> 売りシグナルが0本になる(売りが止まる)まで待機してください。")
        else:
            lines.append("> 今日はエントリー候補がありませんでした。")
            lines.append("> 相場環境が改善するまで待機してください。")
        return "\n".join(lines)

    # ★2026-09-30: 前営業日から続いているシグナルは「継続中」に分ける。
    #   annotate_continuation() を通していない場合(continuing キー無し)は全部新規扱い。
    fresh = [s for s in signals if not s.get("continuing")]
    cont = [s for s in signals if s.get("continuing")]

    if fresh:
        lines.append(f"## 🎯 新規シグナル ({len(fresh)} 件)")
    else:
        lines.append("## 🎯 新規シグナル: **なし**")
        lines.append("")
        lines.append("> 今日新しく点灯した銘柄はありません（下の「継続中」だけです）。")
    lines.append("")

    # 戦略別にグルーピング(新規だけ。継続中は下で別枠)
    by_strategy = {}
    for s in fresh:
        by_strategy.setdefault(s["strategy"], []).append(s)

    strategy_emoji = {"BNF-LITE": "📉", "MOMENTUM": "🚀", "MINERVINI": "📈"}

    for strat in ["BNF-LITE", "MOMENTUM", "MINERVINI"]:
        if strat not in by_strategy:
            continue
        emo = strategy_emoji.get(strat, "●")
        lines.append(f"### {emo} {strat} ({len(by_strategy[strat])} 件)")
        lines.append("")

        # テーブル
        lines.append("| 銘柄 | セクター | 買値 | 損切り | 目標 | 株数 | 必要資金 | 備考 |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for s in by_strategy[strat]:
            lines.append(
                f"| {s['name']} ({s['ticker'].replace('.T','')}) "
                f"| {s['sector']} "
                f"| ¥{s['entry_price']:,.0f} "
                f"| ¥{s['stop_price']:,.0f} "
                f"| ¥{s['target_price']:,.0f} "
                f"| {s['shares']}株 "
                f"| ¥{s['cost']:,.0f} "
                f"| {s['info']} |"
            )
        lines.append("")

    # 継続中(前営業日から条件が続いているもの)
    if cont:
        lines.append(f"## 🔁 継続中 ({len(cont)} 件) ― 前営業日から条件が続いているもの")
        lines.append("")
        lines.append("> **新しい買い指示ではありません。**")
        lines.append("> ・すでに持っているなら何もしない（買い増し・入り直しはバックテストに無い行動です）")
        lines.append("> ・まだ約定していないなら、同じ指示がそのまま有効です"
                     "（MOMENTUM は寄りがピボット以上で約定）")
        lines.append("")
        lines.append("| 銘柄 | 戦略 | 連続 | 買値 | 損切り |")
        lines.append("|---|---|---|---|---|")
        for s in sorted(cont, key=lambda x: -x.get("run_day", 1)):
            lines.append(
                f"| {s['name']} ({s['ticker'].replace('.T','')}) "
                f"| {s['strategy']} "
                f"| {s.get('run_day', 2)}日目 "
                f"| ¥{s['entry_price']:,.0f} "
                f"| ¥{s['stop_price']:,.0f} |"
            )
        lines.append("")

    # 発注用コピペブロック(SBI証券アプリ向け)― 新規だけ
    if not concise and fresh:
        lines.append("---")
        lines.append("## 📱 SBI証券 発注用メモ（新規のみ）")
        lines.append("")
        lines.append("```")
        for i, s in enumerate(fresh, 1):
            lines.append(f"【{i}】{s['name']} ({s['ticker'].replace('.T','')})")
            lines.append(f"   買い指値: ¥{s['entry_price']:,.0f}")
            lines.append(f"   逆指値:   ¥{s['stop_price']:,.0f}")
            lines.append(f"   利確目標: ¥{s['target_price']:,.0f}")
            lines.append(f"   株数:     {s['shares']}株")
            lines.append(f"   必要資金: ¥{s['cost']:,.0f}")
            lines.append(f"   保有期限: {s['hold_days']}日")
            lines.append("")
        lines.append("```")

    # 戦略の説明
    if not concise:
        lines.append("---")
        lines.append("## 📖 戦略メモ")
        lines.append("")
        # ★数値は書かない(2026-12-05 本人指示「シグナルの実際の数値はどこにも出さない」)★
        #   この本文は公開の Issue と Actions のログ(標準出力)にそのまま出る。
        #   閾値の範囲・地合いの倍率・保有日数・利確/損切りの幅は書かない。
        lines.append("- **BNF-LITE**: 業種別の規定値の条件で判定する逆張り")
        lines.append("- **MOMENTUM**: 規定値の条件で判定する高値ブレイクの順張り")
        lines.append("- **MINERVINI**: 規定値の条件で判定する成長株(トレンド+押し目/VCP)")
        lines.append("")
        lines.append("- 閾値は地合いに応じて規定値の条件で調整。PANIC のときは建てる量を減らす")
        lines.append("")

    lines.append("---")
    lines.append("> ⚠️ バックテスト結果は過去データです。実際の投資判断は自己責任で。")
    return "\n".join(lines)


# ============================================================================
# CLI
# ============================================================================

def parse_args():
    p = argparse.ArgumentParser(description="デイリースキャナー v2.7.3")
    p.add_argument("--capital", type=float, default=1_000_000,
                   help="運用資金(円、デフォルト100万)")
    p.add_argument("--risk", type=float, default=1.0,
                   help="1トレードリスク(パーセント、デフォルト1.0)")
    p.add_argument("--output", default=None,
                   help="出力ファイル(Markdown)。GitHub Actionsで使う")
    p.add_argument("--concise", action="store_true",
                   help="簡潔モード(説明・メモを省略)")
    p.add_argument("--json-output", default=None,
                   help="JSON形式での出力ファイル")
    p.add_argument("--log-csv", default="signals_log.csv",
                   help="継続シグナルの判定に使う履歴(前営業日との比較)。"
                        "無ければ全部を新規扱い")
    return p.parse_args()


def main():
    args = parse_args()

    print(f"🎯 デイリースキャナー v2.7.3 起動", flush=True)
    print(f"   運用資金: ¥{args.capital:,.0f}", flush=True)
    print(f"   1トレードリスク: {args.risk}%", flush=True)
    print(f"", flush=True)

    def progress(n, total, name):
        if n % 10 == 0:
            print(f"  スキャン中... {n}/{total} ({name})", flush=True)

    result = scan(capital=args.capital, risk_pct=args.risk, progress_callback=progress)

    # ★前営業日から続いているシグナルに印を付ける(Issue本文で「継続中」に分けるため)
    if result.get("signals") and "error" not in result:
        today = str(result.get("timestamp", datetime.now().isoformat()))[:10]
        annotate_continuation(result["signals"], args.log_csv, today)
        n_cont = sum(1 for s in result["signals"] if s.get("continuing"))
        if n_cont:
            print(f"  🔁 継続中 {n_cont}件 / 新規 {len(result['signals']) - n_cont}件", flush=True)

    # Markdownレポート
    report = generate_markdown_report(result, concise=args.concise)

    # 標準出力にも
    print("")
    print(report)

    # ファイル出力
    if args.output:
        Path(args.output).write_text(report, encoding="utf-8")
        print(f"\n✓ Markdownレポート保存: {args.output}")

    if args.json_output:
        # JSONシリアライズ可能な形に
        json_result = {
            "timestamp": result.get("timestamp"),
            "regime": result.get("regime"),
            "is_halt": result.get("is_halt"),
            "halt_reason": result.get("halt_reason"),
            "vix": result.get("vix"),
            "n225": result.get("n225"),
            "capital": result.get("capital"),
            "signals": result.get("signals", []),
        }
        Path(args.json_output).write_text(
            json.dumps(json_result, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8"
        )
        print(f"✓ JSON保存: {args.json_output}")


if __name__ == "__main__":
    main()
