# PerfLens

PerfLensは、PCゲームのフレーム時間とCPU/GPUテレメトリを収集・解析するためのツールです。このリポジトリは現在、PresentMonの主要なCSV列を正規化し、基本指標を計算するコア部分の初期実装です。すべてのPresentMon出力バージョンとの互換性を保証するものではありません。

## 開発環境

Python 3.12以上が必要です。ランタイム依存は標準ライブラリのみで、テストにpytestを使用します。

```bash
python3 -m pip install -e '.[dev]'
python3 -m pytest -q
```

## 基本的な使い方

```python
from perflens import AnalysisPipeline, CsvReader, StatusReader

capture = CsvReader().read("capture.csv")
result = AnalysisPipeline().run(capture)
print(result.summary.average_fps)

# 指定ディレクトリ外へのパス越えを防ぐため、基準ディレクトリを必須とする。
status = StatusReader("runtime/status").read("game.json")
print(status.values)
```

CSVは `MsBetweenPresents`、`MsBetweenDisplayChange`、`FrameTime` のいずれかをフレームタイムとして認識します。PresentMon Capture Application/v2の`CPUBusy`、`GPUBusy`、`GPUWait`と、それぞれの`Ms*`表記はミリ秒の時間値です。`CPU Busy [%]`、`GPU Busy [%]`、`CPUBusyPercent`、`GPUBusyPercent`など、percentをヘッダーで明示した列だけを使用率として別に取り込みます。範囲外または非有限なテレメトリは欠損扱いとし、`CaptureData.invalid_telemetry_counts`に項目別の件数を記録します。

`DetectedColumns.missing_telemetry`と`AnalysisResult.missing_telemetry`は、物理列ではなく論理項目の`cpu_busy`、`gpu_busy`、`gpu_wait_ms`を返します。CPU/GPU busyは、ミリ秒値またはpercent値のどちらか一方でも利用可能なら存在扱いです。`DetectedColumns`は対応する列の有無、`AnalysisResult`は有効なサンプル値の有無を基準に判定します。

`Ms*`および`*Milliseconds`はミリ秒、`[s]`、`seconds`、`sec`を明記したフレームタイム列は秒として扱います。曖昧な`FrameTime`は値から単位を推測せず、デフォルトでミリ秒です。秒のCSVには`CsvReader("seconds")`を明示できます。

1% Lowと0.1% Lowは、遅い方からそれぞれ`ceil(フレーム数 × 0.01)`、`ceil(フレーム数 × 0.001)`個（最低1個）のフレームタイムを選び、その算術平均を`1000 / 平均ms`でFPSに変換する暫定定義です。p95/p99フレームタイムは補間パーセンタイルとして別に出力します。

暫定的なボトルネック判定は、ヘッダーで明示されたCPU/GPU使用率（percent）だけを使用します。`CPUBusy`、`GPUBusy`、`GPUWait`などの時間値だけではCPU/GPU全体の使用率を断定できないため、ms値だけの入力では`UNDETERMINED`を返します。GPU waitの平均値は解析結果に残しますが、現段階ではボトルネック判定には使いません。

## 暫定status形式

UTF-8（BOM可）のJSON object、または単純な `key=value` を受け付けます。

```json
{"status": {"phase": "capturing"}, "pid": 1234}
```

```text
status=capturing
pid=1234
active=true
temperature=64.5
error=null
```

`StatusDocument.values`は解析・型変換後の値です。`raw_mapping`は、`key=value`では変換前の文字列、JSONではJSONパーサーが生成したmappingの浅いコピーです。`raw_text`はBOM除去後のファイル本文を保持します。JSONのNaN/Infinityを含む非有限floatは拒否します。

`key=value` の値はboolean、null、整数、有限小数だけ安全に型変換し、それ以外は文字列として保持します。ファイル内容をコードやシェルとして実行しません。

## 未実装

- デスクトップUIとグラフ表示
- Windows上のPresentMonへの直接接続
- ゲームプロセスの選択、常駐収集、セッション保存
- 高度なスタッター原因分析とボトルネック判定
