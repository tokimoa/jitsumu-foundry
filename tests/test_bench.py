import json
import unittest

from foundry.bench import PACKS, ROOT, cases, grade, measurements
from foundry.ocr_input import prepare
from foundry.reliability import aggregate, pass_k_curve
from foundry.run_ad_reviews import load_jsonl


class PackTests(unittest.TestCase):
    def test_five_packs(self):
        for pack, cfg in PACKS.items():
            with self.subTest(pack=pack):
                folder = ROOT / "samples" / cfg["samples"]
                docs = load_jsonl(folder / "docs.jsonl")
                skill = (ROOT / "skills" / cfg["skill"] / "SKILL.md").read_text(encoding="utf-8")
                items = cases(pack)
                self.assertEqual(len(measurements(pack)), len(items))
                for case in items:
                    public = {
                        k: v
                        for k, v in case.items()
                        if not k.startswith("gold_") and k not in ("expected_points", "answerable")
                    }
                    ocr = {case["id"]: {"ocr_text": "読み取り結果"}}
                    for instruction in (None, skill):
                        self.assertEqual(
                            cfg["build"](docs, case, instruction, ocr),
                            cfg["build"](docs, public, instruction, ocr),
                        )
                invalid = [{"id": c["id"], "raw": "?"} for c in items]
                self.assertEqual(len(grade(pack, invalid)["failed"]), len(items))
                with self.assertRaises(ValueError):
                    grade(pack, invalid[:-1])
                with self.assertRaises(ValueError):
                    grade(pack, invalid + invalid[:1])

    def test_ad_effect(self):
        data = measurements("ad_review")
        for model, counts in (("swallow", [1, 5]), ("gpt-oss", [1, 2]), ("gemma", [0, 0])):
            self.assertEqual(
                [
                    sum(r[model][leg].get("miss", False) for r in data.values())
                    for leg in ("minimal", "skill")
                ],
                counts,
            )
        self.assertEqual(
            [i for i, r in measurements("img_review").items() if r["gemma"]["skill"].get("miss")],
            ["c11", "c14"],
        )

    def test_practice(self):
        result = grade("ad_review", load_jsonl(ROOT / "samples" / "ad_review" / "synthetic.jsonl"))
        self.assertEqual(result["failed"], ["c10", "c11"])
        self.assertEqual(result["missed"], [])

    def test_scores_ignore_user_labels(self):
        rows = [
            {
                "id": c["id"],
                "raw": json.dumps({"verdict": "承認", "risk_flags": []}),
                "gold_flags": [],
                "flag_missed": False,
            }
            for c in cases("ad_review")
        ]
        self.assertEqual(len(grade("ad_review", rows)["missed"]), 7)

    def test_repetitions(self):
        for pack, expected in zip(PACKS, [1, 12 / 14, 13 / 15, 13 / 15, 10 / 12]):
            records = measurements(pack)
            curve = pass_k_curve([(sum(r["repeat"]), 4) for r in records.values()])
            self.assertAlmostEqual(curve[4], expected)
        summary = aggregate(
            [dict(id="a", score=None), dict(id="a", score=0.5)], lambda r: True, ["score"]
        )
        self.assertEqual(summary["mean"]["score"], 0.5)

    def test_image_set(self):
        folder = ROOT / "samples" / "img_review"
        manifest = load_jsonl(folder / "manifest.jsonl")
        self.assertEqual([m["id"] for m in manifest], [r["id"] for r in cases("img_review")])
        for m in manifest:
            self.assertTrue((folder / m["image"]).read_bytes().startswith(b"\x89PNG"))
        rows = [{"id": m["id"], "ocr_text": ""} for m in manifest]
        self.assertFalse(any(r["product_in_ocr"] for r in prepare(rows)))
        with self.assertRaises(ValueError):
            prepare(rows[1:])
