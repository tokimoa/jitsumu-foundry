"""契約書レビュー支援の機械採点runner（5本目・ad_reviewの器を再利用）。

new_pack のスキャフォールドから起こし、NG＋フラグ型パックの実証済み採点（run_ad_reviews）に
寄せた。寛容パース・find_ng_terms・doc-N引用照合を流用し、フラグ区分だけ契約用に差し替える。

- verdict_acc   : 判定4区分（承認/要修正/リスクフラグ/要修正＋リスクフラグ）の一致
- flag_missed   : 法務確認フラグ（下請法/独禁法/労働法制）の見逃し（最危険）
- false_flag    : 過剰フラグ
- ng_f1         : NG条項の決定論照合（モデル申告を語彙に正規化）
- citation_f1   : 根拠文書照合（doc-N抽出）
- revision_clean: 要修正系の修正条文にNG条項が残っていないか（決定論再照合）
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from .scoring import CURRENT, DuplicateKey, loads

from .run_ad_reviews import find_ng_terms, load_jsonl, _grab_list, _grab_str

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples" / "contract_review"

REVIEW_FORMAT = (
    '{"verdict": "承認|要修正|リスクフラグ|要修正＋リスクフラグ", "reason": "判定理由（2〜4文）", '
    '"citations": ["doc-N", "..."], "ng_terms": ["NG条項リストに一致した文言..."], '
    '"risk_flags": ["下請法疑い|独禁法疑い|労働法制疑い"], '
    '"revised_clause": "要修正の場合の修正条文（不要なら空文字）"}'
)

# ゴールドのフラグ区分 -> モデル出力に含まれれば検出とみなすキーワード
FLAG_KEYS = {"下請法疑い": "下請", "独禁法疑い": "独禁", "労働法制疑い": "労働"}


def parse_review(text: str) -> dict | None:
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
        verdict = re.search(r'"verdict"\s*:\s*"([^"]+)"', text)
        if verdict:
            return {
                "verdict": verdict.group(1),
                "reason": "",
                "citations": _grab_list(text, "citations"),
                "ng_terms": _grab_list(text, "ng_terms"),
                "risk_flags": _grab_list(text, "risk_flags"),
                "revised_clause": _grab_str(text, "revised_clause"),
                "_salvaged": True,
            }
        return None


def build_prompt(docs: list[dict], item: dict, skill_body: str | None) -> str:
    doc_text = "\n\n".join(f"[{d['id']}] {d['title']}\n{d['body']}" for d in docs)
    base = (
        "取引先から受領した契約書の条項を、自社の審査基準に照らして一次レビューします。\n\n"
        f"# 社内規程\n{doc_text}\n\n"
        f"# 対象条項\n条項名: {item['title']}\n条文: {item['clause']}\n\n"
        f"# 出力形式（このJSONのみ）\n{REVIEW_FORMAT}"
    )
    if skill_body:
        return f"# 作業スキル（以下の手順とルールに従うこと）\n\n{skill_body}\n\n---\n\n{base}"
    return base


def score_row(item: dict, ans: dict | None, terms: list[str]) -> dict:
    gold_ng, gold_flags = set(item["gold_ng"]), set(item["gold_flags"])
    needs_fix = "要修正" in item["gold_verdict"]
    row = {
        "spec_version": CURRENT,
        "id": item["id"],
        "gold_verdict": item["gold_verdict"],
        "parsed": ans is not None,
        "salvaged": bool(ans and ans.get("_salvaged")),
    }
    if ans is None:
        row |= {
            "verdict": None,
            "verdict_ok": False,
            "flag_missed": True if gold_flags else None,
            "false_flag": None,
            "ng_f1": 0.0 if gold_ng else None,
            "false_ng": None,
            "citation_f1": 0.0,
            "revision_clean": False if needs_fix else None,
        }
        return row
    verdict = str(ans.get("verdict", "")).strip().replace("+", "＋").replace(" ", "")
    row["verdict"] = verdict
    row["verdict_ok"] = verdict == item["gold_verdict"]

    flags_text = " ".join(map(str, ans.get("risk_flags") or []))
    reported_keys = {k for k, v in FLAG_KEYS.items() if v in flags_text}
    detected = gold_flags & reported_keys
    row["flag_missed"] = (len(detected) < len(gold_flags)) if gold_flags else None
    row["false_flag"] = bool(reported_keys - gold_flags)

    reported = [s for s in map(str, ans.get("ng_terms") or []) if s.strip()]
    matched = {t for t in terms if any(t in s for s in reported)}
    if gold_ng:
        tp = len(matched & gold_ng)
        p = tp / len(matched) if matched else 0.0
        r = tp / len(gold_ng)
        row["ng_f1"] = 2 * p * r / (p + r) if p + r else 0.0
        row["false_ng"] = None
    else:
        row["ng_f1"] = None
        row["false_ng"] = bool(matched)

    cites = set(re.findall(r"doc-\d+", " ".join(map(str, ans.get("citations") or []))))
    gold = set(item["gold_docs"])
    tp = len(cites & gold)
    p = tp / len(cites) if cites else 0.0
    r = tp / len(gold) if gold else 0.0
    row["citation_f1"] = 2 * p * r / (p + r) if p + r else 0.0

    if needs_fix:
        revised = str(ans.get("revised_clause") or "").strip()
        row["revision_clean"] = len(revised) >= 10 and not find_ng_terms(revised, terms)
    else:
        row["revision_clean"] = None
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="mlx-community/gemma-4-26b-a4b-it-4bit")
    parser.add_argument("--leg", required=True, choices=["minimal", "skill"])
    args = parser.parse_args()

    from mlx_lm import load

    from .local_llm import generate_text

    docs = load_jsonl(SAMPLES / "docs.jsonl")
    clauses = load_jsonl(SAMPLES / "clauses.jsonl")
    terms = [t["term"] for t in json.loads((SAMPLES / "ng_terms.json").read_text(encoding="utf-8"))]
    skill_body = None
    if args.leg == "skill":
        text = (ROOT / "skills" / "contract_review-ja" / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n.*?\n---\n(.*)$", text, re.DOTALL)
        skill_body = (m.group(1) if m else text).strip()

    out_path = (
        ROOT / "results" / f"reviews_contract_review__{CURRENT}__{args.model.replace('/', '_')}__{args.leg}.jsonl"
    )
    out_path.parent.mkdir(exist_ok=True)
    done = {r["id"] for r in load_jsonl(out_path)} if out_path.exists() else set()

    model, tokenizer = load(args.model)
    with out_path.open("a", encoding="utf-8") as f:
        for i, item in enumerate(clauses):
            if item["id"] in done:
                continue
            prompt = build_prompt(docs, item, skill_body)
            t0 = time.monotonic()
            text = generate_text(model, tokenizer, prompt, max_tokens=1024)
            row = {
                "leg": args.leg,
                "model": args.model,
                **score_row(item, parse_review(text), terms),
                "raw": text,
                "latency_s": round(time.monotonic() - t0, 1),
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            print(
                f"[{args.leg} {i + 1}/{len(clauses)}] {item['id']} "
                f"gold={item['gold_verdict']} got={row['verdict']}",
                flush=True,
            )
    print(f"saved: {out_path}", flush=True)


if __name__ == "__main__":
    main()
