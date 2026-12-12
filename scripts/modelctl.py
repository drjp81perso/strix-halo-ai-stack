#!/usr/bin/env python3
"""Unified registry-authoritative model acquisition lifecycle."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = ROOT / "registry" / "models.yaml"
LOCK_PATH = ROOT / "registry" / "models.lock.yaml"
STATE_PATH = ROOT / "state" / "models-installed.yaml"
IGNORED = {".cache", ".locks", ".trash", ".staging", ".gitkeep"}


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


resolver = load_module("model_resolver", ROOT / "scripts" / "model_resolver.py")
hf_auth = load_module("hf_auth_modelctl", ROOT / "scripts" / "hf_auth.py")


def load_yaml(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    return yaml.safe_load(path.read_text()) if path.exists() else default


def save_yaml(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(yaml.safe_dump(value, sort_keys=False))
    os.replace(temporary, path)


def load_registry() -> dict[str, Any]:
    return load_yaml(REGISTRY_PATH, {"schema": 2, "models": []})


def model_entry(model_id: str) -> dict[str, Any]:
    for model in load_registry().get("models", []):
        if model.get("id") == model_id:
            return model
    raise KeyError(f"Model is not in registry: {model_id}")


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


def model_root() -> Path:
    value = load_env().get("MODEL_DIR")
    return Path(value).expanduser().resolve() if value else (ROOT / "models").resolve()


def relative_dir(model: dict[str, Any]) -> Path:
    path = Path(model.get("local_dir", f"models/{model['id']}"))
    return Path(*path.parts[1:]) if path.parts and path.parts[0] == "models" else path


def budget_bytes(profile: Optional[Path], budget_gib: Optional[float]) -> Optional[int]:
    if budget_gib is not None:
        return int(budget_gib * 1024 ** 3)
    if profile:
        return resolver.profile_budget(profile)
    return None


def model_path(model: dict[str, Any], filename: str) -> str:
    """Return the container path for one installed model artifact."""
    return "/models/" + str(relative_dir(model) / filename)


def context_policy(model: dict[str, Any]) -> tuple[int, int]:
    """Keep preferred context and required context separate."""
    values = load_env()
    preferred = int(model.get("target_context", values.get("LLM_DEFAULT_CONTEXT_SIZE", "1048576")))
    required = int(model.get("required_context", values.get("LLM_DEFAULT_FIT_CONTEXT", "524288")))
    if required <= 0 or preferred < required:
        raise ValueError(f"{model['id']}: preferred context must be at least required context ({required})")
    return preferred, required


def qualification_context(model: dict[str, Any]) -> int:
    """Return preferred context without shrinking it for a short test."""
    return context_policy(model)[0]


def runtime_definition(model: dict[str, Any], resolution) -> dict[str, Any]:
    """Create a safe default runtime definition for a resolved model."""
    engine = model.get("engine", "llama.cpp-vulkan")
    role = model.get("role", "chat")
    model_id = model["id"]
    if engine not in ("llama.cpp-vulkan", "llama.cpp-vulkan-experimental"):
        existing = model.get("runtime_definition")
        if existing:
            return existing
        raise ValueError(f"{model_id}: automatic runtime generation is not supported for {engine}")

    context, required_context = context_policy(model)
    command = (
        "admit-run ${env.HEAVY_HOST_RESERVE_GB} ${env.HEAVY_MAX_CURRENT_GTT_GB} -- "
        "llama-server --host 127.0.0.1 --port ${PORT} "
        f"--model {model_path(model, resolution.primary_file)} "
    )
    if resolution.projector_file:
        command += f"--mmproj {model_path(model, resolution.projector_file)} "
    command += (
        f"--ctx-size {context} --parallel 1 --n-gpu-layers auto "
        "--fit on --fit-target ${env.GPU_FIT_TARGET_MIB} "
        f"--fit-ctx {required_context} --flash-attn on "
        "--cache-type-k q8_0 --cache-type-v q8_0 "
        "--cache-ram ${profile.LLM_CACHE_RAM_MIB} "
        "--ctx-checkpoints ${profile.LLM_CTX_CHECKPOINTS} "
        "--checkpoint-min-step ${profile.LLM_CHECKPOINT_MIN_STEP} "
        "--cache-reuse ${profile.LLM_CACHE_REUSE} "
        "--batch-size ${profile.LLM_BATCH_SIZE} --ubatch-size ${profile.LLM_UBATCH_SIZE} "
        "--jinja --reasoning off --no-reasoning-preserve"
    )
    inputs = ["text", "image"] if resolution.projector_file else ["text"]
    return {
        "name": model.get("display_name", model_id),
        "description": f"{role}; {resolution.quantization}; {context}-token context",
        "capabilities": {"in": inputs, "out": ["text"], "tools": False, "context": context},
        "cmd": command,
        "ttl": int(model.get("ttl_seconds", 900)),
    }


def ensure_executable_test(model: dict[str, Any]) -> None:
    """Create a generic chat smoke test when the role supports it."""
    model_id = model["id"]
    engine = model.get("engine", "")
    if not engine.startswith("llama.cpp"):
        return
    path = ROOT / "tests/models.yaml"
    data = load_yaml(path, {"schema": 1, "tests": {}})
    tests = data.setdefault("tests", {})
    tests.setdefault(model_id, {
        "kind": "chat-smoke",
        "max_tokens": 128,
        "prompt": "In one short sentence, confirm that the local model is ready.",
    })
    save_yaml(path, data)


def complete_resolution(model_id: str, result) -> None:
    """Store lock, runtime definition, and executable test as one transaction."""
    resolver.save_resolution(model_id, result, LOCK_PATH)
    registry = load_registry()
    for model in registry.get("models", []):
        if model.get("id") != model_id:
            continue
        model["runtime_definition"] = runtime_definition(model, result)
        # Candidate status remains planned until promotion.
        # The executable smoke-test definition permits qualification.
        model["test_status"] = "planned"
        ensure_executable_test(model)
        save_yaml(REGISTRY_PATH, registry)
        return
    raise KeyError(model_id)


def resolve_model(model_id: str, profile: Optional[Path], budget_gib: Optional[float], write=True):
    model = model_entry(model_id)
    acquisition = model.get("acquisition", {})
    repository = acquisition.get("repository") or model.get("source")
    if not repository:
        raise ValueError(f"{model_id}: no Hugging Face repository")

    exact_files = list(model.get("files", []))
    if exact_files and all("*" not in str(path) and "?" not in str(path) for path in exact_files):
        result = resolver.resolve_explicit(repository, exact_files)
    else:
        acquisition_format = str(acquisition.get("format", "")).lower()
        source_looks_gguf = "gguf" in repository.lower()
        has_gguf_selector = acquisition_format == "gguf" or source_looks_gguf
        if not has_gguf_selector:
            raise ValueError(
                f"{model_id}: no exact files and no supported acquisition format; "
                "add exact files or acquisition.format"
            )
        result = resolver.resolve(repository, budget_bytes(profile, budget_gib))
    if write:
        complete_resolution(model_id, result)
    return result


def locked(model_id: str) -> dict[str, Any]:
    value = resolver.load_lock(LOCK_PATH).get("models", {}).get(model_id)
    if not value:
        raise KeyError(f"{model_id}: unresolved; run modelctl resolve")
    return value


def verify_resolution(value: dict[str, Any]) -> None:
    files = value.get("files", [])
    weights = [item for item in files if item.get("role") == "weight"]
    if not weights:
        raise ValueError("Resolved manifest has no weight files")
    counts = {item.get("shard_count") for item in weights if item.get("shard_count")}
    if counts:
        if len(counts) != 1:
            raise ValueError("Resolved manifest has conflicting shard counts")
        count = counts.pop()
        indices = sorted(item.get("shard") for item in weights)
        if indices != list(range(1, count + 1)):
            raise ValueError("Resolved manifest has an incomplete shard set")
    paths = {item.get("path") for item in files}
    if value.get("primary_file") not in paths:
        raise ValueError("Primary runtime file is absent from resolved manifest")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def install(model_id: str, profile: Optional[Path], budget_gib: Optional[float], force=False) -> None:
    model = model_entry(model_id)
    lock = resolver.load_lock(LOCK_PATH).get("models", {}).get(model_id)
    if not lock:
        lock = resolve_model(model_id, profile, budget_gib).to_dict()
    verify_resolution(lock)

    base = model_root()
    destination = base / relative_dir(model)
    staging = base / ".staging" / model_id.replace("/", "__")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    required = [item["path"] for item in lock["files"]]
    def matches(item):
        path = destination / item["path"]
        expected = int(item.get("size", 0) or 0)
        return path.is_file() and (not expected or path.stat().st_size == expected)
    if not force and all(matches(item) for item in lock["files"]):
        print(f"REUSE {model_id}: all resolved artifacts match the lock")
    else:
        command = ["hf", "download", lock["repository"], "--revision", lock["revision"]]
        command.extend(required)
        command.extend(["--local-dir", str(staging)])
        print("RUN", " ".join(command))
        environment, auth_source = hf_auth.environment(load_env(), ROOT / ".env")
        print(f"HF_AUTH {hf_auth.masked_status(auth_source)} source={auth_source}")
        subprocess.run(command, check=True, env=environment)
        for item in lock["files"]:
            source = staging / item["path"]
            if not source.is_file():
                raise RuntimeError(f"Downloaded artifact is missing: {item['path']}")
            expected_size = int(item.get("size", 0) or 0)
            if expected_size and source.stat().st_size != expected_size:
                raise RuntimeError(f"Size mismatch: {item['path']}")
        destination.mkdir(parents=True, exist_ok=True)
        for item in lock["files"]:
            source = staging / item["path"]
            target = destination / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, target)
        shutil.rmtree(staging, ignore_errors=True)

    installed = load_yaml(STATE_PATH, {"schema": 1, "models": {}})
    installed.setdefault("models", {})[model_id] = {
        "revision": lock["revision"],
        "installed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "directory": str(relative_dir(model)),
        "bytes": sum(int(item.get("size", 0) or 0) for item in lock["files"]),
        "status": "verified",
        "files": [
            {"path": item["path"], "size": int(item.get("size", 0) or 0)}
            for item in lock["files"]
        ],
    }
    save_yaml(STATE_PATH, installed)
    print(f"INSTALLED {model_id} -> {destination}")


def expected_files() -> set[Path]:
    base = model_root()
    registry = {model["id"]: model for model in load_registry().get("models", [])}
    values = resolver.load_lock(LOCK_PATH).get("models", {})
    expected = set()
    for model_id, lock in values.items():
        model = registry.get(model_id)
        if not model:
            continue
        directory = base / relative_dir(model)
        expected.update((directory / item["path"]).resolve() for item in lock.get("files", []))
    return expected


def payload_files() -> set[Path]:
    base = model_root()
    if not base.exists():
        return set()
    result = set()
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        if any(part in IGNORED for part in path.relative_to(base).parts):
            continue
        result.add(path.resolve())
    return result


def orphans() -> list[Path]:
    return sorted(payload_files() - expected_files())


def quarantine(apply=False) -> None:
    base = model_root()
    files = orphans()
    total = sum(path.stat().st_size for path in files)
    print(f"{'QUARANTINE' if apply else 'DRY-RUN'} {len(files)} files {total / 1024 ** 3:.2f} GiB")
    for path in files:
        print(" ", path.relative_to(base))
    if not apply or not files:
        return
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target_root = base / ".trash" / stamp
    for path in files:
        target = target_root / path.relative_to(base)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(path, target)
    target_root.mkdir(parents=True, exist_ok=True)
    save_yaml(target_root / "manifest.yaml", {
        "created": stamp,
        "bytes": total,
        "files": [str(path.relative_to(base)) for path in files],
    })
    print("MOVED", target_root)


def remove_mapping_entry(path: Path, section: str, model_id: str) -> None:
    """Remove one model entry from a mapping-based state file."""
    default = {"schema": 1, section: {}}
    data = load_yaml(path, default)
    data.setdefault(section, {}).pop(model_id, None)
    save_yaml(path, data)


def remove(model_id: str, quarantine_files=False, regenerate=True) -> None:
    """Remove all lifecycle evidence for one model as one transaction."""
    registry = load_registry()
    model = next((item for item in registry.get("models", []) if item.get("id") == model_id), None)
    if not model:
        raise KeyError(model_id)
    lock_data = resolver.load_lock(LOCK_PATH)
    lock = lock_data.get("models", {}).get(model_id)
    base = model_root()
    paths = []
    if lock:
        directory = base / relative_dir(model)
        paths = [directory / item["path"] for item in lock.get("files", [])]

    registry["models"] = [item for item in registry["models"] if item.get("id") != model_id]
    save_yaml(REGISTRY_PATH, registry)
    lock_data.setdefault("models", {}).pop(model_id, None)
    save_yaml(LOCK_PATH, lock_data)
    remove_mapping_entry(STATE_PATH, "models", model_id)
    remove_mapping_entry(ROOT / "state/model-qualifications.yaml", "models", model_id)
    remove_mapping_entry(ROOT / "state/model-promotions.yaml", "models", model_id)
    remove_mapping_entry(ROOT / "tests/models.yaml", "tests", model_id)
    remove_mapping_entry(ROOT / "tests/planned-models.yaml", "planned_tests", model_id)

    if quarantine_files and paths:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        target_root = base / ".trash" / stamp
        for path in paths:
            if path.is_file():
                target = target_root / path.relative_to(base)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(path, target)
        print("MOVED", target_root)

    if regenerate:
        run_stack(["./scripts/generate-config"])
    print("REMOVED", model_id)


def reset_to_candidate(model_id: str, restart=True) -> None:
    """Remove derived lifecycle evidence and keep model files for reuse."""
    model = model_entry(model_id)
    was_exposed = bool(model.get("enabled"))
    source = model.get("source", "unknown")
    role = model.get("role", "candidate")

    write_registry_model(model_id, {
        "enabled": False,
        "track": "experimental",
        "lifecycle": "candidate",
        "test_status": "planned",
        "runtime_definition": None,
    })
    registry = load_registry()
    for item in registry.get("models", []):
        if item.get("id") == model_id:
            item.pop("runtime_definition", None)
    save_yaml(REGISTRY_PATH, registry)

    lock = resolver.load_lock(LOCK_PATH)
    lock.setdefault("models", {}).pop(model_id, None)
    save_yaml(LOCK_PATH, lock)
    remove_mapping_entry(STATE_PATH, "models", model_id)
    remove_mapping_entry(ROOT / "state/model-qualifications.yaml", "models", model_id)
    remove_mapping_entry(ROOT / "state/model-promotions.yaml", "models", model_id)
    remove_mapping_entry(ROOT / "tests/models.yaml", "tests", model_id)

    planned_path = ROOT / "tests/planned-models.yaml"
    planned = load_yaml(planned_path, {"schema": 1, "planned_tests": {}})
    planned.setdefault("planned_tests", {})[model_id] = {
        "kind": "candidate-validation",
        "source": source,
        "role": role,
        "assertions": [
            "load-success", "functional-smoke", "memory-fit", "unload-to-baseline",
        ],
    }
    save_yaml(planned_path, planned)

    run_stack(["./scripts/generate-config"])
    if was_exposed and restart:
        run_stack(["./scripts/stop"])
        run_stack(["./scripts/start"])
    print("RESET", model_id, "candidate")


def write_registry_model(model_id: str, changes: dict[str, Any]) -> None:
    registry = load_registry()
    for model in registry.get("models", []):
        if model.get("id") == model_id:
            model.update(changes)
            save_yaml(REGISTRY_PATH, registry)
            return
    raise KeyError(model_id)


def run_stack(command: list[str], capture=False):
    """Run one stack command and optionally return combined output."""
    print("RUN", " ".join(command))
    if capture:
        result = subprocess.run(
            command, cwd=ROOT, env=load_env(), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        if result.stdout:
            print(result.stdout, end="")
        return result
    subprocess.run(command, cwd=ROOT, check=True, env=load_env())
    return None


def model_logs(model_id: str) -> str:
    """Get recent gateway logs for one model without failing recovery."""
    try:
        # Use the buffered log endpoint. The model-specific endpoint is a live stream.
        result = subprocess.run(
            ["./scripts/ai-stack", "logs"], cwd=ROOT, env=load_env(),
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30,
        )
        return result.stdout[-12000:]
    except Exception as error:
        return f"Unable to read model logs: {error}"


def classify_runtime_failure(output: str, logs: str) -> str:
    """Classify runtime and response-contract failures for the UI."""
    text = (output + "\n" + logs).lower()
    # Model-start evidence has priority over the client response contract.
    if "tensor '" in text and "not found" in text:
        return "invalid-artifact"
    if "failed to load model" in text or "model loading error" in text:
        return "invalid-artifact"
    if "admission denied" in text:
        return "admission-denied"
    if "out of memory" in text or "cannot allocate memory" in text or "failed to allocate" in text:
        return "memory-fit"
    if "no such file" in text or "failed to open" in text:
        return "artifact-path"
    if "unknown model architecture" in text or "unsupported architecture" in text:
        return "unsupported-architecture"
    if '"status": 200' in text and '"qualification_state": "runtime-fail"' in text:
        return "test-contract"
    if "finish_reason" in text or "semantic" in text or "response_contract" in text:
        return "test-contract"
    return "runtime-start"


def validate_config_sources() -> None:
    """Stop before state changes when source configuration is invalid."""
    renderer = load_module("render_config_validation", ROOT / "scripts/render-config.py")
    renderer.validate_sources()


def qualify(model_id: str, restart=True) -> None:
    """Temporarily expose an installed candidate, test it, and restore the stack."""
    validate_config_sources()
    model = model_entry(model_id)
    lock = locked(model_id)
    verify_resolution(lock)
    installed = load_yaml(STATE_PATH, {"models": {}}).get("models", {}).get(model_id, {})
    tests = load_yaml(ROOT / "tests/models.yaml", {"tests": {}}).get("tests", {})
    if installed.get("status") != "verified":
        raise ValueError(f"{model_id}: model is not installed and verified")
    if not model.get("runtime_definition"):
        raise ValueError(f"{model_id}: runtime_definition is required before qualification")
    if model_id not in tests:
        raise ValueError(f"{model_id}: executable test is required before qualification")

    original = {
        "enabled": bool(model.get("enabled")),
        "lifecycle": model.get("lifecycle", "candidate"),
        "test_status": model.get("test_status", "planned"),
    }
    passed = False
    failure = ""
    failure_logs = ""
    caught = None
    try:
        write_registry_model(model_id, {
            "enabled": True,
            "lifecycle": "qualification",
            "test_status": "implemented",
        })
        run_stack(["./scripts/generate-config"])
        if restart:
            run_stack(["./scripts/stop"])
            run_stack(["./scripts/start"])
        result = run_stack(["./scripts/ai-stack", "test", model_id], capture=True)
        assert result is not None
        if result.returncode != 0:
            failure_logs = model_logs(model_id)
            failure = classify_runtime_failure(result.stdout or "", failure_logs)
            caught = RuntimeError(
                f"{model_id}: qualification failed ({failure}).\n"
                f"Recent model log:\n{failure_logs}"
            )
        else:
            passed = True
    except Exception as error:
        caught = error
        if not failure:
            failure = "qualification-command"
    finally:
        write_registry_model(model_id, original)
        try:
            run_stack(["./scripts/generate-config"])
        except Exception as restore_error:
            if caught is None:
                caught = restore_error
        if restart:
            run_stack(["./scripts/stop"])
            run_stack(["./scripts/start"])

    qualifications = load_yaml(ROOT / "state/model-qualifications.yaml", {"schema": 1, "models": {}})
    qualifications.setdefault("models", {})[model_id] = {
        "passed": passed,
        "tested_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "revision": lock.get("revision"),
        "failure": failure or None,
        "log_excerpt": failure_logs[-4000:] if failure_logs else None,
    }
    save_yaml(ROOT / "state/model-qualifications.yaml", qualifications)
    if failure == "invalid-artifact":
        # Do not permit a later install to reuse a structurally invalid artifact.
        stale_lock = resolver.load_lock(LOCK_PATH)
        stale_lock.setdefault("models", {}).pop(model_id, None)
        save_yaml(LOCK_PATH, stale_lock)
        remove_mapping_entry(STATE_PATH, "models", model_id)
    if caught:
        raise caught
    print("QUALIFIED", model_id)


def repair_model(model_id: str) -> list[str]:
    """Rebuild safe derived state from registry, lock, and installed evidence."""
    model = model_entry(model_id)
    changes = []
    lock = resolver.load_lock(LOCK_PATH).get("models", {}).get(model_id)
    if lock:
        verify_resolution(lock)
        resolution = resolver.Resolution(
            repository=lock["repository"], revision=lock["revision"],
            format=lock["format"], quantization=lock["quantization"],
            total_bytes=int(lock["total_bytes"]), primary_file=lock["primary_file"],
            projector_file=lock.get("projector_file"),
            files=tuple(resolver.Artifact(**item) for item in lock["files"]),
        )
        if not model.get("runtime_definition") and model.get("engine", "").startswith("llama.cpp"):
            write_registry_model(model_id, {"runtime_definition": runtime_definition(model, resolution)})
            model = model_entry(model_id)
            changes.append("runtime definition")
        tests = load_yaml(ROOT / "tests/models.yaml", {"schema": 1, "tests": {}})
        if model_id not in tests.setdefault("tests", {}) and model.get("engine", "").startswith("llama.cpp"):
            ensure_executable_test(model)
            changes.append("executable test")
    changes.extend(reconcile_test_manifests())
    run_stack(["./scripts/generate-config"])
    return changes


def reconcile_test_manifests(promoted_id: Optional[str] = None) -> list[str]:
    """Repair safe test-manifest invariants before validation."""
    registry = load_registry()
    active_path = ROOT / "tests/models.yaml"
    planned_path = ROOT / "tests/planned-models.yaml"
    active_data = load_yaml(active_path, {"schema": 1, "tests": {}})
    planned_data = load_yaml(planned_path, {"schema": 1, "planned_tests": {}})
    active = active_data.setdefault("tests", {})
    planned = planned_data.setdefault("planned_tests", {})
    changes = []

    for model in registry.get("models", []):
        model_id = model["id"]
        if model.get("enabled"):
            if model_id not in active:
                raise ValueError(f"{model_id}: active model has no executable test")
            if model_id in planned:
                del planned[model_id]
                changes.append(f"removed stale planned test: {model_id}")
        else:
            if model_id not in planned:
                planned[model_id] = {
                    "kind": "candidate-validation",
                    "source": model.get("source", "unknown"),
                    "role": model.get("role", "candidate"),
                    "assertions": [
                        "load-success", "functional-smoke",
                        "memory-fit", "unload-to-baseline",
                    ],
                }
                changes.append(f"added planned test: {model_id}")

    if promoted_id:
        if promoted_id not in active:
            raise ValueError(f"{promoted_id}: promoted model has no executable test")
        planned.pop(promoted_id, None)

    save_yaml(active_path, active_data)
    save_yaml(planned_path, planned_data)
    return changes


def promotion_state() -> dict[str, Any]:
    """Load resumable promotion state."""
    return load_yaml(ROOT / "state/model-promotions.yaml", {"schema": 1, "models": {}})


def record_promotion_stage(model_id: str, stage: str, error: Optional[str] = None) -> None:
    """Record the latest completed promotion stage."""
    state = promotion_state()
    current = state.setdefault("models", {}).setdefault(model_id, {})
    current.update({
        "stage": stage,
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "error": error,
    })
    save_yaml(ROOT / "state/model-promotions.yaml", state)


def set_tool_capability(model_id: str, enabled: bool) -> None:
    """Set advertised tool capability after a tool qualification result."""
    registry = load_registry()
    for model in registry.get("models", []):
        if model.get("id") != model_id:
            continue
        definition = model.get("runtime_definition") or {}
        capabilities = definition.setdefault("capabilities", {})
        capabilities["tools"] = bool(enabled)
        model["runtime_definition"] = definition
        save_yaml(REGISTRY_PATH, registry)
        return
    raise KeyError(model_id)


def qualify_tools(model_id: str, restart=True) -> None:
    """Run the structured tool-call contract and advertise tools after success."""
    model = model_entry(model_id)
    if not model.get("runtime_definition"):
        raise ValueError(f"{model_id}: runtime definition is required")
    tests = load_yaml(ROOT / "tests/models.yaml", {"schema": 1, "tests": {}})
    spec_id = f"{model_id}#tools"
    tests.setdefault("tests", {})[spec_id] = {
        "kind": "tool-call",
        "max_tokens": 512,
        "prompt": "Use the write_file tool to write the exact text ready to /tmp/tool-check.txt.",
    }
    save_yaml(ROOT / "tests/models.yaml", tests)
    set_tool_capability(model_id, True)
    try:
        run_stack(["./scripts/generate-config"])
        if restart:
            run_stack(["./scripts/stop"])
            run_stack(["./scripts/start"])
        run_stack(["./scripts/ai-stack", "test", model_id, spec_id])
    except Exception:
        set_tool_capability(model_id, False)
        run_stack(["./scripts/generate-config"])
        raise
    print("TOOLS_QUALIFIED", model_id)


def promote(model_id: str, restart=True) -> None:
    """Resume promotion safely until API exposure is verified."""
    model = model_entry(model_id)
    qualification = load_yaml(
        ROOT / "state/model-qualifications.yaml", {"models": {}}
    ).get("models", {}).get(model_id, {})
    if not qualification.get("passed"):
        raise ValueError(f"{model_id}: successful qualification is required")
    if not model.get("runtime_definition"):
        raise ValueError(f"{model_id}: runtime_definition is required")
    tests = load_yaml(ROOT / "tests/models.yaml", {"tests": {}}).get("tests", {})
    if model_id not in tests:
        raise ValueError(f"{model_id}: executable test is required")

    try:
        # Repeating these stages is safe. This also repairs partial promotion state.
        write_registry_model(model_id, {
            "enabled": True,
            "track": "active",
            "lifecycle": "executable",
            "test_status": "implemented",
        })
        record_promotion_stage(model_id, "registry-active")

        repaired = reconcile_test_manifests(promoted_id=model_id)
        for change in repaired:
            print("REPAIRED", change)
        record_promotion_stage(model_id, "tests-reconciled")

        run_stack(["./scripts/generate-config"])
        record_promotion_stage(model_id, "config-generated")

        run_stack(["./scripts/validate"])
        record_promotion_stage(model_id, "validated")

        if restart:
            run_stack(["./scripts/stop"])
            run_stack(["./scripts/start"])
            record_promotion_stage(model_id, "restarted")
            run_stack(["./scripts/ai-stack", "models", "--require", model_id])
            record_promotion_stage(model_id, "exposed")
        else:
            record_promotion_stage(model_id, "restart-required")
        print("PROMOTED", model_id)
    except Exception as error:
        previous = promotion_state().get("models", {}).get(model_id, {}).get("stage", "qualified")
        record_promotion_stage(model_id, previous, str(error))
        raise


def demote(model_id: str, restart=True) -> None:
    """Remove API exposure and keep installed and qualification evidence."""
    model_entry(model_id)
    write_registry_model(model_id, {
        "enabled": False,
        "track": "balanced",
        "lifecycle": "candidate",
        "test_status": "planned",
    })
    run_stack(["./scripts/generate-config"])
    if restart:
        run_stack(["./scripts/stop"])
        run_stack(["./scripts/start"])
    print("DEMOTED", model_id)


def status(model_id: Optional[str] = None) -> int:
    registry = load_registry().get("models", [])
    locks = resolver.load_lock(LOCK_PATH).get("models", {})
    installed = load_yaml(STATE_PATH, {"models": {}}).get("models", {})
    rows = [model for model in registry if not model_id or model.get("id") == model_id]
    print(f"{'MODEL':<38} {'RESOLVED':<9} {'INSTALLED':<10} {'ENABLED':<7}")
    for model in rows:
        mid = model["id"]
        print(f"{mid:<38} {str(mid in locks):<9} {str(mid in installed):<10} {str(bool(model.get('enabled'))):<7}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Unified model lifecycle controller")
    sub = parser.add_subparsers(dest="command", required=True)
    resolve_cmd = sub.add_parser("resolve")
    resolve_cmd.add_argument("model_id")
    resolve_cmd.add_argument("--profile", type=Path)
    resolve_cmd.add_argument("--budget-gib", type=float)
    install_cmd = sub.add_parser("install")
    install_cmd.add_argument("model_id")
    install_cmd.add_argument("--profile", type=Path)
    install_cmd.add_argument("--budget-gib", type=float)
    install_cmd.add_argument("--force", action="store_true")
    status_cmd = sub.add_parser("status")
    status_cmd.add_argument("model_id", nargs="?")
    qualify_cmd = sub.add_parser("qualify")
    qualify_cmd.add_argument("model_id")
    qualify_cmd.add_argument("--no-restart", action="store_true")
    tools_cmd = sub.add_parser("qualify-tools")
    tools_cmd.add_argument("model_id")
    tools_cmd.add_argument("--no-restart", action="store_true")
    promote_cmd = sub.add_parser("promote")
    promote_cmd.add_argument("model_id")
    promote_cmd.add_argument("--no-restart", action="store_true")
    demote_cmd = sub.add_parser("demote")
    demote_cmd.add_argument("model_id")
    demote_cmd.add_argument("--no-restart", action="store_true")
    prune_cmd = sub.add_parser("prune")
    prune_cmd.add_argument("--apply", action="store_true")
    repair_cmd = sub.add_parser("repair")
    repair_cmd.add_argument("model_id")
    reset_cmd = sub.add_parser("reset")
    reset_cmd.add_argument("model_id")
    reset_cmd.add_argument("--no-restart", action="store_true")
    remove_cmd = sub.add_parser("remove")
    remove_cmd.add_argument("model_id")
    remove_cmd.add_argument("--quarantine", action="store_true")
    purge_cmd = sub.add_parser("purge")
    purge_cmd.add_argument("--older-than-days", type=int, default=14)
    purge_cmd.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if args.command == "resolve":
        result = resolve_model(args.model_id, args.profile, args.budget_gib)
        print(yaml.safe_dump(result.to_dict(), sort_keys=False))
    elif args.command == "install":
        install(args.model_id, args.profile, args.budget_gib, args.force)
    elif args.command == "status":
        return status(args.model_id)
    elif args.command == "qualify":
        qualify(args.model_id, restart=not args.no_restart)
    elif args.command == "qualify-tools":
        qualify_tools(args.model_id, restart=not args.no_restart)
    elif args.command == "promote":
        promote(args.model_id, restart=not args.no_restart)
    elif args.command == "demote":
        demote(args.model_id, restart=not args.no_restart)
    elif args.command == "repair":
        for change in repair_model(args.model_id):
            print("REPAIRED", change)
    elif args.command == "reset":
        reset_to_candidate(args.model_id, restart=not args.no_restart)
    elif args.command == "prune":
        quarantine(args.apply)
    elif args.command == "remove":
        remove(args.model_id, args.quarantine)
    elif args.command == "purge":
        manager = load_module("legacy_model_manager", ROOT / "scripts" / "model-manager.py")
        manager.purge(model_root(), args.older_than_days, args.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
