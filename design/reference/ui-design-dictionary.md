# UI Design Dictionary 参考抜粋

- 出典: https://ui-design-dictionary.pages.dev/ （2026-11-26 取得）
- 項目数: 108 / カテゴリ数: 15
- 各項目: 名称（日本語）/ 概要 / 使いどころ / タグ / 代表例。プレビューHTMLは省略。

## Navigation（14）

### Hamburger Menu（ハンバーガーメニュー）
- 概要: 三本線アイコンでメニューの開閉を制御する。モバイルで頻出。
- 使いどころ: 画面幅が狭くナビ項目が多い場合
- タグ: Mobile, Responsive
- 例: YouTube, Airbnb, GitHub Mobile

### Tab Bar（タブバー）
- 概要: 画面下部に固定配置される主要セクションの切替UI。iOS/Androidの標準パターン。
- 使いどころ: 3〜5個の主要セクションを持つアプリ
- タグ: Mobile, iOS, Android
- 例: Instagram, Twitter/X, LINE

### Breadcrumb（パンくずリスト）
- 概要: 現在位置までの階層パスを表示し、上位ページへの導線を提供する。
- 使いどころ: 3階層以上のサイト構造
- タグ: Web, Hierarchy
- 例: Amazon, Rakuten, Wikipedia

### Sidebar Navigation（サイドバーナビ）
- 概要: 画面左側に常時表示されるナビゲーション。デスクトップ管理画面の定番。
- 使いどころ: 多数のメニュー項目がある管理系UI
- タグ: Desktop, Admin
- 例: Slack, Notion, Figma

### Mega Menu（メガメニュー）
- 概要: ホバーで大きなパネルが展開され、多数のリンクをカテゴリごとに表示する。
- 使いどころ: 大量のカテゴリやサービスを持つサイト
- タグ: Web, EC, Large Site
- 例: Amazon, Apple, Microsoft

### Pagination（ページネーション）
- 概要: コンテンツを複数ページに分割し、番号付きリンクで移動する。
- 使いどころ: 検索結果・商品一覧
- タグ: Web, List
- 例: Google, GitHub Issues

### Infinite Scroll（無限スクロール）
- 概要: スクロール末尾到達時に自動的にコンテンツを追加読み込みする。
- 使いどころ: SNSフィード・画像ギャラリー
- タグ: Mobile, SNS, Feed
- 例: Twitter/X, Pinterest, TikTok

### Sticky Header（固定ヘッダー）
- 概要: スクロールしても画面上部に固定表示されるヘッダー。
- 使いどころ: ナビを常にアクセス可能にしたい場合
- タグ: Web, Mobile
- 例: Most websites

### Drawer（ドロワー）
- 概要: 画面端からスライドインするパネル。ナビやフィルターに使用。
- 使いどころ: モバイルのメインナビ・フィルターパネル
- タグ: Mobile, Responsive
- 例: Gmail, Google Maps

### Command Palette（コマンドパレット）
- 概要: キーボードショートカットで呼び出す検索+コマンド実行UI。パワーユーザー向け。
- 使いどころ: 多機能アプリでの高速操作
- タグ: Desktop, Productivity
- 例: VS Code, Figma, Notion, Linear

### Segmented Control（セグメンテッドコントロール）
- 概要: 2〜5個の排他的選択肢を横並びボタンで切り替える。タブの軽量版。
- 使いどころ: ビュー切替・フィルター切替
- タグ: iOS, Mobile, Filter
- 例: Apple Maps, iOS Settings

### Tabs（タブ）
- 概要: 同一画面内でコンテンツ領域を切り替える水平タブ。
- 使いどころ: 関連する複数ビューの切替
- タグ: Web, Desktop, Mobile
- 例: Chrome, Material UI

### Stepper / Wizard（ステッパー）
- 概要: 複数ステップのプロセスを順番に案内するナビゲーション。
- 使いどころ: 会員登録・決済フロー・初期設定
- タグ: Form, EC, Onboarding
- 例: Stripe, Shopify

### Anchor Navigation（アンカーナビ）
- 概要: ページ内の各セクションへスムーズスクロールで移動するリンク群。
- 使いどころ: ランディングページ・ドキュメント
- タグ: LP, Web, Long-form
- 例: Apple, MDN

## Layout（9）

### Grid Layout（グリッドレイアウト）
- 概要: コンテンツを均等なグリッドセルに配置する基本レイアウト。
- 使いどころ: 商品一覧・カードUI・ダッシュボード
- タグ: Web, Basic, Responsive
- 例: EC sites, Pinterest

### Masonry Layout（メイソンリー）
- 概要: 高さの異なるカードをレンガ積みのように隙間なく並べるレイアウト。
- 使いどころ: 画像ギャラリー・SNSフィード
- タグ: Web, Image, Pinterest
- 例: Pinterest, Unsplash

### Card Layout（カードレイアウト）
- 概要: 情報を独立したカード単位にまとめて並べるパターン。
- 使いどころ: 商品・記事・ユーザー情報の一覧表示
- タグ: Web, Mobile, Basic
- 例: Trello, Medium, App Store

### Split Screen（スプリットスクリーン）
- 概要: 画面を左右に2分割し、異なるコンテンツを並べるレイアウト。
- 使いどころ: LP・比較表示・メール/チャットUI
- タグ: LP, Web, Desktop
- 例: Slack, Outlook

### Hero Section（ヒーローセクション）
- 概要: ページ冒頭の大きなビジュアル+見出し+CTA。第一印象を決定する。
- 使いどころ: LP・コーポレートサイトのトップ
- タグ: LP, Web, Marketing
- 例: Apple, Stripe, Notion

### Bento Grid（ベントグリッド）
- 概要: 様々なサイズのカードをタイル状に配置するモダンレイアウト。
- 使いどころ: 機能紹介・ダッシュボード
- タグ: Web, Modern, Dashboard
- 例: Apple, Linear, Vercel

### Holy Grail Layout（ホーリーグレイル）
- 概要: ヘッダー+フッター+3カラムの伝統的Webレイアウト。
- 使いどころ: ニュースサイト・ブログ
- タグ: Web, Classic, Desktop
- 例: Yahoo!, News sites

### Full Bleed（フルブリード）
- 概要: コンテンツを画面幅いっぱいに広げるレイアウト。没入感を演出。
- 使いどころ: 写真・動画メインのLP
- タグ: Web, LP, Photo
- 例: Apple, Medium

### Sticky Sidebar（スティッキーサイドバー）
- 概要: メインコンテンツのスクロールに追従するサイドバー。
- 使いどころ: ブログ目次・EC商品詳細の購入ボタン
- タグ: Web, Blog, EC
- 例: Amazon, Hatena Blog

## Forms & Input（17）

### Text Field（テキストフィールド）
- 概要: 1行のテキスト入力。ラベル・プレースホルダー・バリデーション状態を持つ。
- 使いどころ: ログイン・検索・あらゆるフォーム
- タグ: Form, Basic
- 例: Material Design, iOS

### Textarea（テキストエリア）
- 概要: 複数行のテキスト入力。リサイズ可能。
- 使いどころ: コメント・メッセージ・説明文入力
- タグ: Form, Basic
- 例: GitHub Issues, Contact forms

### Select / Dropdown（セレクト）
- 概要: 選択肢のリストから1つを選ぶ。クリックでリストが展開する。
- 使いどころ: 国・都道府県・カテゴリ選択
- タグ: Form, Basic
- 例: EC sites

### Checkbox（チェックボックス）
- 概要: 複数の選択肢から任意の数を選択できるUI。
- 使いどころ: 設定・フィルター・同意確認
- タグ: Form, Basic
- 例: Settings screens

### Radio Button（ラジオボタン）
- 概要: 複数の選択肢から1つだけを選択するUI。排他的選択。
- 使いどころ: 支払い方法・配送方法の選択
- タグ: Form, Basic
- 例: Checkout forms

### Toggle Switch（トグルスイッチ）
- 概要: ON/OFFの2状態を切り替えるスイッチUI。即座に設定が反映される。
- 使いどころ: 設定のON/OFF
- タグ: Form, Mobile, Settings
- 例: iOS Settings, Android

### Slider / Range（スライダー）
- 概要: ドラッグで数値を連続的に選択するUI。
- 使いどころ: 価格帯・音量・明るさ調整
- タグ: Form, Filter
- 例: Spotify, Price filters

### Date Picker（デートピッカー）
- 概要: カレンダーUIから日付を選択する。
- 使いどころ: 予約・スケジュール・期間指定
- タグ: Form, Booking
- 例: Airbnb, Google Calendar

### File Upload（ファイルアップロード）
- 概要: ファイルを選択またはドラッグ&ドロップでアップロードするUI。
- 使いどころ: 画像・書類のアップロード
- タグ: Form, Web
- 例: Dropbox, Google Drive

### Search Bar（検索バー）
- 概要: キーワードを入力してコンテンツを検索するUI。
- 使いどころ: サイト内検索・フィルター
- タグ: Basic, Web, Mobile
- 例: Google, Spotify

### Autocomplete（オートコンプリート）
- 概要: 入力に応じて候補を自動表示し、選択を補助するUI。
- 使いどころ: 検索・住所入力・タグ入力
- タグ: Form, Search
- 例: Google, GitHub

### Tag Input（タグ入力）
- 概要: タグをチップとして追加・削除できるマルチ入力UI。
- 使いどころ: 記事のタグ付け・フィルター選択
- タグ: Form, Tag
- 例: WordPress, Notion

### OTP Input（OTP入力）
- 概要: ワンタイムパスワードを1文字ずつ個別入力するUI。
- 使いどころ: 2要素認証・SMS認証
- タグ: Form, Auth, Security
- 例: Banking apps, Auth services

### Password Strength Meter（パスワード強度メーター）
- 概要: パスワード入力時にリアルタイムで強度を表示するUI。
- 使いどころ: 新規登録・パスワード変更
- タグ: Form, Security
- 例: Web services

### Color Picker（カラーピッカー）
- 概要: 色をビジュアルに選択するUI。
- 使いどころ: テーマ設定・デザインツール
- タグ: Form, Design Tool
- 例: Figma, Canva

### Inline Edit（インラインエディット）
- 概要: 表示テキストを直接クリックして編集モードに切り替えるUI。
- 使いどころ: タイトル編集・セル値の直接変更
- タグ: Form, Advanced
- 例: Notion, Jira, Trello

### Multi-step Form（マルチステップフォーム）
- 概要: 長いフォームをステップに分割し段階的に入力させるUI。
- 使いどころ: 会員登録・アンケート・申し込み
- タグ: Form, UX
- 例: Insurance apps, Typeform

## Data Display（13）

### Table（テーブル）
- 概要: 行と列で構造化されたデータを表示する。ソート・フィルター機能を持つことが多い。
- 使いどころ: 管理画面・レポート・比較表
- タグ: Data, Admin
- 例: Airtable, Google Sheets

### List View（リストビュー）
- 概要: データを垂直リストで表示するシンプルなパターン。
- 使いどころ: メール一覧・連絡先・設定項目
- タグ: Data, Basic, Mobile
- 例: Gmail, iOS Settings

### Tree View（ツリービュー）
- 概要: 階層的なデータを展開/折りたたみ可能なツリーで表示する。
- 使いどころ: ファイルエクスプローラー・組織図
- タグ: Data, Hierarchy
- 例: VS Code, Finder

### Timeline（タイムライン）
- 概要: 時間軸に沿ってイベントを表示するUI。
- 使いどころ: アクティビティログ・プロジェクト進捗
- タグ: Data, History
- 例: GitHub, Facebook

### Kanban Board（カンバンボード）
- 概要: カードをカラム間でドラッグ移動するタスク管理UI。
- 使いどころ: プロジェクト管理・ワークフロー
- タグ: Task, Project
- 例: Trello, Jira, Notion

### Stat Card（統計カード）
- 概要: 数値指標を大きく目立たせるカード。ダッシュボードの定番。
- 使いどころ: ダッシュボード・レポート
- タグ: Dashboard, Data
- 例: Stripe, Google Analytics

### Badge（バッジ）
- 概要: アイコンや要素の隅に付く小さな通知マーク。
- 使いどころ: 未読数・ステータス表示
- タグ: UI Part, Notification
- 例: iOS, Slack

### Tag / Chip（タグ / チップ）
- 概要: カテゴリやステータスを小さなラベルで表現する。
- 使いどころ: カテゴリ分類・ステータス表示・フィルター
- タグ: UI Part, Category
- 例: GitHub Labels, Gmail

### Avatar（アバター）
- 概要: ユーザーのプロフィール画像やイニシャルを円形で表示する。
- 使いどころ: ユーザー識別・コメント・チャット
- タグ: UI Part, User
- 例: Slack, GitHub

### Progress Bar（プログレスバー）
- 概要: タスクや処理の進捗率を横棒グラフで表示する。
- 使いどころ: ファイルアップロード・プロフィール完成度
- タグ: UI Part, Progress
- 例: LinkedIn, YouTube

### Skeleton Screen（スケルトンスクリーン）
- 概要: コンテンツ読み込み中にレイアウトの骨格をプレースホルダーで表示する。
- 使いどころ: ページ読み込み時のレイアウトシフト防止
- タグ: Loading, UX
- 例: Facebook, YouTube, LinkedIn

### Empty State（エンプティステート）
- 概要: データがない時のプレースホルダー表示。行動を促すCTAを含む。
- 使いどころ: 初回利用時・検索結果0件
- タグ: UX, State
- 例: Slack, Notion

### Chart / Graph（チャート）
- 概要: データを折れ線・棒・円などのグラフで視覚化する。
- 使いどころ: ダッシュボード・レポート・分析
- タグ: Data, Dashboard
- 例: Google Analytics, Stripe

## Feedback（8）

### Toast / Snackbar（トースト）
- 概要: 一時的なメッセージを画面端に表示し自動で消えるUI。
- 使いどころ: 操作完了通知・軽微なエラー通知
- タグ: Notification, Lightweight
- 例: Material Design, macOS

### Modal / Dialog（モーダル）
- 概要: 背景を暗転させてコンテンツを前面に表示する。ユーザーの注目を強制する。
- 使いどころ: 確認・フォーム入力・重要な通知
- タグ: Overlay, Critical
- 例: All websites

### Alert / Banner（アラート）
- 概要: 画面上部などに固定表示される重要な通知メッセージ。
- 使いどころ: システム通知・メンテナンス告知・エラー
- タグ: Notification, Important
- 例: GitHub, AWS Console

### Tooltip（ツールチップ）
- 概要: ホバーやフォーカス時に補助情報を小さなポップアップで表示する。
- 使いどころ: アイコンの説明・略語の補足
- タグ: Help, Micro-interaction
- 例: GitHub, Figma

### Popover（ポップオーバー）
- 概要: クリックでトリガーされるリッチなフローティングUI。
- 使いどころ: ユーザープロフィール・詳細情報
- タグ: Overlay, Info
- 例: GitHub, Slack

### Loading Spinner（ローディングスピナー）
- 概要: 処理中であることを示す回転アニメーション。
- 使いどころ: API通信中・ボタン処理中
- タグ: Loading, Basic
- 例: All web apps

### Confirmation Dialog（確認ダイアログ）
- 概要: 破壊的操作の前にユーザーに確認を求めるダイアログ。
- 使いどころ: 削除・送信・決済の最終確認
- タグ: Safety, Confirm
- 例: GitHub 'Delete repository'

### Notification Panel（通知パネル）
- 概要: 通知一覧をドロップダウンパネルで表示する。
- 使いどころ: アプリ内通知の一覧表示
- タグ: Notification, Overlay
- 例: Facebook, GitHub, Slack

## Content（9）

### Accordion（アコーディオン）
- 概要: 見出しクリックで内容の展開/折りたたみを切り替える。
- 使いどころ: FAQ・設定項目・長い情報の折りたたみ
- タグ: Content, FAQ
- 例: FAQ pages, Apple

### Carousel / Slider（カルーセル）
- 概要: 複数のコンテンツを左右にスワイプ/クリックで切り替える。
- 使いどころ: 商品画像・バナー・おすすめ表示
- タグ: Content, Image, Mobile
- 例: EC sites, Netflix

### Lightbox（ライトボックス）
- 概要: 画像をフルスクリーンオーバーレイで拡大表示する。
- 使いどころ: 画像ギャラリー・商品画像
- タグ: Image, Overlay
- 例: Unsplash, EC product pages

### Pricing Table（料金テーブル）
- 概要: 複数プランを横並びで比較表示する。おすすめプランを強調。
- 使いどころ: SaaS料金ページ
- タグ: Marketing, LP, SaaS
- 例: Notion, Vercel, Figma

### Testimonial（テスティモニアル）
- 概要: ユーザーの声・レビュー・推薦文を表示するUI。
- 使いどころ: LP・製品ページ・レビュー
- タグ: Marketing, LP, Trust
- 例: SaaS LPs

### CTA Section（CTAセクション）
- 概要: ユーザーの行動を促す大きなボタンとメッセージのセクション。
- 使いどころ: LP・記事末尾
- タグ: Marketing, LP, Conversion
- 例: SaaS LPs

### FAQ Section（FAQセクション）
- 概要: よくある質問とその回答をまとめた専用セクション。
- 使いどころ: LP・ヘルプページ
- タグ: Support, LP
- 例: Stripe, Notion

### Feature Section（フィーチャーセクション）
- 概要: 製品の機能をアイコン+テキストでグリッド表示する。
- 使いどころ: LP・製品ページの機能紹介
- タグ: LP, Marketing
- 例: SaaS LPs

### Comparison Table（比較テーブル）
- 概要: 複数のオプションを機能ごとに比較する表。
- 使いどころ: プラン比較・製品比較
- タグ: Marketing, Decision
- 例: Apple, SaaS pricing

## Actions（8）

### Button（ボタン）
- 概要: クリックでアクションを実行するUI。Primary/Secondary/Ghostなど複数バリエーション。
- 使いどころ: あらゆるアクショントリガー
- タグ: Basic, Form
- 例: All UI

### FAB（フローティングアクションボタン）
- 概要: 画面上に浮遊する円形のメインアクションボタン。
- 使いどころ: 主要アクション（新規作成・メッセージ送信）
- タグ: Mobile, Material Design
- 例: Gmail, Google Maps

### Context Menu（コンテキストメニュー）
- 概要: 右クリックで表示されるアクションメニュー。
- 使いどころ: ファイル操作・テキスト操作
- タグ: Desktop, Operation
- 例: OS, Figma, VS Code

### Action Sheet（アクションシート）
- 概要: 画面下部からスライドアップするモバイル向けアクション選択UI。
- 使いどころ: 共有・操作選択・確認
- タグ: Mobile, iOS
- 例: iOS Share, LINE

### Split Button（スプリットボタン）
- 概要: メインアクションとドロップダウンによる追加アクションを組み合わせたボタン。
- 使いどころ: 保存+別名保存、送信+予約送信
- タグ: Desktop, Advanced
- 例: Google Docs, Outlook

### Button Group（ボタングループ）
- 概要: 関連するアクションボタンを横並びで結合表示する。
- 使いどころ: テキストエディタのツールバー・表示切替
- タグ: UI Part, Basic
- 例: VS Code, Slack

### Swipe Actions（スワイプアクション）
- 概要: リスト項目を左右にスワイプして操作するモバイルパターン。
- 使いどころ: メール削除・アーカイブ・既読
- タグ: Mobile, Gesture
- 例: iOS Mail, Slack

### Pull to Refresh（プルトゥリフレッシュ）
- 概要: 画面を下に引いてコンテンツを更新するモバイルジェスチャー。
- 使いどころ: フィード・メール・SNSの更新
- タグ: Mobile, Gesture
- 例: Twitter/X, Instagram

## Mobile（4）

### Bottom Sheet（ボトムシート）
- 概要: 画面下部からスライドアップする半モーダルパネル。
- 使いどころ: 詳細表示・フィルター・追加情報
- タグ: Mobile, Overlay
- 例: Google Maps, Apple Maps

### Stories（ストーリーズ）
- 概要: 画面上部の円形アイコン行。タップで全画面コンテンツを表示する。
- 使いどころ: 短期間で消えるコンテンツ共有
- タグ: SNS, Video
- 例: Instagram, LINE, YouTube

### App Bar（アプリバー）
- 概要: アプリ画面上部のタイトルバー。戻るボタン・タイトル・アクションを含む。
- 使いどころ: 全モバイルアプリ
- タグ: Mobile, Navigation
- 例: iOS, Android

### Speed Dial（スピードダイヤル）
- 概要: FABをタップすると複数のサブアクションが扇状に展開するUI。
- 使いどころ: FABの拡張・複数関連アクション
- タグ: Mobile, Material Design
- 例: Google apps

## Social & Communication（5）

### Chat UI（チャットUI）
- 概要: メッセージを左右に振り分けるチャット形式のUI。
- 使いどころ: チャット・カスタマーサポート・AI対話
- タグ: Message, Realtime
- 例: LINE, Slack, ChatGPT

### Comment Thread（コメントスレッド）
- 概要: ネストされたコメントと返信のスレッド表示。
- 使いどころ: ブログ・掲示板・コードレビュー
- タグ: Community, Comment
- 例: Reddit, GitHub PR

### Emoji Reactions（リアクション）
- 概要: メッセージやコンテンツに絵文字で反応するUI。
- 使いどころ: チャット・SNS・コメント
- タグ: Social, Micro-interaction
- 例: Slack, GitHub, Facebook

### Feed Card（フィードカード）
- 概要: SNSフィードの投稿カード。アバター・テキスト・画像・アクション行。
- 使いどころ: SNS投稿一覧・ニュースフィード
- タグ: SNS, Feed
- 例: Twitter/X, Facebook, LinkedIn

### @Mention（メンション）
- 概要: テキスト入力中に@で始まるユーザー候補をサジェストするUI。
- 使いどころ: チャット・コメント・タスク割り当て
- タグ: Social, Input Assist
- 例: Slack, GitHub, Notion

## Onboarding & Guidance（3）

### Walkthrough（ウォークスルー）
- 概要: UIの要素をハイライトし、ステップバイステップで使い方を案内するオーバーレイ。
- 使いどころ: 初回利用時の機能紹介
- タグ: Onboarding, Tutorial
- 例: Slack, Notion

### Welcome Screen（ウェルカム画面）
- 概要: アプリ初回起動時に表示されるスワイプ式のイントロダクション画面。
- 使いどころ: アプリの初回起動・主要機能の紹介
- タグ: Onboarding, Mobile
- 例: Most mobile apps

### Progress Checklist（プログレスチェックリスト）
- 概要: セットアップの完了度をチェックリストで表示し、次のアクションを促す。
- 使いどころ: 初期設定・プロフィール完成度
- タグ: Onboarding, Gamification
- 例: Notion, LinkedIn

## Media（3）

### Video Player（ビデオプレーヤー）
- 概要: 動画再生UI。再生/一時停止・シーク・音量・全画面のコントロールを含む。
- 使いどころ: 動画再生・ストリーミング
- タグ: Media, Video
- 例: YouTube, Netflix

### Audio Player（オーディオプレーヤー）
- 概要: 音声再生UI。再生ボタン・波形・プログレスバーを含む。
- 使いどころ: ポッドキャスト・音楽・音声メッセージ
- タグ: Media, Audio
- 例: Spotify, Apple Music

### Image Gallery（イメージギャラリー）
- 概要: 複数画像をグリッドやスライドで表示する。タップで拡大。
- 使いどころ: 商品画像・ポートフォリオ
- タグ: Image, Media
- 例: Instagram, Google Photos

## Commerce（3）

### Product Card（商品カード）
- 概要: 商品画像・名前・価格・レーティングを1枚にまとめたECカード。
- 使いどころ: 商品一覧ページ
- タグ: EC, Product
- 例: Amazon, ZOZOTOWN

### Shopping Cart（カート）
- 概要: 選択した商品と数量・小計を表示し、決済へ進むUI。
- 使いどころ: ECサイトの買い物かご
- タグ: EC, Checkout
- 例: Amazon, Shopify

### Rating / Review（レーティング）
- 概要: 星やスコアで評価を表示・入力するUI。
- 使いどころ: 商品レビュー・サービス評価
- タグ: EC, Feedback
- 例: Amazon, App Store

## Advanced Patterns（6）

### Dark Mode Toggle（ダークモード切替）
- 概要: ライト/ダークテーマをワンクリックで切り替えるUI。
- 使いどころ: テーマ設定
- タグ: Accessibility, Settings
- 例: Most modern apps

### Drag & Drop（ドラッグ&ドロップ）
- 概要: 要素をドラッグして並べ替えや移動を行うインタラクション。
- 使いどころ: リスト並べ替え・ファイル移動
- タグ: Interaction, Advanced
- 例: Trello, Notion, Figma

### Virtual Scroll（仮想スクロール）
- 概要: 大量データのうち画面に表示される分だけをDOMに描画する最適化パターン。
- 使いどころ: 数千〜数百万行のリスト
- タグ: Performance, Data
- 例: Slack, VS Code, Google Sheets

### Responsive Breakpoints（レスポンシブブレークポイント）
- 概要: 画面幅に応じてレイアウトを変化させるパターン。
- 使いどころ: 全Webサイト
- タグ: Responsive, Basic, CSS
- 例: All modern websites

### Micro-interactions（マイクロインタラクション）
- 概要: ホバー・クリック・遷移時の小さなアニメーションやフィードバック。
- 使いどころ: ボタンホバー・いいね・状態遷移
- タグ: Animation, UX
- 例: Twitter, Stripe

### Keyboard Shortcuts（キーボードショートカット一覧）
- 概要: 利用可能なキーボードショートカットをオーバーレイで一覧表示する。
- 使いどころ: 多機能アプリのショートカット参照
- タグ: Accessibility, Power User
- 例: Gmail, Notion, Figma

## Authentication（2）

### Login Form（ログインフォーム）
- 概要: メール/パスワードでサインインするフォーム。ソーシャルログインボタンを含むことが多い。
- 使いどころ: ログインページ
- タグ: Auth, Form
- 例: All web services

### Sign Up Form（新規登録フォーム）
- 概要: アカウント作成のためのフォーム。
- 使いどころ: 新規登録ページ
- タグ: Auth, Form
- 例: All web services

## Error & System（4）

### 404 Page（404ページ）
- 概要: ページが見つからない時のエラーページ。
- 使いどころ: 存在しないURLアクセス時
- タグ: Error, Web
- 例: GitHub 404, Slack

### Error State（エラー状態）
- 概要: 操作失敗時の状態表示。エラー内容と復旧アクションを提示。
- 使いどころ: API失敗・バリデーションエラー
- タグ: Error, UX
- 例: All web apps

### Maintenance Page（メンテナンス画面）
- 概要: システムメンテナンス中に表示されるページ。
- 使いどころ: 計画メンテナンス・障害時
- タグ: System, Web
- 例: Twitter/X, GitHub

### Cookie Banner（クッキーバナー）
- 概要: Cookie利用の同意を求めるGDPR対応バナー。
- 使いどころ: EU向けWebサイト
- タグ: Legal, Web
- 例: EU websites

