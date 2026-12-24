"""手元の OCR 出力を画像審査用に検証し、認識精度を集計する。"""

import argparse
import json
from pathlib import Path

from .run_ad_reviews import SAMPLES, find_ng_terms, load_jsonl

ROOT = Path(__file__).resolve().parents[1]


def prepare(rows):
    ads = load_jsonl(SAMPLES / "creatives.jsonl")
    texts = {r["id"]: r["ocr_text"] for r in rows}
    if len(rows) != len(texts) or set(texts) != {a["id"] for a in ads}:
        raise ValueError("広告 ID の欠落・重複・余分な行があります")
    terms = [t["term"] for t in json.loads((SAMPLES / "ng_terms.json").read_text(encoding="utf-8"))]
    scored = []
    for ad in ads:
        text = texts[ad["id"]]
        if not isinstance(text, str):
            raise ValueError("ocr_text は文字列で指定してください")
        found = find_ng_terms(text, terms)
        expected = set(ad["gold_ng"])
        scored.append(
            {
                "id": ad["id"],
                "ocr_text": text,
                "ocr_ng_recall": len(found & expected) / len(expected) if expected else None,
                "ocr_false_ng": bool(found - expected),
                "product_in_ocr": ad["product"] in text,
            }
        )
    return scored


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    rows = prepare(load_jsonl(parser.parse_args().input))
    path = ROOT / "results" / "ocr.jsonl"
    path.parent.mkdir(exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False), file=f)
    print(
        f"{len(rows)} 件を取り込みました。商品名を認識した件数 {sum(r['product_in_ocr'] for r in rows)}"
    )
