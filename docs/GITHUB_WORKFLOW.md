# GitHub連携と保存手順

PerfLensの開発履歴は [Parumezatizu/PerfLens](https://github.com/Parumezatizu/PerfLens) の **Private** リポジトリへ保存する。既存のローカル `master` と履歴を維持し、公開設定、branchの改名、force push、履歴の書き換えは行わない。

`origin` は `git@github.com:Parumezatizu/PerfLens.git`。GitHub CLIの認証アカウントは `Parumezatizu` で、既存のSSH設定を使う。トークン・認証ファイル・秘密鍵の内容を表示、転記、コミットしない。認証が使えない場合は秘密情報を要求せず、アカウントと失敗した操作を報告する。

## コミットとPushのタイミング

依頼された変更がまとまり、適用テストと独立レビューが成功した時点、または検証済みの調査checkpointを保存する時点でコミットし、通常のPushでPrivateリポジトリへ反映する。未レビュー・失敗中の変更を完成扱いでコミットしない。進行状態は `ops/STATE.md`、`ops/BACKLOG.md`、`CHANGELOG.md` と同期する。今回のGitHub連携担当は `.gitignore` とこの文書だけを編集し、診断checkpointと進行状態の同期はmain担当が行う。

Push前には `git status --short --branch`、変更内容、staging内容、テスト結果を確認する。stagingは変更した具体的なパスを指定し、無差別な `git add .` やignoredファイルの強制追加を避ける。`git diff --check` と `git diff --cached --stat` で確認した後、現在のbranchを通常の `git push` で送る。初回は `git push --set-upstream origin master` で既存branchの追跡先を設定する。

Push後はPrivate設定、送信先アカウント、送信branchを確認し、ローカルHEADとリモートbranchのcommit SHAが一致することを確かめる。ローカルのファイルは削除しない。競合するremote、別アカウント、public設定、秘密情報の検出候補が見つかった場合は、上書きや公開Pushを進めず、対象と理由をmainへ報告する。

## Gitへ入れるものと除外するもの

コード、テスト、文書、検証済みの小さな構造化診断レポート、必要なUI画像と同梱コンポーネントを保持する。既存の `ops/investigations/` のJSONレポートには機械・process・sessionの識別子、ローカルパス、調査コマンドの出力断片もある。これらは今回確認した意図的な履歴証拠としてPrivateで保持する。Private設定は秘密情報をコミットしてよい理由にはならない。

実行時のログ、Raw CSV/ETL、DB、local data、captures、sessions、artifacts、ビルド出力、依存環境、ダンプ、生成アーカイブは `.gitignore` で除外する。環境設定 `.env` / `.env.*`、credentials、secrets、秘密鍵・鍵ストアも除外する。`.env.example` は秘密値を含まない例としてのみ使用でき、追加前に内容を確認する。CSVの例外は既存の小さな4個の `tests/fixtures/` ファイルに限定する。fixtureやdocs配下に置いたというだけで秘密鍵やログを再含有しない。

生成exeも除外し、必要な `src/perflens/components/presentmon/PresentMon.exe` のみ明示的に保持する。候補PresentMonのステージ、生成CSV/ETL、依存header inventory、元ビルドlogを含む大きなローカル成果物は `artifacts/` の外部保存扱いで、まとめて追加しない。同梱バイナリの更新・リリースは別の署名・SHA・通知・SBOM・配布検証を必要とする。

`.gitignore` は既に追跡されたファイルや過去履歴を消さない。今後秘密情報を発見しても、勝手にファイル削除・untrack・履歴rewriteを行わず、対象パスと検出カテゴリを値なしで報告する。

## 初期確認の範囲と限界（2026-10-08）

連携開始時のHEADは `b5ce25e`、ローカルbranchは `master` のみで、98コミット、追跡ファイル191個、既存remoteなし、shallow cloneではなかった。GitHubアカウント `Parumezatizu` を確認し、同名repoがなかったためPrivateで作成して新規 `origin` を設定した。既存remoteの上書きはない。

全既存refから到達する657個の一意blobを確認し、655個のテキストをGitHub/Slack token、AWS access key、秘密鍵marker、秘密付きwebhook URL、資格情報らしい文字列代入のパターンで点検した。検出候補は0件だった。NULを含む既存UI PNG（1,355,604 bytes）と同梱PresentMon exe（956,768 bytes）はバイナリとして内容スキャンから除外した。

追跡ファイルと全既存refの履歴に `.env`、鍵ファイル、実行時 `.log` / `.etl` はなく、CSVは意図した4個のfixtureだけだった。追跡blobの最大サイズは上記UI PNGで、5MiB以上のblobはなかった。ignoredファイルは確認時点で約859MB、5MiB以上が33個あり、これらをGitへ追加しない。新しく追加するファイルには同じ確認を行う。

これは完全な秘密情報不存在の保証ではない。パターン外の秘密値、符号化された値、バイナリ内部、ignored local dataは網羅しておらず、認証ストアやtoken値を取得して検査したものでもない。将来の変更にはdiffと追加ファイルの点検を継続する。
