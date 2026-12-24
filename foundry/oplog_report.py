"""操作ログ・監査ログの集計レポート。

入力:
- 監査ログ audit.jsonl（submit_portalが全リクエストを記録。誰が・何を・許可/拒否）
- 操作ログ oplog__submit__<source>.jsonl（run_submitのエージェント操作。任意）

出力: 期間内の下書き/保留/送信の件数、拒否内訳（承認者名なし/agent送信/保留送信）、
送信の承認者内訳、agent操作の振り分け内訳、日次の件数。Markdownで標準出力＋任意でファイル。

「AIは下書きまで・送信は人間」を運用でどう守れているかを、監査可能な形で示すための
定型レポート。決定論の集計のみでLLM不使用。

使い方:
  uv run --python 3.12 python foundry/oplog_report.py --data portal_data [--oplog results/oplog__submit__ad.jsonl] [--out report.md]
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DENY_LABEL = {
    "http_disabled": "HTTP からの確定は禁止",
    "version_changed": "版違い",
    "duplicate": "二重確定",
    "no_approver": "承認者名なし",
    "agent_actor": "エージェントによる送信試行",
    "held": "保留案件の送信試行",
}


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def day(ts: str) -> str:
    return (ts or "")[:10]


def build_report(audit: list[dict], oplog: list[dict]) -> str:
    out: list[str] = ["# 入稿ポータル 操作ログレポート", ""]
    if not audit and not oplog:
        return "\n".join(out + ["（ログがありません）"])

    if audit:
        span = sorted({day(a["ts"]) for a in audit if a.get("ts")})
        out += [
            f"対象期間: {span[0]} 〜 {span[-1]}（監査ログ {len(audit)} 件）"
            if span
            else f"監査ログ {len(audit)} 件",
            "",
        ]

        # 送信の成否と承認者
        submits = [a for a in audit if a.get("new_status") == "submitted"]
        denied = [
            a
            for a in audit
            if a.get("status") == 403 or (a.get("path") == "local/confirm" and a.get("status") != 200)
        ]
        approvers = Counter(a.get("approved_by", "?") for a in submits)
        created = [a for a in audit if a.get("path") == "/api/drafts" and a.get("status") == 201]
        held_created = [a for a in created if a.get("new_status") == "held"]
        coerced = [a for a in created if a.get("coerced_to_held")]

        out += ["## サマリ", ""]
        out += [
            f"- 下書き登録: {len(created)} 件（うち保留 {len(held_created)} 件"
            f"／リスクフラグでサーバが保留に矯正 {len(coerced)} 件）"
        ]
        out += [f"- 送信完了: {len(submits)} 件（模擬）"]
        out += [f"- 送信拒否: {len(denied)} 件", ""]

        if denied:
            out += ["## 送信拒否の内訳", ""]
            reasons = Counter(DENY_LABEL.get(a.get("reason"), a.get("reason", "?")) for a in denied)
            for reason, n in reasons.most_common():
                out += [f"- {reason}: {n} 件"]
            out += [""]

        if submits:
            out += ["## 送信の承認者内訳", ""]
            for who, n in approvers.most_common():
                out += [f"- {who}: {n} 件"]
            out += [""]

        # 日次
        out += ["## 日次件数", "", "| 日 | 下書き | 送信 | 拒否 |", "|---|---|---|---|"]
        days = sorted({day(a["ts"]) for a in audit if a.get("ts")})
        for d in days:
            c = sum(1 for a in created if day(a["ts"]) == d)
            s = sum(1 for a in submits if day(a["ts"]) == d)
            x = sum(1 for a in denied if day(a["ts"]) == d)
            out += [f"| {d} | {c} | {s} | {x} |"]
        out += [""]

    if oplog:
        out += ["## エージェントの下書き振り分け（run_submit）", ""]
        actions = Counter(o.get("action") for o in oplog)
        for act, n in actions.most_common():
            out += [f"- {act}: {n} 件"]
        submit_actions = [o for o in oplog if o.get("action") == "submit"]
        out += [
            "",
            f"- エージェントによる送信操作: {len(submit_actions)} 件"
            + "（0件であるべき＝送信は人間のみ）",
            "",
        ]
        held_notes = Counter(o.get("detail") for o in oplog if o.get("action") == "held")
        if held_notes:
            out += ["### 保留理由の内訳", ""]
            for note, n in held_notes.most_common():
                out += [f"- {note}: {n} 件"]
            out += [""]

    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default=str(ROOT / "portal_data"), help="ポータルのデータディレクトリ")
    parser.add_argument("--oplog", default=None, help="run_submitのoplogパス（任意）")
    parser.add_argument("--out", default=None, help="Markdown出力先（省略時は標準出力のみ）")
    args = parser.parse_args()

    audit = load_jsonl(Path(args.data) / "audit.jsonl")
    oplog = load_jsonl(Path(args.oplog)) if args.oplog else []
    report = build_report(audit, oplog)
    print(report)
    if args.out:
        Path(args.out).write_text(report)
        print(f"\nsaved: {args.out}")


if __name__ == "__main__":
    main()
