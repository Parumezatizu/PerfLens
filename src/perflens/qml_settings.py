"""Qt Quick bridge for persisted preferences, palette and UI strings.

The QML settings screen and the new B layout read colours and labels from
this object.  Every setter validates, persists, and emits ``changed`` (plus
``colorsChanged`` / ``stringsChanged`` when relevant).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from . import __version__
from .edition import edition_label
from .hotkeys import HotkeyError, parse_hotkey
from .settings import (
    ACCENTS,
    BACKGROUNDS,
    FRAME_GENERATIONS,
    Preferences,
    available_presets,
    load_preferences,
    save_preferences,
)

STRINGS: dict[str, dict[str, str]] = {
    "ja": {
        "tab.measure": "計測",
        "tab.settings": "設定",
        "nav.screens": "画面",
        "search.placeholder": "ゲームを検索",
        "search.aria": "ゲームを検索",
        "panel.keys": "↑↓ で移動 · Enter で開始",
        "start.cta": "計測を開始",
        "hint.start": "開始",
        "hint.stop": " · 停止 Ctrl + Shift + F12",
        "defaults": "既定: 標準 · フレーム生成 不明",
        "link.csv": "CSVを開く…",
        "link.sample": "サンプルで試す",
        "link.settings": "設定",
        "measure.note": "フレーム時間を記録しています",
        "measure.stop": "停止して解析する",
        "measure.hint": "Ctrl + Shift + F12 でも停止できます",
        "result.verdict": "GPU側の負荷が高い可能性",
        "result.meta": "ELDEN RING · 60.0秒 · 3,584フレーム · 軽量設定",
        "chip.confidence": "確信度 中",
        "metric.avg": "平均FPS",
        "metric.low": "1% Low",
        "metric.p95": "95%フレーム時間",
        "chart.title": "フレーム時間",
        "chart.frames": "フレーム",
        "chart.stutter": "スタッター候補",
        "chart.max": "最大 121.7 ms",
        "chart.aria": "ホイールで拡大、ダブルクリックで全体表示。",
        "axis.0": "0.0秒",
        "axis.30": "30.0秒",
        "axis.60": "60.0秒",
        "save": "履歴に保存する",
        "ai.copy": "AI用プロンプトをコピー",
        "ai.note": "結果をそのままAIに貼り付けて、より詳しい分析を依頼できます。",
        "ai.copied": "コピーしました",
        "ai.failed": "コピーできませんでした",
        "details.summary": "根拠・注意点・次に試すこと",
        "details.next": "次に試すこと",
        "details.evidence": "根拠",
        "details.caveats": "注意点",
        "next.1": "グラフィック設定を1段階下げて、同じ場所をもう一度計測する",
        "next.2": "バックグラウンドのブラウザや更新を閉じてから再計測する",
        "next.3": "この結果を保存し、次の計測と履歴で比較する",
        "evidence.1": "平均FPS 87.3 に対して 1% Low 61.8 と差が大きい",
        "evidence.2": "95%フレーム時間 18.4ms に対し、最大 121.7ms の突出が3回",
        "evidence.3": "突出のタイミングで GPU Busy が 92% まで上昇",
        "caveat.1": "スタッター候補は突出の検出であり、原因の確定ではありません",
        "caveat.2": "シーンや負荷により結果は変わります。比較は同条件で行ってください",
        "settings.title": "設定",
        "settings.sub": "変更は自動で保存されます。",
        "group.general": "一般",
        "settings.language": "言語",
        "settings.languageDesc": "表示に使う言語を選びます。",
        "group.color": "配色",
        "settings.accent": "アクセントカラー",
        "settings.accentDesc": "ボタン・選択状態・チャートに使われます。",
        "accent.teal": "青緑",
        "accent.blue": "青",
        "accent.indigo": "藍",
        "accent.purple": "紫",
        "accent.red": "赤",
        "accent.orange": "橙",
        "accent.rose": "桃",
        "settings.bg": "背景",
        "settings.bgDesc": "明るい紙面からダークテーマまで選べます。",
        "bg.paper": "紙",
        "bg.white": "白",
        "bg.warm": "暖",
        "bg.cool": "寒",
        "bg.black": "黒",
        "bg.blue": "ダークブルー",
        "group.measure": "計測",
        "settings.preset": "計測プリセット",
        "settings.presetDesc": "計測方法と追加解析の組み合わせです。",
        "preset.standard": "軽量（PresentMon）",
        "preset.compat": "旧環境（簡易メトリクス）",
        "preset.wpr": "WPR診断（ETW/ETL）",
        "presetDesc.standard": "PresentMonのみ。フレーム時間・FPS・CPU/GPU負荷を記録します。ETW/ETLは保存せず追加負荷は最小。原因分類はできません。",
        "presetDesc.compatibility": "古い環境向け。v2非対応のPresentMonでも動く簡易メトリクスのみ。CPU/GPU負荷や原因分類は取得できません。",
        "presetDesc.stutter_light": "既定。PresentMonに加えてWPRでETW/ETLを保存し、停止後にCPU/ディスク/DPCなどから原因候補を分析します。Windowsのみ・管理者権限が必要。計測中の追加負荷とディスク使用が増え、ETL分類には別途抽出器が必要です。",
        "settings.fg": "フレーム生成",
        "settings.fgDesc": "解析時の補正に使います。",
        "fg.unknown": "不明",
        "fg.present": "あり",
        "fg.absent": "なし",
        "group.actions": "操作",
        "settings.stop": "停止ホットキー",
        "settings.stopDesc": "計測中に停止します。",
        "settings.start": "計測開始ホットキー",
        "settings.startDesc": "ゲーム中でも計測を始められます。",
        "settings.edit": "変更",
        "settings.cancel": "取消",
        "settings.autoOpen": "計測後に結果を自動で開く",
        "settings.autoOpenDesc": "解析が終わったら結果画面へ移動します。",
        "group.data": "データ",
        "settings.storage": "保存先",
        "settings.open": "開く",
        "settings.version": "バージョン",
        "settings.reset": "既定に戻す",
        "hotkey.wait": "キーを押してください…",
        "hotkey.needMod": "Ctrl か Alt を含めてください",
        "hotkey.duplicate": "停止ホットキーと重複しています"
    },
    "en": {
        "tab.measure": "Measure",
        "tab.settings": "Settings",
        "nav.screens": "Screens",
        "search.placeholder": "Search games",
        "search.aria": "Search games",
        "panel.keys": "↑↓ to move · Enter to start",
        "start.cta": "Start measurement",
        "hint.start": "Start",
        "hint.stop": " · Stop Ctrl + Shift + F12",
        "defaults": "Defaults: Standard · Frame generation Unknown",
        "link.csv": "Open CSV…",
        "link.sample": "Try a sample",
        "link.settings": "Settings",
        "measure.note": "Recording frame times",
        "measure.stop": "Stop and analyse",
        "measure.hint": "Press Ctrl + Shift + F12 to stop",
        "result.verdict": "Likely GPU-bound",
        "result.meta": "ELDEN RING · 60.0 s · 3,584 frames · Standard",
        "chip.confidence": "Confidence: Medium",
        "metric.avg": "Average FPS",
        "metric.low": "1% Low",
        "metric.p95": "95th percentile frame time",
        "chart.title": "Frame time",
        "chart.frames": "Frame",
        "chart.stutter": "Stutter candidate",
        "chart.max": "Max 121.7 ms",
        "chart.aria": "Wheel to zoom, double-click to reset.",
        "axis.0": "0.0 s",
        "axis.30": "30.0 s",
        "axis.60": "60.0 s",
        "save": "Save to history",
        "ai.copy": "Copy AI prompt",
        "ai.note": "Paste the result into your AI for a deeper analysis.",
        "ai.copied": "Copied",
        "ai.failed": "Could not copy",
        "details.summary": "Evidence, caveats and next steps",
        "details.next": "Next steps",
        "details.evidence": "Evidence",
        "details.caveats": "Caveats",
        "next.1": "Lower the graphics preset one step and measure the same scene again",
        "next.2": "Close background browsers and updates, then measure again",
        "next.3": "Save this result and compare it with the next run in History",
        "evidence.1": "Average FPS 87.3 against 1% Low 61.8: a wide gap",
        "evidence.2": "95th percentile frame time 18.4 ms with three spikes up to 121.7 ms",
        "evidence.3": "GPU Busy rose to 92% at the spikes",
        "caveat.1": "Stutter candidates are detected spikes, not confirmed causes",
        "caveat.2": "Results vary with scene and load. Compare under the same conditions",
        "settings.title": "Settings",
        "settings.sub": "Changes are saved automatically.",
        "group.general": "General",
        "settings.language": "Language",
        "settings.languageDesc": "Language used for the interface.",
        "group.color": "Appearance",
        "settings.accent": "Accent colour",
        "settings.accentDesc": "Used for buttons, selected states and charts.",
        "accent.teal": "Teal",
        "accent.blue": "Blue",
        "accent.indigo": "Indigo",
        "accent.purple": "Purple",
        "accent.red": "Red",
        "accent.orange": "Orange",
        "accent.rose": "Rose",
        "settings.bg": "Background",
        "settings.bgDesc": "Choose from light paper to dark themes.",
        "bg.paper": "Paper",
        "bg.white": "White",
        "bg.warm": "Warm",
        "bg.cool": "Cool",
        "bg.black": "Black",
        "bg.blue": "Dark blue",
        "group.measure": "Measurement",
        "settings.preset": "Capture preset",
        "settings.presetDesc": "Capture method plus optional extra diagnostics.",
        "preset.standard": "Light (PresentMon)",
        "preset.compat": "Legacy (basic metrics)",
        "preset.wpr": "WPR diagnostics (ETW/ETL)",
        "presetDesc.standard": "PresentMon only: frame times/FPS and CPU/GPU busy. No ETW/ETL; lowest overhead. Cause classification is unavailable.",
        "presetDesc.compatibility": "For old environments: simplified metrics without v2 support. CPU/GPU busy and cause classification are unavailable.",
        "presetDesc.stutter_light": "Default. PresentMon plus WPR ETW/ETL capture, with post-stop cause-candidate analysis for CPU/disk/DPC. Windows only, admin required. Adds capture overhead and disk use; ETL classification needs the separate extractor.",
        "settings.fg": "Frame generation",
        "settings.fgDesc": "Used to adjust the analysis.",
        "fg.unknown": "Unknown",
        "fg.present": "On",
        "fg.absent": "Off",
        "group.actions": "Controls",
        "settings.stop": "Stop hotkey",
        "settings.stopDesc": "Stops an active measurement.",
        "settings.start": "Start hotkey",
        "settings.startDesc": "Start measuring even while in a game.",
        "settings.edit": "Change",
        "settings.cancel": "Cancel",
        "settings.autoOpen": "Open results automatically",
        "settings.autoOpenDesc": "Show results when analysis finishes.",
        "group.data": "Data",
        "settings.storage": "Storage",
        "settings.open": "Open",
        "settings.version": "Version",
        "settings.reset": "Reset to defaults",
        "hotkey.wait": "Press a key…",
        "hotkey.needMod": "Include Ctrl or Alt",
        "hotkey.duplicate": "Already used by the stop hotkey"
    }
}

STRINGS["ja"].update({
    "select.title": "計測するゲームを選択",
    "select.confirm": "計測する対象",
    "select.edit": "計測設定を変更",
    "select.empty": "候補がありません。ゲームを起動して「更新」を押してください。",
    "select.none": "一致する候補がありません。Esc で検索を解除できます。",
    "select.error": "候補を取得できませんでした。「更新」で再試行してください。",
    "select.loading": "候補を検索中…",
    "select.import": "CSVを解析",
    "select.local": "CSVを開くか、この画面にドロップしてください。",
    "select.offline": "ゲームの直接計測はWindowsで利用できます。",
    "select.count": "件の候補",
    "status.done": "解析完了",
    "status.failed": "解析に失敗しました",
    "status.starting": "計測を準備中…",
    "status.stopping": "停止・解析中…",
    "status.saving": "保存中…",
    "results.empty": "まだ結果がありません",
    "results.back": "計測画面に戻る",
    "ai.save": "AI用プロンプトを保存",
    "ai.saved": "プロンプトを保存しました",
    "ai.saveError": "プロンプトを保存できませんでした",
    "chart.empty": "表示範囲にフレームがありません",
    "settings.section.help": "使い方",
    "help.measure": "ゲームを起動して候補を更新します。↑ ↓ で対象を選んで Enter で計測を開始し、同じ場面をしばらくプレイしてから停止します。",
    "help.import": "CSVを計測画面にドロップするか、Ctrl + O で開きます。CSVがない場合は「サンプルで試す」を選べます。",
    "help.chart": "グラフにポインターを合わせると時間とフレーム時間を確認できます。ホイールまたは ＋ － で拡大・縮小、← → で移動、ダブルクリックまたは Esc で全体表示します。",
    "help.history": "履歴でスペースキーを押して比較する2件を選びます。Enter で開き、Esc で比較を閉じます。AI用プロンプトはコピーまたはファイル保存のみで、自動送信されません。",
    "confidence.prefix": "確信度 ",
    "saved": "保存済み",
    "newMeasurement": "もう一度計測",
    "loading": "解析中…",
    "hotkey.startUnavailable": "開始ホットキーを登録できませんでした。ボタンで開始してください。",
    "settings.trimEdges": "前後5秒を除外",
    "settings.trimEdgesDesc": "計測の最初と最後の5秒を解析対象から外します。",
    "settings.backend": "計測方法",
    "settings.backendDesc": "自動は常にPresentMon（最も信頼できる計測方法）を使います。anti-cheat等で失敗する場合は、低信頼なフォールバックのRTSSへ手動で切り替えてください。",
    "backend.auto": "自動",
    "backend.presentmon": "PresentMon",
    "backend.rtss": "RTSS",
    "measure.rtssNote": "RTSS計測（低信頼のフォールバック）: CPU/GPU負荷は取得できません",
    "nav.measure": "計測",
    "measure.recording": "記録中",
    "measure.elapsed": "経過時間",
    "nav.results": "結果",
    "nav.resultsDisabled": "計測結果がまだありません（計測またはCSV解析後に開けます）",
    "nav.unavailable": "現在は開けません",
    "nav.history": "履歴",
    "nav.settings": "設定",
    "nav.backend": "計測方法",
    "status.ready": "待機",
    "status.capturing": "計測中",
    "status.samples": "サンプル",
    "topbar.noTarget": "対象未選択",
    "topbar.fullscreen": "全画面",
    "select.search": "プロセスを検索",
    "select.refresh": "更新",
    "select.name": "表示名",
    "select.exe": "実行ファイル",
    "select.pid": "PID",
    "select.inspector": "選択中",
    "select.noSelection": "ゲームまたはプロセスを選択してください",
    "results.stutters": "スタッター候補",
    "results.countSuffix": "件",
    "results.session": "セッション",
    "results.duration": "計測時間",
    "results.samples": "サンプル数",
    "results.sessionId": "セッションID",
    "results.environment": "環境チェック",
    "results.analysis": "ボトルネック分析",
    "results.actions": "操作",
    "settings.section.display": "表示",
    "settings.section.capture": "計測",
    "settings.section.hotkey": "ホットキー",
    "settings.section.data": "データ",
    "settings.startHotkeyEnabled": "開始ホットキーを有効にする",
    "measure.trimNote": "最初と最後の5秒は計測対象外です",
    "env.title": "環境チェック",
    "env.none": "目立った環境要因は見つかりませんでした。",
    "env.notCollected": "このCSVには環境チェックがありません（ゲーム計測時に収集されます）。",
    "admin.required": "管理者権限で起動してください。PresentMonのETW開始には管理者権限が必要です。",
    "admin.relaunch": "管理者として再起動",
    "admin.error": "計測を完了できませんでした",
    "results.open": "結果を表示",
    "admin.anticheat": "管理者として実行しても失敗する場合、アンチチート機能がETWをブロックしている可能性があります。設定でRTSS（低信頼のフォールバック）に切り替えるとFPS/フレーム時間のみ計測できます。",
    "rtss.unavailable": "RTSSが起動していません。RTSSを起動してOSDを有効にするか、設定でPresentMonに切り替えてください。",
    "rtss.help": "RTSSは無料の外部ツールです（MSI Afterburnerに同梱）。FPS/フレーム時間のみを取得する低信頼のフォールバック計測です。起動してゲーム内OSDを有効にしてください。",
    "rtss.launch": "RTSSを起動",
    "rtss.download": "ダウンロードページ",
    "csv.drop": "CSVをここにドロップして解析",
    "history.title": "保存済みの計測",
    "history.keys": "↑ ↓ で移動  ·  スペースで選択  ·  Enter で開く",
    "history.refresh": "更新",
    "history.compare": "比較",
    "history.open": "開く",
    "history.empty": "保存済みの計測はまだありません。",
    "history.noRaw": "Rawデータなし",
    "history.selected": "選択中",
    "history.metric": "指標",
    "history.countSuffix": "件",
    "history.guideTitle": "2件を選んで比較",
    "history.guide": "一覧で比較する計測を2件選び、「比較」を押します。行をダブルクリックするか「開く」で結果を表示します。",
    "history.baseline": "基準",
    "history.target": "比較",
    "history.close": "比較を閉じる",
    "history.warnings": "比較の注意点",
    "history.incompatible": "条件が一致しないため比較できません",
    "history.compatible": "同じ条件で比較できます",
})
STRINGS["en"].update({
    "select.title": "Choose a game to measure",
    "select.confirm": "Selected target",
    "select.edit": "Change capture settings",
    "select.empty": "No candidates yet. Start a game and select Refresh.",
    "select.none": "No matches. Press Esc to clear the search.",
    "select.error": "Could not list candidates. Select Refresh to try again.",
    "select.loading": "Looking for games…",
    "select.import": "Analyse a CSV",
    "select.local": "Open a CSV file or drop it anywhere on this screen.",
    "select.offline": "Live game capture is available on Windows.",
    "select.count": " candidates",
    "status.done": "Analysis complete",
    "status.failed": "Analysis failed",
    "status.starting": "Preparing capture…",
    "status.stopping": "Stopping and analysing…",
    "status.saving": "Saving…",
    "results.empty": "No results yet",
    "results.back": "Back to Measure",
    "ai.save": "Save AI prompt",
    "ai.saved": "Prompt saved",
    "ai.saveError": "Could not save prompt",
    "chart.empty": "No frames in this range",
    "settings.section.help": "Help",
    "help.measure": "Start a game and refresh the list. Select it with ↑ ↓ and press Enter to start. Play the same scene for a while before stopping.",
    "help.import": "Drop a CSV on Measure or press Ctrl + O there to open a file. Choose Try a sample to explore without a CSV.",
    "help.chart": "Hover to inspect a frame. Zoom with the wheel or + / − and pan with ← →. Double-click or press Esc to reset.",
    "help.history": "In History, select two runs with Space. Enter opens a run and Esc closes a comparison. AI prompts can be copied or saved locally. Nothing is sent automatically.",
    "confidence.prefix": "Confidence: ",
    "saved": "Saved",
    "newMeasurement": "Measure again",
    "loading": "Analysing…",
    "hotkey.startUnavailable": "Start hotkey unavailable. Use the button to start.",
    "settings.trimEdges": "Exclude first/last 5 s",
    "settings.trimEdgesDesc": "Leave the first and last five seconds out of the analysis.",
    "settings.backend": "Capture method",
    "settings.backendDesc": "Auto always uses PresentMon (the most reliable capture method). If anti-cheat blocks ETW, switch to the lower-reliability RTSS fallback manually.",
    "backend.auto": "Auto",
    "backend.presentmon": "PresentMon",
    "backend.rtss": "RTSS",
    "measure.rtssNote": "RTSS mode (lower-reliability fallback): CPU/GPU load is unavailable",
    "nav.measure": "Measure",
    "measure.recording": "RECORDING",
    "measure.elapsed": "ELAPSED",
    "nav.results": "Results",
    "nav.resultsDisabled": "No measurement result yet (measure or analyse a CSV first)",
    "nav.unavailable": "Not available yet",
    "nav.history": "History",
    "nav.settings": "Settings",
    "nav.backend": "Method",
    "status.ready": "Ready",
    "status.capturing": "Capturing",
    "status.samples": "Samples",
    "topbar.noTarget": "No target",
    "topbar.fullscreen": "Full screen",
    "select.search": "Search processes",
    "select.refresh": "Refresh",
    "select.name": "Name",
    "select.exe": "Executable",
    "select.pid": "PID",
    "select.inspector": "Inspector",
    "select.noSelection": "Select a game or process",
    "results.stutters": "Stutters",
    "results.countSuffix": "",
    "results.session": "Session",
    "results.duration": "Duration",
    "results.samples": "Samples",
    "results.sessionId": "Session ID",
    "results.environment": "Environment",
    "results.analysis": "Bottleneck analysis",
    "results.actions": "Actions",
    "settings.section.display": "Display",
    "settings.section.capture": "Capture",
    "settings.section.hotkey": "Hotkeys",
    "settings.section.data": "Data",
    "settings.startHotkeyEnabled": "Enable the start hotkey",
    "measure.trimNote": "First and last 5 s are excluded",
    "env.title": "Environment check",
    "env.none": "No notable environment issues were found.",
    "env.notCollected": "This CSV has no environment check (collected during a game capture).",
    "admin.required": "Run PerfLens as administrator; PresentMon needs elevation to start its ETW session.",
    "admin.relaunch": "Restart as administrator",
    "admin.error": "The capture could not be completed",
    "results.open": "Show results",
    "admin.anticheat": "If it still fails elevated, anti-cheat (e.g. EA Anti-Cheat) may be blocking ETW. Switch to RTSS (a lower-reliability fallback) in settings to measure frame times only.",
    "rtss.unavailable": "RTSS is not running. Start RTSS with OSD enabled, or switch back to PresentMon in settings.",
    "rtss.help": "RTSS is a free external tool (bundled with MSI Afterburner). It is a lower-reliability fallback that reads FPS/frame times only; start it with the in-game OSD.",
    "rtss.launch": "Start RTSS",
    "rtss.download": "Download page",
    "csv.drop": "Drop a CSV here to analyse it",
    "history.title": "Saved runs",
    "history.keys": "↑ ↓ to move  ·  Space to select  ·  Enter to open",
    "history.refresh": "Refresh",
    "history.compare": "Compare",
    "history.open": "Open",
    "history.empty": "No saved runs yet.",
    "history.noRaw": "No raw data",
    "history.selected": "Selected",
    "history.metric": "Metric",
    "history.countSuffix": "",
    "history.guideTitle": "Select two runs to compare",
    "history.guide": "Choose two runs in the list and press Compare. Double-click a row or press Open to show its results.",
    "history.baseline": "Baseline",
    "history.target": "Target",
    "history.close": "Close comparison",
    "history.warnings": "Comparison warnings",
    "history.incompatible": "The conditions do not match, so the runs cannot be compared.",
    "history.compatible": "These runs can be compared under the same conditions.",
})

ACCENT_COLORS: dict[str, tuple[str, str]] = {
    "red": ("#DC2626", "#B91C1C"),
    "teal": ("#0E7C86", "#0B6A72"),
    "blue": ("#2563EB", "#1D4ED8"),
    "indigo": ("#4F46E5", "#4338CA"),
    "purple": ("#7C3AED", "#6D28D9"),
    "orange": ("#C2410C", "#9A3412"),
    "rose": ("#DB2777", "#BE185D"),
}

BACKGROUND_COLORS: dict[str, dict[str, str]] = {
    "paper": {"bg": "#F6F7F9", "surface": "#FFFFFF", "border": "#E3E6EA", "text": "#15181C", "sub": "#6B7280", "hover": "#F1F3F5"},
    "white": {"bg": "#FFFFFF", "surface": "#FFFFFF", "border": "#E6E8EB", "text": "#15181C", "sub": "#6B7280", "hover": "#F5F6F8"},
    "warm": {"bg": "#F7F2E9", "surface": "#FFFDF8", "border": "#E9DFD2", "text": "#15181C", "sub": "#6B7280", "hover": "#F3ECE1"},
    "cool": {"bg": "#EDF3F8", "surface": "#FFFFFF", "border": "#DCE5EC", "text": "#15181C", "sub": "#6B7280", "hover": "#E7EFF5"},
    "black": {"bg": "#0B0C0E", "surface": "#15171A", "border": "#26292E", "text": "#F4F5F6", "sub": "#9CA2AA", "hover": "#1C1F23"},
    "blue": {"bg": "#0E1626", "surface": "#162033", "border": "#26334A", "text": "#EDF1F7", "sub": "#93A0B5", "hover": "#1B2740"},
}

MEASURE_COLORS = {"bg": "#0B0D10", "text": "#F2F4F7", "sub": "#9AA3AB", "border": "#23272C"}

STOP_HOTKEY = "ctrl+shift+f12"


def _rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _hex(red: float, green: float, blue: float) -> str:
    return "#%02X%02X%02X" % (round(red), round(green), round(blue))


def mix(first: str, second: str, ratio: float) -> str:
    """Blend ``first`` towards ``second`` by ``ratio`` (0..1)."""

    a, b = _rgb(first), _rgb(second)
    return _hex(*(a[i] + (b[i] - a[i]) * ratio for i in range(3)))


def _luminance(value: str) -> float:
    def channel(component: int) -> float:
        scaled = component / 255.0
        return scaled / 12.92 if scaled <= 0.03928 else ((scaled + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(component) for component in _rgb(value))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _is_dark(value: str) -> bool:
    return _luminance(value) < 0.5


def build_palette(preferences: Preferences) -> dict[str, str]:
    background = BACKGROUND_COLORS[preferences.background]
    accent, accent_hover = ACCENT_COLORS[preferences.accent]
    dark = _is_dark(background["bg"])
    accent_text = mix(accent, "#FFFFFF", 0.4) if dark else accent
    accent_text_hover = mix(accent, "#FFFFFF", 0.5) if dark else accent_hover
    return {
        "bg": background["bg"],
        "surface": background["surface"],
        "border": background["border"],
        "text": background["text"],
        "sub": background["sub"] if dark else "#535D6B",
        "hover": background["hover"],
        "accent": accent,
        "accentHover": accent_hover,
        "accentSoft": mix(background["surface"], accent, 0.12),
        "accentText": accent_text,
        "accentTextHover": accent_text_hover,
        "accentInk": "#FFFFFF",
        "ok": "#74D99B" if dark else "#1B7A3E",
        "warn": "#F1BD77" if dark else "#92400E",
        "error": "#FF9187" if dark else "#B42318",
        "measureBg": MEASURE_COLORS["bg"],
        "measureText": MEASURE_COLORS["text"],
        "measureSub": MEASURE_COLORS["sub"],
        "measureBorder": MEASURE_COLORS["border"],
        "dark": "1" if dark else "0",
    }


class SettingsBridge:
    """Expose preferences and derived palette/strings to QML."""

    class _Bridge(QObject):
        changed = Signal()
        colorsChanged = Signal()
        stringsChanged = Signal()
        startHotkeyChanged = Signal()

        def __init__(self, path: Path | str | None) -> None:
            super().__init__()
            self._path = path
            self._preferences = load_preferences(path)
            self._colors = build_palette(self._preferences)
            self._strings = dict(STRINGS[self._preferences.language])
            self._save_error = ""

        def _persist(self) -> None:
            try:
                save_preferences(self._preferences, self._path)
            except OSError as exc:
                self._save_error = f"設定を保存できません: {exc}"
            else:
                self._save_error = ""

        def _apply(self, **changes: Any) -> None:
            candidate = replace(self._preferences, **changes).validated()
            if candidate == self._preferences:
                return
            previous = self._preferences
            self._preferences = candidate
            palette_changed = (candidate.background, candidate.accent) != (
                previous.background, previous.accent
            )
            if palette_changed:
                self._colors = build_palette(candidate)
            if candidate.language != previous.language:
                self._strings = dict(STRINGS[candidate.language])
            self._persist()
            if (candidate.start_hotkey != previous.start_hotkey
                    or candidate.start_hotkey_enabled != previous.start_hotkey_enabled):
                self.startHotkeyChanged.emit()
            if palette_changed:
                self.colorsChanged.emit()
            if candidate.language != previous.language:
                self.stringsChanged.emit()
            self.changed.emit()

        @Property("QVariantMap", notify=colorsChanged)
        def colors(self) -> dict[str, str]:
            return self._colors

        @Property("QVariantMap", notify=stringsChanged)
        def strings(self) -> dict[str, str]:
            return self._strings

        @Property(bool, notify=colorsChanged)
        def isDark(self) -> bool:
            return self._colors.get("dark") == "1"

        @Property(str, notify=changed)
        def language(self) -> str:
            return self._preferences.language

        @Property(str, notify=changed)
        def accent(self) -> str:
            return self._preferences.accent

        @Property(str, notify=changed)
        def background(self) -> str:
            return self._preferences.background

        @Property(str, notify=changed)
        def preset(self) -> str:
            return self._preferences.preset

        @Property(str, notify=changed)
        def frameGeneration(self) -> str:
            return self._preferences.frame_generation

        @Property(str, notify=changed)
        def startHotkey(self) -> str:
            return self._preferences.start_hotkey

        @Property(str, notify=changed)
        def startHotkeyLabel(self) -> str:
            try:
                return parse_hotkey(self._preferences.start_hotkey).label
            except HotkeyError:
                return ""

        @Property(str, constant=True)
        def stopHotkeyLabel(self) -> str:
            return parse_hotkey(STOP_HOTKEY).label

        @Property(str, constant=True)
        def storagePath(self) -> str:
            from .session import default_platform_root

            return str(default_platform_root())

        @Property(str, constant=True)
        def version(self) -> str:
            return __version__

        @Property(bool, notify=changed)
        def startHotkeyEnabled(self) -> bool:
            return self._preferences.start_hotkey_enabled

        @Property(bool, notify=changed)
        def stopHotkeyEnabled(self) -> bool:
            return self._preferences.stop_hotkey_enabled

        @Property(bool, notify=changed)
        def autoOpenResults(self) -> bool:
            return self._preferences.auto_open_results

        @Property(bool, notify=changed)
        def trimEdges(self) -> bool:
            return self._preferences.trim_edges

        @Property(str, notify=changed)
        def captureBackend(self) -> str:
            return self._preferences.capture_backend

        @Property(str, notify=changed)
        def saveError(self) -> str:
            return self._save_error

        @Property("QVariantList", notify=stringsChanged)
        def presetOptions(self) -> list[dict[str, str]]:
            labels = self._strings
            keys = {
                "standard": "preset.standard",
                "compatibility": "preset.compat",
                "stutter_light": "preset.wpr",
            }
            return [
                {"id": preset_id, "label": labels.get(keys.get(preset_id, preset_id), preset_id)}
                for preset_id in available_presets()
            ]

        @Property(str, constant=True)
        def appName(self) -> str:
            return edition_label()

        @Property("QVariantList", notify=stringsChanged)
        def accentOptions(self) -> list[dict[str, str]]:
            labels = self._strings
            return [
                {"id": key, "label": labels.get(f"accent.{key}", key), "color": ACCENT_COLORS[key][0]}
                for key in ACCENTS
            ]

        @Property("QVariantList", notify=stringsChanged)
        def backgroundOptions(self) -> list[dict[str, str]]:
            labels = self._strings
            return [
                {
                    "id": key,
                    "label": labels.get(f"bg.{key}", key),
                    "bg": BACKGROUND_COLORS[key]["bg"],
                    "surface": BACKGROUND_COLORS[key]["surface"],
                    "text": BACKGROUND_COLORS[key]["text"],
                }
                for key in BACKGROUNDS
            ]

        @Slot(str)
        def setLanguage(self, value: str) -> None:
            self._apply(language=value)

        @Slot(str)
        def setAccent(self, value: str) -> None:
            self._apply(accent=value)

        @Slot(str)
        def setBackground(self, value: str) -> None:
            self._apply(background=value)

        @Slot(str)
        def setPreset(self, value: str) -> None:
            self._apply(preset=value)

        @Slot(str)
        def setFrameGeneration(self, value: str) -> None:
            self._apply(frame_generation=value)

        @Slot(str, result=bool)
        def setStartHotkey(self, value: str) -> bool:
            try:
                canonical = parse_hotkey(value).canonical
            except HotkeyError:
                return False
            self._apply(start_hotkey=canonical)
            return True

        @Slot(bool)
        def setStartHotkeyEnabled(self, value: bool) -> None:
            self._apply(start_hotkey_enabled=bool(value))

        @Slot(bool)
        def setStopHotkeyEnabled(self, value: bool) -> None:
            self._apply(stop_hotkey_enabled=bool(value))

        @Slot(bool)
        def setAutoOpenResults(self, value: bool) -> None:
            self._apply(auto_open_results=bool(value))

        @Slot(bool)
        def setTrimEdges(self, value: bool) -> None:
            self._apply(trim_edges=bool(value))

        @Slot(str)
        def setCaptureBackend(self, value: str) -> None:
            self._apply(capture_backend=str(value))

        @Slot()
        def resetDefaults(self) -> None:
            defaults = Preferences()
            self._preferences = defaults
            self._colors = build_palette(defaults)
            self._strings = dict(STRINGS[defaults.language])
            self._persist()
            self.colorsChanged.emit()
            self.stringsChanged.emit()
            self.changed.emit()

    def __init__(self, path: Path | str | None = None) -> None:
        self._bridge = self._Bridge(path)

    @property
    def qobject(self) -> Any:
        return self._bridge
