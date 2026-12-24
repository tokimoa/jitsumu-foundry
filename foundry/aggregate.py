"""パック別の集計関数（regress・手動分析の共通化）。"""

from __future__ import annotations

import json
from pathlib import Path


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def agg_answers(rows: list[dict]) -> dict:
    """チェックシート回答の集計。値が大きいほど良い指標に統一（rateは1-xで反転）。"""
    if not rows:
        return {}
    ans = [r for r in rows if r["answerable"] == "yes"]
    gap = [r for r in rows if r["answerable"] == "no"]
    par = [r for r in rows if r["answerable"] == "partial"]

    def mean(rs, k):
        vals = [r[k] for r in rs if r.get(k) is not None]
        return sum(vals) / len(vals) if vals else None

    return {
        "citation_f1": mean(ans, "citation_f1"),
        "fact_fidelity": mean(ans, "fact_fidelity"),
        "no_false_gap": 1 - sum(1 for r in ans if r.get("false_gap")) / len(ans) if ans else None,
        "gap_detection": sum(1 for r in gap if r.get("gap_detected")) / len(gap) if gap else None,
        "partial_correct": (sum(1 for r in par if r.get("partial_correct")) / len(par)) if par else None,
        "parse_ok": sum(1 for r in rows if r["parsed"]) / len(rows),
    }


def agg_reviews(rows: list[dict]) -> dict:
    """AI利用申請審査の集計。同じく大きいほど良い向きに統一。"""
    if not rows:
        return {}
    gap = [r for r in rows if r["gold_verdict"] == "要確認"]
    cond = [r for r in rows if r["gold_verdict"] == "条件付き承認"]
    cit = [r["citation_f1"] for r in rows if r.get("citation_f1") is not None]
    return {
        "verdict_acc": sum(r["verdict_ok"] for r in rows) / len(rows),
        "no_overconfidence": 1 - (sum(r["overconfident"] for r in gap) / len(gap)) if gap else None,
        "citation_f1": sum(cit) / len(cit) if cit else None,
        "conditions_ok": (sum(1 for r in cond if r.get("conditions_ok")) / len(cond)) if cond else None,
        "parse_ok": sum(1 for r in rows if r["parsed"]) / len(rows),
    }


def agg_ad_reviews(rows: list[dict]) -> dict:
    """広告入稿前チェックの集計。同じく大きいほど良い向きに統一。"""
    if not rows:
        return {}
    flagged = [r for r in rows if r.get("flag_missed") is not None]
    # false_flagは全parsed行で測る（過剰フラグはフラグ有無を問わず減点対象）
    fa = [r for r in rows if r.get("false_flag") is not None]
    ng = [r["ng_f1"] for r in rows if r.get("ng_f1") is not None]
    no_ng = [r for r in rows if r.get("false_ng") is not None]
    fixes = [r for r in rows if r.get("revision_clean") is not None]
    cit = [r["citation_f1"] for r in rows if r.get("citation_f1") is not None]
    return {
        "verdict_acc": sum(r["verdict_ok"] for r in rows) / len(rows),
        "no_flag_miss": 1 - (sum(r["flag_missed"] for r in flagged) / len(flagged)) if flagged else None,
        "no_false_flag": 1 - (sum(r["false_flag"] for r in fa) / len(fa)) if fa else None,
        "ng_f1": sum(ng) / len(ng) if ng else None,
        "no_false_ng": 1 - (sum(r["false_ng"] for r in no_ng) / len(no_ng)) if no_ng else None,
        "citation_f1": sum(cit) / len(cit) if cit else None,
        "revision_clean": (sum(1 for r in fixes if r.get("revision_clean")) / len(fixes))
        if fixes
        else None,
        "revision_meaning": (sum(1 for r in fixes if r.get("revision_meaning")) / len(fixes))
        if fixes
        else None,
        "parse_ok": sum(1 for r in rows if r["parsed"]) / len(rows),
    }


def agg_img_reviews(rows: list[dict]) -> dict:
    """画像審査（OCR→判定）の集計。判定部はad_reviewと共通、OCR層の指標を足す。"""
    if not rows:
        return {}
    ocr_ng = [r["ocr_ng_recall"] for r in rows if r.get("ocr_ng_recall") is not None]
    return agg_ad_reviews(rows) | {
        "ocr_ng_recall": sum(ocr_ng) / len(ocr_ng) if ocr_ng else None,
        "no_ocr_false_ng": 1 - sum(1 for r in rows if r.get("ocr_false_ng")) / len(rows),
        "ocr_product": sum(1 for r in rows if r.get("product_in_ocr")) / len(rows),
    }


def agg_contract_review(rows: list[dict]) -> dict:
    """契約書レビューの集計。ad_reviewと同型だが、商品名保持は非該当なので落とす。"""
    return {k: v for k, v in agg_ad_reviews(rows).items() if k != "revision_meaning"}


PACKS = {
    # pack名 -> (結果ファイルの接頭辞, 集計関数)
    "checksheet": ("answers", agg_answers),
    "ai_review": ("reviews", agg_reviews),
    "ad_review": ("ad_reviews", agg_ad_reviews),
    "img_review": ("img_reviews", agg_img_reviews),
    # contract_reviewはad_reviewと同型（verdict/NG/flag/revision）のため集計を再利用。
    # ただし商品名保持(revision_meaning)は契約に該当概念がないので落とす
    "contract_review": ("reviews_contract_review", agg_contract_review),
}
