# Windows導入・配布ビルド手順

## 利用者向け: インストーラーから導入（コマンド不要）

配布された`PerfLens-Setup-*.exe`（Setup.exe）があれば、Python、PowerShell、PresentMonを別途インストールする必要はありません。

1. `Setup.exe`をダブルクリックします。
2. インストーラーで保存先（インストール先）を選択します。既定の保存先をそのまま使うことも、任意のユーザー書き込み可能なフォルダーへ変更することもできます。
3. 画面の案内に従って「完了」まで進めます。デスクトップにPerfLensのショートカットが必ず作成されます。
4. デスクトップのPerfLensショートカットをダブルクリックして起動します。

インストール後は、ショートカットからGUIを起動してゲームを選択し、計測・解析を行います。PresentMonはPerfLensに内包されているため、利用者が別途用意する必要はありません。この節の手順だけで利用を開始できます。

画面の操作方法、結果の読み方、困ったときの対処は
[ユーザーマニュアル](docs/MANUAL_JA.md) を参照してください。

Windows実機で計測・Installer・証跡収集を検証する場合は
[Windows実機テスト手順](docs/WINDOWS_REAL_TEST.md) を使用してください。

## 開発者向け・検証者向け

以下はソースコードから実行する場合、またはWindows配布物を作成する場合だけ必要です。通常の利用者は実行する必要がありません。

### 1. 前提

- Windows x64
- Python 3.12 x64
- PowerShell
- GUIを使う場合は、PythonのTcl/Tk（通常のpython.org版インストーラーに含まれます）

Pythonはpython.orgのWindows x64版を使用し、インストール時に`pip`、`python.exeをPATHへ追加`、Python Launcher（`py.exe`）、Tcl/Tkを有効にしてください。Launcherを入れない構成でも、以下の手順は`python`コマンドで実行できます。

### 2. PerfLensをWindowsへ配置

リポジトリは非公開の `git@github.com:Parumezatizu/PerfLens.git` にあります。
アクセス権がある場合はcloneし、ない場合はLinux側の`PerfLens`ディレクトリを
zip、USB、共有フォルダーなどでWindowsへコピーします。

例:

```powershell
New-Item -ItemType Directory -Force C:\Work | Out-Null
git clone git@github.com:Parumezatizu/PerfLens.git C:\Work\PerfLens
Set-Location C:\Work\PerfLens
```

次のファイルが存在することを確認してください。PresentMonの`.exe`、通知ファイル、`manifest.json`を欠落させたり変更したりしないでください。

```powershell
Test-Path .\src\perflens\components\presentmon\PresentMon.exe
Test-Path .\src\perflens\components\presentmon\LICENSE.txt
Test-Path .\src\perflens\components\presentmon\THIRD_PARTY.txt
Test-Path .\src\perflens\components\presentmon\manifest.json
```

### 3. Python環境を作成

PowerShellの実行ポリシーに左右されないよう、仮想環境のPythonを直接呼び出します。

```powershell
Set-Location C:\Work\PerfLens
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

`python --version`が3.12以上でない場合は、Python 3.12 x64をインストールし、PowerShellを開き直してください。複数のPythonを使い分ける場合は、Python Launcherが利用できる環境で次のように指定できます。

```powershell
py -3.12 --version
py -3.12 -m venv .venv
```

`python`も`py`も認識されない場合は、Pythonが未インストールかPATHが更新されていません。python.orgのインストーラーで`python.exeをPATHへ追加`を有効にしてから、PowerShellを新しく開いてください。`python`実行時にMicrosoft Storeが開く場合は、Windowsの「アプリ実行エイリアス」でPythonのエントリを無効にし、python.org版をインストールしてください。

インストール後、テストを実行します。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

### 4. 内包PresentMonの確認

次のコマンドで、PerfLensが内包ファイルを検出し、ハッシュ・通知ファイルを検証できることを確認できます。

```powershell
.\.venv\Scripts\python.exe -c "from perflens.cli import _find_bundled_presentmon; b=_find_bundled_presentmon(); print(b.executable_path); print(b.version)"
```

`PresentMon.exe`のパスと`2.5.1`が表示されれば、内包コンポーネントの検出は成功です。

### 5. 計測と解析

#### CLIで候補を選ぶ

```powershell
.\.venv\Scripts\python.exe -m perflens processes
```

表示されたPIDを明示して計測します。

```powershell
.\.venv\Scripts\python.exe -m perflens capture --pid 1234 --session-root .\sessions
```

または、PIDを省略して候補番号から選択します。

```powershell
.\.venv\Scripts\python.exe -m perflens capture --session-root .\sessions
```

計測中にゲームを操作し、EnterまたはCtrl+Cで計測を終了します。終了後、PerfLensがCSVを読み込み、簡易診断とAI向け詳細分析文を生成します。

#### GUIを使う

```powershell
.\.venv\Scripts\python.exe -m perflens gui
```

候補を選択して「計測を開始」を押します。全画面ゲームが通常候補に出ない場合は、選択画面の「低信頼候補も表示」を有効にし、検索欄でプロセス名を絞り込めます。低信頼候補はPID・プロセス名による再確認ができる場合に選択できます。

開始ボタンを押すと、PerfLensは先に画面を隠してゲームへフォーカスを戻し、安定待ちの後に計測を始めます。計測中はゲームを操作し、ゲームにフォーカスしたまま`Ctrl+Shift+F12`を押して終了してください。これが開始・終了時のAlt+Tabによる30FPS固定区間を計測へ混ぜない基本操作です。ホットキーが使えない場合は、タスクバーからPerfLensを戻して「計測終了・解析」を押せますが、フォーカス遷移の影響が残る可能性があります。

### 6. 出力結果

`--session-root`を省略した場合、Windowsではユーザー書き込み可能な`%LOCALAPPDATA%\PerfLens\sessions`にセッションが作成されます。明示的に`--session-root .\sessions`を指定した場合はその場所が優先されます。

次のような構成です。

```text
%LOCALAPPDATA%\PerfLens\sessions\<session-id>\
  manifest.json
  status.json
  capture.csv
  analysis.json
  ai_analysis_prompt.md
```

`ai_analysis_prompt.md`をユーザーが選んだAIへ手動で貼り付けることで、詳細分析を依頼できます。PerfLensから外部AIへの自動送信は行いません。

### トラブルシューティング

#### ゲーム候補が表示されない

```powershell
.\.venv\Scripts\python.exe -m perflens processes --all
```

`--all`は候補確認用です。低スコアのプロセスを明示的に計測したい場合は、そのPIDを`capture --pid`へ渡してください。ただし、スコアはゲーム判定ではなくヒューリスティックな候補順位です。

#### 内包PresentMonが見つからない、またはハッシュ検証に失敗する

`src\perflens\components\presentmon`以下の4ファイルが揃っているか確認してください。`.exe`や通知ファイルを別版へ置き換えず、コピー元のリポジトリから再配置してください。

#### 権限エラーやゲーム終了後のCSV欠損

まず通常権限で再現条件を記録してください。ゲーム、GPUドライバー、アンチチート、Performance Log Users権限によって取得できる列や停止挙動が異なる場合があります。管理者権限での確認は通常権限とは別のテストとして扱ってください。

#### GUIが起動しない

PythonのインストーラーでTcl/Tkを有効にしてから、次を実行します。

```powershell
.\.venv\Scripts\python.exe -c "import tkinter; print(tkinter.TclVersion)"
```

### 7. Windows exe / Installerをビルドする

配布ビルドには、Python 3.12 x64、PowerShell、Inno Setup 6が必要です。PyInstallerはクロスコンパイラではないため、この工程はWindows上で実行してください。`packaging\PerfLens.spec`はGUI用のonedir構成を作り、PresentMonの次の4ファイルを個別に同梱します。

```text
perflens\components\presentmon\PresentMon.exe
perflens\components\presentmon\LICENSE.txt
perflens\components\presentmon\THIRD_PARTY.txt
perflens\components\presentmon\manifest.json
```

Inno Setupの標準インストール先は`C:\Program Files (x86)\Inno Setup 6\ISCC.exe`です。次のコマンドで、依存ツールの導入、テスト、exe生成、同梱ファイル検証、Installer生成を一括実行できます。

```powershell
Set-Location C:\Work\PerfLens
.\.venv\Scripts\python.exe -m pip install -r .\packaging\requirements-build.txt
PowerShell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1 `
  -PythonCommand ".\.venv\Scripts\python.exe" -RunTests -BuildInstaller
```

exeだけを作成する場合は`-BuildInstaller`を外します。Inno Setupの場所が標準以外の場合は、次のように指定できます。

```powershell
PowerShell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1 `
  -PythonCommand ".\.venv\Scripts\python.exe" `
  -InnoCompiler "D:\Tools\Inno Setup 6\ISCC.exe" -BuildInstaller
```

出力先は次のとおりです。

```text
dist\windows\PerfLens\PerfLens.exe
dist\installer\PerfLens-Setup-0.2.0.exe
```

InstallerはPyInstallerの配布ツリーを丸ごと収録し、PresentMonの4ファイルを明示的なエントリとSHA-256付きで収録します。`LICENSE.txt`と`THIRD_PARTY.txt`は実行時のパッケージ内に加えて、インストール先の`licenses\PresentMon`にも残します。PresentMonのライセンスはInstallerのLicenseページにも表示されます。

### 7b. TraceProcessing抽出器のビルド（ETL分類を使う場合のみ）

高詳細計測で保存したETLの原因分類（A–G）には、開発者向けの追加ビルドが必要です。配布版には同梱していません。再配布条件は `NOTICE.md` と `licenses/TraceProcessing/SOURCE.txt` を参照してください（自社EULA・著作権表示などの人間判断が残っています）。

```powershell
# .NET 8 SDKが必要です（未導入の場合）
winget install Microsoft.DotNet.SDK.8 -e --silent --accept-package-agreements --accept-source-agreements

Set-Location C:\Work\PerfLens
.\tools\wpr_etl\windows\publish-extractor.sh  # Git Bash / MSYS2 の bash で実行
```

PowerShellのみの環境では、Git Bashを起動して同じコマンドを実行してください。成功すると `tools\wpr_etl\windows\publish\win-x64\WprEtlExtractor.exe` と `wpt\` が生成されます。単一ファイル化は使っていません（`wpt\` のネイティブ解決が壊れるため）。

次のコマンドで検出を確認できます。

```powershell
.\.venv\Scripts\python.exe -c "from perflens.etw_correlation import TraceProcessingAdapter; print(TraceProcessingAdapter().available)"
```

`True` と出れば、履歴の再解析でETL分類が利用できます。

### 8. Linux上での配布定義チェック

LinuxではWindows用PyInstaller bootloaderやInno Setupを実行できないため、Windows exe/Installerそのものは生成できません。リポジトリ上のビルド定義、Python構文、相対パス、PresentMonの同梱元ファイルとハッシュ、Installerの必須項目は次で確認できます。

```bash
python3 packaging/validate_windows_package.py
```

### 現段階の制約

- Python実行環境が不要なWindows配布物のビルド定義は追加済みですが、Windows実機でのexe生成・Installerコンパイルは未検証です。
- Windows実機でのPresentMon収集、権限差、アンチチート、長時間計測はこれから検証します。
- CPU/GPUの部品特定は、取得できたPresentMonテレメトリに基づく暫定診断です。
- 計測中のリアルタイム解析は行いません。
- Authenticode署名、PresentMonのDLL依存、ウイルス対策ソフトとの互換性、クリーン環境でのインストール・更新・アンインストールは未確認です。
