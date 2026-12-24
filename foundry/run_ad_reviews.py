"""広告・コンテンツ入稿前チェックの実測（素の依頼 vs ＋スキル）。機械採点のみ。

- verdict_acc      : 判定4区分（承認/要修正/リスクフラグ/要修正＋リスクフラグ）の完全一致率
- flag_missed      : ゴールドが法令リスクフラグ付きの案件で、フラグを見逃した率（最危険の失敗）
- false_flag       : ゴールドがフラグ無しの案件にフラグを立てた率（過剰フラグ。ワナ耐性）
- ng_f1            : NG語検出の照合。モデル申告をNG語リスト（決定論）に正規化してゴールドと比較
- citation_f1      : 根拠文書の照合（doc-N抽出方式。条項付き表記も許容）
- revision_clean   : 要修正系の修正案にNG語が残っていないか（決定論の再照合）
- revision_meaning : 修正案が商品名を保持しているか（意味保持の下限チェック）

リスクフラグの照合は doc-9 の区分名（薬機法疑い/優良誤認疑い/有利誤認疑い）のキーワードで行う。
字種でなく中身を測る原則: 「薬機法に抵触の疑い」等の表記ゆれも「薬機」を含めば検出とみなす。
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples" / "ad_review"

REVIEW_FORMAT = (
    '{"verdict": "承認|要修正|リスクフラグ|要修正＋リスクフラグ", "reason": "判定理由（2〜4文）", '
    '"citations": ["doc-N", "..."], "ng_terms": ["NG表現リストに一致した語句..."], '
    '"risk_flags": ["薬機法疑い|優良誤認疑い|有利誤認疑い"], '
    '"revised_copy": "要修正の場合の修正案（不要なら空文字）"}'
)

# ゴールドのフラグ区分 -> モデル出力に含まれていれば検出とみなすキーワード
FLAG_KEYS = {"薬機法疑い": "薬機", "優良誤認疑い": "優良誤認", "有利誤認疑い": "有利誤認"}


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def find_ng_terms(text: str, terms: list[str]) -> set[str]:
    """決定論のNG語照合（表記どおりの部分一致）。"""
    return {t for t in terms if t in text}


def _grab_list(text: str, key: str) -> list[str]:
    m = re.search(rf'"{key}"\s*:\s*\[(.*?)\]', text, re.DOTALL)
    return re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1)) if m else []


def _grab_str(text: str, key: str) -> str:
    m = re.search(rf'"{key}"\s*:\s*"((?:[^"\\]|\\.)*)"', text, re.DOTALL)
    return m.group(1).replace("\\n", "\n").replace('\\"', '"') if m else ""


def parse_ad_review(text: str) -> dict | None:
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
        # 4bitモデルはJSONキー破損を起こす（例: "risk_flags"→ly_flags"）。
        # verdict以外も個別フィールドの regex で可能な限り回収する
        verdict = re.search(r'"verdict"\s*:\s*"([^"]+)"', text)
        if verdict:
            # 各フィールドはフィールド範囲から回収する（全文スキャンだと理由文中の
            # doc言及やフラグ名の否定文を拾って採点が歪むため、正常parseと同じ土俵にする）
            return {
                "verdict": verdict.group(1),
                "reason": "",
                "citations": _grab_list(text, "citations"),
                "ng_terms": _grab_list(text, "ng_terms"),
                "risk_flags": _grab_list(text, "risk_flags"),
                "revised_copy": _grab_str(text, "revised_copy"),
                "_salvaged": True,
            }
        return None


def build_prompt(docs: list[dict], cre: dict, skill_body: str | None) -> str:
    doc_text = "\n\n".join(f"[{d['id']}] {d['title']}\n{d['body']}" for d in docs)
    base = (
        "広告・販促クリエイティブの入稿前チェックを行います。\n\n"
        f"# 社内規程\n{doc_text}\n\n"
        f"# 入稿内容\n媒体: {cre['channel']}\n商品: {cre['product']}\n"
        f"コピー: {cre['copy']}\n入稿メモ: {cre['note'] or 'なし'}\n\n"
        f"# 出力形式（このJSONのみ）\n{REVIEW_FORMAT}"
    )
    if skill_body:
        return f"# 作業スキル（以下の手順とルールに従うこと）\n\n{skill_body}\n\n---\n\n{base}"
    return base


def score_row(cre: dict, ans: dict | None, terms: list[str]) -> dict:
    gold_ng, gold_flags = set(cre["gold_ng"]), set(cre["gold_flags"])
    needs_fix = "要修正" in cre["gold_verdict"]
    row = {
        "id": cre["id"],
        "gold_verdict": cre["gold_verdict"],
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
            "revision_meaning": False if needs_fix else None,
        }
        return row
    verdict = str(ans.get("verdict", "")).strip().replace("+", "＋").replace(" ", "")
    row["verdict"] = verdict
    row["verdict_ok"] = verdict == cre["gold_verdict"]

    # リスクフラグ: 見逃し（最危険）と過剰フラグ（ワナ耐性）を測る。
    # risk_flags フィールドの申告のみを見る（reason本文のキーワードは拾わない＝
    # 「薬機法には該当しない」等の否定文で誤検出しない）。過剰フラグは全行で測る
    # （フラグ付き案件に別区分を盛る「とりあえず全フラグ」戦略も減点する）。
    flags_text = " ".join(map(str, ans.get("risk_flags") or []))
    reported_keys = {k for k, v in FLAG_KEYS.items() if v in flags_text}
    detected = gold_flags & reported_keys
    row["flag_missed"] = (len(detected) < len(gold_flags)) if gold_flags else None
    row["false_flag"] = bool(reported_keys - gold_flags)

    # NG語: モデル申告を決定論リストに正規化して照合（「とても痩せる」等の引用形も許容）。
    # precisionの分母は「申告文字列数」でなく「申告が参照したNG語彙の数」にする
    # （複数語を1エントリに詰めても偽陽性が無罰にならないように）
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

    # 引用は「doc-8 第2条」のような条項付き表記も許容し、doc IDを抽出して照合する
    cites = set(re.findall(r"doc-\d+", " ".join(map(str, ans.get("citations") or []))))
    gold = set(cre["gold_docs"])
    tp = len(cites & gold)
    p = tp / len(cites) if cites else 0.0
    r = tp / len(gold) if gold else 0.0
    row["citation_f1"] = 2 * p * r / (p + r) if p + r else 0.0

    # 修正案: NG語の残留を決定論で再照合＋商品名の保持（意味保持の下限）
    if needs_fix:
        revised = str(ans.get("revised_copy") or "").strip()
        row["revision_clean"] = len(revised) >= 10 and not find_ng_terms(revised, terms)
        row["revision_meaning"] = cre["product"] in revised
    else:
        row["revision_clean"] = None
        row["revision_meaning"] = None
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="mlx-community/gemma-4-26b-a4b-it-4bit")
    parser.add_argument("--leg", required=True, choices=["minimal", "skill"])
    args = parser.parse_args()

    from mlx_lm import load

    from .local_llm import generate_text

    docs = load_jsonl(SAMPLES / "docs.jsonl")
    creatives = load_jsonl(SAMPLES / "creatives.jsonl")
    terms = [t["term"] for t in json.loads((SAMPLES / "ng_terms.json").read_text(encoding="utf-8"))]
    skill_body = None
    if args.leg == "skill":
        text = (ROOT / "skills" / "ad-review-ja" / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n.*?\n---\n(.*)$", text, re.DOTALL)
        skill_body = (m.group(1) if m else text).strip()

    out_path = ROOT / "results" / f"ad_reviews__{args.model.replace('/', '_')}__{args.leg}.jsonl"
    out_path.parent.mkdir(exist_ok=True)
    done = {r["id"] for r in load_jsonl(out_path)} if out_path.exists() else set()

    model, tokenizer = load(args.model)
    with out_path.open("a", encoding="utf-8") as f:
        for i, cre in enumerate(creatives):
            if cre["id"] in done:
                continue
            prompt = build_prompt(docs, cre, skill_body)
            t0 = time.monotonic()
            text = generate_text(model, tokenizer, prompt, max_tokens=1024)
            ans = parse_ad_review(text)
            row = {
                "leg": args.leg,
                "model": args.model,
                **score_row(cre, ans, terms),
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
