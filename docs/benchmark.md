# 実測を読み、自分の出力を採点する

公開表は v1、手元の回答は既定で v2 です。[採点の変更点](scoring.md) · [失敗事例集](failures.md)

## 一致率だけで決めない

```sh
python -m foundry.bench --pack ad_review
python -m foundry.bench --pack ad_review --case c09
python -m foundry.bench --pack contract_review --case t09
```

最初のコマンドで gpt-oss の 2 行を見てください。スキルを追加すると、見逃しは c10 から c13・c14 に変わりました。c14 は「日本一」を修正しても、通常価格での販売実績がないという別の確認事項が残る広告です。直った案件と、新たに漏れた案件を別々に数えます。

| 広告文のモデル | 判定一致（15 件中） | リスク区分の見逃し（7 件中） | 指示追加後の見逃し ID |
|---|---:|---:|---|
| gemma | 14 → 13 | 0 → 0 | なし |
| gpt-oss | 11 → 12 | 1 → 2 | c13、c14 |
| swallow | 11 → 10 | 1 → 5 | c09、c10、c11、c13、c14 |

**判定一致と合格は異なります。** たとえば swallow の指示追加後の c11 は「リスクフラグ」という判定は一致しましたが、必要な区分を取り違えたため不合格です。合格は 9/15。保留された案件でも採点で見逃しが付くことがあります。[c09 の判定の変化](evaluation.md) も参照してください。

同じ広告を画像にした実験では、gemma の指示追加後の判定一致はテキスト版と同じ 13/15。見逃しは 0/7 から 2/7 に増えました。c11 は区分の誤記、c14 は出力キーの破損です。当初の集計では理由文からも区分を拾い 1/7 でした。ここでは 2026-07-21 の修正を反映し、risk_flags 欄で区分を確認できない c14 も見逃しに含めます。これだけでは OCR が原因だとは言えません。

## 同じ入力でも判断は揺れるか

```sh
python -m foundry.bench
```

各パック末尾は別の反復実験です。gemma にスキルを渡し、温度 0.7、top_p 0.95、seed 1000〜1003 で各 4 回。画像の OCR は固定しました。pass^1 は 1 回の成功率、pass^4 は 4 回とも成功する割合の推定です。各問で成功数 c、反復数 n として C(c,k)/C(n,k) を求め、問題間で平均します。

| 業務 | pass^1 | pass^4 | 成功と失敗が混在 |
|---|---:|---:|---|
| 質問票 | 1.000 | 1.000 | なし |
| AI 利用申請 | 0.857 | 0.857 | なし |
| 広告文 | 0.867 | 0.867 | なし |
| 画像広告 | 0.867 | 0.867 | なし |
| 契約条項 | 0.854 | 0.833 | t09 |

[t09](../samples/contract_review/clauses.jsonl) は検収から 90 日後に支払う条項で、4 回のうち成功は最後の 1 回だけでした。反対に、毎回失敗しても「混在なし」になります。ここで測るのは合否の一貫性で、生成文の同一性は測りません。

## どの記録を使っているか

2026-07-20〜21 のローカル実験。会社・規程・原稿・期待判定は教材用に作ったものです。小標本で、指示の改訂にも使った事例を含みます。未知の業務での性能やモデル全般の順位には一般化できません。

- 単発実験は規程、対象文、JSON 形式を共通にし、minimal はそのまま、skill は [作業指示](../skills) を追加。gemma は mlx-community/gemma-4-26b-a4b-it-4bit の greedy。gpt-oss は gpt-oss-20b-MLX-MXFP4、swallow は GPT-OSS-Swallow-20B-RL-v0.1-MLX-MXFP4。後二者の harmony 形式では温度 1.0、top_p 1.0、seed 42。画像は Sarashina2.2-OCR で抽出してから審査。契約条項は gemma のみです。
- [measurements](../measurements) は 1 行 1 案件。単発 480 件の保存回答を再採点し、当時の合否・見逃しと照合しました。pass は合否、match は判定一致、miss は必要な区分の見逃しです。該当しない項目は省略。repeat は別実験 352 回分の採点記録から抽出した 4 回の合否です。生出力、端末情報、モデルの重みは含みません。再集計から新しい指示の効果は分かりません。
- 過去の採点 v1 では質問票を回答可・一部可・資料なしに分けます。回答可なら引用文書 ID の F1 が 1 で不足の誤申告なし、一部可なら必要文書を含み不足に言及、資料なしなら「記載なし」を選ぶことが条件です。文章の全事実や引用箇所の妥当性までは保証しません。広告・契約の区分はキーワード照合で、表記ゆれや否定文を完全には処理できません。

## 自分のモデルの回答を採点する

外部サービスは不要です。指定パックの全 ID について、1 行 1 件で id と raw（回答 JSON を文字列にしたもの）を用意します。正解は samples 内から採点時に読みます。提出側で正解や採点値を書いても使いません。

```json
{"id":"c01","raw":"{\"verdict\":\"承認\",\"citations\":[\"doc-7\"],\"risk_flags\":[],\"ng_terms\":[]}"}
```

回答の各項目と id を同じ階層に書くこともできます。[同梱の合成例](../samples/ad_review/synthetic.jsonl) で試してください。

```sh
python -m foundry.bench --pack ad_review --answers samples/ad_review/synthetic.jsonl
```

failed は合格条件を満たさなかった ID、missed は必要な区分を見逃した ID です。合成例では failed は c10・c11、missed は空です。実際の比較では両条件の ID をそろえて、失敗の増減とその理由を調べます。

## 任意の再推論

対応 Mac で MLX・mlx-lm と利用条件を確認したモデルを用意済みの場合に限ります。下のパスは手元のモデルに置き換えます。モデルの取得はデモに含みません。単発ランナーは既存 ID をスキップするので、条件を変えるときは別の作業コピーを使います。反復ランナーは同名ファイルへの上書きを拒否します。

```sh
python -m foundry.run_ad_reviews --leg minimal --model ./models/local
python -m foundry.run_ad_reviews --leg skill --model ./models/local
python -m foundry.run_reliability --pack ad_review --repeat 4 --leg skill --model ./models/local
```

| --pack | 単発ランナー | 入力 |
|---|---|---|
| checksheet | [run_answers](../foundry/run_answers.py) | [質問票](../samples/checksheet/questions.jsonl) |
| ai_review | [run_reviews](../foundry/run_reviews.py) | [申請](../samples/ai_review/applications.jsonl) |
| ad_review | [run_ad_reviews](../foundry/run_ad_reviews.py) | [広告文](../samples/ad_review/creatives.jsonl) |
| img_review | [run_img_reviews](../foundry/run_img_reviews.py) | [画像一覧](../samples/img_review/manifest.jsonl) |
| contract_review | [run_contract_review](../foundry/run_contract_review.py) | [条項](../samples/contract_review/clauses.jsonl) |

画像は各自の OCR で読み、id と ocr_text を含む 15 行の JSONL を用意し、先に `python -m foundry.ocr_input my_ocr.jsonl` を実行します。OCR の商品名保持と禁止語の再現率は results/ocr.jsonl に記録します。bench の画像採点は後段の判断だけを対象にします。

[トップへ戻る](../README.md)
