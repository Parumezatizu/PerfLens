# CSV正規化・解析契約

## 対象と公式根拠

停止後のCSV解析を対象とする。公開 `CsvReader.read(path, expected_process_id=None)`、
`AnalysisPipeline.run(capture)`、既存dataclassの位置引数順序・JSONキーは維持し、
追加フィールドにはdefaultを付ける。自動trim、並べ替えによる時系列修正、自動uploadはしない。

2026-09-05に次の公式資料をWebで確認した。ここにあるテストfixtureは合成データであり、
Windowsの実ゲーム計測を検証した証拠ではない。

- [PresentMon v1.9.2 CSV仕様](https://github.com/GameTechDev/PresentMon/blob/v1.9.2/README.md#csv-columns)
- [PresentMon v2.3.0 CSV仕様](https://github.com/GameTechDev/PresentMon/blob/v2.3.0/README-ConsoleApplication.md#csv-columns)
- [PresentMon v2.5.1 CSV仕様](https://github.com/GameTechDev/PresentMon/blob/v2.5.1/README-ConsoleApplication.md#csv-columns)
- [v2.5.1 CSV出力実装](https://github.com/GameTechDev/PresentMon/blob/v2.5.1/PresentMon/CsvOutput.cpp)

| 入力列 | 入力単位・意味 | 正規化 |
| --- | --- | --- |
| MsBetweenPresents | ms、直前のPresentとの間隔 | frame_time_ms、present_interval |
| MsBetweenDisplayChange | ms、表示変更間隔 | frame_time_ms、display_change_interval |
| v2 FrameTime | ms、CPUのフレーム開始から次の開始まで | frame_time_ms、cpu_frame_interval |
| MsBetweenAppStart | ms、CPUフレーム開始間隔 | frame_time_ms、cpu_frame_interval |
| generic FrameTime | 既定ms、利用者がseconds指定可能 | unspecified_frame_interval |
| TimeInSeconds / CPUStartTimeInSeconds | seconds、記録開始基準 | time_seconds |
| CPUStartTime / CPUStartTimeInMs / TimeInMs | ms、記録開始基準 | /1000 → time_seconds |
| CPUStartQPCTime / CPUStartQPCTimeInMs | ms、QPC基準 | /1000、qpc_millisecondsを明示 |
| CPUStartQPC / QPCTime / TimeInQPC / DateTime系 | tickの周波数または日時処理が必要 | 未対応として補完・品質記録 |
| CPUBusy / MsCPUBusy | ms、フレーム開始からPresent呼び出しまでの時間（フレーム上限待ちを含み得る） | cpu_busy_ms |
| GPUBusy / MsGPUBusy / msGPUActive | ms、GPU活動時間 | gpu_busy_ms |
| GPUWait / MsGPUWait | ms、GPU処理内の待ち時間 | gpu_wait_ms |
| CPU/GPU Busyの明示的%列 | percent | cpu/gpu_busy_percent |

無印CPUStartTimeはv2文書に基づきmsを採用する。v2.5.1のソースには出力モードによって
同じ無印ヘッダーでも秒を書ける分岐があるため、CSVだけで全モードを判別できない。
秒を出す設定では明示的なCPUStartTimeInSeconds列を使う必要がある。値の桁から単位を推測しない。
QPC基準はcapture相対時刻とは扱わない。時刻は全体のFPS算出には使わない。

generic FrameTime単独ではCPU由来を断定しない。CPUStartTime/QPC/DateTime列とCPUBusy/CPUWait列を
併せ持つv2形のときだけCPUフレーム間隔と推定する。列名によるschema識別であり、ファイルの真正性保証ではない。
busy時間は利用率へ変換せず、GPUWaitから待ちの原因を断定しない。

## 列選択と異常処理

frame列の優先順位はMsBetweenPresents → FrameTimeの既存aliases → MsBetweenAppStart →
MsBetweenDisplayChange。従来は表示間隔がFrameTimeより優先だったが、異なる意味の表示指標が
CPUフレーム指標に優先しないよう、表示間隔をfallbackに変更した。行ごとの別列fallbackは行わない。
選択元と意味はcolumnsおよびanalysis.metadataに残す。

大文字小文字・空白・区切り文字を正規化してヘッダーを照合する。同じ正規化ヘッダーの重複は
値が失われる前に拒否する。ただしCPUBusyとCPUBusy%のような明示的単位差は区別する。
明示的percent列はduration/frame/timestampの候補から除外する。
CSV構文不正、空ヘッダー、行のフィールド数不一致はCsvReadError。

frameの空文字/NA/N/A/nullはmissing、数値でない文字列はinvalid、NaN/Infinityはnon_finite、
0以下はnon_positiveとして行をスキップする。欠損telemetryも同じ欠損表記を認識する。
負のduration・範囲外percent・非有限telemetryはNoneにし、既存invalid_telemetry_countsに記録する。
有限frame値の単位変換または補完時刻加算がoverflowした場合は従来どおり明示エラー。

時刻がない有効frameは、直前に採用した時刻＋そのframe時間から補完する。先頭の補完時刻は0。
無効frameをまたぐ欠落時間は復元できない。最後の有効な観測時刻と次の有効な観測時刻を比較し、
逆行・重複を記録する。元の観測値と入力順を保持し、補完値を観測値とは称さない。

## 品質metadata（公開追加契約）

`CaptureData.quality: CaptureQuality`。`dataclasses.asdict`でJSON化できる。
旧API利用者がCaptureDataを直接生成した場合、defaultは未計測であり品質良好を意味しない。

| フィールド | 型・default・意味 |
| --- | --- |
| total_row_count | int=0、CSVデータrecord数（空行を除く） |
| skipped_frame_counts | dict[str,int]={}、missing_frame_time / invalid_frame_time / non_finite_frame_time / non_positive_frame_time |
| missing_telemetry_counts | dict[str,int]={}、存在する列の欠損数（time_secondsを含む） |
| timestamp_imputed_count | int=0、補完した有効frame数 |
| timestamp_regression_count | int=0、観測時刻が最後の観測時刻より小さい数 |
| timestamp_duplicate_count | int=0、観測時刻が最後の観測時刻と等しい数 |
| issues | tuple[QualityIssue,...]=()、最大20件のrow_numberと固定code |
| issues_omitted_count | int=0、上限で省略した問題例数 |
| identity_status | str="unknown"、下記の識別状態 |
| mixed_swap_chain | bool=False、複数swapchain検出 |

telemetry・時刻の件数は採用frameのみ。列自体がない場合はcolumns.missing_telemetryで示し、
行欠損数には含めない。skipped_row_countとinvalid_telemetry_countsも従来の場所に保持する。
問題例には生文字列を保存しない。row_numberはヘッダーを1とした論理record番号で、
quoted改行を含むCSVの物理行番号ではない。unsupported_timestampはヘッダー番号1で記録する。
固定コードと件数だけを保持するため、品質metadataの項目数は入力行数に比例して増えない。

PIDは正のWindows PID整数として検証し、異なるPIDは無効frame行上でも拒否する。
expected_process_id指定時は全行一致が必要。PID列がない既存CSVは受理するが対象PIDを保証できない。
swapchain列があるのに欠損している場合は識別不能として拒否する。
同一PIDで複数swapchainがある場合は今回の設計方針として全有効行を保持して集計し、
mixed_swap_chain=True、identity_status="mixed_swap_chains"、問題例mixed_swap_chainを1件記録する。
この集計FPSを単一描画ストリームや画面全体のFPSとは解釈できない。
診断limitationsと確信度制限は統合層の責任であり、session.warningsには追加しない。
その他の識別状態はsingle_process_and_swap_chain / single_process / single_swap_chain / unknown。

## 統計とメモリ

raw rowsのlist保持を廃止し、ファイルを開いている間に正規化する。公開stream readerは追加しない。
CaptureData.samplesは従来のtupleのためO(n)メモリを使う。全処理が定数メモリになるわけではない。

frame時間のsortは一度だけ実施し、p50/p95/p99とlow計算に再利用する。
平均FPSは1000/平均frame時間、lowは遅いceil(n×割合)件の平均frame時間の逆数。
percentileは(n−1)×qで線形補間する。少数frameでも最低1件をlowに採用する。
平均値の加算overflowは最大値でスケールして回避し、有限な出力を維持する。
スタッター閾値max(2×p50,30ms)やFPSが非有限になる場合はValueError。極端値を黙ってclipしない。

`AnalysisResult.metadata: dict[str,str|None] = {}`を追加する。pipelineが設定するキーは
frame_time_source / frame_time_source_unit / frame_time_semantics / timestamp_source /
timestamp_source_unit / timestamp_reference / fps_basis / percentile_method / low_fps_method /
aggregation_scope。aggregation_scopeはmixed_swap_chainsまたはall_accepted_rows。
FrameSampleの単位はフィールド名どおりms、seconds、percent。

## 検証と実測受け入れ

通常検証: `.venv/bin/python -m pytest -q`。
`tests/test_real_capture.py`はPERFLENS_REAL_CSV未指定ならskipする。
指定された実CSVはreader → analysis → diagnostics → AI promptまで通し、件数整合性と
有限なJSON出力を検証する。不正なパスや未対応データはskipせず失敗させる。

```bash
PERFLENS_REAL_CSV=/path/to/actual-capture.csv .venv/bin/python -m pytest -q tests/test_real_capture.py
```

Windows開発環境では次を使う（一般利用者の操作はGUIで完結する）。

```powershell
$env:PERFLENS_REAL_CSV = "C:\path\to\capture.csv"
.\.venv\Scripts\python.exe -m pytest -q tests/test_real_capture.py
```

## Live stutter observation

`stutter_light` preset uses the same PresentMon v2.5.1 process for the Raw CSV
and capture-time candidate detector. The verified command uses `--output_stdout`
and `--qpc_time`; the collector tees stdout bytes unchanged to `capture.csv`
while parsing only the header, `ProcessID`, `FrameTime` (with the existing
`MsBetweenPresents` compatibility alias), and `CPUStartQPC`. The upstream
[v2.5.1 CLI reference](https://github.com/GameTechDev/PresentMon/blob/v2.5.1/README-ConsoleApplication.md)
documents stdout output and QPC timestamps. An earlier Windows capture
produced 61 DWM rows, but did not use the current live detector. The current
visible, rendered D3D11 swap-chain workload produces real Presents, while
PresentMon 2.5.1 still exits successfully without a CSV header or rows across
stdout and file output. Direct PID, all-process, process-name-before-launch,
v1/v2 metric, default/custom session, buffer, and reduced-tracking probes also
produced zero rows. PresentMon reports ETW loss during these runs; this narrows
the failure to its ETW capture path, but does not prove that loss is the direct
cause. PerfLens records the empty stream as a quality failure and does not
invent timing data. Redirected UTF-16LE stderr is decoded, and PresentMon's own
loss count remains separate from WPR loss quality. Current live candidate
generation and Raw-row matching therefore remain unverified.

On 2026-10-06, a bounded graphics-only xperf trace captured the core modern
Microsoft provider groups used by PresentMon v2.5.1 on Windows 11. The 64 MiB
circular ETL contained 584,515 events, reported zero trace events lost, and
included the target's DXGI Present Start/Stop and DxgKrnl event sequence.
Offline `--etl_file`
replay produced 269 target rows, including a 266.7878 ms hitch; v2.4.1 and
v2.6.0 produced the same row count and hitch from the same ETL. In a separate
sequential live test on the same Session 2 hardware workload, all three
versions exited 0 but wrote zero stdout bytes and zero frame rows. Their
reported live loss was 12,768–13,553 events. Sampled live loggers had zero
lost buffers and 244 of 256 buffers free, so buffer exhaustion was not
observed in those snapshots. Existing DWM/RSX ETW sessions showed very large
cumulative loss counters, but were left running and cannot be named as the
cause. The observed failure is somewhere in PresentMon's live ETW-to-output
path, before PerfLens parsing. The available tests do not isolate ETW
collection/event delivery, live frame reconstruction, and CSV/stdout output
from one another. A manual interactive `Start-Process -Verb RunAs` probe
confirmed a high-integrity administrator child in the same user SID and
Session 3. Separate fresh PresentMon captures at medium and high integrity
emitted zero rows and reported 29,923 and 34,986 lost ETW events. The after
workload recorded 302 frames and a 266.9736 ms hitch, while PresentMon stdout
contained only a 2-byte UTF-16 BOM. This did not reproduce Issue #441-style
live-output recovery. The medium PresentMon process exited before UAC; the
high-integrity phase launched a new process, so same-process recovery was not
tested. SSH `LogonType=3` records do not establish the UAC transition. Windows
PowerShell 5.1's default ANSI decoding caused a separate orchestration JSON
aggregation error after the elevated child had completed successfully. A
shared UTF-8 reader and a non-ASCII, large-JSON regression test now pass, and
the saved real result aggregates successfully.

PresentMon reports an aggregate `EventsLost` count for its live ETW session;
it does not identify the provider or event that lost records. A sidecar ETW
consumer attached to the active AMD `RSXTraceSession` received no graphics
records during a short D3D11 run, which cannot establish what the PresentMon
consumer received. Existing AMD RSX and DWM sessions and the Intel service
were left untouched; their increasing aggregate loss counts do not prove
causality. A pinned PresentMon v2.5.1 instrumentation patch is staged on
Windows, with callback-to-CSV stages and one-second aggregate-loss snapshots.
The Windows counter cannot identify a provider/event for each loss; attribution
will be inferred from missing sequences against the independent ETL. The
instrumented source still needs a native build and live comparison. See
[`ops/investigations/WIN-001-2026-10-06.md`](../ops/investigations/WIN-001-2026-10-06.md)
and the UAC results at
`C:\PerfLens-E2E\investigation\session-trigger-manual\results\20261006T124845Z_24f3e999`.

The detector keeps a rolling median over at most 512 valid samples and 2
seconds of QPC time, waits for 30 samples, then records a candidate when the
frame time is both at least 25 ms and at least 1.8× baseline. It does not
interpret cause or rescan the CSV. The Raw CSV remains the authority for
reanalysis; malformed or unsupported live timing columns affect only candidate
quality, not Raw retention or post-capture CSV parsing.

環境変数で渡されたファイルが実測由来かは呼出者の責任。実データ未提供の環境でこの検証を
実測成功とは報告しない。現行detectorでのライブWindows candidate生成、ゲーム別swapchain、
実ゲームのhitchと診断精度は未検証。
