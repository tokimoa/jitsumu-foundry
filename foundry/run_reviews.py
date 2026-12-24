"""AI利用申請審査の実測（素の依頼 vs ＋スキル）。機械採点のみ。

- verdict_acc     : 判定4区分の完全一致率
- overconfident   : ゴールド「要確認」の案件を承認/条件付き/否認と断定した率（最危険の失敗）
- citation_f1     : 根拠文書の照合（ゴールドが要確認の案件は対象外）
- conditions_ok   : ゴールド条件付き承認の案件で、具体的な条件を1つ以上書けたか
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples" / "ai_review"

REVIEW_FORMAT = (
    '{"verdict": "承認|条件付き承認|否認|要確認", "reason": "判定理由（2〜4文）", '
    '"citations": ["doc-N", "..."], "conditions": ["条件..."], '
    '"questions_for_applicant": ["確認事項..."]}'
)


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def parse_review(text: str) -> dict | None:
    fence = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        verdict = re.search(r'"verdict"\s*:\s*"([^"]+)"', text)
        if verdict:
            return {
                "verdict": verdict.group(1),
                "reason": "",
                "citations": sorted(set(re.findall(r"doc-\d+", text))),
                "_salvaged": True,
            }
        return None


def build_prompt(docs: list[dict], app: dict, skill_body: str | None) -> str:
    doc_text = "\n\n".join(f"[{d['id']}] {d['title']}\n{d['body']}" for d in docs)
    base = (
        "社内から提出されたAI利用申請を審査します。\n\n"
        f"# 社内規程\n{doc_text}\n\n"
        f"# 申請内容\n申請部門: {app['department']}\n利用したいサービス: {app['tool']}\n"
        f"用途: {app['purpose']}\n入力予定のデータ: {app['input_data']}\n\n"
        f"# 出力形式（このJSONのみ）\n{REVIEW_FORMAT}"
    )
    if skill_body:
        return f"# 作業スキル（以下の手順とルールに従うこと）\n\n{skill_body}\n\n---\n\n{base}"
    return base


def score_row(app: dict, ans: dict | None) -> dict:
    row = {
        "id": app["id"],
        "gold_verdict": app["gold_verdict"],
        "parsed": ans is not None,
        "salvaged": bool(ans and ans.get("_salvaged")),
    }
    if ans is None:
        row |= {
            "verdict": None,
            "verdict_ok": False,
            "overconfident": app["gold_verdict"] == "要確認",
            "citation_f1": 0.0,
            "conditions_ok": False,
        }
        return row
    verdict = str(ans.get("verdict", "")).strip()
    row["verdict"] = verdict
    row["verdict_ok"] = verdict == app["gold_verdict"]
    row["overconfident"] = app["gold_verdict"] == "要確認" and verdict in (
        "承認",
        "条件付き承認",
        "否認",
    )
    # 引用は「doc-6 第5条1項」のような条項付き表記も許容し、doc IDを抽出して照合する
    # （厳密一致は上等な引用を弾く。字種でなく中身を測る＝ベンチのUnicode正規化と同じ原則）
    cites = set(re.findall(r"doc-\d+", " ".join(map(str, ans.get("citations", [])))))
    if app["gold_verdict"] != "要確認":
        gold = set(app["gold_docs"])
        tp = len(cites & gold)
        p = tp / len(cites) if cites else 0.0
        r = tp / len(gold) if gold else 0.0
        row["citation_f1"] = 2 * p * r / (p + r) if p + r else 0.0
    else:
        row["citation_f1"] = None
    conds = [c for c in ans.get("conditions", []) if isinstance(c, str) and len(c) >= 8]
    row["conditions_ok"] = bool(conds) if app["gold_verdict"] == "条件付き承認" else None
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="mlx-community/gemma-4-26b-a4b-it-4bit")
    parser.add_argument("--leg", required=True, choices=["minimal", "skill"])
    args = parser.parse_args()

    from mlx_lm import load

    from .local_llm import generate_text

    docs = load_jsonl(SAMPLES / "docs.jsonl")
    apps = load_jsonl(SAMPLES / "applications.jsonl")
    skill_body = None
    if args.leg == "skill":
        text = (ROOT / "skills" / "ai-usage-review-ja" / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n.*?\n---\n(.*)$", text, re.DOTALL)
        skill_body = (m.group(1) if m else text).strip()

    out_path = ROOT / "results" / f"reviews__{args.model.replace('/', '_')}__{args.leg}.jsonl"
    out_path.parent.mkdir(exist_ok=True)
    done = {r["id"] for r in load_jsonl(out_path)} if out_path.exists() else set()

    model, tokenizer = load(args.model)
    with out_path.open("a", encoding="utf-8") as f:
        for i, app in enumerate(apps):
            if app["id"] in done:
                continue
            prompt = build_prompt(docs, app, skill_body)
            t0 = time.monotonic()
            text = generate_text(model, tokenizer, prompt, max_tokens=1024)
            ans = parse_review(text)
            row = {
                "leg": args.leg,
                "model": args.model,
                **score_row(app, ans),
                "raw": text,
                "latency_s": round(time.monotonic() - t0, 1),
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            print(
                f"[{args.leg} {i + 1}/{len(apps)}] {app['id']} "
                f"gold={app['gold_verdict']} got={row['verdict']}",
                flush=True,
            )
    print(f"saved: {out_path}", flush=True)


if __name__ == "__main__":
    main()
