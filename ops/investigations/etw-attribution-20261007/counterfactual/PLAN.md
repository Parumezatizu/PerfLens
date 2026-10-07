# 既存のPerfLens由来ETWセッションを対象とする最終確認案

対象は `20261005T150227Z_dwm.exe_b41992e7` というETWセッション1個。
保存済み2026-10-05のPerfLens試験manifestと完全一致する。dwm.exe自体ではない。

目的: 独立セッション設定を加えていない元のPresentMonで、停止前後のCSV行数と
DXGI42/43のlost-write通知を比較し、このセッションの欠落への因果寄与を検証する。

実施前: exact名前のlogger設定、GUID/handleとconsumer数、元manifest/statusのSHA、
全DXGI enable先を読み取り保存する。受信者0であることを再確認する。
対象が不在・指紋が変化・consumerが出現した場合は停止しない。

試験: 短い同一D3D11 workloadで標準PresentMonを先に3回計測。
対象の指紋を再確認し、そのETWセッション1個だけを停止。
同じ標準PresentMonで3回再計測。独立設定の対照も取得する。
CSV、stderr loss、独立event19 observer、logger設定、子終了とcleanupを保存。

影響: この過去試験の残ったETW記録設定と未保存バッファが破棄される。
元のloggerを同一状態へ戻すことはできない。設定とmanifestは保存するが、
それは元バッファや元GUIDの復元を保証しない。受信者のない不良セッションを
再作成することは復元策としない。AMD/Intel等のプロセス、RSX、dwm.exeは対象外。

現時点では未承認の提案。ファイル配置だけで停止操作は実施していない。
公開ControlTrace APIで指紋確認と停止を行う実行器を配置し、独立レビューと
新規試験セッションだけのself-testを通してから承認を求める。QUERY→STOPはatomic操作では
ないため、外部による同名logger置換、最後の確認後のconsumer出現や設定変更のraceを
厳密には排除できない。
