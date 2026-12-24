"""合成出力を再生し、実際の模擬ポータルから結果を読み戻す。"""

import argparse
import json
import tempfile
from pathlib import Path

from .oplog_report import build_report
from .replay import portal, terms
from .run_ad_reviews import SAMPLES, load_jsonl, score_row
from .run_submit import inputs, register
from .submit_portal import version
from .trace import render


def replay(folder):
    cases = load_jsonl(SAMPLES / "creatives.jsonl")
    outputs = load_jsonl(SAMPLES / "synthetic.jsonl")
    raw = {r.pop("id"): json.dumps(r, ensure_ascii=False) for r in outputs}
    if not (len(raw) == len(outputs) == len(cases) and set(raw) == {c["id"] for c in cases}):
        raise ValueError("入力と再生データの ID が一対一で対応していません")
    ads = [inputs(c) for c in cases]
    rules = terms()
    ops, answers = [], []
    with portal(folder) as (request, _):
        for ad in ads:
            op, response, answer = register(
                ad,
                raw[ad["id"]],
                rules,
                lambda p: request("/api/drafts", p),
                "ad",
                "synthetic",
                "replay",
            )
            if op["status_code"] != 201:
                raise RuntimeError(response)
            ops.append(op)
            answers.append(answer)
        records = {r["id"]: r for r in request("/api/list")[1]["records"]}
    audit = load_jsonl(folder / "audit.jsonl")
    events = {a["id"]: a for a in audit if a.get("status") == 201}
    for op in ops:
        cid = op["creative_id"]
        if not (
            op["version"] == events[cid]["version"] == version(records[cid])
            and op["action"] == events[cid]["new_status"] == records[cid]["status"]
        ):
            raise RuntimeError(f"{cid} の操作・監査・登録内容が一致しません")
    scores = [score_row(c, a, rules) for c, a in zip(cases, answers)]
    for name, rows in (("oplog", ops), ("scores", scores)):
        (folder / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
        )
    (folder / "audit.md").write_text(build_report(audit, ops), encoding="utf-8")
    drafts = [r for r in records.values() if r["status"] == "draft"]
    revised = sum(r["copy_is_revised"] for r in drafts)
    held = {k for k, r in records.items() if r["status"] == "held"}
    sent = sum(a.get("new_status") == "submitted" for a in audit)
    risk = [s for s in scores if s["flag_missed"] is not None]
    extra = sum(s["id"] in held and s["flag_missed"] is None for s in scores)
    summary = (
        f"全{len(records)}件 ｜ 原文の下書き {len(drafts) - revised} ｜ 修正後の下書き {revised} ｜ "
        f"保留 {len(held)} ｜ 自動送信 {sent}"
    )
    metrics = (
        f"判定一致 {sum(s['verdict_ok'] for s in scores)}/{len(scores)} ｜ "
        f"リスク見逃し {sum(s['flag_missed'] for s in risk)}/{len(risk)} ｜ "
        f"リスク対象外の保留 {extra}/{len(scores) - len(risk)} ｜ 人の確認が必要 {len(records)}件"
    )
    docs = load_jsonl(SAMPLES / "docs.jsonl")
    page = render(summary, metrics, ads, records, answers, ops, events, scores, docs)
    (folder / "report.html").write_text(page, encoding="utf-8")
    return summary, metrics


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["ad", "failures"])
    mode = parser.parse_args().mode
    root = Path("results")
    root.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=mode + "-", dir=root)).resolve()
    print("保存済み出力の再生（合成例）｜ 模擬入稿 ｜ 外部送信なし")
    print("記録先", folder)
    if mode == "ad":
        print(*replay(folder), sep="\n")
        print("c05 から確認 →", (folder / "report.html").as_uri() + "#c05")
    else:
        from .failures import demonstrate

        demonstrate(folder)


if __name__ == "__main__":
    main()
