# PerfLens

PerfLensは、PCゲームのフレーム時間を記録し、「平均FPSでは見えない引っかかり」や
CPU/GPUの偏りを、計測後のデータから整理するデスクトップアプリです。

- ゲームを選んで計測し、停止後に解析するだけの3ステップ
- 平均FPSだけでなく、1% Low、95%フレーム時間、スタッター候補を表示
- 結果を「次に試すこと」まで日本語で提示
- ゲームがなくても、内蔵サンプルとCSV解析で試せる
- 解析はすべてローカル。自動アップロードもAPIキーも不要

![メイン画面](docs/images/main.png)

*画面例。候補のプロセス名は例示用です。*

**使い方の詳細は [ユーザーマニュアル](docs/MANUAL_JA.md) を参照してください。**
仕組みと権利の全体像は [仕様書](docs/SPECIFICATION_JA.md) にまとめています。
アプリ内の「使い方 F1」からも主な内容を確認できます。
Windows実機での検証手順は
[Windows実機テスト手順](docs/WINDOWS_REAL_TEST.md) にあります。

## まず使う

### Windows（配布版）

配布版は **製品版** と **開発版** の2種類です。

| エディション | インストーラー | 内容 |
| --- | --- | --- |
| 製品版（Product） | `PerfLens-Setup-0.3.0.exe` | PresentMon/RTSSによる計測と解析。WPR診断・WPR/ETL解析は搭載しません（一度没） |
| 開発版（Developer） | `PerfLens-Developer-Setup-0.3.0.exe` | 製品版の機能に加えて、実験的なWPR診断（ETW/ETL保存）を有効化。WPRのETL分類にはTraceProcessing抽出器を別途ローカルで用意する必要があります（公開配布物には同梱しません） |

1. 使うエディションのインストーラーを実行します。
2. 画面の案内に従ってインストールします（インストーラーはスタートメニューとデスクトップにショートカットを作成します）。
3. デスクトップの `PerfLens`（開発版は `PerfLens Developer`）ショートカットから起動します。

Python、PowerShell、PresentMonを別途インストールする必要はありません。
起動時にWindowsの確認（UAC）が表示された場合は、「はい」を選んで管理者権限で起動してください（PresentMonのETW計測に必要です）。
最新版は [GitHub Releases](https://github.com/Parumezatizu/PerfLens/releases) で公開しています。

### Linux / ソースから

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m pip install PySide6   # 既定のpocket画面
.venv/bin/perflens gui
```

既定のGUIはQt Quick版（pocket）です。PySide6が無い場合はTk画面へ自動で
切り替わります。pocketでもライブ計測・履歴・比較を利用できます（計測は
Windowsのみ）。

Tk画面（フォールバック）には `python3-tk` が必要です。ライブ計測はWindows専用の
ため、LinuxではCSV解析と履歴・比較を利用します。

### ゲームなしで試す

メイン画面の「サンプルで試す」を押すと、合成データで結果画面を確認できます。
実際のゲーム性能ではありません。

「CSVを解析」で読み込んだ結果は「計測として保存」を押すとRaw Runとして
履歴・比較へ追加できます（Linuxでも利用可能）。

### コマンドでCSVを解析する

```bash
perflens analyze capture.csv
perflens analyze --demo
perflens analyze capture.csv --json result.json --markdown report.md
```

## 基本の流れ

1. ゲームを起動する。
2. PerfLensの一覧からゲームを選ぶ。
3. 「計測を開始」を押す（PerfLensは自動で最小化されます）。
4. ゲームを30〜120秒ほど普段どおり操作する。
5. `Ctrl + Shift + F12` で停止する。
6. 結果と「次に試すこと」を確認する。

![計測中](docs/images/capture.png)

## 結果の見方

![解析結果](docs/images/results.png)

| 指標 | 意味 |
| --- | --- |
| 平均FPS | 計測区間の平均フレームレート |
| 1% Low | 最も重い1%のフレームだけで見たFPS |
| 95%フレーム時間 | 全体の95%がこの時間以内に描画された目安 |
| スタッター候補 | 通常より極端に長いフレーム（原因の確定ではありません） |

「確信度」はデータ量と質から見た自信の目安です。PerfLensは原因を断定せず、
根拠・注意点・次に試すことを分けて表示します。詳しくは
[ユーザーマニュアル](docs/MANUAL_JA.md) を参照してください。

## 主な機能

| 機能 | 説明 |
| --- | --- |
| ゲーム計測 | Windowsでプロセス候補を表示し、PresentMonで計測 |
| CSV解析 | PresentMon形式のCSVを読み込み、同じ解析画面で表示 |
| サンプル | ゲーム不要で画面と判定を確認 |
| 履歴 | 保存済みRunの再解析、2件比較、JSON書き出し |
| レポート | 判定・指標・根拠・次に試すことをMarkdownで保存 |
| AI分析文 | 詳細分析の依頼文をコピー・保存（自動送信なし） |
| WPR診断（開発版のみ） | WindowsでWPR/ETLを保存（実験的。ETL分類は別途抽出器が必要） |

![使い方](docs/images/help.png)

## 対応環境

| 環境 | ライブ計測 | CSV解析 | 履歴・比較 |
| --- | --- | --- | --- |
| Windows 10/11 (x64) | 対応 | 対応 | 対応 |
| Linux (x64) | 非対応 | 対応 | 対応 |

Windowsのライブ計測には、PerfLensに同梱されたPresentMonを使用します。
利用者が別途PresentMonをインストールする必要はありません。既定のpocket画面は
ライブ計測（Windows）・CSV解析・履歴・比較に対応します。

## データの保存とプライバシー

Windowsでは `%LOCALAPPDATA%\PerfLens`、Linuxでは `~/.local/share/PerfLens` に
セッションとRunを保存します。旧開発版の `./sessions` / `./platform` が存在し、
新しい既定ディレクトリがまだ無い場合は、互換のため旧ディレクトリを読みます。

```text
sessions/<session-id>/
  manifest.json
  status.json
  capture.csv        # 元データ。残すと再解析できます
  analysis.json
  ai_analysis_prompt.md

platform/
  runs/<hash>/run.manifest.json
  artifacts/<sha256>.bin
  catalog.sqlite     # 履歴検索用。Rawから再構築できます
```

CSVを「計測として保存」すると `platform/` にRaw Runとして登録され、
履歴・比較で開けるようになります。

解析はすべてローカルで行います。自動アップロード、アカウント、APIキーは不要です。
AI分析文は、利用者が任意のAIへ手動で貼り付けるための文章です。

## 計測設定

| 設定 | 用途と影響 |
| --- | --- |
| 軽量（PresentMon） | PresentMonのみ。フレーム時間/FPS/CPU/GPU負荷を記録。ETW/ETLは保存せず追加負荷は最小。原因分類はできません |
| 旧環境（簡易メトリクス） | v2メトリクス非対応の古い環境向け。簡易フレーム時間のみ。CPU/GPU負荷や原因分類は取得できません |
| WPR診断（開発版のみ・Windows） | PresentMonに加えてWPR/ETLを保存。停止後にCPU/ディスク/DPC等から原因候補を分析。Windowsのみ・管理者権限が必要。計測中の追加負荷とディスク使用が増えます |

製品版の既定は **軽量（PresentMon）** で、設定には「軽量」「旧環境」だけが表示されます。WPR診断は製品版では一度没にしたため、製品版のバンドルにはWPRプロファイルもWPR解析UIも含まれません。開発版のソース実行・開発版ビルドでは従来どおりWPR診断を既定として利用できます。

公開配布物（製品版・開発版とも）にはTraceProcessing抽出器を同梱していません。開発版でWPR診断を使うとETLは保存されますが、ETL分類は「抽出器を利用できません」と表示されます。抽出器をローカルでビルドして開発版の `perflens/components/wpr` に配置した場合のみETL分類が有効になります。抽出器の再配布条件と同梱手順は [ADR-040](docs/DECISIONS.md) と [ETL統合文書](docs/ETL_ANALYSIS_INTEGRATION.md) を参照してください。

## 開発者向け

Python 3.12以上が必要です。ランタイム依存は標準ライブラリのみですが、既定の
pocket画面だけは任意のPySide6を使用します（無い場合はTkへフォールバック）。
テストにはpytestを使用します。

```bash
python3 -m pip install -e '.[dev]'
python3 -m pytest -q
```

Windowsでの導入手順は [WINDOWS_SETUP.md](WINDOWS_SETUP.md) を参照してください。
Windows向けexe/Installerのビルド定義は [packaging](packaging) にあります。
PyInstallerは対象OS上で実行する必要があるため、Linux上ではWindows exeは生成できません。

### ソースから実行

```python
from perflens import AnalysisPipeline, CsvReader, StatusReader

capture = CsvReader().read("capture.csv")
result = AnalysisPipeline().run(capture)
print(result.summary.average_fps)

# 指定ディレクトリ外へのパス越えを防ぐため、基準ディレクトリを必須とする。
status = StatusReader("runtime/status").read("game.json")
print(status.values)
```

### CLI

```bash
perflens processes          # ゲーム候補を表示
perflens processes --all    # 低スコア候補も表示
perflens capture --pid 1234 # PID指定で計測
perflens analyze capture.csv
perflens analyze capture.csv --save-run   # 履歴・比較で開けるRaw Runとして保存
perflens export --run-id <id> --output run.json
perflens gui                # GUIを起動
```

`perflens` コマンドはソース実行/開発環境向けです。Windowsインストーラー版は
GUIのみを同梱し、コンソール用コマンドは含みません。

PIDを省略した `capture` は候補から選択します。`--pid` を明示した場合は
低スコア候補も対象になりますが、プロセス名だけでゲームと断定はしません。

セッション保存先を省略した場合の既定値は、Windowsが
`%LOCALAPPDATA%\PerfLens\sessions`、その他が
`~/.local/share/PerfLens/sessions` です。

### UI実装（開発者向け）

既定はQt Quick版（pocket）です。PySide6が無いソース実行環境ではTk画面へ自動で切り替わります。
Windows配布版もQt Quick版（pocket）で起動し、PySide6 6.10.3を同梱します。
ソース版ではリポジトリ直下で以下を実行します。旧指定の `b` は pocket と同じ `PerfLens.qml` を開き、Qt 必須です。互換用の `--toolkit dpg` は `python3 -m pip install -e '.[dpg]'` で追加できます。

```bash
python3 -m pip install -e '.[qt]'
perflens gui                  # 既定: pocket（PySide6必須、無ければtk）
perflens gui --toolkit tk     # ライブ計測・履歴・比較
perflens gui --toolkit qml    # 既存のQMLプレビュー
```

`pocket` はライブ計測（Windows）、CSV解析、サンプル、履歴、2件比較に対応します。
計測設定は製品版では軽量／旧環境、開発版では軽量／旧環境／WPR診断から選べます。CSV結果は「計測として保存」で履歴へ追加できます。計測中は自動で最小化し、停止はボタンか `Ctrl+Shift+F12` です。

> 現在、Markdownレポート保存、Raw-free JSON書き出し、AIプロンプトのファイル保存、
> 履歴フィルタ、停止区間の質問（通常プレイ性能）はTk版のみで、pocketでは未提供です。

![pocket画面](docs/images/pocket-home.png)

### 設計文書

- [ユーザーマニュアル](docs/MANUAL_JA.md)
- [仕様書（仕組みと権利）](docs/SPECIFICATION_JA.md)
- [プロジェクトの現状と仕様](docs/PROJECT_STATUS_JA.md)
- [アーキテクチャ](docs/ARCHITECTURE.md) / [ロードマップ](docs/ROADMAP.md) /
  [設計判断](docs/DECISIONS.md)
- [UI設計](docs/UI_DESIGN.md) / [品質ゲート](docs/QUALITY_GATES.md)
- [CSV解析仕様](docs/CSV_ANALYSIS.md) / [自動化とExport](docs/AUTOMATION.md)
- [作業状態](ops/STATE.md) / [バックログ](ops/BACKLOG.md)

### CSV仕様の要点

`MsBetweenPresents`、`MsBetweenDisplayChange`、`FrameTime` のいずれかを
フレームタイムとして認識します。PresentMon Capture Application/v2の
`CPUBusy`、`GPUBusy`、`GPUWait` と `Ms*` 表記はミリ秒の時間値です。
`CPU Busy [%]`、`GPUBusyPercent` など、percentを明示した列だけを使用率として
別に取り込みます。範囲外または非有限な値は欠損として記録します。

`Ms*` と `*Milliseconds` はミリ秒、`[s]`、`seconds`、`sec` を明記した列は秒として
扱います。曖昧な `FrameTime` は既定でミリ秒です。

1% Lowと0.1% Lowは、遅い方から `ceil(フレーム数 × 0.01)`、
`ceil(フレーム数 × 0.001)` 個（最低1個）のフレーム時間の算術平均を
`1000 / 平均ms` でFPSに変換します。p95/p99は補間パーセンタイルです。

### status形式

UTF-8（BOM可）のJSON object、または `key=value` を受け付けます。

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

`key=value` の値はboolean、null、整数、有限小数だけ安全に型変換し、それ以外は
文字列として保持します。ファイル内容をコードやシェルとして実行しません。
statusファイルは既定で8 MiBまでです。

## 配布とPresentMon

PerfLens本体はMIT License（[LICENSE](LICENSE)、Copyright (c) 2026 parumezatizu）です。
配布版ではPresentMonを別途インストールさせず、PerfLensの配布物にCLIを含めます。
現在のコンポーネントは
[src/perflens/components/presentmon](src/perflens/components/presentmon) にあり、
起動時にマニフェストのSHA-256と通知ファイルを検証します。同梱ランタイム
（Python/Tcl-Tk/PyInstallerブートローダー）のライセンス原文は [licenses/](licenses) にあり、
配布物にも同梱されます。配布前には、正確なタグ・コミット・ハッシュ、
SBOM（`packaging/generate_sbom.py`が生成し`packaging/sbom.cdx.json`に保存）、
Windows上の署名・DLL依存も確認します。詳細は
[NOTICE.md](NOTICE.md) と [docs/DECISIONS.md](docs/DECISIONS.md) を参照してください。
ETL分類用のTraceProcessing抽出器は配布物に含めません（開発者ビルドのみ・
[docs/SPECIFICATION_JA.md](docs/SPECIFICATION_JA.md) の3.2参照）。

### Windows exe / Installer ビルド

Windows x64上で、Python 3.12の仮想環境とInno Setup 6を用意した後:

```powershell
Set-Location C:\Work\PerfLens  # 例: clone先に読み替えてください
.\.venv\Scripts\python.exe -m pip install -r .\packaging\requirements-build.txt

# 製品版
PowerShell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1 `
  -PythonCommand ".\.venv\Scripts\python.exe" -Edition product -RunTests -BuildInstaller

# 開発版
PowerShell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1 `
  -PythonCommand ".\.venv\Scripts\python.exe" -Edition developer -BuildInstaller
```

成果物:

```text
dist\windows\PerfLens\PerfLens.exe
dist\windows-developer\PerfLens-Developer\PerfLens.exe
dist\installer\PerfLens-Setup-0.3.0.exe
dist\installer\PerfLens-Developer-Setup-0.3.0.exe
```

Linux上では、リポジトリの構文・相対パス・同梱元ファイル・ハッシュ・Installer定義を
次で確認できます。

```bash
python3 packaging/validate_windows_package.py
```

Inno Setupのコンパイル、Windows実機での起動、PresentMonの実計測、署名・DLL依存、
クリーン環境でのインストールとアンインストールはWindows側の検証項目です。

## 現在実装中・未確認

- Windows実機でのプロセス列挙・PresentMon CLIの実計測
- Windows実機での内包PresentMonの署名・DLL依存・クリーン環境確認
- Linux版のライブ計測（PresentMonはWindows専用）
- より詳細なハードウェアテレメトリ（温度、電力、VRAMなど）
- AI向け詳細分析文の内容・回答フォーマットの継続改善

現在の計測コアは、Linux上ではFakeプロセス・Fake collectorでテストできます。
実際のPresentMon収集はWindows実機またはWindows CIで検証します。

### 同梱 PresentMon の検証

Windows 計測用に [PresentMon 2.5.1 x64](https://github.com/GameTechDev/PresentMon/releases/download/v2.5.1/PresentMon-2.5.1-x64.exe) を
`PresentMon.exe` として保持します。SHA-256 は
`9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191` です。
リポジトリ直下で次を実行し、不一致の場合は使用・配布を止めてください。

```bash
cd src/perflens/components/presentmon
echo '9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191  PresentMon.exe' | sha256sum -c -
```

更新時は上流リリースの x64 版とライセンスを確認し、取得した原本と同梱版の
ハッシュを照合してから、同じディレクトリの `manifest.json` の取得元・版・
コミット・各ハッシュと本節を一緒に更新します。
