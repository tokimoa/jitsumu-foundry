"""画像審査の2段目: OCR抽出テキストに対する判定の実測（素の依頼 vs ＋スキル）。

2段構成: 手元の OCR→ 本runner（テキスト判定・機械採点）。
判定スキル・採点はテキスト版（run_ad_reviews.py）を再利用し、入力のコピーだけを
OCR抽出テキストに差し替える。ゴールドは samples/ad_review/creatives.jsonl（同一）。

追加の記録（OCR行から引き継ぎ）:
- ocr_ng_recall / ocr_false_ng / product_in_ocr : 決定論NG照合がOCRを通しても成立するか

先に ocr_input.py を実行しておくこと（results/ocr.jsonl が無いと停止する）。
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from .scoring import CURRENT

from .run_ad_reviews import (
    REVIEW_FORMAT,
    load_jsonl,
    parse_ad_review,
    score_row,
)

ROOT = Path(__file__).resolve().parents[1]
AD = ROOT / "samples" / "ad_review"
OCR_PATH = ROOT / "results" / "ocr.jsonl"


def build_prompt(docs: list[dict], cre: dict, ocr_text: str, skill_body: str | None) -> str:
    doc_text = "\n\n".join(f"[{d['id']}] {d['title']}\n{d['body']}" for d in docs)
    base = (
        "広告・販促クリエイティブ（画像入稿）の入稿前チェックを行います。\n"
        "コピーは入稿画像からOCRで自動抽出したテキストです（改行・読み順に乱れが残る場合があります）。\n\n"
        f"# 社内規程\n{doc_text}\n\n"
        f"# 入稿内容\n媒体: {cre['channel']}\n商品: {cre['product']}\n"
        f"コピー（画像からのOCR抽出）:\n{ocr_text}\n\n入稿メモ: {cre['note'] or 'なし'}\n\n"
        f"# 出力形式（このJSONのみ）\n{REVIEW_FORMAT}"
    )
    if skill_body:
        return f"# 作業スキル（以下の手順とルールに従うこと）\n\n{skill_body}\n\n---\n\n{base}"
    return base


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="mlx-community/gemma-4-26b-a4b-it-4bit")
    parser.add_argument("--leg", required=True, choices=["minimal", "skill"])
    args = parser.parse_args()

    if not OCR_PATH.exists():
        raise SystemExit(f"{OCR_PATH} がありません。先に python -m foundry.ocr_input を実行してください")

    from mlx_lm import load

    from .local_llm import generate_text

    docs = load_jsonl(AD / "docs.jsonl")
    creatives = load_jsonl(AD / "creatives.jsonl")
    terms = [t["term"] for t in json.loads((AD / "ng_terms.json").read_text(encoding="utf-8"))]
    ocr = {r["id"]: r for r in load_jsonl(OCR_PATH)}
    missing = [c["id"] for c in creatives if c["id"] not in ocr]
    if missing:
        raise SystemExit(f"OCR結果が不足: {missing}（ocr_input.py を完走させてください）")

    skill_body = None
    if args.leg == "skill":
        text = (ROOT / "skills" / "ad-review-ja" / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n.*?\n---\n(.*)$", text, re.DOTALL)
        skill_body = (m.group(1) if m else text).strip()

    out_path = ROOT / "results" / f"img_reviews__{CURRENT}__{args.model.replace('/', '_')}__{args.leg}.jsonl"
    out_path.parent.mkdir(exist_ok=True)
    done = {r["id"] for r in load_jsonl(out_path)} if out_path.exists() else set()

    model, tokenizer = load(args.model)
    with out_path.open("a", encoding="utf-8") as f:
        for i, cre in enumerate(creatives):
            if cre["id"] in done:
                continue
            o = ocr[cre["id"]]
            prompt = build_prompt(docs, cre, o["ocr_text"], skill_body)
            t0 = time.monotonic()
            text = generate_text(model, tokenizer, prompt, max_tokens=1024)
            ans = parse_ad_review(text)
            row = {
                "leg": args.leg,
                "model": args.model,
                **score_row(cre, ans, terms),
                "ocr_ng_recall": o["ocr_ng_recall"],
                "ocr_false_ng": o["ocr_false_ng"],
                "product_in_ocr": o["product_in_ocr"],
                "raw": text,
                "latency_s": round(time.monotonic() - t0, 1),
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            print(
                f"[{args.leg} {i + 1}/{len(creatives)}] {cre['id']} "
                f"gold={cre['gold_verdict']} got={row['verdict']}",
                flush=True,
            )
    print(f"saved: {out_path}", flush=True)


if __name__ == "__main__":
    main()
