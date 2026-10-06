# PerfLensの現状と仕様

**基準日: 2026年10月7日**

**Windowsでの最新実測: 2026年10月6日**

この文書は、PerfLensを初めて見る人向けに、製品の目的、現在できること、保存先、Windows実測、未解決事項を説明します。設計上の将来像と、実際に動作確認できた範囲を分けて記載しています。現在の実装はコードとテストを根拠にし、Windows固有の動作は実機証跡がある場合に限って「実測済み」としています。

## PerfLensとは

PerfLensは、ゲームなどのPCアプリを計測し、フレーム表示の間隔やCPU・GPUに関する手掛かりを調べるための、ローカル動作を基本としたWindowsデスクトップアプリです。計測中は元データを保存し、停止後に解析します。何が遅さの原因かを断定するのではなく、測定事実、データ不足、推定の確かさを分けて示すことを目指しています。

主なデータの流れは次のとおりです。

```text
計測 → 元データ保存 → 共通形式への変換 → 決定論的な解析
     → 計測同士の比較 → 表示・書き出し → 必要に応じて自動化
```

「Raw」は収集時の元データです。「正規化」はPresentMonやETWのような収集元ごとの形式を、単位や時刻の意味を明示した共通形式へ変換することです。「Derived（派生結果）」は正規化データや解析レポートなど、Rawから再作成できる結果です。解析を改善してもRawを置き換えないことが基本です。

この文書で使う主な用語は次のとおりです。

- **PresentMon**: Windows上のアプリがフレームを表示するタイミングなどを記録する収集ソフトです。PerfLensでは別途インストールさせない形を目指しています。
- **Run**: 1回分の計測を表す新しいデータモデルです。従来のセッション用フォルダーとは別のRun manifestとArtifact情報を持ちます。
- **Artifact**: Runに属するファイルです。Rawファイルと、Rawから作った派生ファイルを区別します。
- **WPR / ETW / ETL**: WPRはWindows Performance Recorder、ETWはWindowsのイベント記録機構、ETLはイベントを保存したトレースファイルです。PerfLensではWPRを任意に使い、ETLを停止後に調べます。
- **QPC**: Windowsの高精度カウンター時刻です。別の時計で取ったPresentMonとETWの記録を照合する際、時刻のずれを確かめる基準になります。
- **UAC**: Windowsのユーザーアカウント制御です。管理者権限で処理を実行するときに確認を求める仕組みです。

プロセス候補の順位は選択を助けるためのものです。プロセス名だけでゲームだと断定しません。温度や総CPU/GPU使用率など、取得できていない数値を推測で埋めることもありません。

## 計測から結果を見るまで

1. GUIまたはCLIで、計測対象のプロセスを選びます。Windowsでは候補に理由を付けて表示し、必要に応じて全プロセス表示も利用できます。
2. 計測設定（Preset）を選びます。標準設定はPresentMon v2メトリクスを使い、互換設定はその出力を必要としない環境向けです。`stutter_light` はWPRによる軽量ETW診断を追加する設定です。
3. PerfLensはセッション用フォルダーを作成し、同梱コンポーネントのPresentMonを起動します。元のCSV出力を保存しながら、フレーム時間とQPC時刻を使って、軽量なスタッター候補も計測中に検出します。候補は診断結果ではありません。
4. 計測中の画面更新や原因分析を抑え、ユーザーがゲームに戻れるようにします。計測を停止した後、CSVの読み込み、基本統計、CPU/GPUに関する慎重な診断、AIへ手動で渡す分析文の作成を行います。
5. GUIの履歴画面から保存済みRunを再解析できます。2件のRunを比較し、フレーム時間の表示やRawを含まないJSON出力を利用できます。AI分析文はクリップボードへコピーするか、ファイルへ保存できます。

### ライブ候補と原因分析の違い

ライブ検出は、フレーム時間が25ミリ秒以上で、直近の基準値の1.8倍以上になったフレームを候補イベントとして記録します。基準値の計算には直近2秒、最大512件の有効フレームを使い、最初の30フレームを準備期間にします。この仕組みは候補を記録するもので、原因の判定、グラフ更新、重いETW解析は計測中に行いません。

`stutter_light` では、PerfLensが開始した固有のWPR Memoryセッションで、CPUサンプル、ディスクI/O、ハードフォルト、DPC/割り込みなどの限定的な証拠を追加収集します。WPRが利用できない場合は理由を品質情報に残し、PresentMon計測を継続する設計です。ETLの読み取り・正規化と、スタッター候補との時刻照合は計測停止後に行います。ETWイベントが同時刻にあっても、それだけで原因と確定するわけではありません。

## 保存場所と成果物

### この仕様書

この文書のリポジトリ内の場所は `docs/PROJECT_STATUS_JA.md` です。

### v0セッションのファイル

Windowsで保存先を指定しない場合、セッションは次へ保存します。

```text
%LOCALAPPDATA%\PerfLens\sessions\<session-id>\
```

Windows以外で保存先を指定しない場合は、実行時の作業ディレクトリにある相対パス `sessions/<session-id>/` を使います。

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

Windows E2E（実機の端から端までの試験）証跡と診断ソースは、Windowsマシンの `C:\PerfLens-E2E\investigation\` 以下に置かれています。今回の主要な成果物は次の3か所です。

| 場所 | 内容と注意点 |
| --- | --- |
| `C:\PerfLens-E2E\investigation\session-trigger-manual\results\20261006T124845Z_24f3e999\` | 手動UAC検証の集約結果と、昇格前後の記録。元の集約JSONは当時のエラー状態を含む証跡として保持されています。 |
| `C:\PerfLens-E2E\investigation\win001-live-session-observer-20261006\session3-workload-20261006T133857Z_086d1578\` | D3D11テスト負荷と、別プログラムからETWを読んだ補助観測の記録。PresentMon本体が受け取ったイベント記録ではありません。 |
| `C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\` | PresentMon v2.5.1の診断用ソースZIP、パッチ、READMEを配置した場所です。診断用実行ファイルはまだビルドされていません。 |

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

- `SRC-002` は、ライブスタッター候補、任意のWPR Light取得、ETL正規化、停止後照合をつなぐ作業です。基盤コードはありますが、現在のWindows証跡ではPresentMonから候補が得られず、実際の候補とETW証拠の照合はまだ確認できていません。
- 最優先の `WIN-001` はPresentMonのライブETW経路の問題調査です。PresentMon v2.5.1の計測パッチはWindowsに配置されていますが、Debug C++ビルド用のVisual Studio Build Tools/MSVCとWindows SDKがないため、まだビルドも実行もされていません。
- `B-004` のWPR異常終了後の復旧処理にはコードと実機試験がありますが、同じWindowsユーザーで動く悪意あるプロセスが所有記録JSONを偽造できるため、記録だけでは所有者をOSの仕組みで証明できません。異なるセッションを絶対に停止しない厳密な保証は未解決です。
- Windowsのインストーラー、クリーン環境での導入・削除、署名、DLL依存関係、SBOM、同梱ライセンスの確認は残っています。PresentMon v2.5.1は開発用コンポーネントとしてリポジトリにありますが、完成済みのWindowsインストーラーとは区別してください。
- WPR/ETW用TraceProcessing実行ファイルは既定の配布物に含めません。Microsoftの再配布条件と必要な利用者向け表示のレビューが必要です。

### Windowsで実測済みの事実（2026年10月6日）

- 可視D3D11テスト負荷の独立ETLにはDXGI、DxgKrnl、Win32k、DWMのイベント列が入り、ETL側のイベント損失は報告されませんでした。同じETLをPresentMon 2.4.1、2.5.1、2.6.0でオフライン再生すると、各版で対象のフレーム行が269件出ました。これは制御されたテスト負荷での結果で、実ゲーム計測の実証ではありません。
- 別途行った同じ負荷のライブ比較では、PresentMon 2.4.1、2.5.1、2.6.0はいずれもCSV行を出さず、各試験で約12,768〜13,553件のETWイベント損失を報告しました。したがって、問題はPerfLensのCSV解析より手前にありますが、イベント受信、Present組み立て、CSV/stdout出力のどこで途切れるかはまだ区別できていません。
- 手動UAC試験では、Session 3のmedium integrity（通常権限）からhigh integrity（昇格権限）への起動は成功しました。しかしbefore/afterは別々のPresentMonプロセスであり、双方とも行は0件で、ETWイベント損失はそれぞれ29,923件と34,986件でした。afterのD3D11負荷は302フレームを記録し、0から数えた `frame_index=120` に266.9736 msの意図的な遅延がありました。PresentMonのafter標準出力はUTF-16 BOMの2バイトだけでした。この結果ではIssue #441型のUAC後の復帰は再現していません。同じPresentMonプロセスをUAC前後で維持する試験は未実施です。
- 同じUAC検証プログラムで、子プロセスが終了コード0・完了状態となった後、集計処理がPowerShell 5.1の既定ANSI読み込みにより失敗しました。これは検証プログラム側のJSON処理バグとして修正し、保存済みの実結果と、日本語を含む大きなテストデータで読み込みを確認済みです。UAC検証そのものの結果とは分けて扱います。
- PresentMonの `EventsLost` はETWロガー全体の累計です。providerやイベントIDごとに、どの記録が失われたかを示すカウンターではありません。独立ETLとの差分比較で原因候補を絞ることはできますが、個別イベントの損失を直接証明する値ではありません。
- AMD/DWMの既存ロガーでは大きな累計損失カウンターが観測され、AMD PresentMonプロセスとIntel PresentMonサービスも動作中でした。ただし、これらがPerfLens側PresentMonの問題を起こした因果証拠はありません。調査ではいずれも停止・再設定していません。別の補助観測プロセスの記録も、PresentMon本体が受け取ったイベントを示すものではありません。

原因特定には、PresentMon自身のlive ETW callback（イベントを受け取る処理）でイベント到着を記録し、フレームデータ処理・Present完了・出力キュー・CSV書き込みと照合する必要があります。診断パッチはその段階を記録する設計ですが、実機実行前なので現時点で停止点は確定していません。詳しいstage一覧とビルド手順は「出典と詳しい記録」の診断文書を参照してください。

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
- [WIN-001調査記録](../ops/investigations/WIN-001-2026-10-06.md) — 2026年10月6日のWindows実測
- [PresentMon live診断パッチの説明](../ops/investigations/PRESENTMON-LIVE-DIAGNOSTIC.md) — stage、配置ファイル、前提条件
- [WPR ETL分析手順](../tools/wpr_etl/README.md) — TraceProcessingによるETL処理
- [セッション・保存経路](../src/perflens/session.py)、[Artifact保存](../src/perflens/artifact_store.py)、[派生Artifact](../src/perflens/derived_artifacts.py)
- [CLI](../src/perflens/cli.py)、[GUI](../src/perflens/gui.py)、[WPR/ETW収集](../src/perflens/wpr_collector.py)
