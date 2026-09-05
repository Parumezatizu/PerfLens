# PerfLens Project Status

このファイルはチャット履歴に依存せず、別セッションから作業を再開するための
プロジェクト引き継ぎ記録です。作業の区切り、方針の確定、重大な変更のたびに更新します。

## 2026-09-05 現在の目標

PerfLensを、ユーザーが別途PresentMonやCSVを用意せずに、Windows上でゲームを選択し、
好みの時間だけ計測し、停止後に解析まで完了できるPCゲーム性能解析ツールにする。

PresentMon CSV解析基盤の再設計は実装済みで、実測CSVの受け入れ検証が残っています。対象は次のとおりです。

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

更新後の環境ではGPT-6 Astra mediumの実装役Arendt、独立評価役Wegenerを使用。
利用制限後、ユーザーから消費抑制とモデル変更の裁量を受領。仕上げの独立レビューには
GPT-5.6 Luna mediumを使用。以後もタスクに応じてモデルを選び、重複調査を避ける。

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
- CSV再設計を実装済み。計画は`CSV_REDESIGN_PLAN.md`、契約は`docs/CSV_ANALYSIS.md`。
  行単位の読込、品質情報、指標の意味と単位の明示、数値境界と診断の改善を実装。

## 次に行う順番

1. ユーザーのWindows実測CSVを入手し、`tests/test_real_capture.py`の受け入れ試験を実行する。
2. 実測データの指標・時刻・swapchain構成を確認し、推定の意味と限界を評価する。
3. WindowsのGUI→計測停止→解析表示、完成installerのクリーン環境試験を実施する。
4. 配布前の署名・DLL依存・SBOM確認を完了する。
全体調査と既存の回帰テストを無条件にやり直さず、未検証事項を進める。

## 今回の実装方針

- 開始／終了付近と有効な長時間フレームは自動除外しない。
- 無効フレームをスキップし理由・件数を記録。CSV構造破損やPID混在は失敗とする。
- 既存API・JSONキーを保ち、品質情報を追加する。
- 複数swap chainは明示的に混在集計とし、部品診断は不明・低確信度にする。
- 外部の実測CSVを`PERFLENS_REAL_CSV`で指定する受け入れ試験を用意する。

## 直近の検証記録

- Codex CLI: `0.153.2` から `0.153.4` へ更新済み。新しいCodexセッションを開始すると
  更新後のCLIが使われる。
- PerfLens: `.venv/bin/python -m pytest -q` → `196 passed, 1 skipped`（実測未提供）。
- `compileall`、Windowsパッケージ定義の静的検証、diff whitespace検証は成功。
- 合成FrameSample生成→統計→診断→AI: 10万件1.43秒、100万件14.31秒。
  Linuxの同一プロセス累積peak RSSは61.8 / 434.6 MiB。CSV読込・ディスク保存を含まない。
  全工程が定数メモリになったわけではなく、100万件では数百MiBを使用する。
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
