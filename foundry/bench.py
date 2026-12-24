"""保存された採点を再集計する。自分の出力の採点には --answers を使う。"""

import argparse
import json
from pathlib import Path

from .aggregate import PACKS as AGGREGATORS
from .reliability import pass_k_curve
from .scoring import CURRENT, HISTORICAL
from . import run_answers
from .run_reliability import PACKS, ROOT, load_jsonl

LABELS = {
    "checksheet": "質問票",
    "ai_review": "AI 利用申請",
    "ad_review": "広告文",
    "img_review": "画像広告",
    "contract_review": "契約条項",
}


def indexed(rows, expected):
    result = {row["id"]: row for row in rows}
    if len(rows) != len(result) or set(result) != set(expected) or len(rows) != len(expected):
        raise ValueError("ID の重複・欠落・対象外の行があります")
    return result


def cases(pack):
    cfg = PACKS[pack]
    folder = ROOT / "samples" / cfg["samples"]
    return load_jsonl(folder / cfg["items"])


def measurements(pack):
    items = cases(pack)
    data = indexed(load_jsonl(ROOT / "measurements" / f"{pack}.jsonl"), [r["id"] for r in items])
    models = {"gemma"} if pack == "contract_review" else {"gemma", "gpt-oss", "swallow"}
    for item in items:
        r = data[item["id"]]
        if (
            set(r) != models | {"id", "repeat"}
            or len(r["repeat"]) != 4
            or not all(type(v) is bool for v in r["repeat"])
        ):
            raise ValueError(f"計測条件が不足しています {r['id']}")
        fields = {"pass"}
        if pack != "checksheet":
            fields.add("match")
        if item.get("gold_flags"):
            fields.add("miss")
        for model in models:
            if set(r[model]) != {"minimal", "skill"}:
                raise ValueError(f"比較対象なし {model}")
            for score in r[model].values():
                if set(score) != fields or any(type(v) is not bool for v in score.values()):
                    raise ValueError(f"不正な採点 {r['id']}")
    return data


def describe(scores):
    passed = sum(s["pass"] for s in scores)
    outcome = f"合格 {passed}/{len(scores)}"
    if "match" in scores[0]:
        outcome += f"　判定一致 {sum(s['match'] for s in scores)}/{len(scores)}"
    flags = [s["miss"] for s in scores if "miss" in s]
    if flags:
        outcome += f"　見逃し {sum(flags)}/{len(flags)}"
    return outcome


def report(pack, case_id=None):
    data = measurements(pack)
    if case_id is not None:
        if case_id not in data:
            raise ValueError(f"対象外の ID {case_id}")
        data = {case_id: data[case_id]}
    print(f"\n■ {LABELS[pack]} ｜ {case_id or pack}")
    for model in ("gemma", "gpt-oss", "swallow"):
        if model not in next(iter(data.values())):
            continue
        for leg, label in (("minimal", "素の依頼"), ("skill", "指示あり")):
            scores = {i: r[model][leg] for i, r in data.items()}
            missed = [i for i, s in scores.items() if s.get("miss")]
            print(f"  {model:8} {label}　{describe(list(scores.values()))}", " ".join(missed))
    counts = [(sum(r["repeat"]), 4) for r in data.values()]
    curve = pass_k_curve(counts)
    mixed = [i for i, r in data.items() if len(set(r["repeat"])) > 1]
    print(
        f"  別実験 gemma＋指示　pass^1 {curve[1]:.3f} → pass^4 {curve[4]:.3f}　成功と失敗が混在 {mixed or 'なし'}"
    )


def grade(pack, rows, *, spec=CURRENT):
    if spec != CURRENT and not (spec == HISTORICAL and pack == "checksheet"):
        raise ValueError("旧採点との比較は質問票のみです")

    def score(item, answer):
        if pack == "checksheet":
            return run_answers.score_row(item, answer, spec=spec)
        return cfg["score"](item, answer, terms)

    cfg = PACKS[pack]
    items = cases(pack)
    by_id = indexed(rows, [it["id"] for it in items])
    terms = []
    if cfg["ng_terms"]:
        path = ROOT / "samples" / cfg["samples"] / "ng_terms.json"
        terms = [t["term"] for t in json.loads(path.read_text(encoding="utf-8"))]
    results = []
    for it in items:
        row = by_id[it["id"]]
        if "raw" in row:
            raw = row["raw"]
        elif "answer_status" in row or "verdict" in row:
            raw = json.dumps(
                {
                    k: v
                    for k, v in row.items()
                    if k
                    in (
                        "answer_status",
                        "answer",
                        "verdict",
                        "citations",
                        "reason",
                        "conditions",
                        "risk_flags",
                        "ng_terms",
                        "revised_copy",
                        "revised_clause",
                    )
                },
                ensure_ascii=False,
            )
        else:
            raise ValueError(f"{it['id']} の回答がありません")
        if not isinstance(raw, str):
            raise ValueError("raw は文字列で指定してください")
        try:
            ans = cfg["parse"](raw)
            if ans and any(
                not isinstance(ans.get(k, []), list)
                for k in ("citations", "risk_flags", "ng_terms", "conditions")
            ):
                ans = None
            result = score(it, ans)
        except (TypeError, ValueError):
            result = score(it, None)
        results.append(result)
    # OCR の精度と、読み取った文に対する判断の精度は別々に測る。
    aggregate = AGGREGATORS["ad_review" if pack == "img_review" else pack][1]
    return {
        "spec_version": spec,
        "metrics": aggregate(results),
        "failed": [r["id"] for r in results if not cfg["success"](r)],
        "missed": [r["id"] for r in results if r.get("flag_missed")],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", choices=PACKS)
    parser.add_argument(
        "--spec", choices=[HISTORICAL, CURRENT], help="自分の回答の採点版（v1 は質問票のみ）"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--case")
    group.add_argument("--answers", type=Path)
    args = parser.parse_args()
    if args.spec and not args.answers:
        parser.error("--spec は --answers と併用してください")
    if (args.case or args.answers) and not args.pack:
        parser.error("--pack を指定してください")
    try:
        if args.answers:
            print(
                json.dumps(
                    grade(args.pack, load_jsonl(args.answers), spec=args.spec or CURRENT),
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return
        print(f"過去の実測を再集計（採点 {HISTORICAL}） ｜ 再推論なし ｜ 合格の条件は業務別")
        for pack in [args.pack] if args.pack else PACKS:
            report(pack, args.case)
    except (OSError, KeyError, ValueError, TypeError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
