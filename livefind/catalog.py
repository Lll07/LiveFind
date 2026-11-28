import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "data" / "products.json"


def load_catalog(path=DATA_FILE):
    products = json.loads(Path(path).read_text(encoding="utf-8"))
    ids = [p["id"] for p in products]
    assert len(ids) == len(set(ids)), "duplicate product ID"
    return products
