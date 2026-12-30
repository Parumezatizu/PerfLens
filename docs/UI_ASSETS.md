# PerfLens UI Assets

## 方針

装飾は解析内容より目立たせず、データ、状態、操作の理解を補助するものに限定する。
絵文字、キャラクター、人物、マスコット、顔、動物、およびそれらを想起させる
シルエットは使用しない。ロゴや背景にも例外を設けない。

画像がなくても成立するUIを基準とし、まず色面、1 pxの境界線、余白、タイポグラフィ、
実データから描くグラフで構成する。生成画像は情報を表すグラフの代用品にしない。

## 生成画像の候補

採用候補は、意味を持たない抽象的な背景またはテクスチャだけとする。

- 細いフレームタイム波形を思わせる非周期的ライン。
- 奥行きを抑えた技術グリッド、ドットマトリクス、等高線。
- 低彩度のスペクトログラム風グラデーション。
- ノイズの少ない微細な粒状テクスチャ。

用途は起動画面、空状態、結果ヘッダーの限定領域とし、計測中ページには読み込まない。
文字や指標の背後では使わず、必要なら単色面を挟む。ブランドロゴ、操作アイコン、
診断チャートは生成画像にせず、再現可能なベクターまたはコード描画とする。

## 生成・採用条件

- 禁止プロンプト: 人物、身体、顔、目、動物、ロボット、アバター、マスコット、
  キャラクター、ゲーム固有IP、既存企業ロゴ、文字、透かし、UIスクリーンショット。
- 推奨原稿: 2048×1024 pxまたは2048×2048 px、sRGB PNG。配布時は表示寸法ごとに
  1x/2xへ縮小し、不要なメタデータを除く。
- 透明度: 通常4–8%、最大12%。テキスト領域とのコントラスト基準を満たさない場合は
  さらに下げるか不採用とする。
- 容量: 1アセット250 KB以下、初期表示で読む装飾画像の合計500 KB以下を目安にする。
- 計測中: 新規デコード、リサイズ、合成、アニメーション、周期更新を禁止する。
- 高コントラスト設定または軽量表示では、装飾を完全に無効化できる構成にする。

## 過去のデザイン候補（原本は Git タグ v0.3.0 に保存）

`assets/ui/perflens-telemetry-background-v1.png` は、UI設計の検討用に生成した
抽象テレメトリ背景です。人物、顔、動物、マスコット、ロゴ、判読可能な文字は含めず、
目視確認済みです。未採用のため作業ツリーから削除し、実行時アセットおよび配布物には含めません。
1672×941 RGB PNG、約1.3 MiBで、上記の250 KB目安を超えるため、採用前に縮小・圧縮と
アクセシビリティ確認が必要です。

| 項目 | 記録 |
| --- | --- |
| ファイル | `assets/ui/perflens-telemetry-background-v1.png` |
| 用途 | 結果ヘッダーまたは起動画面の背景候補。計測中は不使用 |
| 作成日 | 2026-09-08 |
| 生成方法 | built-in imagegen（新規生成、入力素材なし） |
| SHA-256 | `4570a93fd82a4d64ffa44fe3231fd43939a2b9018dc4d0b85e9632b7b8886a49` |
| 確認 | Codex。キャラクター・文字・透かし・外部素材なしを確認 |
| 権利状態 | 配布前に生成サービスの利用条件と商用再配布条件を確認するまで未確定 |

生成プロンプト（記録用）:

```text
Use case: productivity-visual
Asset type: PerfLens desktop performance-analysis UI decoration, background texture
Primary request: a restrained abstract telemetry background for a PC performance analysis tool
Scene/backdrop: deep charcoal desktop interface background with a subtle technical grid
Subject: nonliteral frame-time waveform traces, fine graph-paper grid, sparse small data ticks without readable text
Style/medium: flat 2D digital texture, crisp but low-contrast, professional software instrumentation aesthetic
Composition/framing: wide 16:9 composition, ample empty dark space for UI panels and labels, no focal object
Lighting/mood: calm, precise, analytical, low visual noise
Color palette: charcoal and graphite base, muted cyan traces, restrained amber warning accents
Materials/textures: very subtle screen grain and vector-like linework, suitable as a semi-transparent overlay
Text (verbatim): ""
Constraints: no characters, no people, no faces, no mascots, no animals, no logos, no brand marks, no readable text, no watermark; keep contrast low enough that foreground UI remains accessible
```

## 権利と記録

生成物ごとに、ファイル名、用途、作成日、生成サービス/モデルと版、完全なプロンプト、
入力素材の有無、利用規約またはライセンスURL、商用利用・再配布可否、編集内容、
SHA-256、確認者をアセット台帳へ記録する。外部入力素材は出所とライセンス証跡も残す。
権利条件が確認できない生成物、第三者IPに似た生成物、透かしや判読可能な文字を含む
生成物は配布しない。リリース時は必要に応じて`THIRD_PARTY.txt`とSBOMへ反映する。

UIコード変更はまだ行わず、上記画像はデザイン候補としてのみ保持する。
