# 承認済み・単一logger counterfactual

## 目的

標準PresentMonのlive出力欠落に、履歴上のPerfLens logger
`20261005T150227Z_dwm.exe_b41992e7` が寄与しているか、同じWindows機上で
停止前後を比較する。dwm.exeプロセスそのものではなく、過去の試験で残った
ETW logger 1個だけが対象。

## 解釈の境界 — 2026-10-09独立レビュー

この試験の結果は、実施時点のpeer設定・負荷に対する一方向のcounterfactualとして
解釈する。runnerは試験開始から停止直前までの現在のDXGI enable先が安定していることを
確認するが、October 7の全peer集合との一致は検証しない。保存済み
`baseline-peers.json`は対象loggerの設定を記録しており、完全な歴史的peer inventoryではない。
保存Event 19には`RSXTraceSession`の通知が含まれる一方、最新のOctober 9 inventoryでは
RSXが列挙されていない。従って成功しても、「現在の条件で対象loggerを停止すると出力が
どう変わるか」を示すにとどまり、October 7のinitiating peerを確定しない。

停止したsessionと未flush bufferは復元できず、この1回の試験でA-B-A比較はできない。
この制約は生成される`inputs.json`にも記録する。歴史的原因の確定には、October 7時点の
peer集合を示す追加の同時刻証拠、または別途レビュー・承認された実験が必要となる。

## 承認と停止条件

ユーザーは2026-10-08に、この名前のlogger 1個だけを停止する対照試験を明示的に
承認した。停止前に次の全条件を満たす。ひとつでも異なれば試験を中断し、停止しない。

- 名前、GUID `{3C24B945-C03E-11F1-916D-C8A3E87FC7B0}`、handle `41`、mode `8388864`が
  直近確認値と一致し、ETW queryでrealtime consumer数0を取得できる。
- `xperf -loggers`にも対象が一意に存在し、元のDXGI/DxgKrnl/Win32k等のprovider設定が
  期待される。
- 停止前コホート開始時と停止直前で対象の固定設定、DXGI providerの全enable先、
  元のmanifest/status SHA-256が一致する。
- 標準PresentMon 3回とIndependentSession対照1回が正常終了し、それらの所有loggerが消える。
- 独立Kernel-EventTracing event 19 observerがlossなしで停止し、ETLを解析できる。
- gateとobserverの実行バイナリがレビュー済みbuild SHA-256に一致する。

C++ gateはGUID・handle・mode・realtime・consumer数0を照合し、停止直前に再queryする。
runnerは両helper executableのSHA-256を固定し、provider levels・keywords・match-all masksを
含む安定logger設定全体が保存済み`baseline-peers.json`と一致することも要求する。
通常の`--stop`は承認済みの履歴logger名だけを受け付ける。queryからControlTrace STOP
までのraceはOS API上なくせない。

## 比較手順

1. 全logger inventory、対象logger設定、対象query、DXGI enable先、元manifest/statusの
   ハッシュを保存する。
2. 独立event 19 observerを開始し、標準PresentMon 3回と独立設定のPresentMon 1回を
   同じhardware D3D11 workloadで計測する。CSV、stderr、loss、frame/hitch情報を保存する。
3. observerを通常停止してevent 19 ETLを保存・解析する。停止直前に1と同じ状態を再取得し、
   全条件を再検証する。
4. 条件がすべて一致したときだけ、対象loggerを一度停止する。停止後queryが4201となり、
   `xperf -loggers`から対象が消えたことを確認する。
5. 同じPresentMon 4回のコホートと独立event 19 observerを実行し、CSV・stderr・loss・
   workload・event 19の発生数とSessionNameを保存する。終了時にも対象loggerが不在で、
   他のDXGI enable先に予期しない差がないことを確認する。

## 影響と保存場所

対象loggerが保持する未flush ETW bufferと元のsession identityは破棄され、同じ状態には
戻せない。元manifest/statusのSHAと設定記録は証跡であり、bufferやsessionを復元しない。
AMD/Intel関連process/service、RSX、dwm.exe、その他の既存ETW loggerは停止・変更しない。

Windows実行先は新規ディレクトリ
`C:\PerfLens-E2E\investigation\peer-counterfactual-approved-20261008-r1`。
各runは`results/approved_peer_counterfactual_<UTC>_<nonce>/`へ新規作成し、既存出力を
上書きしない。ETL、CSV、全logger inventory等の大きな実行証跡はignoredな`artifacts/`
へ回収し、repoには要約とSHA・検証内容のみ記録する。

## 実施状況

2026-10-08に対象logger 1個の停止試験は承認済み。Windows MSVC buildとPowerShellの
外側・タスク内スクリプト構文確認は通過し、focused tests 25件、全体454件・2 skip、
package validation、compileallも通過した。Windows実行では最初のScheduled Taskが
Session 3の権限SID取得に失敗し、Python runnerより前に終了した。状態記録は保存され、
taskは解除済み、`results/`は作成されていない。

読み取り専用調査で、Code Integrityイベント3033/3077がunsigned `trace_gate.exe`を
Enterprise signing level要件違反として拒否したことを確認した (Policy ID
`{0283ac0f-fff1-49ae-ada1-8a933130cad6}`)。実行ポリシー・署名・Code Integrity設定は
永続的には変更していない。最初のScheduled TaskのPowerShell起動引数にはprocess-scoped
`ExecutionPolicy Bypass`を付けていた。読み取り確認でhostのeffective policyが`Restricted`
(全scopeは`Undefined`)と分かったため、ローカルtask script起動に必要な同引数は維持する。
これは永続設定を変更せず、Code Integrityも回避しない。権限SID確認を`whoami /groups`へ直し、build scriptで両PowerShell
スクリプトの構文を再確認したが、署名ブロック確認後はゲート自己テストも計測も
再実行していない。対象loggerへのSTOP、observer、PresentMonコホートは未実行。

独立レビューを受け、対象の全安定設定とprovider levels/keywords/match-all masksを
`baseline-peers.json`の記録値に固定照合し、gate/observer両バイナリのSHA-256も固定した。
署名済み`xperf`/`logman`/`Get-Counter`で設定・loss・consumerの大半は読めるが、session
GUIDを確認できずSTOPも名前指定のため、承認済みGUID guardの代わりにはならない。Windowsの
証明書ストアにはCode Signing EKUを持つ利用可能な証明書がなく、repo内にも署名手順はない。

最後に保存した読み取り専用`xperf -loggers` (2026-10-08 06:16 UTC) でも対象名・Logger Id
`0x29`は列挙され、Events Lostは820,038,089、全256 buffer free、lost bufferは0。
06:28 UTCの再確認でも同じ名前・Logger Id・buffer状態で列挙され、Events Lostは
820,041,183だった。`logman query -ets`でもprovider設定を確認した。
直前の動作したC++ read-only queryではGUID・handle・modeが承認時の期待値と一致し、
consumerは0だった。後続のxperf表示だけではGUIDやconsumer数を確認できない。実行制約と
残る選択肢は[実行ブロッカー記録](EXECUTION-BLOCK-20261008.md)を参照。
