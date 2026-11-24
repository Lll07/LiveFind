import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .catalog import ROOT, load_catalog
from .dify import extract
from .search import compare, recommend

PRODUCTS = load_catalog()
SESSIONS = {}
WEB = ROOT / "web"


class Handler(BaseHTTPRequestHandler):
    def send_json(self, value, status=200):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/products":
            self.send_json({"room_id": "demo-room", "snapshot": "演示数据，非实时抖音商品", "products": PRODUCTS})
            return
        if path == "/api/health":
            self.send_json({"ok": True, "dify_configured": bool(os.getenv("DIFY_API_KEY") and os.getenv("DIFY_BASE_URL"))})
            return
        name = "index.html" if path == "/" else path.lstrip("/")
        file = (WEB / name).resolve()
        if not file.is_relative_to(WEB.resolve()) or not file.is_file():
            self.send_error(404)
            return
        types = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml"}
        content = file.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", types.get(file.suffix, "application/octet-stream") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size > 8192:
                self.send_json({"error": "请求过大"}, 413)
                return
            body = json.loads(self.rfile.read(size))
        except (ValueError, TypeError):
            self.send_json({"error": "JSON 格式错误"}, 400)
            return
        if self.path == "/api/chat":
            query = str(body.get("query", "")).strip()[:500]
            if not query:
                self.send_json({"error": "请输入需求"}, 400)
                return
            sid = str(body.get("session_id") or secrets.token_urlsafe(12))[:80]
            previous = SESSIONS.get(sid, {})
            answer = recommend(PRODUCTS, query, previous, extract(query, sid))
            SESSIONS[sid] = answer["state"]
            self.send_json({"session_id": sid, **answer})
        elif self.path == "/api/compare":
            ids = body.get("ids", [])
            if not isinstance(ids, list) or len(ids) > 3:
                self.send_json({"error": "最多比较 3 件商品"}, 400)
                return
            self.send_json(compare(PRODUCTS, ids))
        else:
            self.send_json({"error": "未找到接口"}, 404)


def main():
    port = int(os.getenv("PORT", "8765"))
    print(f"LiveFind: http://localhost:{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
