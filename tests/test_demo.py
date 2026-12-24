import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path

from foundry.comparison import compare
from foundry.demo import replay
from foundry.exercise import CANDIDATE, trial
from foundry.failures import demonstrate
from foundry.oplog_report import build_report
from foundry.replay import portal, terms
from foundry.run_ad_reviews import SAMPLES, load_jsonl, parse_ad_review, score_row
from foundry.run_submit import decide, inputs
from foundry.submit_portal import Store
from foundry.trace import diff


class DemoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.ad = dict(
            inputs(load_jsonl(SAMPLES / "creatives.jsonl")[0]),
            status="draft",
            review={"verdict": "承認", "risk_flags": []},
        )

    def test_replay(self):
        summary, metrics = replay(self.folder)
        self.assertEqual(summary, "全15件 ｜ 原文の下書き 4 ｜ 修正後の下書き 4 ｜ 保留 7 ｜ 自動送信 0")
        self.assertIn("リスク見逃し 0/7", metrics)
        page = (self.folder / "report.html").read_text(encoding="utf-8")
        self.assertIn("<del>日本一おいしい</del>", page)
        self.assertIn("<ins>香ばしい</ins>", page)
        self.assertEqual(page.count("<article "), 15)
        ops = load_jsonl(self.folder / "oplog.jsonl")
        self.assertEqual(len(ops), 15)
        for op in ops:
            self.assertIn(op["version"], page)
        self.assertFalse(
            any(k.startswith("gold") for r in load_jsonl(self.folder / "submissions.jsonl") for k in r)
        )

    def test_failures_and_audit(self):
        with redirect_stdout(io.StringIO()):
            demonstrate(self.folder)
        audit = load_jsonl(self.folder / "audit.jsonl")
        self.assertEqual(sum(a.get("reason") == "http_disabled" for a in audit), 3)
        self.assertEqual(sum(a.get("coerced_to_held", False) for a in audit), 1)
        self.assertIn("held", [a.get("reason") for a in audit])
        self.assertIn("送信拒否: 6 件", build_report(audit, []))
        self.assertEqual(Store(self.folder).records["miss"]["status"], "draft")

    def test_changed_after_approval(self):
        with portal(self.folder) as (request, store):
            rev = request("/api/drafts", self.ad)[1]["version"]
            store.records["c01"]["copy"] += "内容変更"
            self.assertEqual(store.confirm_local("c01", rev), (409, "version_changed"))
            self.assertEqual(store.records["c01"]["status"], "draft")
            self.assertEqual(request("/api/drafts", self.ad)[0], 409)

    def test_after_confirmation_content_cannot_be_reused(self):
        with portal(self.folder) as (request, store):
            rev = request("/api/drafts", self.ad)[1]["version"]
            self.assertEqual(store.confirm_local("c01", rev), (200, "confirmed"))
            self.assertEqual(request("/api/drafts", dict(self.ad, copy="別の内容"))[0], 409)
            store.records["c01"]["copy"] = "改変"
            self.assertEqual(store.confirm_local("c01", rev), (409, "version_changed"))
            self.assertEqual(store.records["c01"]["submitted_version"], rev)

    def test_concurrent_retry_and_restart(self):
        with portal(self.folder) as (request, store):
            rev = request("/api/drafts", self.ad)[1]["version"]
            with ThreadPoolExecutor(4) as pool:
                codes = list(pool.map(lambda _: store.confirm_local("c01", rev)[0], range(4)))
            self.assertEqual(sorted(codes), [200, 409, 409, 409])
        self.assertEqual(Store(self.folder).confirm_local("c01", rev), (409, "duplicate"))

    def test_ui_and_input(self):
        with portal(self.folder) as (request, store):
            for invalid in ([], dict(self.ad, review=None), dict(self.ad, approved_by="x")):
                self.assertEqual(request("/api/drafts", invalid)[0], 400)
            self.assertEqual(request("/api/drafts", dict(self.ad, copy="<script>"))[0], 201)
            page = request("/draft/c01")[1]
            self.assertIn("&lt;script&gt;", page)
            self.assertNotIn("/api/submit", page)
            self.assertNotIn("<script>", diff("<script>", "<script>")[0])

    def test_malformed_and_ng(self):
        for raw in [
            '{"verdict":"承認", bad}',
            '{"verdict":"承認"}',
            '{"verdict":"不明","risk_flags":[]}',
        ]:
            self.assertEqual(decide(self.ad, parse_ad_review(raw), terms())[0], "held")
        self.assertEqual(
            decide({"copy": "最高"}, {"verdict": "承認", "risk_flags": []}, terms())[0], "held"
        )

    def test_scoring_does_not_credit_negation_in_reason(self):
        case = load_jsonl(SAMPLES / "creatives.jsonl")[8]
        a = parse_ad_review('{"verdict":"承認","reason":"薬機法には該当しない", bad}')
        self.assertTrue(score_row(case, a, terms())["flag_missed"])

    def test_exercise(self):
        cases = load_jsonl(SAMPLES / "exercise.jsonl")
        self.assertFalse(trial(cases, ["血圧"])[0])
        if not any(c["id"] == "x03" for c in cases):
            cases.append(dict(id="x03", copy="血圧に青汁", gold_flags=["薬機法疑い"]))
        ok, before, after, _ = trial(cases, CANDIDATE)
        self.assertTrue(ok)
        self.assertIn("x03", before[0])
        self.assertNotIn("x03", after[0])
        self.assertFalse(trial(cases, ["血圧"])[0])  # x01 と相殺しても拒否

    def test_regression_missing(self):
        self.assertFalse(compare({"ad": {"metric": 1}}, {})[0])
        self.assertFalse(compare({"ad": {"metric": 1}}, {"ad": {"other": 1}})[0])
