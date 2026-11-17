# QMLチャート方式の比較と採用判断

## 候補とライセンス適合性（Qt 公式文書で確認済み）

| 方式 | ライセンス | 判定 |
|---|---|---|
| Qt Graphs | GPLv3 のみ（LGPL 非対応） | ❌ 除外（MIT プロジェクトと両立不可） |
| Qt Charts | GPLv3 のみ（LGPL 非対応） | ❌ 除外（同上） |
| Qt Quick Shapes | QtQuick の一部 → LGPL 選択可 | ✅ 候補 |
| QML Canvas | QtQuick の一部 → LGPL 選択可 | ✅ 候補 |
| 自作 QQuickPaintedItem | 自作コード（MIT）＋ QtQuick（LGPL） | ✅ 候補 |
| PyQtGraph + NumPy | MIT（本体）＋ BSD（NumPy） | ✅ 候補（ただし QWidget 系・QML 非ネイティブ） |

出典: https://doc.qt.io/qt-6/licensing.html
（"Modules available under GNU General Public License v3" 一覧に
Qt Graphs / Qt Charts が明記。PyQtGraph は MIT。）

## 測定条件

- 実機: Windows 11 + PySide6 6.10.1 + Python 3.12（開発 venv）
- データ: 決定的な疑似フレームタイム（約 8ms 基線＋スパイク〜500ms）
- 件数: 5,000 / 20,000 / 100,000 点 → min/max バケットで 2,000 点以下に間引き
- `decimate_ms`: 間引き計算（Python）の中央値
- `update_ms`: 描画アイテムへのデータ反映コスト（パン／ズーム相当）
- `render_ms_p50`: offscreen での 1 フレーム描画の中央値
  （※ソフトウェアラスタライズのため GPU 性能の代理指標であり、
  実 GPU での数値ではない。描画の成否確認が主目的）
- `nonbg_ratio`: 保存 PNG の非背景ピクセル率（何も描かれていない失敗の検出用）

## 測定結果（Windows 実機・offscreen ソフトウェアラスタライズ）

| 方式 | decimate 5k/20k/100k | update（注1） | render p50 5k/20k/100k | 描画の正しさ |
|---|---|---|---|---|
| Qt Quick Shapes | 1.5 / 4.3 / 19.3 ms | 3.2 / 3.2 / 17.1 ms | 9.4 / 9.8 / 14.8 ms | ○（スパイク全域に表示） |
| QML Canvas | 同左 | setup混入のため参考外 | 8.7 / 8.7 / 8.7 ms | ×（無描画。原因未特定） |
| 自作 QQuickPaintedItem | 同左 | 0.2 / 0.1 / 0.05 ms | 9.8 / 10.5 / 19〜32 ms | ○（スパイク全域に表示） |
| PyQtGraph | 1.5 / 4.2 / 26.3 ms | 約5〜6 ms（再描画） | 10.8 / 10.9 / 11〜20 ms | ○（スパイク全域に表示） |

- 注1: `update` は方式ごとに計測内容が異なる（Shapes=JS配列構築、
  Painted=setData 1回、PyQtGraph=プロット再構築、Canvas=初回セットアップ混入）。
  パン時の支配項は decimate＋render。
- ズーム時（表示窓10k点→間引き）：slice 6.2ms＋decimate 1.0ms＝約7ms
  （実機・Python実測）。60fpsのパン操作に収まる。
- 初回全域間引き（100k点→2000点）：約40〜50ms（一度きり）。
- render は offscreen ソフトウェア描画の値であり、実 GPU 性能ではない。
  方式間の相対比較と「描かれること」の確認にのみ使う。

## 評価（7 観点）

1. ライセンス適合性: Shapes/Canvas/PaintedItem は LGPL のみで適合。
   PyQtGraph は MIT だが下記により不採用。
   Qt Graphs / Qt Charts は GPLv3 のため除外確定（再掲）。
2. 大規模データ描画性能: いずれも間引き後2000点で同程度。
   ボトルネックは Python 側の間引き（100k点で約20〜50ms・初回のみ）。
3. スタッターピーク保持: min/max バケット間引き＋赤マーカーで全方式が保持
   （PNG ピクセル検証済み。Canvas は無描画のため未検証）。
4. パン・ズーム応答性: Painted が最速の更新経路（setData 0.05ms）。
   Shapes は JS 配列構築が 100k 点で 17ms かかり 60fps を割る恐れ。
5. QML との統合性: Shapes/Canvas/Painted は QML ネイティブ。
   PyQtGraph は QWidget のため QML シーンに載らず別ウィンドウになる。
6. CPU・GPU負荷: 方式間で大差なし（offscreen 計測の範囲）。
   実機GPUでの確認は残課題。
7. 保守性: Painted は約100行の自前コードで挙動を完全制御。
   Shapes は Qt6QuickShapes プラグインの解決に ctypes プリロードが必要
   （Python バインディングが存在しない）という脆弱性あり。
   Canvas は headless で無描画になる未解決事項あり。

## 採用判断

**自作 QQuickPaintedItem を採用する。**
理由：LGPL適合、実測で最速の更新経路、描画の正しさを検証済み、
プラグイン解決の脆弱性なし、パン／ズーム／範囲選択を一か所で実装できる、
依存追加なし。Canvas は対話環境での再検証が取れるまで代替候補として保持
（QML のみで完結するため、将来の差し替えは容易）。Shapes は
Qt6QuickShapes の解決に ctypes ハックが必要なため不採用。
PyQtGraph は QML シーンに載らないため不採用（オフライン解析用には適する）。

## 検証の限界（正直な記録）

- offscreen 計測は GPU 性能を表さない。実機の対話デスクトップでの
  体感確認は別途必要であり、未実施のまま採用とはしない。
- SSH 非対話セッションでは QML プラグインの解決に注意点が見つかった：
  対応する Python バインディングを先に import しないと、エンジンが
  プラグインの依存 DLL を解決できず QML ロードが失敗する
  （`LOAD_WITH_ALTERED_SEARCH_PATH` が PySide6 ディレクトリを
  カバーしないためと推定）。Qt6QuickShapes.dll には Python バインディングが
  存在しないため、Shapes の利用には ctypes プリロードが必要になる。
  実アプリでは使用する Qt モジュールをエンジン生成前に import すること。
- Tk 同梱ランタイム由来の QML ディスクキャッシュ破損で同様の失敗を
  観測した（`QML_DISABLE_DISK_CACHE=1` で回避して検証）。
  実アプリではキャッシュ有効が既定。化けた場合はキャッシュ削除で復旧。
