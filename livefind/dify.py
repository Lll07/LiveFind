import json
import os
import re
import urllib.request
from dataclasses import dataclass
from time import perf_counter
from urllib.error import HTTPError

from .search import BUDGET_OPERATORS, CATEGORIES, COLORS, SIZE_PATTERN, STYLES, valid_budget


@dataclass
class Extraction:
    status: str
    elapsed_ms: int = 0
    conditions: dict | None = None
    tokens: int | None = None


def normalize(answer):
    if not isinstance(answer, str):
        raise ValueError("Dify answer must be a JSON string")
    answer = answer.strip()
    if answer.startswith("```json\n") and answer.endswith("```"):
        answer = answer[len("```json\n"):-3]
    value = json.loads(answer)
    allowed = {"category": CATEGORIES, "color": COLORS, "color_group": ("浅色", "深色")}
    if not isinstance(value, dict) or value.keys() - (allowed.keys() | {"terms", "size", "max_price", "price_operator"}):
        raise ValueError("Dify returned fields outside the contract")
    for name, options in allowed.items():
        if name in value and (not isinstance(value[name], str) or value[name] not in options):
            raise ValueError(f"Invalid Dify field: {name}")
    terms = value.get("terms", [])
    if not isinstance(terms, list) or any(term not in STYLES for term in terms):
        raise ValueError("Invalid Dify terms")
    if "color" in value and "color_group" in value:
        raise ValueError("Dify returned two color filters")
    if "size" in value and (not isinstance(value["size"], str) or not re.fullmatch(SIZE_PATTERN, value["size"])):
        raise ValueError("Invalid Dify size")
    if "max_price" in value and not valid_budget(value["max_price"]):
        raise ValueError("Invalid Dify budget")
    if "price_operator" in value and ("max_price" not in value or value["price_operator"] not in BUDGET_OPERATORS):
        raise ValueError("Invalid Dify budget operator")
    return value


def extract(query, session_id):
    """Extract one turn of preferences; report failures without exposing secrets."""
    key = os.getenv("DIFY_API_KEY")
    base = os.getenv("DIFY_BASE_URL")
    if not key or not base:
        return Extraction("not_configured")
    payload = json.dumps({"inputs": {}, "query": query, "response_mode": "blocking", "user": session_id}, ensure_ascii=False).encode()
    start = perf_counter()
    tokens = None
    try:
        request = urllib.request.Request(base.rstrip("/") + "/chat-messages", payload, {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=8) as response:
            result = json.load(response)
        if not isinstance(result, dict):
            raise ValueError("Invalid Dify response")
        metadata = result.get("metadata")
        usage = metadata.get("usage") if isinstance(metadata, dict) else None
        total_tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
        tokens = total_tokens if type(total_tokens) is int else None
        conditions = normalize(result.get("answer"))
    except HTTPError as error:
        error.close()
        return Extraction(f"http_{error.code}", round((perf_counter() - start) * 1000))
    except OSError:
        return Extraction("network_error", round((perf_counter() - start) * 1000))
    except ValueError:
        return Extraction("invalid_response", round((perf_counter() - start) * 1000), tokens=tokens)
    return Extraction("ok", round((perf_counter() - start) * 1000), conditions, tokens)
