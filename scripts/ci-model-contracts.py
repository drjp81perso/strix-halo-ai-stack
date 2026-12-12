#!/usr/bin/env python3
"""Validate model lifecycle contracts without an inference endpoint."""
from __future__ import annotations

from pathlib import Path
import json
import re
import shlex
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]


def load(path: str, default=None):
    file = ROOT / path
    if not file.exists():
        return default if default is not None else {}
    return yaml.safe_load(file.read_text()) or (default if default is not None else {})


def error(errors: list[str], message: str) -> None:
    errors.append(message)


def main() -> int:
    errors: list[str] = []
    warnings: list[str] = []
    registry = load("registry/models.yaml", {"models": []})
    lock = load("registry/models.lock.yaml", {"models": {}})
    active_tests = load("tests/models.yaml", {"tests": {}}).get("tests", {})
    planned = load("tests/planned-models.yaml", {"planned_tests": {}}).get("planned_tests", {})
    config = load("config/llama-swap.yaml", {"models": {}})
    policy = load("templates/runtime-policy.yaml", {})
    forbidden = set(policy.get("llama_server", {}).get("forbidden_flags", []))
    required = set(policy.get("llama_server", {}).get("required_flags", []))
    models = registry.get("models", [])
    ids = [item.get("id") for item in models]

    if None in ids:
        error(errors, "registry model is missing id")
    if len(ids) != len(set(ids)):
        error(errors, "registry contains duplicate model IDs")

    enabled_ids = {item["id"] for item in models if item.get("enabled")}
    config_ids = set(config.get("models", {}))
    if enabled_ids != config_ids:
        error(errors, f"enabled/config mismatch: enabled={sorted(enabled_ids)} config={sorted(config_ids)}")

    groups = config.get("routing", {}).get("router", {}).get("settings", {}).get("groups", {})
    grouped = [member for group in groups.values() for member in group.get("members", [])]
    unknown_grouped = set(grouped) - config_ids
    if unknown_grouped:
        error(errors, f"routing contains unknown models: {sorted(unknown_grouped)}")
    if len(grouped) != len(set(grouped)):
        error(errors, "routing contains duplicate model membership")

    for model in models:
        model_id = model["id"]
        enabled = bool(model.get("enabled"))
        if enabled:
            if model_id not in active_tests:
                error(errors, f"{model_id}: active model has no executable test")
            if model_id in planned:
                error(errors, f"{model_id}: active model has stale planned test")
            definition = model.get("runtime_definition")
            if not definition:
                error(errors, f"{model_id}: active model has no runtime definition")
                continue
            command = definition.get("cmd", "")
            try:
                tokens = shlex.split(command)
            except ValueError as exc:
                error(errors, f"{model_id}: invalid runtime quoting: {exc}")
                continue
            if "llama-server" in tokens:
                missing = required - set(tokens)
                bad = forbidden & set(tokens)
                if missing:
                    error(errors, f"{model_id}: missing runtime flags {sorted(missing)}")
                if bad:
                    error(errors, f"{model_id}: forbidden runtime flags {sorted(bad)}")
                model_index = tokens.index("--model") + 1 if "--model" in tokens else -1
                if model_index < 0 or model_index >= len(tokens):
                    error(errors, f"{model_id}: no explicit model path")
                elif any(char in tokens[model_index] for char in "*?"):
                    error(errors, f"{model_id}: runtime model path contains wildcard")
                capabilities = definition.get("capabilities", {})
                context = capabilities.get("context")
                if "--ctx-size" in tokens:
                    value = tokens[tokens.index("--ctx-size") + 1]
                    if str(context) != value:
                        error(errors, f"{model_id}: advertised context {context} differs from runtime {value}")
                if capabilities.get("tools") and "--jinja" not in tokens:
                    error(errors, f"{model_id}: tools are advertised without Jinja templates")
        elif model_id not in planned:
            error(errors, f"{model_id}: candidate has no planned test")

    for model_id, resolution in lock.get("models", {}).items():
        if model_id not in ids:
            warnings.append(f"{model_id}: lock entry has no registry model")
        files = resolution.get("files", [])
        paths = [item.get("path") for item in files]
        if not paths or resolution.get("primary_file") not in paths:
            error(errors, f"{model_id}: invalid resolved manifest")
        shard_counts = {item.get("shard_count") for item in files if item.get("shard_count")}
        if shard_counts:
            if len(shard_counts) != 1:
                error(errors, f"{model_id}: conflicting shard counts")
            else:
                count = next(iter(shard_counts))
                indices = sorted(item.get("shard") for item in files if item.get("role") == "weight")
                if indices != list(range(1, count + 1)):
                    error(errors, f"{model_id}: incomplete shard set")

    result = {"status": "pass" if not errors else "fail", "errors": errors, "warnings": warnings}
    print(json.dumps(result, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
