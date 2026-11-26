# PerfLens UI Design

## 現行UI（B: コマンドパレット）

`perflens gui` の既定画面は Qt Quick の B シェル（`qml/PerfLens.qml`）で、
コマンドパレット型の選択、暗転する計測画面、1枚のレポート、設定タブで
構成する。PySide6 が無い環境では従来どおり Tk にフォールバックする。

- 選択: `qml/BSelect.qml`
- 計測: `qml/BMeasure.qml`
- 結果: `qml/BResults.qml`
- 設定: `qml/BSettings.qml`
- 共通部品: `qml/BButton.qml`, `BKeys.qml`, `BSegment.qml`, `BSwitch.qml`
- 色・文言・設定値: `src/perflens/qml_settings.py`（`SettingsBridge`）

タブは「計測 / 設定」の2つ。計測中（starting / capturing / stopping）は
タブを隠し、停止ボタンだけを残す。旧pocketシェル、Tk、DPG は
`archive/legacy-ui/` に退避した（Tk/DPG の実体は PySide6 同梱までの
フォールバックとして `src/perflens` に残している）。

## トークン

色は `SettingsBridge.colors` が生成する。既定は **ダークブルー + 橙**。

| 名前 | 既定 |
|---|---|
| bg | `#0E1626` |
| surface | `#162033` |
| border | `#26334A` |
| text | `#EDF1F7` |
| sub | `#93A0B5` |
| accent | `#C2410C`（橙） |
| accentSoft | accent 12% + surface |
| accentText | ダーク時は accent 60% + 白 |
| ok / warn / error | `#1B7A3E` / `#B45309` / `#C42B1C` |
| measureBg / measureText / measureSub | `#0B0D10` / `#F2F4F7` / `#9AA3AB` |

背景プリセット: 紙 / 白 / 暖 / 寒 / 黒 / ダークブルー。
アクセント: 青緑 / 青 / 藍 / 紫 / 橙 / 桃。
ライト背景では accent をそのまま文字色に、ダーク背景では白寄りに補正する。
淡色（選択行・チップ）は accent と surface の混合でライト/ダークに追従する。

書体は Yu Gothic UI（Windows）→ Noto Sans JP。サイズは 12 / 14 / 20 / 32、
計測中の時計は 88。数字は等幅数字を優先する。余白は 8px 基準で
8 / 16 / 24 / 32 / 48、画面外周は 48。角丸はカード 12・ボタン 8・
キーキャップ 3。影は使わない。モーションは 150ms ease-out をスイッチの
つまみと色にだけ使い、計測画面では使わない。

## 画面

### 選択（B1）
中央 640px のパネル。検索、候補リスト、フッター（キー操作のヒントと
「計測を開始」）。候補は自動選択し、Enter 相当の開始ボタンは選択が
あるときだけ有効。パネル下に開始/停止ホットキー、既定値、CSV・サンプル・
設定への入口を置く。

### 計測（B2）
背景 `#0B0D10`。対象名、経過時間（88px）、記録中の注記、停止ボタン1つ。
タブは出さない。前後5秒を除外する設定が有効なときは
「最初と最後の5秒は計測対象外です」と表示する。

### 結果（B3)
1枚のレポート。判定（20px）と確信度チップ、平均FPS / 1% Low /
95%フレーム時間、フレーム時間チャート（スパイク付き）、
「環境チェック」（メモリ・ディスク・HDD・電源・温度・クロック・
バックグラウンドを重大度順に複数カード表示）、「履歴に保存」、
「もう一度計測」、AI用プロンプト、セッションノート。環境チェックは
セッション計測のみ（CSV/サンプルでは非表示）。ゲームの場所が取得
できない場合は保存先ドライブで代替し、その旨を参考カードに明記。
保存は CSV 由来の Run のときだけ有効。

### 設定（B4）
- 一般: 言語（日本語 / English）
- 配色: アクセントカラー、背景
- 計測: プリセット（標準 / 互換 / WPR診断）、フレーム生成（不明 / あり / なし）、
  前後5秒を除外（既定ON。生CSVは保持し、解析対象だけを前後5秒短縮）
- 操作: 停止ホットキー（Ctrl+Shift+F12、有効スイッチ）、計測開始ホットキー
  （その場でキーを押して変更、Escで取消、Ctrl/Alt/Win必須、停止キーとの
  重複は拒否）、計測後に結果を自動で開く
- データ: 保存先 `%LOCALAPPDATA%\PerfLens\sessions`、バージョン、既定に戻す

## 設定の永続化

`perflens.settings.Preferences` が言語・配色・プリセット・フレーム生成・
開始ホットキー・開始/停止の有効フラグ・自動オープンを保持する。保存先は
Windows が `%LOCALAPPDATA%\PerfLens\settings.json`、Linux が
`$XDG_CONFIG_HOME/PerfLens/settings.json`。壊れたファイルや不明キーは
既定値にフォールバックし、保存は一時ファイル + `os.replace` で行う。

`perflens.qml_settings.SettingsBridge` が QML へ `colors` / `strings` と
各設定値を公開する。変更は即時に保存され、`changed` / `colorsChanged` /
`stringsChanged` / `startHotkeyChanged` を発火する。

## ホットキー

- 開始: `StartHotkeyBridge` がアイドル中に登録。選択中のゲームがあれば
  計測を開始し、無ければウィンドウを復帰させる。設定変更で再登録する。
- 停止: `CaptureBridge` が計測中だけ登録する。設定で無効化できる。
- 登録は `perflens.hotkeys.WindowsHotkeyListener` が専用メッセージスレッドで
  行い、コールバックは Qt のキュー経由で GUI スレッドへ渡す。
- 修飾キーは Ctrl / Alt / Win のいずれかを必須とし、F1–F24・英数字・
  Space/Tab/Insert/Delete/Home/End/PageUp/PageDown/矢印を扱う。

## 旧UI

`archive/legacy-ui/` を参照。

- `qml/`: 旧pocketシェルとその部品（実行時には読み込まない）
- `tests/`: 旧pocket向けの視覚テスト
- `tk-dpg/`: Tk / Dear PyGui のスナップショット。本体は PySide6 同梱までの
  フォールバックとして残す。

## 未確認

- Windows 実機での Yu Gothic UI 表示と、対話セッションでの開始ホットキー登録。
- PySide6 同梱・インストーラ（未着手）。
