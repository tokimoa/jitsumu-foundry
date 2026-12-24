"""採点の版と、全パックに共通の入力検証。"""

import json

HISTORICAL = "v1"
CURRENT = "v2"


class DuplicateKey(ValueError):
    """後の値で上書きすると判定が変わり得る入力。"""


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise DuplicateKey("JSON に重複キーがあります")
        obj[key] = value
    return obj


def loads(text):
    return json.loads(text, object_pairs_hook=_unique)


def load_jsonl(path):
    rows = []
    with path.open(encoding="utf-8") as f:
        for number, line in enumerate(f, 1):
            if line.strip():
                try:
                    row = loads(line)
                    if not isinstance(row, dict):
                        raise ValueError("各行はオブジェクトで指定してください")
                    rows.append(row)
                except ValueError as exc:
                    raise ValueError(f"{path.name} {number} 行目: {exc}") from exc
    return rows
