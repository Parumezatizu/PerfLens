# Windows実機テスト手順

PerfLensをWindows実機で検証するための、ファイル配置・実行手順・合否判定・
証跡収集のチェックリストです。Linux上のunit testやXvfbの画面確認は、
Windows実機の代替にはなりません。

対象コミット: テスト時に `git rev-parse HEAD` で記録してください。この文書の例は
`4c50277` 以降を想定しています。

## 0. 最短ルート

時間がない場合は、次の順で実施します。

1. `C:\Work\PerfLens` に対象コミットを配置する。
2. `py -3.12 -m venv .venv` と `pip install -e ".[dev]"` を実行する。
3. `pytest` と `packaging\validate_windows_package.py` を通す。
4. ゲームを起動し、`perflens gui` で30〜120秒計測する。
5. `capture.csv` が0行でないこと、結果画面、セッション5ファイルを確認する。
6. 「保存済みの計測」で再解析し、2回目を計測して比較する。
7. 必要なら `build_windows.ps1 -RunTests -BuildInstaller` でInstallerを作る。
8. 証跡を `C:\PerfLens-E2E\real-test-<日時>` にまとめる。

## 1. 先に決めること

- テストするゲームを1本決める。まずシングルプレイまたはベンチマークモードを
  優先する。PresentMonによるFPS計測自体に開発元の許可は一般に不要だが、
  オンライン対戦・ランクマッチでは利用規約や大会ルールで外部ツールが制限
  される場合がある。気になるタイトルは公式規約を確認し、自己責任で判断する。
- 通常権限で試す。管理者権限は別テストとして記録する。
- ゲーム設定（解像度、画質、フレーム上限、V-Sync、可変リフレッシュ、
  ウィンドウモード）を固定し、メモする。
- 計測は30〜120秒を目安にする。開始直後と終了直前のロード画面は避ける。
- 可能ならWindows 11 x64で実施する。Windows 10は未検証のため、
  実施した場合はOSビルドを記録する。

## 2. ファイルの配置先

推奨パスは次のとおりです。別の場所を使う場合は読み替えてください。

| 用途 | 配置先 |
| --- | --- |
| リポジトリ | `C:\Work\PerfLens` |
| Python仮想環境 | `C:\Work\PerfLens\.venv` |
| 同梱PresentMon（ソース） | `C:\Work\PerfLens\src\perflens\components\presentmon\PresentMon.exe` |
| 同梱PresentMon（ビルド後） | `C:\Work\PerfLens\dist\windows\PerfLens\perflens\components\presentmon\PresentMon.exe` |
| セッション（既定） | `%LOCALAPPDATA%\PerfLens\sessions` |
| Run/Artifact（既定） | `%LOCALAPPDATA%\PerfLens\platform` |
| PyInstaller出力 | `C:\Work\PerfLens\dist\windows\PerfLens\PerfLens.exe` |
| Installer | `C:\Work\PerfLens\dist\installer\PerfLens-Setup-0.2.0.exe` |
| Installerの既定インストール先 | `%LOCALAPPDATA%\Programs\PerfLens` |
| Windows E2Eハーネス出力 | `C:\Work\PerfLens\tools\windows_e2e\results` |
| 実機テスト証跡 | `C:\PerfLens-E2E\real-test-<YYYYMMDD-HHmm>` |

### Linuxからリポジトリを移す場合

Linuxの`.venv`、`build`、`dist`、`sessions`、`platform`、`__pycache__`、
`.pytest_cache`、`artifacts`はWindowsへコピーしないでください。Windows用の
仮想環境とビルドを新規作成します。

ネットワークが使えない場合は、Linux側で対象コミットのbundleを作り、
Windowsへコピーしてcloneします。

Linux:

```bash
cd /path/to/PerfLens
git status --short
git rev-parse HEAD
git bundle create /tmp/PerfLens-<short-sha>.bundle --all
```

Windows:

```powershell
New-Item -ItemType Directory -Force C:\Work | Out-Null
git clone C:\Temp\PerfLens-<short-sha>.bundle C:\Work\PerfLens
Set-Location C:\Work\PerfLens
git rev-parse HEAD
```

GitHubへ接続できる場合は通常のcloneでも構いません。

```powershell
git clone git@github.com:Parumezatizu/PerfLens.git C:\Work\PerfLens
```

## 3. 前提ソフトウェア

- Windows x64（Windows 11を推奨）
- Python 3.12 x64（python.org版。Microsoft Store版は避ける）
- PowerShell
- Git（bundle/cloneを使う場合）
- Inno Setup 6（Installerを作る場合のみ）
- テスト対象ゲーム

Pythonのインストール時に`pip`、`python.exeをPATHへ追加`、`py.exe`、
`Tcl/Tk`を有効にします。

```powershell
py -3.12 --version
git --version
```

## 4. 配置と環境作成

```powershell
Set-Location C:\Work\PerfLens

Test-Path .\src\perflens\components\presentmon\PresentMon.exe
Test-Path .\src\perflens\components\presentmon\LICENSE.txt
Test-Path .\src\perflens\components\presentmon\THIRD_PARTY.txt
Test-Path .\src\perflens\components\presentmon\manifest.json

py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

内包PresentMonの検出とハッシュ検証:

```powershell
.\.venv\Scripts\python.exe -c "from perflens.cli import _find_bundled_presentmon; b=_find_bundled_presentmon(); print(b.executable_path); print(b.version)"
```

`PresentMon.exe`のパスと`2.5.1`が出れば成功です。

## 5. 自動テスト

```powershell
Set-Location C:\Work\PerfLens
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe packaging\validate_windows_package.py
.\.venv\Scripts\python.exe -m compileall -q src tools
```

- `pytest`のskipは環境依存です。skip名を証跡へ記録してください。
- `packaging\validate_windows_package.py`が失敗する場合、PresentMonの4ファイル、
  SHA-256、spec、Inno定義、バージョン整合性のどれが原因か出力を確認します。
- この段階ではまだ実ゲーム計測の合否ではありません。

## 6. ソース実行での実ゲームテスト

### 6.1 プロセス候補

```powershell
.\.venv\Scripts\python.exe -m perflens processes
.\.venv\Scripts\python.exe -m perflens processes --all
```

ゲームを起動した状態で実行し、候補名・PID・ウィンドウタイトルを記録します。
全画面排他モードで見つからない場合は、ゲームをボーダーレス/ウィンドウモードに
して再確認します。

### 6.2 GUI計測

```powershell
.\.venv\Scripts\python.exe -m perflens gui
```

1. ゲームを起動する。
2. PerfLensの一覧からゲームを選ぶ。必要なら「低信頼候補も表示」と検索を使う。
3. 計測設定は既定の「WPR診断」のまま（軽量化したい場合のみ「軽量」を選ぶ）。
4. 「計測を開始」を押す。PerfLensが最小化され、ゲームへフォーカスが戻る。
5. ゲームを30〜120秒操作する。
6. ゲームにフォーカスしたまま`Ctrl+Shift+F12`を押す。
7. 結果画面が表示されるまで待つ。

ホットキーが効かない場合は、タスクバーからPerfLensを戻して
「計測終了・解析」を押します。この場合はフォーカス遷移の影響が残るため、
結果に警告が出ることを確認します。

### 6.3 結果画面で確認すること

- 判定、確信度、平均FPS、1% Low、95%フレーム時間、スタッター候補が出る。
- 「次に試すこと」が表示される。
- フレームタイム推移が描画される。
- 「レポート保存」でMarkdownを保存できる。
- 「AI分析文をコピー」「AI分析文を保存」が動く（プロンプト生成に失敗した
  セッションでは無効になり、警告が表示される）。
- 「フォルダーを開く」でセッションフォルダーが開く。

### 6.4 セッションの確認

```powershell
$Session = Get-ChildItem "$env:LOCALAPPDATA\PerfLens\sessions" -Directory |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
$Session.FullName
Get-ChildItem $Session.FullName | Select-Object Name,Length,LastWriteTime

# CSVの行数と先頭行
(Get-Content "$($Session.FullName)\capture.csv" | Measure-Object -Line).Lines
Get-Content "$($Session.FullName)\capture.csv" -TotalCount 2
```

期待:

- `manifest.json`、`status.json`、`capture.csv`、`analysis.json`、
  `ai_analysis_prompt.md`が存在する。
- `capture.csv`が0行ではない。数十秒の計測なら数百〜数千行程度。
- `analysis.json`の`summary.frame_count`がCSVの有効行数と整合する。
- `capture.csv`は解析後も変更されていない（ハッシュを記録する）。

```powershell
Get-FileHash "$($Session.FullName)\capture.csv" -Algorithm SHA256
```

### 6.5 履歴・比較

1. メイン画面の「保存済みの計測」を開く。
2. 今回のRunが一覧に出ることを確認する。
3. 「再解析して表示」を押し、結果とグラフが出ることを確認する。
4. 同じゲーム・同じ設定でもう一度計測する。
5. 2件を選んで「2件を比較」を押し、比較画面が出ることを確認する。
6. 「Run JSONを保存」でRawなしJSONを保存できることを確認する。

### 6.6 CSV解析と「計測として保存」

1. メイン画面の「CSVを解析」を押す。
2. `capture.csv`を選ぶ。
3. 結果画面の「計測として保存」を押す。
4. ステータスが「保存済みの計測に追加しました」になることを確認する。
5. 「保存済みの計測」にCSV由来のRunが増えることを確認する。

CLIでも確認できます。

```powershell
.\.venv\Scripts\python.exe -m perflens analyze "$($Session.FullName)\capture.csv" --save-run
```

## 7. exe / Installerのテスト

### 7.1 ビルド

```powershell
Set-Location C:\Work\PerfLens
.\.venv\Scripts\python.exe -m pip install -r .\packaging\requirements-build.txt
PowerShell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1 `
  -PythonCommand ".\.venv\Scripts\python.exe" -RunTests -BuildInstaller
```

出力:

```text
dist\windows\PerfLens\PerfLens.exe
dist\installer\PerfLens-Setup-0.2.0.exe
```

Inno Setupが標準以外の場所にある場合:

```powershell
PowerShell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1 `
  -PythonCommand ".\.venv\Scripts\python.exe" `
  -InnoCompiler "D:\Tools\Inno Setup 6\ISCC.exe" -BuildInstaller
```

### 7.2 exe単体

```powershell
.\dist\windows\PerfLens\PerfLens.exe
```

- 起動すること。
- プロセス候補が出ること。
- 実ゲーム計測ができること。
- `perflens\components\presentmon`の4ファイルが同梱されていること。

### 7.3 Installer

1. `dist\installer\PerfLens-Setup-0.2.0.exe`を実行する。
2. 管理者権限を要求せず、ユーザー単位でインストールできることを確認する。
3. デスクトップショートカットが作成されることを確認する。
4. `%LOCALAPPDATA%\Programs\PerfLens\PerfLens.exe`から起動する。
5. 実ゲーム計測を1回行う。
6. アンインストールし、`%LOCALAPPDATA%\PerfLens\sessions`と`platform`の
   ユーザーデータが残ることを確認する（仕様として消さない）。

## 8. WPR診断（既定）/ETLテスト

既定の「WPR診断」ではPresentMonに加えてWPR/ETLを保存できます。軽量化したい場合は計測設定を「軽量」に切り替えてください。管理者権限や
Performance Log Users権限が必要な場合があります。

注意:

- ETL分類にはTraceProcessing抽出器のビルドが必要です（`WINDOWS_SETUP.md`
  の「7b」を参照）。ビルド済みの場合は `TraceProcessingAdapter().available`
  が `True` になります。未ビルドの場合は「抽出器を利用できません」と
  表示されるのが現状の期待値です。
- 既存のWPR/ETWセッションを停止・変更しないでください。
- 計測前に`wpr -status`で記録中でないことを確認します。

```powershell
wpr -status
```

結果画面とセッションフォルダーで、ETLが保存されたか、抽出器不足の理由が
表示されるかを確認します。

### 合成ワークロードのE2E

`tools\windows_e2e\RUN_TEST.cmd`は、ゲームの代わりに可視DXGIワークロードを使う
自動E2Eです。対話ログオンユーザーで実行してください。SSH経由の場合は
タスクスケジューラの「対話型」で起動します。

`RUN_TEST.cmd`は`%LOCALAPPDATA%\Python\bin\python.exe`を前提にしています。
このパスが無い場合は、`RUN_TEST.cmd`の`PYTHON`を一時的にvenvのPythonへ
変更するか、`run_presentmon_probe.py`、`run_capture.py`、
`run_wpr_recovery.py`をそれぞれvenv Pythonで実行してください。
変更した`RUN_TEST.cmd`はコミットしないでください。

```powershell
Set-Location C:\Work\PerfLens
.\tools\windows_e2e\RUN_TEST.cmd
```

結果は`tools\windows_e2e\results`に保存されます。これは実ゲームの代替では
ありませんが、PresentMonの0行問題、WPR所有権、停止処理の回帰確認に使えます。

## 9. 証跡の収集

テスト後に、次のフォルダーを作ってまとめます。

```powershell
$Stamp = Get-Date -Format "yyyyMMdd-HHmm"
$Evidence = "C:\PerfLens-E2E\real-test-$Stamp"
New-Item -ItemType Directory -Force $Evidence | Out-Null
New-Item -ItemType Directory -Force "$Evidence\screenshots" | Out-Null
New-Item -ItemType Directory -Force "$Evidence\logs" | Out-Null

Set-Location C:\Work\PerfLens
git rev-parse HEAD | Out-File "$Evidence\commit.txt" -Encoding utf8
git status --short | Out-File "$Evidence\git-status.txt" -Encoding utf8
systeminfo | Out-File "$Evidence\systeminfo.txt" -Encoding utf8
Get-ComputerInfo | Out-File "$Evidence\computerinfo.txt" -Encoding utf8
Get-CimInstance Win32_VideoController |
    Format-List * | Out-File "$Evidence\gpu.txt" -Encoding utf8
py -3.12 --version 2>&1 | Out-File "$Evidence\python.txt" -Encoding utf8

Get-FileHash .\src\perflens\components\presentmon\PresentMon.exe -Algorithm SHA256 |
    Out-File "$Evidence\presentmon-sha256.txt" -Encoding utf8
Get-FileHash .\dist\installer\PerfLens-Setup-0.2.0.exe -Algorithm SHA256 |
    Out-File "$Evidence\installer-sha256.txt" -Encoding utf8
```

アプリを閉じた状態で、セッションとRunをコピーします。

```powershell
Copy-Item "$env:LOCALAPPDATA\PerfLens\sessions" "$Evidence\sessions" -Recurse
Copy-Item "$env:LOCALAPPDATA\PerfLens\platform" "$Evidence\platform" -Recurse
Copy-Item "C:\Work\PerfLens\tools\windows_e2e\results" "$Evidence\e2e-results" -Recurse -ErrorAction SilentlyContinue
```

`$Evidence\notes.md`に次を記録します。

- テスト日時、Windowsエディション/ビルド、CPU、GPU、ドライバー
- ゲーム名、バージョン、解像度、画質、V-Sync、フレーム上限、API
- 通常権限/管理者権限の別
- アンチチート、セキュリティソフト、仮想化の有無
- 実行したコマンドと結果
- 失敗した項目とエラーメッセージ
- 画面写真のファイル名

画面写真はSnipping Toolまたは`Win+Shift+S`で撮り、
`$Evidence\screenshots`へ保存します。最低限、次を撮ります。

1. プロセス選択画面
2. 計測中画面
3. 結果画面
4. 履歴一覧
5. 比較画面（実施した場合）
6. Installerのインストール完了画面（実施した場合）

## 10. 合否判定

| ID | 項目 | 合格条件 |
| --- | --- | --- |
| W1 | 環境 | `py -3.12`、`pytest`、package validationが成功 |
| W2 | 候補検出 | 対象ゲームが候補に出る。PID/ウィンドウ名が一致 |
| W3 | GUI計測 | 30秒以上の計測で`capture.csv`が0行でない |
| W4 | 停止 | `Ctrl+Shift+F12`で停止し、結果画面へ遷移する |
| W5 | 解析 | FPS、1% Low、p95、スタッター候補、判定が表示される |
| W6 | 保存 | manifest/status/capture/analysis/promptが揃う |
| W7 | Raw不変 | 解析前後の`capture.csv` SHA-256が一致 |
| W8 | 履歴 | 再解析して結果とグラフが出る |
| W9 | 比較 | 2件比較が表示され、非互換時の警告が理解できる |
| W10 | CSV保存 | 「計測として保存」でRunが増え、履歴から開ける |
| W11 | レポート | Markdownを保存して内容を確認できる |
| W12 | exe | `PerfLens.exe`が起動し、実ゲームを計測できる |
| W13 | Installer | ユーザー単位で導入・起動・アンインストールできる |
| W14 | データ保持 | アンインストール後もユーザーデータが残る |
| W15 | WPR（任意） | ETLが保存される。抽出器ビルド済みならETL分類が出る。未ビルドなら抽出器不足の表示が正しい |

失敗時は「どのIDが、どの条件で、何を期待し、実際に何が起きたか」を
`notes.md`へ書きます。成功扱いにするのは、W1〜W12（Installerを試す場合は
W13〜W14）が揃った場合です。W15は任意です。

## 11. 失敗時に見る場所

| 症状 | 確認先 |
| --- | --- |
| 候補が出ない | `perflens processes --all`、ゲームのウィンドウモード |
| CSVが0行 | `status.json`、`manifest.json`、PresentMonのstderr、ETWイベント損失 |
| 停止できない | ホットキー登録、タスクバーからの停止、`status.json` |
| 解析が失敗 | `analysis.json`、`status.json`の`error`、Pythonのtraceback |
| 履歴が空 | `%LOCALAPPDATA%\PerfLens\platform\runs`、`catalog.sqlite` |
| 比較できない | 2件のRunの環境・単位・品質警告 |
| Installerが失敗 | `%TEMP%\Setup Log*.txt`、Inno Setupのコンパイルログ |
| 起動しない | イベントビューア、Windows Defender/SmartScreen、`PerfLens.exe`の配置 |

ETW損失を疑う場合は、読み取り専用で次を確認します。`xperf`はWindows
Performance Toolkit導入時だけ利用できます。

```powershell
wpr -status
xperf -loggers
Get-WinEvent -LogName "Microsoft-Windows-Kernel-EventTracing/Admin" -MaxEvents 50
```

既存セッションの停止・変更は行わないでください。

## 12. 既知の制約

- 配布版のETL分類は未同梱の抽出器に依存します。
- Windows 10は未検証です。
- Authenticode署名、DLL依存、ウイルス対策ソフト、クリーン環境での
  インストール・更新・アンインストールは未確認です。
- ゲームのアンチチートによっては情報取得が制限されます。
- この手順はテストの再現性を優先し、通常権限を基本とします。
