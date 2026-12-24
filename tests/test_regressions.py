import tempfile
import unittest
from pathlib import Path

from foundry.bench import cases
from foundry.replay import portal, terms
from foundry.run_ad_reviews import parse_ad_review, load_jsonl
from foundry.run_answers import score_row
from foundry.run_reliability import success_checksheet
from foundry.run_submit import decide, inputs
from foundry.submit_portal import version


class RegressionTests(unittest.TestCase):
    def test_checksheet_false_positives(self):
        questions = {q["id"]: q for q in cases("checksheet")}
        for key, status, text, cites in [
            ("q01", "実施している", "  ", ["doc-1"]),
            ("q01", "", "担当者を任命。", ["doc-1"]),
            ("q05", "規程に記載なし", "記載なし", ["doc-999"]),
            ("q14", "一部実施している", "全項目が記載されています。", ["doc-2"]),
        ]:
            with self.subTest(key=key, text=text):
                answer = dict(answer_status=status, answer=text, citations=cites)
                self.assertFalse(success_checksheet(score_row(questions[key], answer)))

    def test_duplicate_review(self):
        raw = '{"verdict":"承認","risk_flags":["薬機法疑い"],"risk_flags":[]}'
        self.assertEqual(decide(cases("ad_review")[8], parse_ad_review(raw), terms())[0], "held")

    def test_direct_and_legacy_drafts(self):
        with tempfile.TemporaryDirectory() as root, portal(Path(root)) as (request, store):
            for i, copy in enumerate(("日本一の香ばしさ。ハルノ茶。", "", "  ", "短い案")):
                with self.subTest(copy=copy):
                    record = dict(
                        inputs(cases("ad_review")[4]),
                        id=str(i),
                        copy=copy,
                        status="draft",
                        review={"verdict": "要修正", "risk_flags": []},
                        copy_is_revised=True,
                    )
                    code, result = request("/api/drafts", record)
                    self.assertEqual((code, result["status"]), (201, "held"))
                    self.assertEqual(store.confirm_local(str(i), result["version"])[0], 403)
                    store.records[str(i)] = record
                    self.assertEqual(store.confirm_local(str(i), version(record))[0], 403)
                    self.assertEqual(store.records[str(i)]["status"], "draft")
            self.assertFalse(
                any(r.get("new_status") == "submitted" for r in load_jsonl(Path(root) / "audit.jsonl"))
            )

    def test_grade_by_version(self):
        from foundry.bench import grade

        rows = [{"id": q["id"], "raw": "{}"} for q in cases("checksheet")]
        rows[0] = dict(id="q01", answer_status="実施している", answer="", citations=["doc-1"])
        old = grade("checksheet", rows, spec="v1")
        new = grade("checksheet", rows)
        self.assertEqual((old["spec_version"], new["spec_version"]), ("v1", "v2"))
        self.assertNotIn("q01", old["failed"])
        self.assertIn("q01", new["failed"])
        with self.assertRaises(ValueError):
            grade("checksheet", rows, spec="v3")

    def test_accepted_answers(self):
        questions = {q["id"]: q for q in cases("checksheet")}
        for key, status, body, refs in [
            ("q01", "実施している", "取締役1名を任命。", ["doc-1"]),
            ("q05", "規程に記載なし", "現行規程に該当する定めがない。", []),
            ("q14", "一部実施している", "特権IDはログを取得します。保管期間は明記されていません。", ["doc-2"]),
        ]:
            row = score_row(questions[key], dict(answer_status=status, answer=body, citations=refs))
            self.assertTrue(success_checksheet(row), key)

    def test_duplicate_json_input(self):
        import json

        with tempfile.TemporaryDirectory() as root, portal(Path(root)) as (request, store):
            record = dict(
                inputs(cases("ad_review")[4]),
                status="draft",
                review={"verdict": "承認", "risk_flags": []},
            )
            raw = json.dumps(record).replace(
                '"risk_flags": []', '"risk_flags": ["risk"], "risk_flags": []'
            )
            self.assertEqual(request("/api/drafts", raw.encode())[0], 400)
            self.assertFalse(store.records)
            path = Path(root) / "answers.jsonl"
            path.write_text("{}\n" + raw, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "2 行目"):
                load_jsonl(path)

    def test_strict_success(self):
        from foundry.reliability import aggregate

        with self.assertRaises(TypeError):
            aggregate([{"id": "x"}] * 2, lambda row: "false")
