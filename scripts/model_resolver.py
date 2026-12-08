#!/usr/bin/env python3
"""Resolve Hugging Face GGUF repositories into complete artifact sets."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, Optional
import argparse
import json
import os
import re
import urllib.parse
import urllib.request
import yaml
import importlib.util
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = ROOT / "registry" / "models.lock.yaml"
HF_API = "https://huggingface.co/api"
_AUTH_SPEC = importlib.util.spec_from_file_location("hf_auth", ROOT / "scripts/hf_auth.py")
hf_auth = importlib.util.module_from_spec(_AUTH_SPEC)
assert _AUTH_SPEC.loader
sys.modules.setdefault("hf_auth", hf_auth)
_AUTH_SPEC.loader.exec_module(hf_auth)
QUANT_ORDER = (
    "Q5_K_M", "Q4_K_M", "Q6_K", "Q5_K_S", "Q4_K_S", "Q3_K_M",
    "Q3_K_S", "Q2_K", "IQ4_XS", "IQ3_M", "IQ2_M", "Q8_0", "BF16", "F16",
)
QUANT_RE = re.compile(
    r"(?<![A-Z0-9])(" + "|".join(re.escape(x) for x in sorted(QUANT_ORDER, key=len, reverse=True)) + r")(?![A-Z0-9])",
    re.I,
)
SHARD_RE = re.compile(r"^(.*?)-(\d{5})-of-(\d{5})\.gguf$", re.I)


@dataclass(frozen=True)
class Artifact:
    path: str
    size: int
    role: str = "weight"
    shard: Optional[int] = None
    shard_count: Optional[int] = None


@dataclass(frozen=True)
class Resolution:
    repository: str
    revision: str
    format: str
    quantization: str
    total_bytes: int
    primary_file: str
    projector_file: Optional[str]
    files: tuple[Artifact, ...]

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["files"] = [asdict(item) for item in self.files]
        return value


def load_env() -> dict[str, str]:
    values = dict(os.environ)
    path = ROOT / ".env"
    if path.exists():
        for raw in path.read_text().splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values.setdefault(key, value.strip().strip('"').strip("'"))
    return values


def hf_json(path: str) -> dict[str, Any]:
    token_value, _ = hf_auth.token(os.environ, ROOT / ".env")
    request = urllib.request.Request(f"{HF_API}{path}")
    if token_value:
        request.add_header("Authorization", f"Bearer {token_value}")
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode())


def repository_metadata(repository: str) -> dict[str, Any]:
    quoted = urllib.parse.quote(repository, safe="/")
    return hf_json(f"/models/{quoted}?blobs=true")


def discover(query: str, limit: int = 30) -> list[dict[str, Any]]:
    """Return only Hugging Face repositories that contain GGUF model weights."""
    params = urllib.parse.urlencode({
        "search": query,
        "filter": "gguf",
        "sort": "downloads",
        "direction": "-1",
        "limit": limit,
        "full": "true",
    })
    data = hf_json(f"/models?{params}")
    rows = []
    for item in data if isinstance(data, list) else []:
        repository = str(item.get("id", ""))
        if not repository:
            continue
        try:
            metadata = repository_metadata(repository)
        except Exception:
            continue
        groups = group_gguf_files(metadata.get("siblings", []))
        if not groups:
            continue
        rows.append({
            "repository": repository,
            "downloads": int(item.get("downloads", 0) or 0),
            "likes": int(item.get("likes", 0) or 0),
            "license": (metadata.get("cardData", {}) or {}).get("license", "unknown"),
            "quantizations": {
                name: sum(file.size for file in files)
                for name, files in groups.items()
            },
        })
    return rows


def quantization(path: str) -> Optional[str]:
    match = QUANT_RE.search(path.upper())
    return match.group(1).upper() if match else None


def is_projector(path: str) -> bool:
    return "mmproj" in Path(path).name.lower()


def is_partial_component(path: str) -> bool:
    """Identify component GGUF files that are not standalone models."""
    name = Path(path).name.lower()
    component_patterns = (
        r"^trunk\d+[-_.]", r"^layer\d+[-_.]", r"^block\d+[-_.]",
        r"[-_.]trunk\d+[-_.]", r"[-_.]layer\d+[-_.]",
    )
    return any(re.search(pattern, name) for pattern in component_patterns)


def group_gguf_files(siblings: Iterable[dict[str, Any]]) -> dict[str, list[Artifact]]:
    """Group complete weight files by quantization; reject incomplete shards."""
    grouped: dict[str, list[Artifact]] = {}
    for item in siblings:
        path = str(item.get("rfilename", ""))
        if not path.lower().endswith(".gguf") or is_projector(path) or is_partial_component(path):
            continue
        quant = quantization(path)
        if not quant:
            continue
        shard_match = SHARD_RE.match(path)
        artifact = Artifact(
            path=path,
            size=int(item.get("size", 0) or 0),
            shard=int(shard_match.group(2)) if shard_match else None,
            shard_count=int(shard_match.group(3)) if shard_match else None,
        )
        grouped.setdefault(quant, []).append(artifact)

    complete: dict[str, list[Artifact]] = {}
    for quant, files in grouped.items():
        sharded = [item for item in files if item.shard_count]
        unsharded = [item for item in files if not item.shard_count]
        candidates: list[list[Artifact]] = []
        if unsharded:
            candidates.extend([[item] for item in unsharded])
        by_family: dict[tuple[str, int], list[Artifact]] = {}
        for item in sharded:
            match = SHARD_RE.match(item.path)
            assert match
            by_family.setdefault((match.group(1), item.shard_count or 0), []).append(item)
        for (_, count), family in by_family.items():
            indices = sorted(item.shard or 0 for item in family)
            if indices == list(range(1, count + 1)):
                candidates.append(sorted(family, key=lambda item: item.shard or 0))
        if candidates:
            complete[quant] = min(candidates, key=lambda group: sum(item.size for item in group))
    return complete


def choose_projector(siblings: Iterable[dict[str, Any]], preferences=("Q8_0", "BF16", "F16")) -> Optional[Artifact]:
    candidates = [
        Artifact(str(item.get("rfilename", "")), int(item.get("size", 0) or 0), role="projector")
        for item in siblings
        if str(item.get("rfilename", "")).lower().endswith(".gguf") and is_projector(str(item.get("rfilename", "")))
    ]
    for preference in preferences:
        matching = [item for item in candidates if preference in item.path.upper()]
        if matching:
            return min(matching, key=lambda item: item.size)
    return min(candidates, key=lambda item: item.size) if len(candidates) == 1 else None


def resolve_explicit(repository: str, paths: Iterable[str]) -> Resolution:
    """Resolve exact registry paths for GGUF, BIN, ONNX, or SafeTensors."""
    requested = list(paths)
    if not requested:
        raise ValueError(f"{repository}: no explicit artifacts")
    if any("*" in path or "?" in path for path in requested):
        raise ValueError(f"{repository}: wildcard artifacts require a format resolver")
    metadata = repository_metadata(repository)
    by_path = {
        str(item.get("rfilename", "")): item
        for item in metadata.get("siblings", [])
    }
    missing = [path for path in requested if path not in by_path]
    if missing:
        raise ValueError(f"{repository}: artifacts not found: {', '.join(missing)}")
    artifacts = []
    for path in requested:
        role = "projector" if is_projector(path) else "weight"
        artifacts.append(Artifact(
            path=path,
            size=int(by_path[path].get("size", 0) or 0),
            role=role,
        ))
    weights = [item for item in artifacts if item.role == "weight"]
    if not weights:
        raise ValueError(f"{repository}: explicit artifacts have no model weight")
    suffix = Path(weights[0].path).suffix.lower().lstrip(".") or "file"
    projector = next((item for item in artifacts if item.role == "projector"), None)
    return Resolution(
        repository=repository,
        revision=str(metadata.get("sha", "")),
        format=suffix,
        quantization=quantization(weights[0].path) or "explicit",
        total_bytes=sum(item.size for item in artifacts),
        primary_file=weights[0].path,
        projector_file=projector.path if projector else None,
        files=tuple(artifacts),
    )


def resolve(repository: str, budget_bytes: Optional[int] = None, preferences=QUANT_ORDER) -> Resolution:
    metadata = repository_metadata(repository)
    siblings = metadata.get("siblings", [])
    groups = group_gguf_files(siblings)
    if not groups:
        raise ValueError(f"{repository}: no complete GGUF quantization family")

    projector = choose_projector(siblings)
    projector_bytes = projector.size if projector else 0
    selected_quant = None
    selected_files = None
    for preference in preferences:
        files = groups.get(preference)
        required_bytes = sum(item.size for item in files or []) + projector_bytes
        if files and (budget_bytes is None or required_bytes <= budget_bytes):
            selected_quant, selected_files = preference, files
            break
    if selected_files is None:
        available = sorted(groups.items(), key=lambda item: sum(file.size for file in item[1]))
        if budget_bytes is not None:
            raise ValueError(f"{repository}: no complete GGUF set fits {budget_bytes} bytes")
        selected_quant, selected_files = available[0]

    all_files = list(selected_files) + ([projector] if projector else [])
    return Resolution(
        repository=repository,
        revision=str(metadata.get("sha", "")),
        format="gguf",
        quantization=str(selected_quant),
        total_bytes=sum(item.size for item in all_files),
        primary_file=selected_files[0].path,
        projector_file=projector.path if projector else None,
        files=tuple(all_files),
    )


def load_lock(path: Path = LOCK_PATH) -> dict[str, Any]:
    if not path.exists():
        return {"schema": 1, "models": {}}
    return yaml.safe_load(path.read_text()) or {"schema": 1, "models": {}}


def save_resolution(model_id: str, resolution: Resolution, path: Path = LOCK_PATH) -> None:
    data = load_lock(path)
    data.setdefault("schema", 1)
    data.setdefault("models", {})[model_id] = resolution.to_dict()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def profile_budget(profile: Path) -> int:
    """Return the artifact budget from explicit device-memory profile data."""
    values = {}
    for raw in profile.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key] = value.strip().strip('"').strip("'")
    if "MODEL_ARTIFACT_BUDGET_GIB" in values:
        capacity = float(values["MODEL_ARTIFACT_BUDGET_GIB"])
        return int(capacity * 1024 ** 3)
    if "GPU_MAPPABLE_GIB" in values:
        capacity = float(values["GPU_MAPPABLE_GIB"])
        return int(capacity * 0.85 * 1024 ** 3)
    match = re.search(r"(?:discrete|unified)-(\d+)gb", profile.stem, re.I)
    if not match:
        raise ValueError(f"Cannot infer device memory from profile: {profile.name}")
    return int(int(match.group(1)) * 0.85 * 1024 ** 3)


def main() -> int:
    parser = argparse.ArgumentParser(description="Discover and resolve complete GGUF artifact sets")
    sub = parser.add_subparsers(dest="command", required=True)
    find = sub.add_parser("discover")
    find.add_argument("query")
    find.add_argument("--limit", type=int, default=30)
    find.add_argument("--json", action="store_true")
    select = sub.add_parser("resolve")
    select.add_argument("model_id")
    select.add_argument("repository")
    select.add_argument("--profile", type=Path)
    select.add_argument("--budget-gib", type=float)
    select.add_argument("--write-lock", action="store_true")
    select.add_argument("--json", action="store_true")
    args = parser.parse_args()

    if args.command == "discover":
        rows = discover(args.query, args.limit)
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for row in rows:
                quantizations = ", ".join(row["quantizations"])
                print(f'{row["repository"]:<60} {quantizations}')
        return 0

    budget = None
    if args.profile:
        budget = profile_budget(args.profile)
    elif args.budget_gib is not None:
        budget = int(args.budget_gib * 1024 ** 3)
    result = resolve(args.repository, budget_bytes=budget)
    if args.write_lock:
        save_resolution(args.model_id, result)
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(f"MODEL {args.model_id}")
        print(f"REPOSITORY {result.repository}@{result.revision}")
        print(f"QUANTIZATION {result.quantization}")
        print(f"DOWNLOAD_GIB {result.total_bytes / 1024 ** 3:.2f}")
        print(f"PRIMARY {result.primary_file}")
        for artifact in result.files:
            print(f" FILE {artifact.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
