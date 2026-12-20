# Local automation

PerfLensの初期automationは、計測設定の再利用、Rawを含まないローカルexport、
決定論的な閾値評価に限定します。外部コマンド、PowerShell、GPU設定変更、
クラウド送信は実行しません。

## CapturePreset

GUIの計測設定から次の組み込みPresetを選べます。

- `standard`: v2メトリクスを有効化し、ゲーム終了時にPresentMonを終了する。
- `compatibility`: v2メトリクスを無効化し、互換性を優先する。
- `stutter_light`: PresentMon live候補検知と任意のWPR Memory/ETW収集を有効化する。
  WPRの権限不足・未導入時はPresentMon-onlyで続行し、ETW解析不可の理由を保存する。

`stutter_light`では計測中に原因判定をせず、停止後にTraceProcessingでETLを正規化して
候補前後のCPU sample、Disk I/O、Hard Fault、DPC/ISRを相関します。WindowsのTraceProcessing
extractorは任意のself-contained build componentです。開発時は
`tools/wpr_etl/windows/publish-extractor.sh`でstagingできます。配布物へ含める場合は
Microsoftの再配布条件を確認したうえで`PERFLENS_INCLUDE_TRACEPROCESSING=1`を明示します。
標準packageはETL Raw artifactを保存しつつ、extractorなしの品質状態を記録します。

Preset ID、表示名、PresentMonフラグはlegacy sessionの`manifest.json`へ保存
されます。CLIでは組み込みPresetまたは、同じ項目を持つローカルJSONを指定できます。

```powershell
perflens capture --pid 1234 --preset stutter_light  # 既定
perflens capture --pid 1234 --preset-file .\preset.json
```

## Safe JSON export

保存済みRunを再解析し、Run/Environment/Machine、正規化件数、boundedなDerived
Metric/Event、閾値評価をJSONへ出力できます。Raw CSVの内容やファイルパスは含めません。
完了画面と履歴ブラウザの単一Run再解析後にも同じ形式をGUIから保存できます。
履歴の2件比較では、指標のBaseline/Target値、差分、定義、証拠ID、警告をRaw-free
JSONへ出力できます。GUIはPerfLensのPlatform/Session保存領域、CLIはPlatform保存
領域配下への出力を拒否します。出力先は別のユーザー指定ディレクトリにしてください。

履歴ブラウザで単一Runを再解析した後は、`AI分析文をコピー`で、保存済みの
`ReanalysisResult`だけから詳細分析依頼文をクリップボードへコピーできます。
この経路はCSV/Rawを再読込せず、`build_reanalysis_ai_payload()`でRun概要・正規化件数・
決定論的AnalysisReport・制約だけを上限付きで渡します。保存済みメタデータのパスと
Markdown fence文字はサニタイズされ、外部AIへの自動送信やコマンド実行はありません。
同じAI分析文は`AI分析文を保存`からUTF-8の`.md`/`.txt`として保存できます。
保存先はPlatform/Session領域配下を拒否し、atomic replaceで書き込みます。

```powershell
perflens export `
  --run-id "legacy:20260908T010203Z_game.exe_ab12cd34" `
  --output "$env:USERPROFILE\Desktop\perflens-summary.json" `
  --rules "$env:USERPROFILE\Desktop\perflens-rules.json"
```

## Threshold rules

ルールはmetric値を比較するだけで、条件成立時にプロセスやシェルを起動しません。
欠損metricや`None`値は`unavailable`となり、0や正常値に推測しません。

```json
{
  "rules": [
    {
      "rule_id": "low-fps",
      "metric_key": "average_fps",
      "operator": "lt",
      "threshold": 60,
      "severity": "warning",
      "message": "平均FPSが目標を下回っています"
    },
    {
      "rule_id": "high-frame-time",
      "metric_key": "frame_time_p95_ms",
      "operator": "gt",
      "threshold": 33.3,
      "severity": "critical"
    }
  ]
}
```

`operator`は`lt`、`lte`、`gt`、`gte`、`eq`、`ne`のいずれかです。

## API boundary

`build_run_export()`は`ReanalysisResult`からRaw-freeなdictを作り、
`build_comparison_export()`は検証済み`ComparisonView`から比較summaryを作り、
`build_reanalysis_ai_payload()`は保存済みRun向けのRaw-free AIデータを作り、
`generate_reanalysis_ai_prompt()`はそれを固定形式のMarkdownへ描画します。
`write_json_export()`と`write_text_export()`がatomic replaceでローカル保存します。
低レベルwriterを
直接呼ぶ場合は、上書き禁止対象を`protected_roots`へ必ず渡してください。CLIの
 高レベルexportはPlatform rootを自動的に保護します。
