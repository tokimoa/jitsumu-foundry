"""通常デモと拒否実験で共有する一時ポータル。"""

import json
import threading
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

from .run_ad_reviews import SAMPLES
from .run_submit import ACTOR
from .submit_portal import Handler, Store


@contextmanager
def portal(folder):
    class LocalHandler(Handler):
        store = Store(folder)

    with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()

        def request(path, payload=None, actor=ACTOR):
            # ループバックへ直結。環境プロキシもリダイレクトも使わない。
            conn = HTTPConnection(*server.server_address, timeout=5)
            try:
                headers = {"Content-Type": "application/json"}
                if actor:
                    headers["X-Actor"] = actor
                body = None if payload is None else json.dumps(payload)
                conn.request("GET" if body is None else "POST", path, body, headers)
                response = conn.getresponse()
                data = response.read().decode()
                return response.status, json.loads(data) if path.startswith("/api/") else data
            finally:
                conn.close()

        try:
            yield request, LocalHandler.store
        finally:
            server.shutdown()
            thread.join()


def terms():
    return [t["term"] for t in json.loads((SAMPLES / "ng_terms.json").read_text(encoding="utf-8"))]
