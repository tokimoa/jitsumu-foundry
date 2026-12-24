# 失敗事例集

まず質問票で、引用先だけ正しい空回答を採点します。リポジトリのルートで実行してください。

```sh
python - <<'PY'
from foundry.bench import cases
from foundry.run_answers import score_row
from foundry.run_reliability import success_checksheet

q = next(q for q in cases("checksheet") if q["id"] == "q01")
answer = dict(answer_status="実施している", answer=" ", citations=["doc-1"])
for spec in ("v1", "v2"):
    row = score_row(q, answer, spec=spec)
    print(spec, "合格" if success_checksheet(row) else "不合格")
PY
```

結果は **v1 合格、v2 不合格**。次に空白を「取締役1名を任命しています。」に替えると両方で合格します。文面が規程どおりかは人が確認してください。

## 6 件の再発を防ぐ

| 場面 | 失敗のきっかけ | 現在の挙動と、実務で確認すること |
|---|---|---|
| 質問票の採点 | q01 の空回答、q05 の架空引用、q14 の「全項目が記載されています」 | v2 ではすべて不合格。区分、本文、引用先、不足の明示を分けて点検する |
| JSON の読み取り | 同じ回答に `"risk_flags":["薬機法疑い"]` と `"risk_flags":[]` が共存 | 重複キーを含む回答は採用せず保留。提出ファイルの行自体が壊れていれば行番号を返して停止する |
| 入稿の確定 | 直接登録した修正案に「日本一」が残る。古い下書きに空白や短すぎる案がある | 登録時に保留。保存済みの下書きも確定時に再照合し、拒否理由を監査ログに残す |
| 期日の範囲 | 「3-5日」を 3 月 5 日と解釈 | `UNRESOLVED` を返す。月日なら「3月5日」と明記する |
| うるう日 | 2027 年 12 月 1 日時点の「2月29日」を当年の暦で棄却 | 先に年を決めて 2028-02-29 と解決。年を明記した無効日は補正しない |
| 反復の集計 | 成功判定が文字列 `"false"` を返すと成功扱いになる | Metrics 0.1.2 から真偽値以外は TypeError。入力時に型を確認する |

[Foundry の回帰テスト](../tests/test_regressions.py) は `python -m unittest discover -s tests -p test_regressions.py -v` で実行できます。[期日のテスト](https://github.com/tokimoa/jitsumu-skills/blob/main/tests/test_resolve_date.py) と [集計のテスト](https://github.com/tokimoa/jitsumu-metrics/blob/main/tests/test_reliability.py) は各リポジトリで `python -m pytest -q` を実行します。

## まだ人が見つける必要のある誤り

`python -m foundry.demo failures` の miss は、辞書にない「血糖値」を AI も見落とすため下書きになります。同じ辞書を再照合しても救えません。[演習](evaluation.md) では 1 件を救う修正が別の見逃しを生む様子を試せます。

[採点仕様と互換性](scoring.md) · [広告の監査記録](ad.md) · [入口に戻る](../README.md)
