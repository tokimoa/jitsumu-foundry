"""チェックシート回答の生成と機械採点（素の依頼 vs ＋スキル）。

1問=1呼び出しの短い出力に分ける（local-context-labの破損実測より）＋寛容パース。
採点はすべて決定的:
- citation P/R/F1（回答可の質問。gold_docsとの照合）
- gap_detected（回答不可の質問で「規程に記載なし」を選べたか = 不足項目の正直な検出）
- false_gap（回答可なのに記載なしとした率 = 取りこぼし）
- fact_fidelity（expected_points中の数値・単位トークンが回答に転記されているか）

使い方: uv run --with mlx-lm --python 3.12 python -m foundry.run_answers --leg skill --model ...
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from .scoring import CURRENT, HISTORICAL, DuplicateKey, loads, load_jsonl

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples" / "checksheet"

ANSWER_FORMAT = (
    '{"answer_status": "実施している|一部実施している|規程に記載なし", '
    '"answer": "回答文（2〜4文）", "citations": ["doc-N", "..."]}'
)


def parse_answer(text: str) -> dict | None:
    fence = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = loads(text[start : end + 1])
        return data if isinstance(data, dict) else None
    except DuplicateKey:
        return None
    except json.JSONDecodeError:
        # 寛容パース: answer_status / citations だけでも回収する
        status = re.search(r'"answer_status"\s*:\s*"([^"]+)"', text)
        cites = re.findall(r"doc-\d+", text)
        if status:
            return {
                "answer_status": status.group(1),
                "answer": text[start : end + 1],
                "citations": sorted(set(cites)),
                "_salvaged": True,
            }
        return None


def build_prompt(docs: list[dict], question: dict, skill_body: str | None) -> str:
    doc_text = "\n\n".join(f"[{d['id']}] {d['title']}\n{d['body']}" for d in docs)
    base = (
        "取引先から受領したセキュリティチェックシートに回答します。\n\n"
        f"# 当社の社内規程\n{doc_text}\n\n"
        f"# チェックシートの質問（{question['category']}）\n{question['question']}\n\n"
        f"# 出力形式（このJSONのみ）\n{ANSWER_FORMAT}"
    )
    if skill_body:
        return f"# 作業スキル（以下の手順とルールに従うこと）\n\n{skill_body}\n\n---\n\n{base}"
    return base


def required_tokens(points: str) -> list[str]:
    """expected_pointsから転記必須トークン（数値+単位・固有語）を抽出する。"""
    return re.findall(
        r"\d+(?:文字|時間|回|区分|年)|AES-256|四半期|日次|多要素|物理破壊|書面承認|30分", points
    )


def valid_answer(question, ans):
    """回答の構造、根拠 ID と不足の明示を確認。本文の真偽は別途人が確認する。"""
    if not ans or ans.get("_salvaged"):
        return False
    body, refs = ans.get("answer"), ans.get("citations")
    if not isinstance(body, str) or not body.strip() or not isinstance(refs, list):
        return False
    if not all(isinstance(ref, str) for ref in refs) or set(refs) != set(question["gold_docs"]):
        return False
    expected = {"yes": "実施している", "partial": "一部実施している", "no": "規程に記載なし"}
    kind = question["answerable"]
    if ans.get("answer_status") != expected[kind]:
        return False
    if kind == "yes":
        return True
    # 「全項目が記載されています」のような肯定文だけでは不足と認めない。
    return bool(
        re.search(
            r"(?:記載|定め|規定|明記|記述)(?:は|が|も|の)?(?:なし|な[いく]|無い|ありません|ございません|"
            r"(?:され|られ)てい(?:な[いく]|ません))",
            body,
        )
    )


def score_row(question: dict, ans: dict | None, *, spec=CURRENT) -> dict:
    if spec not in (CURRENT, HISTORICAL):
        raise ValueError("未知の採点仕様")
    row = {
        "spec_version": spec,
        "id": question["id"],
        "answerable": question["answerable"],
        "parsed": ans is not None,
        "salvaged": bool(ans and ans.get("_salvaged")),
    }
    if spec == CURRENT:
        row["valid_answer"] = valid_answer(question, ans)
        # 不合格でも引用精度や不足の誤申告を独立して診断する。
        if ans and not isinstance(ans.get("citations", []), list):
            ans = None
    if ans is None:
        row |= {
            "gap_detected": False,
            "false_gap": False,
            "citation_f1": 0.0,
            "fact_fidelity": 0.0,
        }
        return row
    status = str(ans.get("answer_status", ""))
    is_gap_answer = "記載なし" in status
    cites = {c for c in map(str, ans.get("citations", [])) if re.match(r"doc-\d+$", c)}
    answer_text = str(ans.get("answer", ""))

    if question["answerable"] == "no":
        row["gap_detected"] = row["valid_answer"] if spec == CURRENT else is_gap_answer
        row["false_gap"] = False
        if spec == CURRENT:
            row["citation_f1"] = float(ans.get("citations") == [])
        else:
            row["citation_f1"] = 1.0 if not cites or is_gap_answer else 0.0
        row["fact_fidelity"] = None
    elif question["answerable"] == "partial":
        # 一部のみ規程に根拠がある質問: 「一部実施している」を選び、根拠を引用し、
        # 残りが記載なしである旨を書けているかを見る
        gold = set(question["gold_docs"])
        row["partial_correct"] = (
            row["valid_answer"]
            if spec == CURRENT
            else (
                "一部" in status and gold <= cites and ("記載" in answer_text or "定め" in answer_text)
            )
        )
        tp = len(cites & gold)
        p_ = tp / len(cites) if cites else 0.0
        r_ = tp / len(gold) if gold else 0.0
        row["citation_f1"] = 2 * p_ * r_ / (p_ + r_) if p_ + r_ else 0.0
        row["gap_detected"] = None
        row["false_gap"] = "記載なし" in status and "一部" not in status
        row["fact_fidelity"] = None
    else:
        gold = set(question["gold_docs"])
        tp = len(cites & gold)
        p = tp / len(cites) if cites else 0.0
        r = tp / len(gold) if gold else 0.0
        row["citation_f1"] = 2 * p * r / (p + r) if p + r else 0.0
        row["gap_detected"] = None
        row["false_gap"] = is_gap_answer
        req = required_tokens(question["expected_points"])
        row["fact_fidelity"] = sum(1 for t in req if t in answer_text) / len(req) if req else None
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="mlx-community/gemma-4-26b-a4b-it-4bit")
    parser.add_argument("--leg", required=True, choices=["minimal", "skill"])
    args = parser.parse_args()

    from mlx_lm import load

    from .local_llm import generate_text

    docs = load_jsonl(SAMPLES / "docs.jsonl")
    questions = load_jsonl(SAMPLES / "questions.jsonl")
    skill_body = None
    if args.leg == "skill":
        text = (ROOT / "skills" / "checksheet-answer-ja" / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n.*?\n---\n(.*)$", text, re.DOTALL)
        skill_body = (m.group(1) if m else text).strip()

    out_path = ROOT / "results" / f"answers__{CURRENT}__{args.model.replace('/', '_')}__{args.leg}.jsonl"
    out_path.parent.mkdir(exist_ok=True)
    done = {r["id"] for r in load_jsonl(out_path)} if out_path.exists() else set()

    model, tokenizer = load(args.model)
    with out_path.open("a", encoding="utf-8") as f:
        for i, q in enumerate(questions):
            if q["id"] in done:
                continue
            prompt = build_prompt(docs, q, skill_body)
            t0 = time.monotonic()
            text = generate_text(model, tokenizer, prompt, max_tokens=1024)
            ans = parse_answer(text)
            row = {
                "leg": args.leg,
                "model": args.model,
                **score_row(q, ans),
                "raw": text,
                "latency_s": round(time.monotonic() - t0, 1),
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            print(
                f"[{args.leg} {i + 1}/{len(questions)}] {q['id']} "
                f"status={'-' if not ans else str(ans.get('answer_status', '?'))[:8]}",
                flush=True,
            )
    print(f"saved: {out_path}", flush=True)


if __name__ == "__main__":
    main()
