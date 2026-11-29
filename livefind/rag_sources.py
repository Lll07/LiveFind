"""Read the source of truth for independent host transcript excerpts."""
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from .catalog import ROOT

DEFAULT_SOURCE_FILE = ROOT / "data" / "rag_anchor_evidence.json"
SOURCE_ID = re.compile(r"[a-z0-9-]+")


def load_anchor_evidence(path=None):
    file = Path(path or os.getenv("LIVEFIND_RAG_ANCHOR_EVIDENCE_PATH") or DEFAULT_SOURCE_FILE)
    items = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError("Anchor evidence must be an array")
    sources = {}
    for item in items:
        if not isinstance(item, dict) or any(not isinstance(item.get(key), str) or not item[key].strip()
                                            for key in ("evidence_id", "product_id", "text", "source_label")):
            raise ValueError("Invalid anchor evidence record")
        evidence_id = item["evidence_id"]
        terms = item.get("term_evidence", {})
        if (not SOURCE_ID.fullmatch(evidence_id) or not SOURCE_ID.fullmatch(item["product_id"])
                or evidence_id in sources or type(item.get("is_demo")) is not bool
                or not isinstance(terms, dict) or any(not term or not isinstance(span, str)
                                                       or not span.strip() or span not in item["text"]
                                                       for term, span in terms.items())):
            raise ValueError("Invalid anchor evidence ID, demo flag or terms")
        source_url = item.get("source_url")
        if source_url is not None and (not isinstance(source_url, str) or urlsplit(source_url).scheme != "https"
                                       or not urlsplit(source_url).hostname):
            raise ValueError("Anchor source_url must be an HTTPS URL")
        sources[evidence_id] = item
    return sources
