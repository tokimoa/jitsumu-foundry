"""公開済みの採点とデモから、掲載値を独立に組み立て直す。"""

import tempfile
import unittest
from pathlib import Path

from foundry.bench import LABELS, ROOT, measurements
from foundry.demo import replay
from foundry.reliability import pass_k_curve

README = (ROOT / "README.md").read_text(encoding="utf-8")
BENCH = (ROOT / "docs/benchmark.md").read_text(encoding="utf-8")
EVAL = (ROOT / "docs/evaluation.md").read_text(encoding="utf-8")
LEGS = ("minimal", "skill")


class PublicNumbers(unittest.TestCase):
    def test_five_packs(self):
        single = repeats = cases = 0
        for pack, label in LABELS.items():
            data = measurements(pack)
            n = len(data)
            cases += n
            single += sum(2 * (len(r) - 2) for r in data.values())
            counts = [(sum(r["repeat"]), len(r["repeat"])) for r in data.values()]
            repeats += sum(k for _, k in counts)
            passes = [sum(r["gemma"][leg]["pass"] for r in data.values()) for leg in LEGS]
            lines = [s for s in README.splitlines() if s.startswith(f"| [{label}](samples/{pack})")]
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0].split("|")[-2].strip(), f"{passes[0]}/{n} → {passes[1]}/{n}")
            curve = pass_k_curve(counts)
            mixed = "、".join(i for i, r in data.items() if len(set(r["repeat"])) > 1) or "なし"
            self.assertIn(f"| {label} | {curve[1]:.3f} | {curve[4]:.3f} | {mixed} |", BENCH)
            if pack == "ad_review":
                self.assertEqual(curve[1], curve[4])
                self.assertIn(
                    f"ともに {curve[1]:.3f}。{sum(c == k for c, k in counts)} 件は毎回成功し、残り {sum(c == 0 for c, k in counts)} 件は毎回失敗",
                    EVAL,
                )
        self.assertIn(f"{len(LABELS)} 業務で計 {cases} 件", README)
        self.assertIn(f"単発 {single} 件と反復 {repeats} 回分", README)
        self.assertIn(f"単発 {single} 件", BENCH)
        self.assertIn(f"別実験 {repeats} 回分", BENCH)

    def test_contract_examples(self):
        data = measurements("contract_review")
        for item in ("t05", "t09"):
            outcomes = ["合格" if ok else "不合格" for ok in data[item]["repeat"]]
            self.assertIn(f"| {item} | {' | '.join(outcomes)} |", README)

    def test_ad_comparisons(self):
        data = measurements("ad_review")
        n = len(data)
        risk = sum("miss" in r["gemma"]["skill"] for r in data.values())
        self.assertIn(f"判定一致（{n} 件中） | リスク区分の見逃し（{risk} 件中）", BENCH)
        for model in ("gemma", "swallow", "gpt-oss"):
            a, b = [sum(r[model][leg]["match"] for r in data.values()) for leg in LEGS]
            before, after = [[i for i, r in data.items() if r[model][leg].get("miss")] for leg in LEGS]
            c, d = len(before), len(after)
            self.assertIn(f"| {model} | {a} → {b} | {c} → {d} | {'、'.join(after) or 'なし'} |", BENCH)
            if model == "gpt-oss":
                self.assertIn(f"広告文 {n} 件を gpt-oss-20b", README)
                self.assertIn(
                    f"{'、'.join(before)} の見逃しは解消し、代わりに {' と '.join(after)} を見逃しました",
                    README,
                )
                self.assertIn(f"{a} 件から {b} 件に改善", README)
                self.assertIn(f"{risk} 件中 {c} 件から {d} 件に増加", README)
                self.assertIn(f"{a}/{n} → {b}/{n} に改善しても見逃しが {c}/{risk} → {d}/{risk}", EVAL)
            if model == "swallow":
                for count, ids in [(a, before), (b, after)]:
                    compact = "c" + "、".join(i[1:] for i in ids)
                    self.assertIn(f"| {count}/{n} | {len(ids)}/{risk}（{compact}） |", EVAL)
                passed = sum(r[model]["skill"]["pass"] for r in data.values())
                self.assertIn(f"合格は {passed}/{n}", BENCH)

    def test_ad_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            summary, metrics = replay(Path(folder))
        self.assertIn(summary + "\n" + metrics, (ROOT / "docs/ad.md").read_text(encoding="utf-8"))
        total, *parts = summary.split(" ｜ ")
        self.assertIn("、".join(s + " 件" for s in parts), README)
        self.assertIn(f"全 {total[1:-1]} 件を確認", README)
