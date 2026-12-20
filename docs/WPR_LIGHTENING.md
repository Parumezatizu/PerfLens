# WPR診断の軽量化検討（2026-12-20）

## 現状

- プロファイル: `src/perflens/components/wpr/StutterLight.wprp`
- 方式: WPR Memory（循環バッファ）、`NT Kernel Logger`
- バッファ: `BufferSize=256` × `Buffers=128`（設定上の容量 32 MiB）
- Keywords: `CpuConfig` / `ProcessThread` / `SampledProfile` / `CSwitch` /
  `ReadyThread` / `DiskIO` / `DiskIOInit` / `HardFaults` / `DPC` / `Interrupt`
- スタックウォークと詳細File I/Oは不使用（Light）。
- `CSwitch` と `ReadyThread` は停止後の原因分類に必須。削除すると
  `tools/wpr_etl/windows/Program.cs` の文脈スイッチ/Ready待ち分類が機能しない。
- 計測中の追加負荷とディスク使用があるため、既定のWPR診断でもUIに明記する。
- ETL分類（A〜G）には任意のTraceProcessing抽出器が必要。未配置でも
  Raw ETLとPresentMon結果は保存される。

## 軽量化案（検証してから採用）

優先度順。いずれも原因分類のパリティ、イベント損失、ETLサイズ、計測中CPU負荷を
同一ゲーム・同一シーンでA/B比較してから既定に反映する。

1. **SampledProfileの間隔を粗くする（第一候補）**
   - CPUサンプル数を直接減らせる。1ms相当から2〜5msへ。
   - 影響: 短いCPUバーストの取りこぼし、A分類の感度低下の可能性。
   - 確認: 保存済みETLの再解析で分類結果が変わらないか、実ゲームで候補が
     残るかを比較。
2. **`DiskIOInit` の必要性をA/B確認**
   - I/O完了側だけで分類できるなら開始イベント分を削減できる。
   - 影響: I/O待ちの開始・遅延推定の精度。`UseDiskIOData()` の抽出結果と
     分類パリティを確認してから判断。
3. **プロファイルを2段階化する（必要なら）**
   - 「WPR診断（標準）」: 現在のKeywordsで原因分類可能。
   - 「WPR診断（軽量）」: まず `SampledProfile` を粗くするなどの限定構成。
   - 既存の `stutter_light` のCSV/ETL契約を壊さないよう、別プロファイル/別
     presetとして追加し、既定を勝手に軽量版へ切り替えない。
4. **バッファ縮小は非推奨（保留）**
   - 32 MiBから16 MiB等へ減らすと常駐メモリは下がるが、循環記録の保持時間が
     短くなり欠落リスクが上がる。短時間計測なら効果が薄く、長い計測では
     原因分類の証拠を失うため、まず他案を検証する。
5. **常時WPRを避ける**
   - WPR診断を明示選択したときだけ開始する（既定はWPR診断だが、軽量/
     旧環境では開始しない）。停止操作時は直ちにWPRを停止する。
   - RTSS計測ではETW/ETLを取らない。
6. **WPR以外の収集経路は対象外**
   - 直接ETW購読や専用ドライバは別ADR・別検証。現行のプロセス境界
     （PresentMon/WPR/extractor）は維持する。

## 検証手順のたたき台

1. 同一PC・同一ゲーム・同一シーン・同一長さで、現行プロファイルと候補プロファイルを
   複数回ずつ計測（順序入替え）。
2. 記録項目: 計測中CPU使用率、ETLサイズ、Events Lost / Log Buffers Lost、
   停止後解析時間、原因分類（A〜G）と候補イベントの一致率。
3. 保存済みRaw ETLを新設定で再抽出し、少なくとも1つの既知ETLで分類パリティを確認。
4. 問題が無い候補だけを `docs/DECISIONS.md` に記録し、既定プロファイルを更新する。
