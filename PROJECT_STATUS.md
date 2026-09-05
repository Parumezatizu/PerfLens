# PerfLens Project Status

このファイルはチャット履歴に依存せず、別セッションから作業を再開するための
プロジェクト引き継ぎ記録です。作業の区切り、方針の確定、重大な変更のたびに更新します。

## 2026-09-05 現在の目標

PerfLensを、ユーザーが別途PresentMonやCSVを用意せずに、Windows上でゲームを選択し、
好みの時間だけ計測し、停止後に解析まで完了できるPCゲーム性能解析ツールにする。

現在の最優先タスクは、PresentMon CSV解析基盤を再設計することです。対象は次のとおりです。

- 旧形式を含むPresentMon CSVを正規化する。
- 欠損値、異常値、列差、単位差を安全に扱う。
- 解析結果が「測定事実」「推定」「不明」を区別する。
- 実データで検証できる受け入れテストの入口を用意する。
- 既存のCLI、GUI、セッション保存、AI向け手動プロンプトを壊さない。

リアルタイム解析・オーバーレイは対象外です。計測中はゲームへの影響を抑え、停止後に
CSVを解析します。詳細な判断は、PerfLensの簡易診断に加えて、定型化した情報をユーザーの
好みのAIへ手動で渡す方式を維持します。自動アップロードやAPIキー必須化は行いません。

## 作業体制

- **Lead / 統合**: このエージェント。全体設計、変更範囲の調整、統合、最終検証を担当。
- **Implementation**: 割り当てられたファイルの実装とテストを担当。
- **Evaluation**: 実装を独立にレビューし、旧形式・欠損値・異常値・実データ、性能、
  セキュリティ、PresentMon再配布条件を評価する。

ユーザーが指定したGPT-6 Astra Mediumは、このセッションのサブエージェント選択肢として
確認できなかったため、利用可能な範囲ではGPT-5.6 Luna Maxを優先する。モデルを事実と
して偽装せず、利用できない場合はその旨を報告する。

## 完了済みの基盤

- Gitリポジトリを初期化し、ユーザー指定のGit identityを設定済み。
- Windowsプロセス候補の列挙・選択・PID再検証の初期実装。
- PresentMon Standalone CLI v2.5.1 x64を内包する境界、マニフェスト、SHA-256検証、
  LICENSE/THIRD_PARTY通知、Windowsビルド定義を追加。
- 計測開始時にGUIを隠してゲームへフォーカスを戻し、計測中はGUIへフォーカスを戻さない
  フローと、停止用ホットキー／フォールバックを実装。
- 停止後に `capture.csv`、`status.json`、`analysis.json`、
  `ai_analysis_prompt.md` をセッションへ保存する流れを実装。
- GUIとWindows installerの定義を追加。Windows実機でのexe生成、署名、DLL依存、
  クリーン環境インストールは未検証。
- オフラインAI handoff用の、上限付き・プライバシー配慮済みプロンプトを実装。

## 現在の実装境界

- `CsvReader.read(path, expected_process_id=None)` がPresentMon-like CSVを
  `CaptureData`へ正規化する。
- `AnalysisPipeline.run(capture)` が基本統計、1%/0.1% low、p50/p95/p99、
  スタッター候補、限定的なCPU/GPU候補を返す。
- `FrameSample`はフレームタイムをmsへ正規化し、CPU/GPU busyのms値と明示的なpercent値を
  別フィールドで保持する。
- 生CSVは解析失敗時も保持する設計で、解析ルールの改善後に再解析できる。
- 現在のCSV読込は全行をメモリへ読み込む。大規模CSVへの対応は今回の再設計で評価する。

## 次に行う順番

1. `csv_reader.py`、`models.py`、`analysis.py`、`diagnostics.py`、`session.py`、
   `ai_export.py` と関連テストを全体調査する。
2. 現状、問題点、後方互換性、データ品質の扱い、実データ試験方法を文書化する。
3. 旧形式・欠損値・異常値・実データに対する変更計画を提示し、重大な仕様選択を確定する。
4. 実装役が解析基盤とテストを変更し、評価役が独立レビューする。
5. 既存テスト、追加テスト、可能ならWindows上の実PresentMon CSV受け入れテストを実行する。
6. 結果の各数値・診断ラベル・確信度・限界をユーザー向けに説明する。
7. 最終diffを確認し、重大な変更はGitへ保存する。

## 未確定・ユーザー判断が必要な点

- 解析時に計測開始直後／終了直前を自動除外するか。初期案は、実データを隠さないため
  **既定では除外せず、任意の分析範囲として扱う**。
- 異常なフレーム行を「スキップして品質警告」にするか「解析失敗」にするか。初期案は、
  フレームタイムが無効な行はスキップし、比率と理由を記録する。
- 旧APIを維持したまま品質メタデータを追加するか。初期案は、既存の戻り値とJSONキーを
  維持し、末尾に任意の品質情報を追加する非破壊方式。
- 「実データ」はこのLinux環境から収集できないため、Windowsで取得したCSVを
  `PERFLENS_REAL_CSV`等で受け取る受け入れテスト方式にするか。

## 直近の検証記録

- Codex CLI: `0.153.2` から `0.153.4` へ更新済み。新しいCodexセッションを開始すると
  更新後のCLIが使われる。
- PerfLens: `.venv/bin/python -m pytest -q` → `149 passed`。
- Windows exe / Inno Setup installer / 実ゲーム計測: 未検証。
- 実ゲームのPresentMon CSV: この環境には未提供。

## 再開時の最初の確認

```bash
cd /home/parumezatizu/Desktop/codex/PerfLens
git status --short
sed -n '1,260p' PROJECT_STATUS.md
sed -n '1,220p' AGENTS.md
```

その後、上記の「次に行う順番」の1から再開する。チャットの記憶ではなく、このファイルと
`README.md`、`ARCHITECTURE.md`、`ROADMAP.md`、`DECISIONS.md`、Git履歴を正本とする。
