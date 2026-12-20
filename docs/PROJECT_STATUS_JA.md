# PerfLensの現状と仕様

**基準日: 2026年11月16日**

**Windowsでの最新実測: 2026年10月8日**

この文書は、PerfLensを初めて見る人向けに、製品の目的、現在できること、保存先、Windows実測、未解決事項を説明します。設計上の将来像と、実際に動作確認できた範囲を分けて記載しています。現在の実装はコードとテストを根拠にし、Windows固有の動作は実機証跡がある場合に限って「実測済み」としています。

## 利用者向けの入口

アプリの操作方法、結果の読み方、用語、トラブル対処は
[ユーザーマニュアル](MANUAL_JA.md) にまとめています。アプリ内では
「使い方 F1」から主な内容を確認できます。

現在のGUIは次の流れを提供します。

- ゲーム候補の選択、計測、停止後の解析
- 平均FPS、1% Low、95%フレーム時間、スタッター候補の表示
- 判定の根拠、注意点、「次に試すこと」の表示
- ゲーム不要のサンプル表示と、PresentMon形式CSVの解析
- CSVをRaw Runとして保存し、履歴・比較へ追加
- インストール先フォルダー由来の表示名（例: Wuthering Waves Game）とウィンドウタイトルの記録
- フレーム生成（FG）有効/無効の記録・表示、FG不一致の比較警告
- 保存済みRunの再解析・2件比較・RawなしJSON書き出し
- MarkdownレポートとAI分析文の保存
- 日本語のアプリ内ヘルプ

Windowsではライブ計測、LinuxではCSV解析・CSVのRun保存・履歴・比較を利用できます。

## 最新の原因調査

CSVが空になる問題は、PresentMonがCSVを作る前のWindows ETW配送で、
DXGIの表示イベントが失われるところまで特定できました。受信者のいない
ETWセッションが他の通常セッションへ欠落を波及させる仕組みを、独立した
試験で再現しています。

現在残っているDWM名のセッションは、過去のPerfLens試験の保存記録と
名前が完全一致し、現在の受信者数は0です。PresentMonの強制終了で
セッションが残ることも、新しい試験セッションで確認しました。
過去の試験の終了経緯と、既存セッションのどれが欠落の起点かは、
まだ一意に確定していません。

追加試験でも、元の同梱版は3回ともCSVが0行で、独立セッション設定を加えた
修正版は504行・停止前のイベント損失0でした。既存セッションを停止する
比較試験は承認待ちです。修正版の依存ライブラリ・ライセンス・SBOMを
製品とは別の成果物ディレクトリで整理し、独立レビューとLinux・Windowsの
整合性検証を終えました。ただし再配布条件などの確認は残っています。
永続保存先は `artifacts/presentmon-package-stage-20261008/`、Windows側は
`C:\PerfLens-E2E\investigation\presentmon-package-stage-20261008` です。
同じ試験内で受信から検出までの時刻を追う診断も、私の実機再試験と
独立レビューを終えました。208行すべてを結び付け、イベント損失は0でした。
今回の引っ掛かりでは、約267msのフレーム処理に加え、PresentMon受信前に
約1.51秒の待ちがありました。別の行には処理・出力側の長い待ちもあります。
以前の約1秒の試験とは別の測定で、待ちの原因をFlushTimerだけには断定していません。
元データと診断入力は `artifacts/same-run-latency-20261008/`、Windows側は
`C:\PerfLens-E2E\investigation\same-run-latency-20261008` に保存しています。

さらにETWのバッファ送出を診断用に約100ms間隔で促す比較を、実行順を逆にしても確認しました。全4回でCSV210行・イベント損失0・正常終了です。イベント到達の中央値は通常の約1.22秒から約0.15秒、引っ掛かりの処理開始から検出までは約1.74秒から約0.43～0.46秒になりました。この合計には約267～269msのフレーム処理自体も含まれます。ETWのバッファ送出待ちが大きく寄与する証拠ですが、唯一の原因や実ゲームでの追加負荷までは確定していません。製品にはまだ組み込んでいません。成果物は `artifacts/flush-delivery-20261008/`、Windowsは `C:\PerfLens-E2E\investigation\flush-delivery-20261008-revision3` です。

GitHub保存先は非公開の [Parumezatizu/PerfLens](https://github.com/Parumezatizu/PerfLens)、ブランチは `master` です。既存履歴を保持した通常Pushが完了しています。

ETWの独立セッション設定を加えたReleaseビルドでは、当初の2回ともCSV出力が
復活しました。隔離したPerfLensの実機試験も11項目すべて通過し、206行と
約267ミリ秒のスタッター候補を記録しました。元の同梱PresentMonはまだ
置き換えていません。終了処理の小さな改善は元の同梱版でも実機検証済みです。配布条件の確認と、
処理開始から検出まで約1秒かかる時間の切り分けが残っています。この約1秒は
意図的な約267ミリ秒の停止自体も含み、すべてが検出処理の待ち時間ではありません。既存のDWM・RSXセッションや常駐ソフトは変更していません。

調査記録は `ops/investigations/ETW-ATTRIBUTION-2026-10-07.md`、
Gitで保持する小さな証跡は `ops/investigations/etw-attribution-20261007/`、
Windowsの実機成果物は
`C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007\` にあります。

## PerfLensとは

PerfLensは、ゲームなどのPCアプリを計測し、フレーム表示の間隔やCPU・GPUに関する手掛かりを調べるための、ローカル動作を基本としたWindowsデスクトップアプリです。計測中は元データを保存し、停止後に解析します。何が遅さの原因かを断定するのではなく、測定事実、データ不足、推定の確かさを分けて示すことを目指しています。

主なデータの流れは次のとおりです。

```text
計測 → 元データ保存 → 共通形式への変換 → 決定論的な解析
     → 計測同士の比較 → 表示・書き出し → 必要に応じて自動化
```

「Raw」は収集時の元データです。「正規化」はPresentMonやETWのような収集元ごとの形式を、単位や時刻の意味を明示した共通形式へ変換することです。「Derived（派生結果）」は正規化データや解析レポートなど、Rawから再作成できる結果です。解析を改善してもRawを置き換えないことが基本です。

この文書で使う主な用語は次のとおりです。

- **PresentMon**: Windows上のアプリがフレームを表示するタイミングなどを記録する収集ソフトです。ライブ計測ではETW providerをリアルタイム購読し、受け取ったイベントを処理してCSVを出力します。PerfLensでは別途インストールさせない形を目指しています。
- **Run**: 1回分の計測を表す新しいデータモデルです。従来のセッション用フォルダーとは別のRun manifestとArtifact情報を持ちます。
- **Artifact**: Runに属するファイルです。Rawファイルと、Rawから作った派生ファイルを区別します。
- **WPR / ETW / ETL**: ETWはWindowsのイベント記録機構、ETLはイベントを保存するトレースファイル形式です。WPRはETW記録を開始・保存するツールの一つで、xperfなど別の記録方法もあります。ETWをライブ購読するPresentMonは直接CSVを出力します。保存済みETLをPresentMonへ入力してオフライン再生し、別のCSVを作ることもできます。PerfLensの任意のWPR ETLは、通常のPresentMon CSVとは別のRaw証拠で、停止後の調査に使います。
- **QPC**: Windowsの高精度カウンター時刻です。別の時計で取ったPresentMonとETWの記録を照合する際、時刻のずれを確かめる基準になります。
- **UAC**: Windowsのユーザーアカウント制御です。管理者権限で処理を実行するときに確認を求める仕組みです。

プロセス候補の順位は選択を助けるためのものです。プロセス名だけでゲームだと断定しません。温度や総CPU/GPU使用率など、取得できていない数値を推測で埋めることもありません。

## 計測から結果を見るまで

1. GUIまたはCLIで、計測対象のプロセスを選びます。Windowsでは候補に理由を付けて表示し、必要に応じて全プロセス表示も利用できます。
2. 計測設定（Preset）を選びます。既定はWPR診断（`stutter_light`）で、PresentMon v2メトリクスにWPR/ETLの追加調査を組み合わせます。「軽量（`standard`）」はPresentMonのみ、「旧環境（`compatibility`）」はv2非対応環境向けの簡易メトリクスです。
3. PerfLensはセッション用フォルダーを作成し、同梱コンポーネントのPresentMonを起動します。元のCSV出力を保存しながら、フレーム時間とQPC時刻を使って、軽量なスタッター候補も計測中に検出します。候補は診断結果ではありません。
4. 計測中の画面更新や原因分析を抑え、ユーザーがゲームに戻れるようにします。計測を停止した後、CSVの読み込み、基本統計、CPU/GPUに関する慎重な診断、AIへ手動で渡す分析文の作成を行います。
5. GUIの履歴画面から保存済みRunを再解析できます。2件のRunを比較し、フレーム時間の表示やRawを含まないJSON出力を利用できます。AI分析文はクリップボードへコピーするか、ファイルへ保存できます。

### ライブ候補と原因分析の違い

ライブ検出は、フレーム時間が25ミリ秒以上で、直近の基準値の1.8倍以上になったフレームを候補イベントとして記録します。基準値の計算には直近2秒、最大512件の有効フレームを使い、最初の30フレームを準備期間にします。この仕組みは候補を記録するもので、原因の判定、グラフ更新、重いETW解析は計測中に行いません。

`stutter_light` では、PerfLensが開始した固有のWPR Memoryセッションで、CPUサンプル、ディスクI/O、ハードフォルト、DPC/割り込みなどの限定的な証拠を追加収集します。WPRが利用できない場合は理由を品質情報に残し、PresentMon計測を継続する設計です。ETLの読み取り・正規化と、スタッター候補との時刻照合は計測停止後に行います。現行のMemory循環記録では、開始・停止時刻だけから実際にETLへ残った期間を確定できないため、保持範囲はunknownとして扱います。欠落イベントは反証に使わず、相関品質をpartialとして表示します。ETWイベントが同時刻にあっても、それだけで原因と確定するわけではありません。

## 保存場所と成果物

### この仕様書

この文書のリポジトリ内の場所は `docs/PROJECT_STATUS_JA.md` です。

### v0セッションのファイル

Windowsで保存先を指定しない場合、セッションは次へ保存します。

```text
%LOCALAPPDATA%\PerfLens\sessions\<session-id>\
```

Windows以外で保存先を指定しない場合は、`~/.local/share/PerfLens/sessions/<session-id>/`
（`XDG_DATA_HOME` がある場合はその配下）を使います。

通常の完了セッションには、次のファイルが含まれます。

| ファイル | 内容 |
| --- | --- |
| `manifest.json` | セッション、対象プロセス、Preset、状態などの記録 |
| `status.json` | セッション状態と、計測時に読めたゲーム側status情報 |
| `capture.csv` | PresentMonの元出力。再解析の基礎となるRawデータ |
| `analysis.json` | 停止後に作られる統計と診断結果 |
| `ai_analysis_prompt.md` | 手動で外部AIへ渡すための、上限付き分析依頼文 |

Presetや計測結果に応じて、`wpr.etl`、`etw_raw/`、`etw_normalized.jsonl`、`stutter_candidates.json`、`clock_sync.json`、`wpr_quality.json`、`wpr_recovery.json` などが追加されます。WPR/ETWのファイルは任意であり、全セッションに存在するわけではありません。`wpr.etl` がない場合でも、PresentMon CSVによる基本結果を利用できます。

### Run / Artifactのプラットフォーム保存領域

GUIとCLIは、v0セッション保存とは別に、新しいRun/Artifact形式の保存領域も既定で利用します。

```text
Windows:     %LOCALAPPDATA%\PerfLens\platform\
非Windows:   platform/
```

配下の `runs/` にはRun IDから作るハッシュ名のフォルダーがあり、各Runの `run.manifest.json` と `artifacts/` が保存されます。Artifactファイル名もArtifact IDのハッシュで決まるため、利用者向けの固定ファイル名ではありません。元CSV、status、環境情報などはArtifactとして管理され、正規化済みデータと解析レポートは別の派生Artifactとして保存されます。保存済み内容を読む際はサイズとSHA-256を照合します。

```text
platform/
  catalog.sqlite
  runs/<Run IDのSHA-256>/
    run.manifest.json
    artifacts/<Artifact IDのSHA-256>.bin
```

`catalog.sqlite` はこの領域の直下に置かれる履歴検索用データベースです。RunやArtifactのメタデータを検索しやすくするための再構築可能な索引であり、Rawデータ本体は格納しません。索引が使えない場合はRun manifestから履歴を読み直せます。

v0セッションと新しいRun/Artifact領域は併存しています。完了したv0セッションを新領域へ読み取り専用で取り込み、再解析と派生Artifact保存を行います。新領域への保存が失敗しても、既に完了したv0セッションを失敗扱いにせず、警告として分けます。

### ETW調査出力とWindows実機証跡

```text
artifacts/wpr_etl/trace_20261002_full-run/
```

これは2026年10月2日のETLを調べた開発用のローカル出力です。`report.md`、CSV、Raw exportなどの解析物を含みます。`.gitignore` の `artifacts/` 対象であり、製品のセッション保存先でも、Git管理された入力データでもありません。

Windows E2E（実機の端から端までの試験）証跡と診断ソースは、Windowsマシンの `C:\PerfLens-E2E\investigation\` 以下に置かれています。今回の主要な成果物は次の場所にあります。

| 場所 | 内容と注意点 |
| --- | --- |
| `C:\PerfLens-E2E\investigation\session-trigger-manual\results\20261006T124845Z_24f3e999\` | 手動UAC検証の集約結果と、昇格前後の記録。元の集約JSONは当時のエラー状態を含む証跡として保持されています。 |
| `C:\PerfLens-E2E\investigation\win001-live-session-observer-20261006\session3-workload-20261006T133857Z_086d1578\` | D3D11テスト負荷と、別プログラムからETWを読んだ補助観測の記録。PresentMon本体が受け取ったイベント記録ではありません。 |
| `C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\results\provider-filter-ab-20261007\` | PresentMon v2.5.1の実機診断結果です。`first-complete-trigger-diagnostic`、`first-complete-trigger-active-tail`、`first-complete-trigger-gpu-delayed`などの各runフォルダーに `report.json`、診断TSV、標準出力、独立graphics ETLがあります。ソースZIP・パッチ・READMEは一つ上のフォルダーにあります。診断用DebugバイナリはWindows上でビルド・実行しました。これらは通常のPerfLensセッション保存先ではありません。 |
| `C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\results\reverse-order-ab-20261007\` | session modeの逆順A/B結果です。IndependentSessionを先、標準realtimeを後に実行しました。ライブcallback、標準出力、診断TSV、独立ETLを保存しています。既存のDWM/RSXやAMD/Intel logger/processは変更していません。 |
| `C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\results\provider-filter-ab-20261007\live-dualsink-peer-parser-fix-retry02-20261007\` | `xperf -loggers` の読み取りパーサーを修正して再実施した直接DXGI計測です。標準realtimeとIndependentSessionのcallback・同一session ETL、DWM/RSX loggerの前後カウンターを保存しています。既存sessionは停止・再設定していません。 |
| `C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\results\pm-independent-product-20261007\20261007T092617Z_2de679f7\` | 隔離したPerfLens複製を、IndependentSession診断バイナリで動かした実機E2E結果です。210行のライブCSV/Raw一致、実スタッター候補1件、WPR ETL抽出、部分的なETW相関を記録しています。配布中のPresentMonを差し替えた結果ではありません。 |

Windows向け製品ビルドを作る場合に予定されている出力先は次のとおりです。

```text
dist\windows\PerfLens\
dist\installer\
```

これらはビルド定義上の出力先です。2026年10月7日時点で、この場所にWindows配布版が実ビルドされ、クリーンなPCで検証されたという意味ではありません。

## 機能と開発状況

### 実装済み（コードと通常のテストで確認できる範囲）

- Python 3.12以降を中心としたGUI/CLI、セッション状態管理、PresentMon起動、Raw CSVの保存、CSV品質検証と決定論的な基本分析。
- PresentMon CSVの正規化、Run/Environment/Machine/Artifactのデータモデル、読み取り専用の再解析、バージョン付きの正規化・解析Artifact保存。
- 履歴一覧とアプリ名・状態・日付での絞り込み、単一Runの再解析、同一マシンの2件比較、フレーム時間の事後表示。
- Rawを含めないRun/比較JSONの書き出し、しきい値ルール評価、AIへ手動で渡す分析文の作成。AIへの自動送信やAPIキーは要求しません。
- `stutter_light` のためのWPR/ETWアダプター、ETL保持、QPC/UTC同期検証、TraceProcessingを使った停止後抽出・正規化・照合経路。WPRの失敗やExtractor未配置を品質情報で区別します。
- 手動UAC検証プログラムのJSON集計を行うWindows PowerShell 5.1のUTF-8読み込み修正と回帰テスト。

上記は機能のコードがあるという意味です。特にPresentMonのWindowsライブ計測が現在の試験機で正常に結果を出すことや、リリース配布物として検証済みであることまでは意味しません。

### 実装中・検証待ち

- `SRC-002` のコード経路は、隔離したPerfLens複製とIndependentSession診断バイナリによるWindows実機試験を通過しました。210行がライブCSVとRaw CSVで一致し、約268.4621 msの候補が正確なCSV行と結合しました。WPR ETL抽出後、候補は利用できたCPU/ディスク記録と相関しました。ただし元の同梱PresentMonはまだ差し替えておらず、WPR profileはDXGI/DxgKrnlを記録しません。正規化と相関の品質状態は`partial`です。
- `WIN-001` のA/Bは逆順でも再現しました。IndependentSessionを先に動かすと、対象DXGI event 42/43がライブcallbackと独立ETL双方で267件ずつ一致しました。両方の記録に含まれるイベントのsource timestamp間隔は最大0.5µs差でした（callbackの実到着時刻の比較ではありません）。ETW損失は0、CSVは265行で、負荷側が報告した意図的な遅延は266.9277 ms、CSV上の最大FrameTimeは266.9095 msでした。標準realtimeを後に動かすと、独立ETLには各269件ある対象イベントがPresentMon callbackには0件で、CSV行もありませんでした。標準modeの損失カウンターは開始時3,962、capture終了時29,845（shutdown後の診断TSVは32,982）まで増えました。この切り分けでは欠落はPresentMonのevent callbackより前で起きており、処理やCSV parserよりETWのsession間EventWrite干渉を強く示します。ただし、特定のpeer session/providerや損失カウンター内のprovider/eventは特定できていません。既存logger/processは停止・再設定していません。保存済みbuild scriptとrun reportを照合し、両ビルドの機能上の差分がIndependentSession flagだけであることと、実行時のlogger modeを確認しました。診断バイナリは製品へ未反映で、package verificationが残っています。
- `B-004` のWPR異常終了後の復旧処理にはコードと実機試験がありますが、同じWindowsユーザーで動く悪意あるプロセスが所有記録JSONを偽造できるため、記録だけでは所有者をOSの仕組みで証明できません。異なるセッションを絶対に停止しない厳密な保証は未解決です。
- Windowsのインストーラー、クリーン環境での導入・削除、署名、DLL依存関係、SBOM、同梱ライセンスの確認は残っています。PresentMon v2.5.1は開発用コンポーネントとしてリポジトリにありますが、完成済みのWindowsインストーラーとは区別してください。
- WPR/ETW用TraceProcessing実行ファイルは既定の配布物に含めません。2026-11-17に
  人間判断で「配布しない」と確定しました（開発者ビルドのみ。全量分類は
  `tools/wpr_etl/analyze.py` で実行）。詳細は
  [docs/SPECIFICATION_JA.md](SPECIFICATION_JA.md) の3.2と[ops/ESCALATION.md](../ops/ESCALATION.md)を参照。
- PerfLens本体は2026-11-17にMIT Licenseへ確定しました（[LICENSE](../LICENSE)、
  著作権者 parumezatizu）。SBOMと同梱ランタイムのライセンス原文
  （Python/Tcl-Tk/PyInstaller）も `licenses/` にあり、validatorが検査します。

### 原因調査の最新到達点（10月7日23:21 JST）

ライブCSVが空になる一因は、PresentMonがイベントを受け取る前のWindows ETW配送です。同じ条件の記録を同時に行うと、通常セッションではDXGIイベント42/43が0件、独立セッションでは257件ずつ入りました。ETW自身の失敗通知にも対象イベントと`0xC0000017`が記録されました。

さらに自作の受信者なしETWセッションで、同じエラーと、別の正常な通常セッションまでイベントを失う挙動を再現しました。独立セッションは256件すべて取得し、失敗する自作セッションだけを対象イベントから外すと通常セッションも復旧しました。これは「ほかのETWセッションの失敗がPresentMonへ波及する」仕組みの実証です。既存DWM／RSXの両方に失敗通知はありますが、通知は波及先にも出るため、どちらが最初の失敗元かは断定していません。`0xC0000017`だけでPC全体のメモリ不足やsshdのメモリ使用との関係も断定できません。

製品本体と同梱PresentMonはまだ変更していません。修正版診断バイナリによるCSV復旧・製品経路の実測と、配布物として完成していることは別です。調査の証拠・保存ディレクトリは[最新のETW調査記録](../ops/investigations/ETW-ATTRIBUTION-2026-10-07.md)、小さな結果JSONとC++ソースは[証拠ディレクトリ](../ops/investigations/etw-attribution-20261007/)にあります。下記はそれ以前の調査履歴を含みます。

### Windowsで実測済みの事実（2026年10月6〜7日）

- 可視D3D11テスト負荷の独立ETLにはDXGI、DxgKrnl、Win32k、DWMのイベント列が入り、ETL側のイベント損失は報告されませんでした。同じETLをPresentMon 2.4.1、2.5.1、2.6.0でオフライン再生すると、各版で対象のフレーム行が269件出ました。これは制御されたテスト負荷での結果で、実ゲーム計測の実証ではありません。
- 2026年10月6日のreleaseバイナリ比較では、PresentMon 2.4.1、2.5.1、2.6.0はいずれもCSV行を出さず、各試験で約12,768〜13,553件のETWイベント損失を報告しました。10月7日の同一診断ソースA/Bと逆順再試験では、標準modeでそれぞれ23,239件、およびcapture終了時29,845件の損失と対象DXGI callback欠落があり、IndependentSession modeでは損失0・270行、逆順runでは265行でした。逆順IndependentSession runでは、267件ずつのevent 42/43について、ライブcallback記録と独立ETLのsource timestamp間隔の差が最大0.5µsでした（callback到着時刻の差ではありません）。標準runではETLに各269件ある一方でcallbackは0件でした。公式説明と合わせて、他ETW sessionとのEventWrite干渉を強く示しますが、競合した具体的なsession/providerは分かりません。旧releaseの高loss値がどのprovider/eventに対応するかも特定できていません。
- 手動UAC試験では、Session 3のmedium integrity（通常権限）からhigh integrity（昇格権限）への起動は成功しました。しかしbefore/afterは別々のPresentMonプロセスであり、双方とも行は0件で、ETWイベント損失はそれぞれ29,923件と34,986件でした。afterのD3D11負荷は302フレームを記録し、0から数えた `frame_index=120` に266.9736 msの意図的な遅延がありました。PresentMonのafter標準出力はUTF-16 BOMの2バイトだけでした。この結果ではIssue #441型のUAC後の復帰は再現していません。同じPresentMonプロセスをUAC前後で維持する試験は未実施です。
- 同じUAC検証プログラムで、子プロセスが終了コード0・完了状態となった後、集計処理がPowerShell 5.1の既定ANSI読み込みにより失敗しました。これは検証プログラム側のJSON処理バグとして修正し、保存済みの実結果と、日本語を含む大きなテストデータで読み込みを確認済みです。UAC検証そのものの結果とは分けて扱います。
- PresentMonの `EventsLost` はETWロガー全体の累計です。providerやイベントIDごとに、どの記録が失われたかを示すカウンターではありません。A/Bの標準modeでは独立ETLにあった対象DXGI event 42/43の列がPresentMon callbackで0件、IndependentSession modeでは各272件届きました。この比較は欠落の場所を「PresentMonが受け取る前」と示しますが、どのpeer session/providerが損失を誘発したかは現在の証拠だけでは決まりません。
- 2026年10月7日11:16:49 UTCまでの読み取り専用snapshotでは、DiscordのDXGI loggerはIndependentSession modeでloss 0、DWM名loggerは726,968,686件、AMDの`RSXTraceSession`は500,174,921件の累積lossでした。直近77秒ではそれぞれ349,779件と349,737件増え、3区間で増加数がほぼ一致しました。これは共通の高頻度イベント経路を調べる手掛かりですが、session全体のcounterなのでproviderや原因を特定する証拠ではありません。AMD processとRSX sessionの関連は強い一方、DWM名sessionの作成者は未特定です。logger thread IDを読み取り照合すると、3 sessionともSystem PID 4のthreadでした。作成者の特定にはつながっていません。既存loggerやvendor processは停止・再設定していません。
- 保存済みの独立ETLでDXGI event 42/43のdescriptorを再確認すると、どちらも`Level=0`（LOG_ALWAYS）でした。ETL由来CSVは`Keyword=0x2`、生callback TSVは`0x8000000000000002`を記録しており、表示差の理由は未解明です。Level 0はレベルによる絞り込みを通過するため、DiscordのLevel 4設定だけでは対象外になりません。ただしproviderの有効化設定は、イベントが実際にそのloggerへ届いた証明ではありません。直接DXGI dual-sink試験をやり直したところ、標準modeでは対象42/43がcallbackと同一session ETLの双方に現れず、session全体で1,892件のloss、lost bufferは0でした。IndependentSessionでは42/43が双方に238件ずつ記録され、lossは0でした。再試験中、DWM名loggerとRSX loggerは実際に稼働し、両方の累積lossが両modeで同程度に増えました。しかしlogger全体のカウンターなので、どちらかが原因とも、特定provider/eventが失われたとも断定できません。最初の試験で出たpeer `found=false` は、xperf出力の空白揃えに対応できないパーサーが自分のloggerも含めて誤判定した結果であり、当時のpeer不存在の証拠にはなりません。PresentMon v2.5.1のupstreamコード確認では、ライブ実行はETW real-time loggerを購読し、オフライン再生は保存済みETLを直接読む別経路でした。upstreamのsession設定にはIndependentSession flagがありません。詳細・限界・成果物は[WIN-001調査記録](../ops/investigations/WIN-001-2026-10-06.md)に記載しています。
- 2026年10月7日12:04:35〜12:04:51 UTCの読み取り専用再確認では、DWM名loggerとRSX loggerの`EventsLost`が15.963秒で64,332件・64,318件増え、lost bufferはどちらも0でした。DWM名loggerは256個すべてのbufferが空きと表示され、`BuffersWritten`も337のままなのに`EventsLost`が増えています。DiscordのIndependentSessionはloss 0でした。AMD PresentMonはSession 3、Intel PresentMon serviceはSession 0で稼働中でしたが、DWM名loggerの作成者は分かっていません。この近い増加数は共通のイベント損失経路を探す手掛かりであり、原因の特定ではありません。

2026年10月7日のDebug計測では、別の短い計測条件において、PresentMonが別PIDのseed Presentを処理したDxgKrnlイベント273（`VSyncDPCMultiPlane_Info`）を初回の正常な完了として扱い、初回同期を実行しました。初回同期前に保留された対象PresentはPresentMon内部のreason 8で破棄され、計測を続けると後続PresentがCSVへ出ました。さらに別のA/Bでは、標準realtime session modeで対象Present callbackが届かず、IndependentSession modeで届くようになりました。これはMicrosoftが文書化するEventWrite session isolationと整合しますが、損失を引き起こした特定のpeer/loggerは不明です。隔離したPerfLens製品経路ではIndependentSession診断バイナリでライブCSVからWPR相関までを通しました。配布用同梱バイナリは未変更です。A/B、製品経路の結果と限界は、[WIN-001調査記録](../ops/investigations/WIN-001-2026-10-06.md)を参照してください。

### 構造レビューで見つかった追加課題

2026年10月7日に、GPT-6.1-sol/mediumのサブエージェントが設計文書・主要実装・テストを読み取り専用で確認しました。全面的な作り直しは不要という評価ですが、次の重大な境界問題を実際に再現しました。

- `stopping`状態の保存が失敗すると、PresentMonとWPRの停止処理へ入る前に、画面側だけがセッションを非アクティブ扱いにできました。この経路を修正し、状態保存に失敗しても両collectorの停止を試みる回帰テストを追加しました。
- WPRの円環メモリー記録では、ETLに残った実イベントの範囲がcapture開始・停止時刻より狭くなる可能性があります。相関処理を修正し、保持範囲が確認できない間は`partial`扱いとし、「観測なし」を反証に使わないようにしました。実際の保持範囲を確定するETLメタデータは未実装です。
- Platform履歴の再解析ではRaw CSVからQPC周波数を受け取らないため、初回計測時と同じCSVでも時刻列が変わる例がありました。長時間起動中のプロセスではRun開始時刻にもプロセス起動時刻が使われています。
- PresentMon lossやETWのcoverage品質が、履歴再解析・比較・Raw-free exportへ一貫して引き継がれません。
- 2つのArtifactStore writerが同じRunへ同時に保存すると、両方の保存が成功したように見える一方、最後のmanifest更新で一方のArtifact参照が失われる再現がありました。

関連する95件のテストはレビュー中に通過しましたが、これらの競合・失敗注入シナリオは既存テストで確認されていませんでした。停止経路には回帰テストを追加し、独立したパッチ再レビューでblocker・major・minorの指摘がないことを確認しました。円環ETL相関では、保持範囲unknown、loss検出・unknown、正規化partialに加え、相関窓がcapture boundsからはみ出す場合も「観測なし」を反証に使わないよう修正しました。独立再レビューでblocker・major・minorの指摘がないことを確認しています。全体の品質ゲートは434件成功・2件skip、Windowsパッケージ定義検査・compileall・差分チェックも成功しました。ただし、実際の円環ETL保持範囲の取得方法は未確定です。残る問題は[Backlog](../ops/BACKLOG.md)の順に対応します。ほかに、任意AI文書の生成失敗がセッション全体をfailedにする点、ETWの対象範囲をtarget/system/otherで明示できない点も改善候補として記録しています。

### 将来構想

- HWiNFOなど他の情報源、Linux計測器からの取り込みと、より豊かな温度・電力・VRAMなどのテレメトリ。
- 複数回計測の集約、テレメトリ重ね合わせ、より詳細な比較グラフ。
- 必要性と境界を検証した後の、Windows CollectorとLinux側の解析・保存サービスの分離、Web UI。
- ライブ原因判定、自動チューニング、強制クラウド送信、アンチチート回避は初期製品の対象外です。

## この文書の読み方と関連資料

進行中の優先順位はBacklogとState、確定している設計上の約束はDecisions、段階的な構想はRoadmapが正本です。以下の実装ファイルは現在の挙動を確かめるための参照先です。記述と実装が食い違う場合は、現在のコードを優先してください。

- [README](../README.md) — 利用方法、開発・配布ビルドの入口
- [Vision](VISION.md)、[Architecture](ARCHITECTURE.md)、[Decisions](DECISIONS.md)、[Roadmap](ROADMAP.md)
- [Project State](../ops/STATE.md)、[Backlog](../ops/BACKLOG.md)、[Blocked work](../ops/BLOCKED.md)
- [WIN-001調査記録](../ops/investigations/WIN-001-2026-10-06.md) — 2026年10月6〜7日のWindows実測
- [PresentMon live診断パッチの説明](../ops/investigations/PRESENTMON-LIVE-DIAGNOSTIC.md) — stage、配置ファイル、前提条件
- [WPR ETL分析手順](../tools/wpr_etl/README.md) — TraceProcessingによるETL処理
- [セッション・保存経路](../src/perflens/session.py)、[Artifact保存](../src/perflens/artifact_store.py)、[派生Artifact](../src/perflens/derived_artifacts.py)
- [CLI](../src/perflens/cli.py)、[GUI](../src/perflens/gui.py)、[WPR/ETW収集](../src/perflens/wpr_collector.py)
