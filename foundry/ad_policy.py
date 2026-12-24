"""登録と確定で共通の広告チェック。判定には入稿する本文を使う。"""

from .run_ad_reviews import SAMPLES, find_ng_terms
from .scoring import loads


def terms():
    return [t["term"] for t in loads((SAMPLES / "ng_terms.json").read_text(encoding="utf-8"))]


def copy_issue(copy, revised, forbidden):
    if not isinstance(copy, str) or not copy.strip():
        return "empty_copy"
    if revised and len(copy.strip()) < 10:
        return "short_revision"
    if find_ng_terms(copy, forbidden):
        return "forbidden_term"
    return None


def hold_reason(record):
    review = record.get("review")
    if (
        not isinstance(review, dict)
        or review.get("_salvaged")
        or not isinstance(review.get("risk_flags"), list)
    ):
        return "invalid_review"
    if review["risk_flags"]:
        return "risk_flag"
    if review.get("verdict") not in ("承認", "要修正"):
        return "invalid_verdict"
    revised = review["verdict"] == "要修正"
    issue = copy_issue(record.get("copy"), revised, terms())
    if issue:
        return issue
    if record.get("copy_is_revised", False) is not revised:
        return "revision_mismatch"
    return None
