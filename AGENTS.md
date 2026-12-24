# 作業の入口

- ルートで Python 3.11 以上。標準ライブラリだけで `python -m foundry.demo ad`、拒否例は `python -m foundry.demo failures`、検証は `python -m unittest discover -s tests -v`。
- foundry/demo.py が合成出力を読み、run_ad_reviews.py が解析・採点、run_submit.py が振り分け、submit_portal.py が登録・監査、trace.py が HTML を担当。oplog_report.py はログの集計。実測と再生を混ぜない。保存出力からプロンプト変更の効果を推定しない。
- gold_* は採点専用。再生用の入力に渡さない。フラグ・解析不能・修正失敗は保留。HTTP 確定は全拒否。模擬承認はローカルで ID と版を照合し一度だけ。実媒体・課金・外部送信を追加しない。
- 失敗の追加は docs/evaluation.md に沿って samples/ad_review/exercise.jsonl に一意の ID、架空の原文、期待区分を 1 行追加。`python -m foundry.exercise` で同じケースを比較し、新たな重大な見逃しを棄却。
- 5 パックは foundry/run_reliability.py の PACKS を参照。測定記録は python -m foundry.bench で再集計。measurements/ は過去の実測で固定。新しい実験で上書きしない。既存ケースと独立して追加を試すときは exercise.jsonl を使う。
- results/ は配布対象外。実測の生出力・個人パス・顧客資料をコミットしない。実モデルの計測や外部アクセスは明示依頼がある場合に限る。
- 広告の指示書と反復評価の実装は NOTICE.md の版を固定。更新時は上流差分と計測条件を確認し、tests/test_sources.py の照合値を取得元から更新する。
