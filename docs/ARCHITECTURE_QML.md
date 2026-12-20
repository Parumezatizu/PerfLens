# PerfLens QML移行計画（初版）

対象ブランチ: `feature/qml-ui`（worktree `../PerfLens-qml`）。

> 2026-11-24 追記: ADR-046 により、pocket（Qt Quick）がソース実行時の暫定既定に
> なった。以下の「既定は変えない」はこの計画の初版時点の前提で、現在は
> `perflens gui` の既定が pocket、PySide6不在時はTkへフォールバックする。
> 配布版もpocket（PySide6 6.10.3同梱）で起動する。

## Phase 0 調査結果（事実と仮説の区別）

### 事実（コード・一次情報で確認済み）
- UIは `src/perflens/gui.py`（Tkinter, 約4600行）に集中。表示と進行管理が
  同居しているが、計測・解析の実体は分離済み：
  `SessionOrchestrator`（計測）、`ReanalysisService`（履歴再解析）、
  `analyze_capture_file_with_data`（CSV解析）、`DeterministicComparisonEngine`
  （比較）、`build_run_export`（Raw-free出力）、`ai_export`（AI文）、
  `events.py`（停止区間・通常プレイ性能）。
- QMLへ渡す表示用モデルは既にUI非依存で存在する：
  `visualization.py`（`SessionBrowserItem`, `FrameTimeView`,
  `ComparisonView`）、`presentation.py`（`AnalysisPresentation`）、
  `events.py` の JSON 化関数。QML 側はこれらを薄く包むだけでよい。
- 起動方式：`perflens gui [--toolkit {tk,dpg}]`（`cli.py`）。QML は
  `--toolkit qml` として追加し、既定は変えない。
- 配布方式：PyInstaller spec + Inno Setup + `validate_windows_package.py` +
  CycloneDX SBOM + `licenses/*` 原文。QML も同じ枠組みに載せる。
- テスト：pytest 700件超。Qt を要しない純粋ロジックは Linux CI で回せる。
- PySide6 6.10.1 を Windows 実機に導入済み（Qt 6.10.1）。`QtGraphs` /
  `QtCharts` / `QtQuick` の各モジュールは wheel に含まれる。
- Dear PyGui 版は `dpg_*` で進行中（本計画と競合しない。QML が既定に
  なった時点で Tk と DPG の両方を削除する）。

### ライセンス調査結果（Qt 公式文書で確認）
- PySide6 本体・Qt 基盤（Core/Gui/Quick/QML等）は **LGPLv3 選択可**。
  これは MIT プロジェクトと両立する（動的リンク相当の配布＋義務履行が条件）。
- **Qt Graphs と Qt Charts は GPLv3 のみ（LGPL 非対応）。**
  使えばアプリ全体が GPL になるため、PerfLens では使用禁止。
  指令書の「Qt Graphs を初期候補」は、この法的根拠により却下する。
- グラフ描画は `QQuickPaintedItem`（QPainter、LGPL 対象）による自前実装と
  する。パン／ズーム／範囲選択を自前で持つ分、依存が減り検証も閉じる。
- LGPL 遵守の配布チェックリスト（条文同梱・再リンク手順等）は別途作成し、
  リリース前に人間が承認する（現時点で配布可とはしない）。

### 仮説（検証が必要）
- QQuickPaintedItem＋間引きで 10 万点級も 60fps 操作できること。
  → Phase 2 で実測し、ダメなら描画方式を見直す（未完成扱いにしない）。
- offscreen プラットフォームでの QML ロード試験が Linux CI で動くこと。
  → スキャフォルド時に確認し、動かなければ Windows 実機試験に限定する。

## Phase 1 アーキテクチャ設計

### 責務分離
- `core`（既存・無変更）：計測・解析・履歴・比較・ export・AI文・回答。
- `qml_bridge.py`（新規・薄い層）：core の結果を Qt が扱える形に載せるだけ。
  判定・計算ロジックをここに書かない。既存の view-model モジュール
  （`visualization.py` 等）をそのまま使う。
- `qml/*.qml`（新規）：見た目と画面遷移のみ。数値の丸めや条件分岐の
  ようなロジックは Python 側に置き、QML は表示に専念する。

### Python <-> QML 連携
- 画面状態・選択・設定：`QObject` + `pyqtProperty`/`pyqtSignal`
  （双方向バインディング）。
- 一覧（ゲーム候補・履歴・比較表）：`QAbstractListModel` サブクラス
  （role ベース。QML の Repeater/TableView と直結）。
- グラフ点列：Python 側で LOD 間引き済みの `list[float]` を
  `pyqtProperty(list)` で渡し、QML の paint item が描く。
  間引きは `qml_lod.py`（純粋関数・単体テスト対象）に集約し、
  スタッターのピークを消さない min/max バケット方式とする。
- イベント（計測完了・質問回答・エラー）：Qt signal のみ。
  ワーカースレッドから QML を直接触らない。

### スレッド設計
- 計測・再解析・export は既存どおりワーカースレッドで実行し、
  完了だけを signal で GUI スレッドへ返す（Tk 版と同一パターン）。
- 停止・キャンセルは既存の orchestrator 経路を使う（新設しない）。

### グラフ描画方式（決定）
- `QQuickPaintedItem` + QPainter（アンチエイリアス）。理由：
  (1) GPL モジュールを避けられる唯一の現実策、
  (2) 依存ゼロで挙動を完全に制御できる、
  (3) 間引きと連動した LOD が組みやすい。
- 操作：ドラッグでパン、ホイールでズーム、範囲選択は後続フェーズ。
- 描画負荷が計測に影響しないよう、計測中は結果画面を作らず、
  グラフ更新は結果確定後のみ行う（既存方針を踏襲）。

### コンポーネント再利用
- `PerfCard`（大数字カード）、`SectionCard`（折りたたみ根拠欄）、
  `QuestionDialog`（イベント質問モーダル）、`GameRow`（ゲーム行）を
  共通化。色・余白・角丸・150〜250ms アニメーションはテーマ単一管理し、
  `animationsEnabled` フラグ＋環境変数で無効化できるようにする。

### エラー処理
- 例外は Python 側で日本語メッセージ化して signal で渡す。
  QML 側で例外を握りつぶさない。計測中の失敗は既存の復旧経路に従う。

### テスト可能性
- `qml_lod.py`、view-model 整形、bridge のデータ変換は純粋関数／
  `QCoreApplication` 不要範囲で単体テストする。
- QML ロード試験は offscreen で試し、無理なら Windows 実機に限定して
  STATE に記録する（検証済みと偽らない）。

## Phase 2 UI基盤（最初の到達目標）

「QML 版を起動し、実際の解析結果を読み込み、フレームタイムグラフを
滑らかに操作できる状態」。ダミーデータ先行可だが、到達判定は実データ。

1. `qml_app.py` エントリ＋`qml/main.qml`（空の画面遷移つき）。
2. ブリッジ：CSV→解析→`FrameTimeView`→点列モデルの一本道。
3. グラフ画面：パン／ズーム付き折れ線＋スタッター点。実データで
   操作感を確認する（主観＋簡易FPS計測）。
4. LOD 間引きの単体テストと実測メモ（`ops/` に記録）。

## Phase 3 以降（概要・詳細は実装時に展開）

- 計測フロー接続（候補一覧→設定→開始→停止→結果）。
- イベント質問・通常プレイ性能・FG 表示の移植（`events.py` 再利用）。
- 履歴・比較・CSV・設定・ヘルプ画面。
- パッケージング（spec collect、System32 VC 固定、GPL モジュール混入検査、
  SBOM、validator、iss、LICENSES）、既定切替、Tk/DPG 削除、MANUAL 改訂。

## 配布・ライセンスの扱い（未解決・人間判断待ち）

- LGPL 遵守チェックリストの作成と承認（再リンク手順・条文同梱等）。
- PySide6 の GPL モジュール（Graphs/Charts/DataVisualization 等）を
  誤って同梱しない検査（spec + validator + CI grep）。
- 署名・クリーン環境検証は既存ゲートに統合（別途承認済み事項）。
