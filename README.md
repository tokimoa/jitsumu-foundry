# jitsumu-foundry

**業務を AI に任せる前に、どの失敗を止められるか試す。** 日本語の社内規程と架空の申請・広告・契約を使い、指示を足す前後の判断を比べられます。

> **広告運用の方へ**　[広告審査から模擬入稿までを 5 分で試す](docs/ad.md) ｜ [承認後に残予算が変わったら](docs/budget.md)

広告文 15 件の実験で、あるモデルの判定一致は **11 件から 12 件に改善**しました。同時に、専門家に回すべきリスクの見逃しは **7 件中 1 件から 2 件に増加**しました。どの案件が漏れたのか、手元で確かめられます。

## まず動かす

Python 3.11 以上の標準ライブラリで動作します。モデル、GPU、API キーは不要です。[ZIP で入手](https://github.com/tokimoa/jitsumu-foundry/archive/refs/heads/main.zip)する場合は展開先で最後の行だけ実行してください。

```sh
git clone https://github.com/tokimoa/jitsumu-foundry.git
cd jitsumu-foundry
python -m foundry.demo ad
```

**合成出力の再生**　原文の下書き 4 件、修正後の下書き 4 件、保留 7 件、自動送信 0 件。端末に表示される HTML で、原文から修正差分、規程、操作ログまで追えます。禁止語の照合で止まらない誤承認もあるため、人が全 15 件を確認します。

![広告 c05 の原文、修正案、規程、コードの判断、操作記録](docs/c05.png)

## 次に、失敗を再現する

| 知りたいこと | コマンド | 読み方 |
|---|---|---|
| AI が誤って承認したら？ | `python -m foundry.demo failures` | [下書きに進む誤りと、送信を拒む仕組み](docs/ad.md) |
| 指示を加えると良くなる？ | `python -m foundry.bench` | [実測の比較と採点条件](docs/benchmark.md) |
| 失敗を直したら別の案件が漏れた？ | `python -m foundry.exercise` | [1 件追加して悪い案を棄却する演習](docs/evaluation.md) |
| 手元の変更が他の業務を壊していない？ | `python -m unittest discover -s tests -v` | [テストと変更箇所の地図](AGENTS.md) |

## 5 つの業務パック

下表は過去の **Gemma 4 26B A4B・4bit** の単発実測（採点 v1）です。手元の回答は既定で v2 採点です。合格の条件は業務ごとに違います。画像広告には同じ 15 件の広告文を使っています。

| 教材 | 合格の条件 | 素の依頼 → 指示あり |
|---|---|---:|
| [質問票](samples/checksheet) | 資料の不足を伝える、または必要な根拠を引用する | 28/32 → 32/32 |
| [AI 利用申請](samples/ai_review) | 判定が一致し、確認すべき申請を断定しない | 9/14 → 12/14 |
| [広告文](samples/ad_review) | 判定が一致し、必要なリスク区分を落とさない | 14/15 → 13/15 |
| [画像広告](samples/img_review) | OCR で読んだ広告に同じ条件を適用する | 11/15 → 12/15 |
| [契約条項](samples/contract_review) | 判定が一致し、法務確認の区分を落とさない | 7/12 → 10/12 |

**実測とデモは別です。** [実測記録](measurements)は採点結果のみを収録し、再集計できます。デモは合成した出力を使い、実際に解析・登録・監査します。実媒体への送信、課金、予算変更は行いません。教材の規程は架空で、適法性を判定する用途には使えません。

[失敗事例集で空回答を採点する](docs/failures.md) · [採点仕様 v1 と v2 の違い](docs/scoring.md)

## ひとつの案件から、関連する実装まで

- **広告の修正を依頼する**　[Skills の c14 入力例](https://github.com/tokimoa/jitsumu-skills/blob/main/docs/examples.md#広告審査) を試してから、ここで `python -m foundry.bench --pack ad_review --case c14` を実行します。禁止語を消しても残る価格の論点を、過去の採点と照らし合わせます。
- **判断の揺れを調べる**　[Metrics の実行例](https://github.com/tokimoa/jitsumu-metrics#過去の実測で試す) では、同じ契約 12 件の採点から「4 回とも失敗した t05」と「合否が揺れた t09」を区別できます。

## 自分の業務で試す

[手元の出力を採点する](docs/benchmark.md) · [予算変更の段階的な導入と Codex への依頼例](docs/budget.md) · [作業指示書](skills)

関連プロジェクト　[業務別の指示書集 jitsumu-skills](https://github.com/tokimoa/jitsumu-skills) · [反復信頼性の指標 jitsumu-metrics](https://github.com/tokimoa/jitsumu-metrics)

[MIT License](LICENSE) · [出典と利用範囲](NOTICE.md)
