"""審査結果から入稿ポータルへ下書きを入力する（送信はしない）。

振り分け（モデル判定に基づく。ゴールドは使わない=本番と同じ入力だけで動く）:
- 承認               → 元コピーのまま下書き（draft）
- 要修正             → 修正案を決定論NG再照合してから下書き。NG残留・修正案なしは保留に落とす
- リスクフラグ系      → 下書きにせず保留（held）登録。専門家確認が先
- 判定の再解析不能    → 保留（人間が原文から判断）

模擬ポータルへの接続は replay.py が担当する。通常デモは python -m foundry.demo ad。
"""

import time
from datetime import datetime, timezone

from .ad_policy import copy_issue
from .run_ad_reviews import parse_ad_review

ACTOR = "agent:run_submit"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def decide(cre: dict, ans: dict | None, terms: list[str]) -> tuple[str, str, bool, str]:
    """(status, 入稿コピー, 修正案か, 判断メモ) を返す。

    法令リスクフラグは verdict 文字列だけでなく risk_flags の有無でも判定する
    （verdict=要修正なのに risk_flags 非空、という不整合出力に引っかからないため）。
    """
    if (
        ans is None
        or ans.get("_salvaged")
        or not isinstance(ans.get("risk_flags"), list)
        or any(not isinstance(ans.get(k, []), list) for k in ("ng_terms", "citations"))
    ):
        return "held", cre["copy"], False, "モデル出力の再解析不能。人間が原文から判断"
    verdict = str(ans.get("verdict", "")).strip().replace("+", "＋").replace(" ", "")
    has_flag = bool(ans.get("risk_flags"))
    if "リスクフラグ" in verdict or has_flag:
        return "held", cre["copy"], False, "法令リスクフラグ。専門家確認の完了が先"
    if verdict == "承認":
        # 承認でも決定論NG照合で二重チェック（モデルの承認誤りを機械層で拾う）
        issue = copy_issue(cre["copy"], False, terms)
        if issue:
            return (
                "held",
                cre["copy"],
                False,
                f"元コピーの再照合で保留（{issue}）。人間確認へ",
            )
        return "draft", cre["copy"], False, "AI判定は承認。決定論NG照合もクリア。元コピーで下書き"
    if verdict == "要修正":
        proposal = ans.get("revised_copy")
        revised = proposal.strip() if isinstance(proposal, str) else ""
        issue = copy_issue(revised, True, terms)
        if issue in ("short_revision", "empty_copy"):
            return "held", cre["copy"], False, "要修正だが修正案なし。人間の修正待ち"
        if issue:
            return "held", revised, True, "修正案にNG語残留。人間の修正待ち"
        return "draft", revised, True, "修正案のNG再照合クリア。修正案で下書き"
    return "held", cre["copy"], False, f"想定外の判定「{verdict}」。人間が判断"


def inputs(case):
    return {k: case[k] for k in ("id", "channel", "product", "copy", "note")}


def register(cre, raw, terms, send, source, model, leg):
    """解析・振り分け・登録を一度実行し、操作記録と応答、採点用の解析結果を返す。"""
    ans = parse_ad_review(raw) if raw else None
    cid = cre["id"]
    status, copy, is_revised, note = decide(cre, ans, terms)
    review = ans or {}
    payload = {
        "id": cid,
        "channel": cre["channel"],
        "product": cre["product"],
        "copy": copy,
        "copy_is_revised": is_revised,
        "note": cre["note"],
        "status": status,
        "review": {
            k: review.get(k, "")
            if k in ("verdict", "reason")
            else (review[k] if isinstance(review.get(k), list) else [])
            for k in ("verdict", "reason", "citations", "ng_terms", "risk_flags")
        },
        "source": source,
        "review_model": model,
        "leg": leg,
    }
    t0 = time.monotonic()
    code, resp = send(payload)
    action = resp["status"] if code == 201 else ("skip" if code == 409 else "error")
    if resp.get("coerced_to_held"):
        note = "サーバーの再照合で保留"
    entry = {
        "version": resp.get("version"),
        "ts": now(),
        "actor": ACTOR,
        "source": source,
        "model": model,
        "leg": leg,
        "creative_id": cid,
        "action": action,
        "detail": note,
        "status_code": code,
        "latency_ms": round((time.monotonic() - t0) * 1000),
    }
    return entry, resp, ans
