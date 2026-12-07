#!/usr/bin/env python3
"""Format and verify the llama-swap model catalog."""
from __future__ import annotations

import argparse
import json
import sys


def rows(document: dict) -> list[dict]:
    """Return model rows from an OpenAI-compatible catalog."""
    return [
        item for item in document.get("data", [])
        if item.get("meta", {}).get("llamaswap", {}).get("type") == "model"
    ]


def format_catalog(document: dict) -> str:
    """Format the model catalog as a stable table."""
    output = [f"{'ID':<46} {'STATE':<9} {'CTX':<7} DESCRIPTION"]
    for item in rows(document):
        model_id = str(item.get("id", "?"))
        state = str(item.get("status", {}).get("value", "?"))
        context = str(item.get("context_length", "-"))
        description = str(item.get("description", ""))
        output.append(f"{model_id:<46} {state:<9} {context:<7} {description}")
    return "\n".join(output)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--require", help="Fail when this model ID is absent")
    args = parser.parse_args()
    document = json.load(sys.stdin)
    print(format_catalog(document))
    if args.require and args.require not in {item.get("id") for item in rows(document)}:
        print(f"ERROR: model is not exposed: {args.require}", file=sys.stderr)
        return 1
    if args.require:
        print(f"EXPOSED {args.require}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
