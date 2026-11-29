import json
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from .agent import run_agent
from .catalog import ROOT
from .catalog_db import CatalogDB
from .dify import extract
from .pricing import price_fields, price_reply
from .rag import run_workflow
from .search import ROOM_ID, compare, recommend

CATALOG = CatalogDB()
SESSIONS = {}
WEB = ROOT / "web"


def find_products(query, state, session_id):
    extraction = extract(query, session_id)
    rerank = None
    if os.getenv("DIFY_RAG_API_KEY"):
        rerank = lambda search_state, eligible: run_workflow(query, search_state, eligible, session_id)
    answer = recommend([], query, state, extraction.conditions, rerank=rerank,
                       eligible_query=CATALOG.eligible_products)
    return {**answer, "dify": {"status": extraction.status, "elapsed_ms": extraction.elapsed_ms}}


def price_followup(query, state):
    if not re.search(r"(?:便宜|划算|贵|省)(?:了)?多少|比(?:平时|历史(?:参考)?价|参考价).*(?:便宜|贵|划算)吗", query):
        return None
    number = re.search(r"(?<!\d)(\d{1,4})\s*号", query)
    position = re.search(r"第\s*([一二三123])\s*件", query)
    last = state.get("last_ids", [])
    verified = state.get("last_verified_ids", [])
    if number:
        products = [p for p in CATALOG.list_products() if p["number"] == int(number.group(1))]
    elif position:
        index = dict(zip("一二三123", (0, 1, 2, 0, 1, 2)))[position.group(1)]
        products = CATALOG.list_products(ids=last[index:index + 1])
    elif len(last) == 1 or (len(verified) == 1 and verified[0] in last):
        products = CATALOG.list_products(ids=last if len(last) == 1 else verified)
    else:
        products = []
    if not products:
        return {"reply": "你想查哪件？请说商品编号或上一轮结果里的顺序。",
                "products": [], "state": state, "no_result": True}
    product = products[0]
    reply = price_reply(product)
    return {"reply": reply, "products": [{**product, **price_fields(product), "reason": "价格对比"}],
            "state": state, "no_result": False}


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
            self.send_json({"room_id": ROOM_ID, "snapshot": "天猫公开商品资料与历史参考价，挂车和库存为演示设置", "products": CATALOG.list_products()})
            return
        if path == "/api/health":
            base = os.getenv("DIFY_BASE_URL")
            self.send_json({"ok": True, "catalog_storage": "sqlite", "dify_configured": bool(os.getenv("DIFY_API_KEY") and base),
                            "rag_configured": bool(os.getenv("DIFY_RAG_API_KEY") and base),
                            "agent_configured": bool(os.getenv("DIFY_AGENT_API_KEY") and base)})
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
        if self.path == "/api/tools/check-stock":
            if not isinstance(body, dict) or any(
                not isinstance(body.get(key), str) or not body[key].strip()
                for key in ("product_id", "color", "size")
            ):
                self.send_json({"error": "product_id、color 和 size 必须是非空字符串"}, 400)
                return
            self.send_json(CATALOG.check_stock(body["product_id"], body["color"], body["size"]))
        elif self.path == "/api/tools/search-products":
            query = body.get("query") if isinstance(body, dict) else None
            if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
                self.send_json({"error": "query 必须是 1 至 500 个字符的非空字符串"}, 400)
                return
            result = find_products(query.strip(), {}, secrets.token_urlsafe(12))
            self.send_json({"search_result": result})
        elif self.path == "/api/chat":
            query = str(body.get("query", "")).strip()[:500]
            if not query:
                self.send_json({"error": "请输入需求"}, 400)
                return
            sid = str(body.get("session_id") or secrets.token_urlsafe(12))[:80]
            previous = SESSIONS.get(sid, {})
            answer = price_followup(query, previous)
            agent_trace = None
            if answer is None and os.getenv("DIFY_AGENT_API_KEY"):
                answer, agent_trace = run_agent(query, previous, CATALOG, lambda state: find_products(query, state, sid), sid)
            if answer is None:
                answer = find_products(query, previous, sid)
                if agent_trace is not None:
                    agent_trace["fallback"] = "search_products"
            SESSIONS[sid] = answer["state"]
            self.send_json({"session_id": sid, **answer, **({"agent": agent_trace} if agent_trace is not None else {})})
        elif self.path == "/api/compare":
            ids = body.get("ids", [])
            if not isinstance(ids, list) or len(ids) > 3 or any(not isinstance(pid, str) for pid in ids):
                self.send_json({"error": "最多比较 3 件商品"}, 400)
                return
            self.send_json(compare(CATALOG.list_products(ids=ids), ids))
        else:
            self.send_json({"error": "未找到接口"}, 404)


def main():
    CATALOG.initialize()
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8765"))
    with ThreadingHTTPServer((host, port), Handler) as httpd:
        print(f"LiveFind: http://{host}:{port}", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
