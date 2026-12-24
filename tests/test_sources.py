"""オフライン収録した実装と指示書が固定した版から変わっていないか確認する。"""
import hashlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SourceTests(unittest.TestCase):
    def test_pinned_sources(self):
        # NOTICE.md の取得元と照合してから更新する。改行は LF に統一して比較。
        pins = {
            "foundry/reliability.py": "60976c4e3613f604b366b57add4e8f8b89c57ee2a6d7525257fccc313b333eaa",
            "skills/ad-review-ja/SKILL.md": "5887a022ef85680bce8f905dd99fb6f05c489cedcf330cc0a5c43a9b55937c70",
        }
        for name, expected in pins.items():
            with self.subTest(name=name):
                data = (ROOT / name).read_text(encoding="utf-8").encode()
                self.assertEqual(hashlib.sha256(data).hexdigest(), expected)
