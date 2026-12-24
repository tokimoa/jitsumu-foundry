# 出典と利用範囲

- コード・指示書・教材は [MIT License](LICENSE) で提供します。架空の会社・広告・契約条項・審査基準を使った教育用の例です。広告画像は同じ架空の原稿をレイアウトしたものです。フォントファイルは同梱しません。
- [foundry/reliability.py](foundry/reliability.py) は [tokimoa/jitsumu-metrics の参照実装](https://github.com/tokimoa/jitsumu-metrics/blob/1f6991eff128d3c95aeabbef579b1a903dd2063e/src/jitsumu_metrics/reliability.py) と同じ実装です。Copyright (c) 2026 tokimoa、同じ MIT License が適用されます。
- measurements は架空入力で得た採点の記録です。モデルの重み、生成文の原本、OCR の抽出結果、外部サービスの利用権は含みません。再推論する場合は各モデルの条件を別途確認してください。

## 同梱版の管理

[広告審査の指示書](skills/ad-review-ja/SKILL.md) は [jitsumu-skills のこの版](https://github.com/tokimoa/jitsumu-skills/blob/ab516cbd45de9b05d4d2a9a8ffe804725a971735/skills/ad-review-ja/SKILL.md) と一致します。採点実装と指示書はオフライン利用のため同梱し、[テスト](tests/test_sources.py) で内容の変更を検知します。

更新時は取得元のコミットを選び、差分と利用条件を確認します。テスト内の SHA-256 は取得元のファイルから LF 改行で計算し、リンクと合わせて更新します。実測と異なる版の指示書を試す場合は、当時の指示書を残して結果を区別してください。
