"""Evaluate model-selected action sequences through LiveFind's chat API."""
import argparse
import json
from pathlib import Path
import urllib.request

from livefind.catalog import ROOT


def evaluate(base, cases):
    report = []
    for case in cases:
        session_id = None
        previous_ids = []
        for turn in case["turns"]:
            payload = json.dumps({"query": turn["query"], "session_id": session_id}).encode()
            request = urllib.request.Request(base + "/api/chat", payload, {"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=90) as response:
                answer = json.load(response)
            session_id = answer["session_id"]
            agent = answer.get("agent", {})
            steps = agent.get("steps", [])
            status = agent.get("status", "agent_not_enabled")
            actions = [step["action"] for step in steps]
            ids = [p["id"] for p in answer["products"]]
            numbers = [p["number"] for p in answer["products"]]
            passed = actions == turn["actions"] and status == turn["status"]
            if "numbers" in turn:
                passed = passed and numbers == turn["numbers"]
            if "minimum_products" in turn:
                passed = passed and len(ids) >= turn["minimum_products"]
            if "positions" in turn:
                targets = [previous_ids[i - 1] for i in turn["positions"] if i <= len(previous_ids)]
                passed = passed and len(targets) == len(turn["positions"]) and ids == targets
            if turn.get("compares_first_two"):
                passed = passed and bool(steps) and ids == steps[0]["result_ids"][:2]
            report.append({"id": case["id"], "query": turn["query"], "passed": passed, "elapsed_ms": agent.get("elapsed_ms"),
                           "expected": turn, "status": status, "steps": steps, "numbers": numbers})
            previous_ids = answer["state"].get("last_ids", [])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--cases", type=Path, default=ROOT / "data" / "agent_eval_seed.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = evaluate(args.url.rstrip("/"), json.loads(args.cases.read_text(encoding="utf-8")))
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    passed = sum(row["passed"] for row in rows)
    print(f"Agent checks: {passed}/{len(rows)} passed; report: {args.output}")
    if passed != len(rows):
        parser.exit(1)


if __name__ == "__main__":
    main()
