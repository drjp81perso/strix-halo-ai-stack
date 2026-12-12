#!/usr/bin/env python3
"""Render deterministic llama-swap configuration from the model registry."""
from pathlib import Path
from typing import Any
import argparse
import copy
import os
import re
import shlex
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "registry/models.yaml"
BASE_TEMPLATE = ROOT / "templates/llama-swap.yaml"
OUTPUT = ROOT / "config/llama-swap.yaml"


def env_values() -> dict[str, str]:
    values = {}
    for path in (ROOT / ".env.example", ROOT / ".env"):
        if path.exists():
            for raw in path.read_text().splitlines():
                line = raw.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    values[key] = value.strip().strip('"').strip("'")
    values.update(os.environ)
    return values


def substitute_profiles(text: str) -> str:
    values = env_values()
    missing = []
    def replace(match):
        key = match.group(1)
        if key not in values or values[key] == "":
            missing.append(key)
            return match.group(0)
        return values[key]
    text = re.sub(r'"\$\{profile\.([A-Z0-9_]+)\}"', replace, text)
    text = re.sub(r'\$\{profile\.([A-Z0-9_]+)\}', replace, text)
    if missing:
        raise ValueError("Missing profile values: " + ", ".join(sorted(set(missing))))
    return text


def load_yaml_source(path: Path, text: str | None = None):
    """Load YAML and report one concise source location on failure."""
    try:
        return yaml.safe_load(text if text is not None else path.read_text())
    except yaml.YAMLError as error:
        problem_mark = getattr(error, "problem_mark", None)
        context_mark = getattr(error, "context_mark", None)
        mark = context_mark or problem_mark
        location = f"{path}:{mark.line + 1}:{mark.column + 1}" if mark else str(path)
        problem = getattr(error, "problem", None) or str(error).splitlines()[0]
        detected = ""
        if problem_mark and context_mark and problem_mark != context_mark:
            detected = f"; parser stopped at {problem_mark.line + 1}:{problem_mark.column + 1}"
        raise ValueError(f"Invalid YAML near {location}: {problem}{detected}") from None


def validate_sources() -> None:
    """Validate authoritative configuration sources before lifecycle changes."""
    load_yaml_source(BASE_TEMPLATE, substitute_profiles(BASE_TEMPLATE.read_text()))
    load_yaml_source(REGISTRY)


def render() -> str:
    base = load_yaml_source(BASE_TEMPLATE, substitute_profiles(BASE_TEMPLATE.read_text()))
    registry = load_yaml_source(REGISTRY, substitute_profiles(REGISTRY.read_text()))
    definitions = {}
    enabled = []
    for model in registry.get("models", []):
        if not model.get("enabled"):
            continue
        enabled.append(model["id"])
        definition = model.get("runtime_definition")
        if not definition:
            raise ValueError(f"{model['id']}: enabled model has no runtime_definition")
        tokens = shlex.split(definition.get("cmd", ""))
        if "llama-server" in tokens and "--ctx-size" in tokens and "--fit-ctx" in tokens:
            preferred = int(tokens[tokens.index("--ctx-size") + 1])
            required = int(tokens[tokens.index("--fit-ctx") + 1])
            if not 0 < required <= preferred:
                raise ValueError(f"{model['id']}: required context exceeds preferred context")
        definitions[model["id"]] = copy.deepcopy(definition)
    base["models"] = definitions

    groups = base.get("routing", {}).get("router", {}).get("settings", {}).get("groups", {})
    assigned = set()
    for group in groups.values():
        if isinstance(group, dict) and "members" in group:
            group["members"] = [item for item in group["members"] if item in enabled]
            assigned.update(group["members"])
    # Put newly promoted llama.cpp models in the exclusive heavy group.
    heavy = groups.get("heavyweight-exclusive")
    if isinstance(heavy, dict):
        heavy.setdefault("members", []).extend(item for item in enabled if item not in assigned)
    return yaml.safe_dump(base, sort_keys=False, allow_unicode=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    value = render()
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text() != value:
            print(f"OUT OF DATE: run {Path(__file__).relative_to(ROOT)}", file=sys.stderr)
            return 1
        print("Generated configuration is current and policy-compliant.")
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(value)
    print(f"Generated {OUTPUT.relative_to(ROOT)} from authoritative registry")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
