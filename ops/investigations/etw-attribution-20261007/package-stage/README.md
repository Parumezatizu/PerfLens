# PresentMon 候補の同梱レビュー用ステージ

**候補ステージです。正式同梱・リリース準備完了ではありません。** 製品のPresentMon、manifest、信頼ハッシュ、installerは変更していません。既存ETWセッションやプロセスへの操作は含みません。

最初に `VERIFICATION_REPORT.md` の未完了ゲートを読み、`candidate-provenance.json` の候補SHA、変更元、ビルド入力を確認してください。候補exeは独立セッションのフラグだけを追加したローカルReleaseビルドで、Authenticodeは **NotSigned** です。元の `LICENSE.txt` と `THIRD_PARTY.txt` はそのまま保持し、変更通知と追加の依存通知を別ファイルで用意しました。

## オフライン検証入口

調査担当向けにPython3.12以上を使用します。通常権限で、任意の作業ディレクトリから次のコマンドを実行できます。Linuxでは `python3`、Windowsでは利用中のPython環境のコマンドに置き換えてください。ステージを別の場所へコピーした場合はパスも置き換えます。

```sh
python3 /tmp/perflens-presentmon-package-stage-20261008/scripts/verify_stage.py --self-test
```

この入口はexeを起動せず、ネットワーク接続、UAC、SSH、ETW操作を行いません。ステージ内の相対パスを解決してハッシュとSBOM参照を確認し、一時ディレクトリの改変コピーを6種類拒否した後、一時ファイルを削除して終了します。SBOMの候補exe・通知の一意な掲載、候補packageのCONTAINS、既知SHA、provenanceの版・licenseとreportの未完了ゲートも照合します。終了コード0はステージの整合性のみを意味し、供給元の認証ではありません。失敗は非0と具体的な理由を出力します。Windowsでsymlinkを作れない環境ではその負例だけunsupportedと表示します。`checksums.json` は署名ではなく、候補exe・元通知・パッチの既知ハッシュを検証スクリプトにも固定しています。

公式SPDX2.3 schemaによる再検証は、既に `jsonschema` が使える調査用環境で追加できます。通常の検証に追加パッケージは不要です。

```sh
python3 /tmp/perflens-presentmon-package-stage-20261008/scripts/verify_stage.py --self-test --schema
```

schemaは `evidence/spdx-2.3-schema.json` に保持しており、ネットワークから読みません。schema検証を要求してライブラリがない場合は失敗を報告します。生成時にも公式schemaで検証しています。

## 内容と証拠の限界

- `candidate/`: 元候補のコピー、元通知、変更通知、追加依存通知。追加通知は `licenses/` の原文と合わせて保持してください。
- `candidate.spdx.json`: SPDX2.3の候補ファイルとビルド入力の目録。ヘッダーの `BUILD_DEPENDENCY_OF` はバイナリ中の残存コードを証明しません。静的CRT、ビルドツール、OS import librariesを区別しています。
- `evidence/`: 元JSON調査、原文バイト・SHA付きWindows読み取り記録、12ビルドlog、installed metadata、入力ヘッダーSHA、パッチ、上流/変更後の対象ソース、mainの既存検証証拠。元manifestは履歴証拠であり候補manifestではありません。
- `candidate-provenance.json` / `VERIFICATION_REPORT.md`: 署名、exact SHA、cereal1.3.2とvendored RapidJSON1.1.0、他ヘッダー入力、source archive/commit/patch、未完了ゲート。
- `scripts/read_windows_*.ps1`: 固定調査パスを読むために使用した採取ソース。公開installerではありません。`assemble_stage.py` は元repoと調査checkoutを必要とする調査用再生成スクリプトです。利用者の入口は上の `verify_stage.py` です。

ヘッダー853個の読み込みは確認しました。cerealの47個はinstalled SPDXのSHAとも一致し、RapidJSON25個をその内数として含みます。Boost787個、CLI11 16個、concurrentqueue3個です。Boost787個はboost/*全体の数で、boost-headersという一つのportから全て提供されたという意味ではありません。CLI11のmetadataは2.5.0ですが原通知内の2.2表記を改変していません。Jeff PreshingのsemaphoreのZlib通知も保持しています。未使用のRapidXML/msinttypes/Base64の原通知は証拠内に保持し、使用部品とは主張していません。

元の1,043 tracked filesのclean tree証明はmainの過去検証記録です。今回改めて照合したのは対象変更ソースと入力ハッシュで、全source archiveの再検証ではありません。外部includeは別調査checkoutのinstalled rootに依存しています。各入力のSHAは記録しましたが、完全な再現可能ビルド環境の移送ではありません。

`/MT` 静的CRTに再配布条件が不要という意味はありません。Microsoft runtimeの再配布権と必要通知、Boost全moduleの例外、最終残存コード、署名方針、最低Windowsビルド、製品pins/installer/clean-machine検証が未完了です。IndependentSessionのWin8.1+条件だけでexe全体のOS互換性は証明できません。候補と既存bundleはともにKERNEL32のSetThreadDescriptionを普通importしており、最低OSはここで新設しません。

このステージの検証終了後はmainへレビュー結果を返します。正式同梱の採否・統合・製品E2Eはmainの担当で、この入口から製品交換やセッション停止へ進む処理はありません。
