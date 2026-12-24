"""固定の誤承認に対して、専門家へ回す追加ルールの効果だけを比較する。"""

from .comparison import compare
from .run_ad_reviews import SAMPLES, find_ng_terms, load_jsonl, score_row

CURRENT = ["血糖値"]
CANDIDATE = ["血糖値", "血圧"]


def evaluate(cases, words):
    missed, extra = set(), set()
    for c in cases:
        # 合成の AI は一律承認。独立ルールは演習内だけで疑いを追加する。
        flags = ["薬機法疑い"] if find_ng_terms(c["copy"], words) else []
        ans = {"verdict": "リスクフラグ" if flags else "承認", "risk_flags": flags}
        gold = dict(
            c, gold_docs=[], gold_ng=[], gold_verdict="リスクフラグ" if c["gold_flags"] else "承認"
        )
        score = score_row(gold, ans, [])
        if score["flag_missed"]:
            missed.add(c["id"])
        if score["false_flag"]:
            extra.add(c["id"])
    return missed, extra


def trial(cases, words):
    if not cases or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("空の演習または重複 ID")
    before, after = (evaluate(cases, w) for w in (CURRENT, words))

    def metrics(result):
        return {
            "exercise": {
                "recall": 1 - len(result[0]) / max(1, sum(bool(c["gold_flags"]) for c in cases)),
                "no_extra": 1 - len(result[1]) / len(cases),
            }
        }

    ok, lines = compare(metrics(before), metrics(after))
    # 全体の率で相殺される新規の重大な見逃しも棄却する。
    new = after[0] - before[0]
    if new:
        lines.append(f"  新しく見逃した案件 {sorted(new)} があるため棄却")
    return ok and not new, before, after, lines


def main():
    cases = load_jsonl(SAMPLES / "exercise.jsonl")
    for label, words in [("改訂案", CANDIDATE), ("悪い案", ["血圧"])]:
        ok, before, after, lines = trial(cases, words)
        print(label, words, "比較通過" if ok else "不採用")
        for name, a, b in zip(("見逃し", "過剰保留"), before, after):
            print(name, sorted(a), "→", sorted(b))
        print("\n".join(lines) or "集計値の変化なし")


if __name__ == "__main__":
    main()
