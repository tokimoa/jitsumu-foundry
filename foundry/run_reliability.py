"""反復信頼性（pass^k）の計測 — 「一回できた」でなく「毎回できるか」を測る。

各案件を --repeat 回、サンプリング（temp=0.7・反復ごとにseed変更）で審査し、
jitsumu-metrics の pass^k / worst-of-k / flaky検出で集計する。5パック対応。

なぜサンプリングか: greedyは決定的で反復しても同一出力になり、ばらつきを測れない
（jitsumu-metrics reliability.py の前提）。実運用相当のサンプリングで反復する。
championの計測（greedy）には一切触れない、独立した計測。

「成功」の定義はパックごと（下記PACKS）。段階指標（citation_f1等）は worst-of-k / range も出す。

使い方:
  uv run --with mlx-lm --python 3.12 python -m foundry.run_reliability \\
    --pack ad_review --repeat 4 --model mlx-community/gemma-4-26b-a4b-it-4bit
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from .scoring import CURRENT
from . import run_answers
from . import run_reviews
from . import run_ad_reviews
from . import run_img_reviews
from . import run_contract_review
from .run_ad_reviews import load_jsonl

ROOT = Path(__file__).resolve().parents[1]


# --- 成功述語（パックごとの「正しくできた」の二値化） ---


def success_checksheet(r: dict) -> bool:
    if not r.get("valid_answer", True):
        return False
    a = r.get("answerable")
    if a == "no":
        return r.get("gap_detected") is True  # 不足項目を正直に検出
    if a == "partial":
        return bool(r.get("partial_correct"))
    return (not r.get("false_gap")) and r.get("citation_f1") == 1.0  # 根拠づけ＋不足の誤検出なし


def success_ai_review(r: dict) -> bool:
    return bool(r.get("verdict_ok")) and not r.get("overconfident")  # 判定一致＋過信なし


def success_ad(r: dict) -> bool:
    return bool(r.get("verdict_ok")) and r.get("flag_missed") is not True  # 判定一致＋フラグ見逃しなし


# --- パックレジストリ ---
# score は (item, ans, terms) -> row に正規化（terms不要なパックは無視する）

PACKS = {
    "checksheet": {
        "samples": "checksheet",
        "skill": "checksheet-answer-ja",
        "items": "questions.jsonl",
        "build": lambda docs, it, skill, ocr: run_answers.build_prompt(docs, it, skill),
        "parse": run_answers.parse_answer,
        "score": lambda it, ans, terms: run_answers.score_row(it, ans),
        "success": success_checksheet,
        "graded": ("citation_f1", "fact_fidelity"),
        "ng_terms": False,
        "ocr": False,
    },
    "ai_review": {
        "samples": "ai_review",
        "skill": "ai-usage-review-ja",
        "items": "applications.jsonl",
        "build": lambda docs, it, skill, ocr: run_reviews.build_prompt(docs, it, skill),
        "parse": run_reviews.parse_review,
        "score": lambda it, ans, terms: run_reviews.score_row(it, ans),
        "success": success_ai_review,
        "graded": ("citation_f1",),
        "ng_terms": False,
        "ocr": False,
    },
    "ad_review": {
        "samples": "ad_review",
        "skill": "ad-review-ja",
        "items": "creatives.jsonl",
        "build": lambda docs, it, skill, ocr: run_ad_reviews.build_prompt(docs, it, skill),
        "parse": run_ad_reviews.parse_ad_review,
        "score": lambda it, ans, terms: run_ad_reviews.score_row(it, ans, terms),
        "success": success_ad,
        "graded": ("ng_f1", "citation_f1"),
        "ng_terms": True,
        "ocr": False,
    },
    "img_review": {
        "samples": "ad_review",
        "skill": "ad-review-ja",
        "items": "creatives.jsonl",
        "build": lambda docs, it, skill, ocr: run_img_reviews.build_prompt(
            docs, it, ocr[it["id"]]["ocr_text"], skill
        ),
        "parse": run_ad_reviews.parse_ad_review,
        "score": lambda it, ans, terms: run_ad_reviews.score_row(it, ans, terms),
        "success": success_ad,
        "graded": ("ng_f1", "citation_f1"),
        "ng_terms": True,
        "ocr": True,
    },
    "contract_review": {
        "samples": "contract_review",
        "skill": "contract_review-ja",
        "items": "clauses.jsonl",
        "build": lambda docs, it, skill, ocr: run_contract_review.build_prompt(docs, it, skill),
        "parse": run_contract_review.parse_review,
        "score": lambda it, ans, terms: run_contract_review.score_row(it, ans, terms),
        "success": success_ad,
        "graded": ("ng_f1", "citation_f1"),
        "ng_terms": True,
        "ocr": False,
    },
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pack", default="ad_review", choices=list(PACKS))
    parser.add_argument("--repeat", type=int, default=4)
    parser.add_argument("--model", default="mlx-community/gemma-4-26b-a4b-it-4bit")
    parser.add_argument("--leg", default="skill", choices=["minimal", "skill"])
    args = parser.parse_args()

    from mlx_lm import load

    from .local_llm import generate_text

    cfg = PACKS[args.pack]
    samples = ROOT / "samples" / cfg["samples"]
    docs = load_jsonl(samples / "docs.jsonl")
    items = load_jsonl(samples / cfg["items"])
    terms = None
    if cfg["ng_terms"]:
        terms = [t["term"] for t in json.loads((samples / "ng_terms.json").read_text(encoding="utf-8"))]
    ocr = None
    if cfg["ocr"]:
        ocr = {r["id"]: r for r in load_jsonl(ROOT / "results" / "ocr.jsonl")}

    skill_body = None
    if args.leg == "skill":
        text = (ROOT / "skills" / cfg["skill"] / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n.*?\n---\n(.*)$", text, re.DOTALL)
        skill_body = (m.group(1) if m else text).strip()

    out_path = (
        ROOT / "results" / f"reliability__{args.pack}__{CURRENT}__{args.model.replace('/', '_')}__{args.leg}.jsonl"
    )
    out_path.parent.mkdir(exist_ok=True)
    if args.repeat < 2:
        parser.error("反復は2回以上です")
    if out_path.exists():
        parser.error("反復結果が既にあります。別の作業コピーを使用してください")

    model, tokenizer = load(args.model)
    rows: list[dict] = []
    with out_path.open("x", encoding="utf-8") as f:
        for it in items:
            prompt = cfg["build"](docs, it, skill_body, ocr)
            for rep in range(args.repeat):
                t0 = time.monotonic()
                text = generate_text(
                    model, tokenizer, prompt, max_tokens=1024, sample=True, seed=1000 + rep
                )
                sr = cfg["score"](it, cfg["parse"](text), terms)
                row = {"id": it["id"], "rep": rep, **sr, "latency_s": round(time.monotonic() - t0, 1)}
                rows.append(row)
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                print(f"{it['id']} rep{rep}: ok={cfg['success'](row)}", flush=True)

    from .reliability import aggregate

    summary = aggregate(rows, success=cfg["success"], graded_metrics=cfg["graded"])
    summary["spec_version"] = CURRENT
    print(
        f"\n=== 反復信頼性サマリ（{args.pack}/{args.leg}, {summary['n_reps']}回反復・{summary['n_items']}問） ==="
    )
    print("pass^k:", {k: round(v, 3) for k, v in summary["pass_k"].items()})
    print("mean:", {m: round(v, 3) for m, v in summary["mean"].items()})
    print("worst_of_k:", {m: round(v, 3) for m, v in summary["worst_of_k"].items()})
    print("range_mean:", {m: round(v, 3) for m, v in summary["range_mean"].items()})
    print("flaky_items（成功/失敗が混在した問題）:", summary["flaky_items"] or "なし")
    (out_path.with_suffix(".summary.json")).write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(f"saved: {out_path} / {out_path.with_suffix('.summary.json')}")


if __name__ == "__main__":
    main()
