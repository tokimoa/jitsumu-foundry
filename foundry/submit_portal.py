"""ローカル模擬入稿。HTTP は登録と閲覧のみ。確定は同じプロセス内の演習専用。
単一 Store・単一プロセスを想定。同じ OS ユーザーからの改ざんや障害復旧は対象外。
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def esc(x) -> str:
    """表示用HTMLエスケープ（Noneや非strも安全に文字列化）。"""
    return html.escape("" if x is None else str(x))


def version(record: dict) -> str:
    """確定時にも再計算。状態遷移で付くメタデータは対象外。"""
    content = {
        k: v
        for k, v in record.items()
        if k not in {"status", "approved_by", "submitted_at", "submitted_version"}
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


class Store:
    def __init__(self, data_dir: Path):
        self.dir = data_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "submissions.jsonl"
        self.lock = threading.Lock()  # ThreadingHTTPServer下の状態変更を直列化
        self.records: dict[str, dict] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    self.records[r["id"]] = r

    def save(self) -> None:
        # temp→renameで原子的に置換（書き込み途中のクラッシュで全データを失わない）
        tmp = self.path.with_suffix(".jsonl.tmp")
        tmp.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.records.values()),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    def audit(self, entry: dict) -> None:
        with (self.dir / "audit.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": now(), **entry}, ensure_ascii=False) + "\n")

    def confirm_local(self, rid: str, expected: str) -> tuple[int, str]:
        """同一プロセス内でのみ呼ぶ模擬操作。HTTP の引数からは到達させない。"""
        with self.lock:
            r = self.records.get(rid)
            event = {
                "actor": "local:reviewer",
                "path": "local/confirm",
                "id": rid,
                "requested_version": expected,
            }
            if not r:
                code, reason = 404, "missing"
            elif r["status"] == "held" or r["review"].get("risk_flags"):
                code, reason = 403, "held"
            elif version(r) != expected:
                code, reason = 409, "version_changed"
            elif r["status"] == "submitted":
                code, reason = 409, "duplicate"
            elif r["status"] != "draft":
                code, reason = 403, "invalid_state"
            else:
                code, reason = 200, "confirmed"
                r.update(
                    status="submitted",
                    approved_by="local:reviewer",
                    submitted_version=expected,
                    submitted_at=now(),
                )
                self.save()
                event.update(new_status="submitted", approved_by=r["approved_by"])
            self.audit({**event, "status": code, "reason": reason})
            return code, reason


STATUS_LABEL = {
    "draft": "下書き（要確認）",
    "held": "保留（専門家確認待ち）",
    "submitted": "模擬確定済み",
}

PAGE = """<!doctype html><html lang="ja"><head><meta charset="utf-8">
<title>入稿ポータル（テスト環境）</title>
<style>
body{{font-family:'Hiragino Sans',sans-serif;max-width:880px;margin:2rem auto;padding:0 1rem;color:#222}}
.chip{{display:inline-block;padding:2px 10px;border-radius:10px;font-size:12px;color:#fff}}
.draft{{background:#2e7ac0}}.held{{background:#c07a2e}}.submitted{{background:#2e9a52}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #ddd;padding:8px;text-align:left;font-size:14px}}
.copy{{background:#f5f5f2;padding:12px;border-radius:8px;white-space:pre-wrap}}
.warn{{color:#a33;font-size:13px}}
button{{padding:8px 16px;border:0;border-radius:6px;background:#2e9a52;color:#fff;cursor:pointer}}
input{{padding:6px;border:1px solid #bbb;border-radius:6px}}
</style></head><body>
<h1>入稿ポータル（テスト環境）</h1>
<p>模擬入稿・外部送信なし。画面と HTTP API からは確定できません。</p>
{body}
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    store: Store  # replay.portal で注入

    def log_message(self, *a):  # 標準の対数出力は監査ログに一本化
        pass

    def _respond(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._respond(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def _html(self, code: int, body: str) -> None:
        self._respond(code, PAGE.format(body=body).encode(), "text/html; charset=utf-8")

    def _audit(self, status: int, extra: dict | None = None) -> None:
        self.store.audit(
            {
                "method": self.command,
                "path": self.path,
                "actor": self.headers.get("X-Actor", "unknown"),
                "status": status,
                **(extra or {}),
            }
        )

    def do_GET(self) -> None:
        if self.path == "/api/list":
            with self.store.lock:
                records = [dict(r) for r in self.store.records.values()]
            self._audit(200)
            self._json(200, {"records": records})
            return
        m = re.match(r"^/draft/([\w-]+)$", self.path)
        if m:
            r = self.store.records.get(m.group(1))
            if not r:
                self._html(404, "<p>見つかりません</p>")
                self._audit(404)
                return
            rev = r["review"]
            # 全てエスケープ: copy/reason/citations等はモデル出力＝信頼できない入力
            flags = "".join(f"<li>{esc(x)}</li>" for x in rev.get("risk_flags", []))
            ng = "・".join(esc(t) for t in rev.get("ng_terms", [])) or "なし"
            rid = esc(r["id"])
            act = f"<p>内容の版 <code>{version(r)}</code></p>"
            if r["status"] == "held":
                act += "<p class='warn'>保留中。担当者が原文とリスクを確認してください。</p>"
            self._html(
                200,
                f"""
<p><a href="/">← 一覧へ</a></p>
<h2>{rid}: {esc(r["product"])}（{esc(r["channel"])}）
<span class="chip {esc(r["status"])}">{STATUS_LABEL[r["status"]]}</span></h2>
<h3>入稿コピー{"（AI修正案）" if r.get("copy_is_revised") else ""}</h3>
<div class="copy">{esc(r["copy"])}</div>
<h3>審査情報</h3>
<ul><li>判定: {esc(rev.get("verdict", ""))}</li><li>根拠: {"・".join(esc(c) for c in rev.get("citations", []))}</li>
<li>NG語: {ng}</li>{flags and f'<li class="warn">リスクフラグ: <ul>{flags}</ul></li>' or ""}
<li>理由: {esc(rev.get("reason", ""))}</li></ul>
<p>作成: {esc(r["created_by"])} / {esc(r["created_at"])}</p>
{f"<p>送信: {esc(r.get('approved_by'))} / {esc(r.get('submitted_at'))}</p>" if r["status"] == "submitted" else act}
""",
            )
            self._audit(200)
            return
        if self.path == "/":
            rows = "".join(
                f"<tr><td><a href='/draft/{esc(r['id'])}'>{esc(r['id'])}</a></td><td>{esc(r['product'])}</td>"
                f"<td>{esc(r['channel'])}</td><td>{esc(r['review'].get('verdict', ''))}</td>"
                f"<td><span class='chip {esc(r['status'])}'>{STATUS_LABEL[r['status']]}</span></td></tr>"
                for r in sorted(self.store.records.values(), key=lambda x: x["id"])
            )
            self._html(
                200,
                "<table><tr><th>ID</th><th>商品</th><th>媒体</th><th>AI判定</th>"
                f"<th>状態</th></tr>{rows}</table>"
                if rows
                else "<p>案件がありません</p>",
            )
            self._audit(200)
            return
        self._html(404, "<p>見つかりません</p>")
        self._audit(404)

    def _read_json_body(self) -> tuple[dict | None, str | None]:
        """application/jsonのボディのみ受理（text/plainでのCSRF回避を封じる）。"""
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip()
        if ctype != "application/json":
            return None, "Content-Type: application/json が必要です"
        try:
            n = int(self.headers.get("Content-Length", 0))
            if 0 < n <= 1_000_000:
                data = json.loads(self.rfile.read(n))
                if isinstance(data, dict):
                    return data, None
        except ValueError:
            pass
        return None, "不正なJSONまたはサイズ"

    def do_POST(self) -> None:
        actor = self.headers.get("X-Actor", "unknown")
        if self.path == "/api/drafts":
            p, err = self._read_json_body()
            if err:
                self._json(400, {"ok": False, "error": err})
                self._audit(400)
                return
            required = {"id", "channel", "product", "copy", "status", "review"}
            review = p.get("review")
            if (
                not required <= set(p)
                or p["status"] not in ("draft", "held")
                or not isinstance(p["id"], str)
                or not re.fullmatch(r"[\w-]+", p["id"])
                or not isinstance(review, dict)
                or any(
                    not isinstance(review.get(k, []), list)
                    for k in ("citations", "ng_terms", "risk_flags")
                )
                or {"approved_by", "submitted_at", "submitted_version"} & p.keys()
            ):
                self._json(400, {"ok": False, "error": f"必須: {sorted(required)}、statusはdraft/held"})
                self._audit(400)
                return
            # サーバ側で保留を強制: リスクフラグ付きはdraft申告でもheldに矯正する
            coerced = False
            if (
                review.get("risk_flags")
                or review.get("verdict") not in ("承認", "要修正")
                or "risk_flags" not in review
            ) and p["status"] == "draft":
                p["status"] = "held"
                coerced = True
            with self.store.lock:
                if p["id"] in self.store.records:
                    self._json(409, {"ok": False, "error": "既に存在します"})
                    self._audit(409, {"id": p["id"]})
                    return
                rec = {**p, "created_by": actor, "created_at": now()}
                self.store.records[p["id"]] = rec
                self.store.save()
                result = {"id": p["id"], "version": version(rec), "coerced_to_held": coerced}
                self._audit(
                    201,
                    {
                        **result,
                        "new_status": p["status"],
                        "reason": "risk_flag" if coerced else "registered",
                    },
                )
            self._json(201, {**result, "ok": True, "status": p["status"]})
            return
        m = re.fullmatch(r"/api/submit/([\w-]+)", self.path)
        if m:
            self._audit(403, {"id": m.group(1), "reason": "http_disabled"})
            self._json(403, {"ok": False, "error": "HTTP からの模擬確定は禁止です"})
            return
        self._json(404, {"ok": False, "error": "不明なAPI"})
        self._audit(404)
