# PerfLens

PerfLensは、PCゲームをユーザーが選択して計測し、停止後にCSVを解析して、フレームタイムの乱れやCPU/GPUボトルネックを説明するツールです。最終的な配布版ではPresentMon Standalone CLIをPerfLensに内包し、ユーザーがPresentMonやCSVを別途用意しなくても計測から解析まで完了できることを目指します。

現在は、オフライン解析基盤と、Windows向けのプロセス候補・PresentMon実行・セッション統合の初期実装を進めています。PresentMon v2.5.1 x64 CLI、公式通知ファイル、ハッシュ付きマニフェストを開発配布物に含めていますが、Windows実機での収集・署名・DLL依存確認はまだ未完了です。

開発の現在地を自然な日本語でまとめた[プロジェクトの現状と仕様](docs/PROJECT_STATUS_JA.md)を用意しています。作業上の正本となる現在地、次の作業、未確定事項は[ops/STATE.md](ops/STATE.md)に記録しています。新しいセッションでは、まずこのファイルを確認してください。

将来のプラットフォーム構成は[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)、段階的な実装順序は[docs/ROADMAP.md](docs/ROADMAP.md)、確定・提案中の設計判断は[docs/DECISIONS.md](docs/DECISIONS.md)に記録しています。作業順序と品質基準は[AGENTS.md](AGENTS.md)と[docs/QUALITY_GATES.md](docs/QUALITY_GATES.md)に定義しています。

UIの状態遷移・視覚設計は[docs/UI_DESIGN.md](docs/UI_DESIGN.md)、非キャラクター装飾と生成アセットの採用条件は[docs/UI_ASSETS.md](docs/UI_ASSETS.md)に記録しています。計測中は装飾の読み込みやアニメーションを行いません。

CSV基盤の変更方針は[CSV_REDESIGN_PLAN.md](CSV_REDESIGN_PLAN.md)、対応形式・解析指標の定義・実測CSVの試験手順は[CSV_ANALYSIS.md](docs/CSV_ANALYSIS.md)を参照してください。
ローカルPreset、Raw-free JSON export、閾値ルールは[docs/AUTOMATION.md](docs/AUTOMATION.md)を参照してください。

## 利用者向け: Windows版の導入（コマンド不要）

配布された`PerfLens-Setup-*.exe`（Setup.exe）があれば、Python、PowerShell、PresentMonを別途インストールする必要はありません。

1. `Setup.exe`をダブルクリックします。
2. インストーラーで保存先（インストール先）を選択し、画面の案内に従います。既定の保存先から変更することもできます。
3. 「完了」まで進めます。デスクトップにPerfLensのショートカットが自動作成されます。
4. デスクトップのPerfLensショートカットをダブルクリックして起動します。

インストーラーはユーザー単位で導入でき、内包されたPresentMonもPerfLensと一緒に配置されます。利用者はコマンドを入力せず、計測対象のゲームをGUIで選択して計測・解析を開始できます。開発者向けのビルド手順は、後述の「開発者向け」節に分離しています。

## 開発者向け: 開発環境

Python 3.12以上が必要です。ランタイム依存は標準ライブラリのみで、テストにpytestを使用します。

```bash
python3 -m pip install -e '.[dev]'
python3 -m pytest -q
```

Windowsでの導入手順は[WINDOWS_SETUP.md](WINDOWS_SETUP.md)を参照してください。

Windows向けのexe/Installerビルド定義は[packaging](packaging)にあります。
PyInstallerは対象OS上で実行する必要があるため、Linux上ではWindows exeの生成は行えません。

## 開発者向け: ソースからの実行

```python
from perflens import AnalysisPipeline, CsvReader, StatusReader

capture = CsvReader().read("capture.csv")
result = AnalysisPipeline().run(capture)
print(result.summary.average_fps)

# 指定ディレクトリ外へのパス越えを防ぐため、基準ディレクトリを必須とする。
status = StatusReader("runtime/status").read("game.json")
print(status.values)
```

## 計測フロー（初期CLI）

Windows上では、次のコマンドでゲーム候補を確認できます。

```bash
perflens processes
perflens processes --all
perflens gui
```

GUIには標準/互換の計測Presetがあり、選択したPresetはセッションへ記録されます。
完了画面と履歴ブラウザから、保存済みRunや2件比較のRaw-free JSONをGUIだけで保存できます。
履歴ブラウザで単一Runを再解析した後は、決定論的な詳細分析依頼文をGUIからクリップボードへコピーし、ユーザーが選んだ各種AIへ貼り付けられます。
同じ分析文をMarkdownまたはテキストファイルとして保存することもできます。
CLIからの詳細exportと閾値評価も利用できます。exportはRaw CSVを含めず、PerfLens管理領域への上書きを拒否します。形式は
[docs/AUTOMATION.md](docs/AUTOMATION.md)を参照してください。

PIDを指定して計測する場合は次の形式です。`--presentmon`は開発・検証時の明示指定で、通常は内包されたPresentMonを自動検出します。

```bash
perflens capture --pid 1234 --presentmon path/to/PresentMon.exe
```

PIDを省略すると通常スコアの候補を表示して選択します。`--pid`を明示した場合は低スコア候補も再確認対象に含めますが、プロセス名だけでゲームと断定はしません。計測中はゲームを操作し、EnterまたはCtrl+Cで計測を終了してください。PerfLensはその後にだけCSVを読み込み、解析結果を出力します。PresentMon CSVに`ProcessID`列がある場合は、選択したPIDと一致することも検証します。

GUIでは、全画面ゲームやアンチチートで情報が制限される場合に備えて低信頼候補も初期表示し、プロセス名・ウィンドウタイトルで絞り込めます。システム内部プロセスは一覧から除外します。候補はゲーム判定ではなく選択のための順位付けです。

計測開始時はGUIを隠してゲームへフォーカスを戻し、安定待ちの後にPresentMonを起動します。計測中はGUIへフォーカスを戻さず、`Ctrl+Shift+F12`をゲーム画面上で押すと計測を終了してから解析します。ホットキーが使えない環境ではタスクバーからGUIを戻して停止できますが、その操作でゲームのフォーカスが変わるため、結果に影響し得ます。

セッションは次のように保存されます。

WindowsのGUI/CLIで保存先を省略した場合は`%LOCALAPPDATA%\PerfLens\sessions\<session-id>\`、その他の環境ではカレントディレクトリの`sessions/<session-id>/`です。

```text
sessions/<session-id>/
  manifest.json
  status.json
  capture.csv
  analysis.json
  ai_analysis_prompt.md
```

`capture.csv`は元データとして残るため、解析ルールを改善した後に再解析できます。
新しいArtifactStoreは将来の再解析用契約として追加中ですが、既存のv0セッション保存形式は変更せず読み書きできます。
`ai_analysis_prompt.md`は、計測結果を各種AIへ手動で貼り付けるための詳細分析依頼文です。PerfLensは外部AIへ自動送信せず、実行ファイルのフルパスなど個人情報になり得る値も既定では出力しません。
プロンプトには貼り付けやすいよう生CSV全文を含めず、統計と上位の異常フレームを上限付きで含めます。`status.json`も読み取り、プロンプト内のstatus情報はサイズ上限を超えた場合に省略したことを明示します。より細かな確認が必要な場合は、同じセッションの`capture.csv`をユーザーの判断で追加添付してください。

CSVは `MsBetweenPresents`、`MsBetweenDisplayChange`、`FrameTime` のいずれかをフレームタイムとして認識します。PresentMon Capture Application/v2の`CPUBusy`、`GPUBusy`、`GPUWait`と、それぞれの`Ms*`表記はミリ秒の時間値です。`CPU Busy [%]`、`GPU Busy [%]`、`CPUBusyPercent`、`GPUBusyPercent`など、percentをヘッダーで明示した列だけを使用率として別に取り込みます。範囲外または非有限なテレメトリは欠損扱いとし、`CaptureData.invalid_telemetry_counts`に項目別の件数を記録します。

`DetectedColumns.missing_telemetry`と`AnalysisResult.missing_telemetry`は、物理列ではなく論理項目の`cpu_busy`、`gpu_busy`、`gpu_wait_ms`を返します。CPU/GPU busyは、ミリ秒値またはpercent値のどちらか一方でも利用可能なら存在扱いです。`DetectedColumns`は対応する列の有無、`AnalysisResult`は有効なサンプル値の有無を基準に判定します。

`Ms*`および`*Milliseconds`はミリ秒、`[s]`、`seconds`、`sec`を明記したフレームタイム列は秒として扱います。曖昧な`FrameTime`は値から単位を推測せず、デフォルトでミリ秒です。秒のCSVには`CsvReader("seconds")`を明示できます。

1% Lowと0.1% Lowは、遅い方からそれぞれ`ceil(フレーム数 × 0.01)`、`ceil(フレーム数 × 0.001)`個（最低1個）のフレームタイムを選び、その算術平均を`1000 / 平均ms`でFPSに変換する暫定定義です。p95/p99フレームタイムは補間パーセンタイルとして別に出力します。

`AnalysisPipeline`の従来の候補判定は、ヘッダーで明示されたCPU/GPU使用率（percent）を中心に扱います。停止後の`BottleneckAnalyzer`は、PresentMon v2の`CPUBusy`、`GPUBusy`、`GPUWait`などのms値もフレーム時間との比率として暫定的に利用します。ただし、これはCPU/GPU全体の使用率ではないため、ms値だけの診断は確信度を下げ、根拠と限界を必ず表示します。`GPUWait`単独では根本原因を確定しません。

## 暫定status形式

UTF-8（BOM可）のJSON object、または単純な `key=value` を受け付けます。

```json
{"status": {"phase": "capturing"}, "pid": 1234}
```

```text
status=capturing
pid=1234
active=true
temperature=64.5
error=null
```

`StatusDocument.values`は解析・型変換後の値です。`raw_mapping`は、`key=value`では変換前の文字列、JSONではJSONパーサーが生成したmappingの浅いコピーです。`raw_text`はBOM除去後のファイル本文を保持します。JSONのNaN/Infinityを含む非有限floatは拒否します。

`key=value` の値はboolean、null、整数、有限小数だけ安全に型変換し、それ以外は文字列として保持します。ファイル内容をコードやシェルとして実行しません。
StatusReaderは、過大な入力による負荷を避けるため、既定でstatusファイルを8 MiBまでに制限します。

## 現在実装中・未確認

- Windows実機でのプロセス列挙・PresentMon CLIの実計測
- Windows実機での内包PresentMonの署名・DLL依存・クリーン環境確認
- より詳細なハードウェアテレメトリ（温度、電力、VRAMなど）
- Service/SDKを利用した高度な収集
- AI向け詳細分析文の内容・回答フォーマットの継続改善

現在の計測コアは、Linux上ではFakeプロセス・Fake collectorでテストできます。実際のPresentMon収集はWindows実機またはWindows CIで検証します。

## 配布とPresentMon

配布版ではPresentMonを別途インストールさせず、PerfLensの配布物にCLIを含めます。現在のコンポーネントは[src/perflens/components/presentmon](src/perflens/components/presentmon)にあり、起動時にマニフェストのSHA-256と通知ファイルを検証します。配布前には、正確なタグ・コミット・ハッシュ、SBOM、Windows上の署名・DLL依存も確認します。詳細は[NOTICE.md](NOTICE.md)と[docs/DECISIONS.md](docs/DECISIONS.md)を参照してください。

## 開発者向け: Windows exe / Installer ビルド

Windows x64上で、Python 3.12の仮想環境とInno Setup 6を用意した後、次のコマンドでPyInstallerのonedir配布物を作成できます。PresentMonの実行ファイル、`LICENSE.txt`、`THIRD_PARTY.txt`、`manifest.json`はspecに個別指定され、ビルド後にハッシュ検証されます。

```powershell
Set-Location C:\Work\PerfLens
.\.venv\Scripts\python.exe -m pip install -r .\packaging\requirements-build.txt
PowerShell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1 `
  -PythonCommand ".\.venv\Scripts\python.exe" -RunTests -BuildInstaller
```

成果物は次の場所です。

```text
dist\windows\PerfLens\PerfLens.exe
dist\installer\PerfLens-Setup-0.2.0.exe
```

InstallerはPyInstallerの配布ツリー全体を収録し、PresentMonの4ファイルを個別エントリとして確認します。さらに`LICENSE.txt`と`THIRD_PARTY.txt`を`licenses\PresentMon`へ配置し、インストーラーのLicenseページにもPresentMonのライセンスを表示します。

Linux上では、Windows exe/Installerの生成はできません。代わりに、リポジトリの構文・相対パス・同梱元ファイル・ハッシュ・Installer定義を次で確認できます。

```bash
python3 packaging/validate_windows_package.py
```

Inno Setupのコンパイル、Windows実機での起動、PresentMonの実計測、署名・DLL依存、クリーン環境でのインストールとアンインストールはWindows側の未検証項目です。
