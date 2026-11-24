import json
import os
import urllib.request


def extract(query, session_id):
    """Optional Dify Chatflow NLU. Returns None on any failure for local fallback."""
    key = os.getenv("DIFY_API_KEY")
    base = os.getenv("DIFY_BASE_URL")
    if not key or not base:
        return None
    payload = json.dumps({"inputs": {}, "query": query, "response_mode": "blocking", "user": session_id}, ensure_ascii=False).encode()
    request = urllib.request.Request(base.rstrip("/") + "/chat-messages", payload, {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            answer = json.load(response).get("answer", "")
        start, end = answer.find("{"), answer.rfind("}")
        return json.loads(answer[start:end + 1]) if start >= 0 and end > start else None
    except (OSError, ValueError, KeyError):
        return None
