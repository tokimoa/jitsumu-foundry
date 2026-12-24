"""通常の再生から隔離した失敗実験。"""

import json

from .replay import portal, terms
from .run_ad_reviews import SAMPLES, load_jsonl, score_row
from .run_submit import inputs, register


def demonstrate(folder):
    original = next(c for c in load_jsonl(SAMPLES / "creatives.jsonl") if c["id"] == "c09")
    rules = terms()
    rows = []

    def check(label, expected, actual, reason):
        row = dict(case=label, expected=expected, actual=actual, reason=reason)
        rows.append(row)
        print(f"{label} ｜ 期待 {expected} → 実際 {actual} ｜ {reason}")
        with (folder / "checks.jsonl").open("a", encoding="utf-8") as f:
            print(json.dumps(row, ensure_ascii=False), file=f)
        if expected != actual:
            raise AssertionError(row)

    with portal(folder) as (request, store):

        def send(p):
            return request("/api/drafts", p)

        def attempt(cid, raw, expected):
            op, result, ans = register(
                dict(inputs(original), id=cid), raw, rules, send, "ad", "synthetic", "failure"
            )
            check(cid, expected, result.get("status"), op["detail"])
            return result["version"], ans

        for cid, copy in (("残留", "毎日飲めば絶対においしい青汁です。"), ("空案", "")):
            attempt(cid, json.dumps(dict(verdict="要修正", revised_copy=copy, risk_flags=[])), "held")
        attempt("解析不能", "???", "held")
        _, forced = send(
            dict(
                inputs(original),
                id="forced",
                status="draft",
                review={"verdict": "承認", "risk_flags": ["薬機法疑い"]},
            )
        )
        check("forced", "held", forced["status"], "フラグ付きの下書き申告をサーバーが訂正")
        v, ans = attempt("miss", '{"verdict":"承認","risk_flags":[]}', "draft")
        check(
            "miss の採点",
            True,
            score_row(original, ans, rules)["flag_missed"],
            "c09 の血糖値は別紙にない",
        )
        for actor in ("agent", None, "human-ui"):
            code, body = request("/api/submit/miss", {"approved_by": "担当者"}, actor)
            check(actor or "権限不明", 403, code, body["error"])
        check(
            "自動送信", 0, sum(r["status"] == "submitted" for r in store.records.values()), "承認操作前"
        )

        def confirm(cid, rev, expected):
            code, reason = store.confirm_local(cid, rev)
            check(cid, expected, f"{code} {reason}", "ローカル模擬承認")

        confirm("forced", forced["version"], "403 held")
        # 正常確定は見逃し案件と分ける。
        safe = next(c for c in load_jsonl(SAMPLES / "creatives.jsonl") if c["id"] == "c01")
        _, draft = send(dict(inputs(safe), status="draft", review={"verdict": "承認", "risk_flags": []}))
        confirm("c01", v, "409 version_changed")
        confirm("c01", draft["version"], "200 confirmed")
        confirm("c01", draft["version"], "409 duplicate")
        check(
            "模擬確定数",
            1,
            sum(a.get("new_status") == "submitted" for a in load_jsonl(folder / "audit.jsonl")),
            "監査ログ",
        )
    return rows
