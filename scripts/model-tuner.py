#!/usr/bin/env python3
"""Tune active llama.cpp models on the local hardware."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Iterable, Optional
import argparse
import copy
import datetime
import json
import math
import os
import re
import subprocess
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "registry/models.yaml"
STATE_ROOT = ROOT / "state/tuning"

TUNABLE_FLAGS = {
    "batch_size": "--batch-size",
    "ubatch_size": "--ubatch-size",
    "cache_ram_mib": "--cache-ram",
    "ctx_checkpoints": "--ctx-checkpoints",
    "checkpoint_min_step": "--checkpoint-min-step",
    "cache_reuse": "--cache-reuse",
}
DEFAULT_LADDER = (
    {"batch_size": 2048, "ubatch_size": 512},
    {"batch_size": 4096, "ubatch_size": 512},
    {"batch_size": 4096, "ubatch_size": 1024},
    {"batch_size": 4096, "ubatch_size": 2048},
    {"batch_size": 8192, "ubatch_size": 1024},
    {"batch_size": 8192, "ubatch_size": 2048},
)
CACHE_LADDER = (
    {"cache_ram_mib": 8192, "ctx_checkpoints": 64, "checkpoint_min_step": 4096, "cache_reuse": 256},
    {"cache_ram_mib": 12288, "ctx_checkpoints": 64, "checkpoint_min_step": 4096, "cache_reuse": 256},
    {"cache_ram_mib": 16384, "ctx_checkpoints": 64, "checkpoint_min_step": 4096, "cache_reuse": 256},
)


def load_yaml(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    return yaml.safe_load(path.read_text()) if path.exists() else default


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


def save_yaml(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(yaml.safe_dump(value, sort_keys=False))
    os.replace(temporary, path)


def model_entry(model_id: str) -> dict[str, Any]:
    for model in load_yaml(REGISTRY, {"models": []}).get("models", []):
        if model.get("id") == model_id:
            return model
    raise KeyError(model_id)


def replace_flag(command: str, flag: str, value: Any) -> str:
    """Replace or append one numeric llama.cpp flag."""
    pattern = rf"(?<!\S){re.escape(flag)}\s+\S+"
    replacement = f"{flag} {value}"
    if re.search(pattern, command):
        return re.sub(pattern, replacement, command)
    marker = " --jinja"
    return command.replace(marker, f" {replacement}{marker}") if marker in command else command + " " + replacement


def apply_parameters(command: str, parameters: dict[str, Any]) -> str:
    for key, value in parameters.items():
        if key in TUNABLE_FLAGS:
            command = replace_flag(command, TUNABLE_FLAGS[key], value)
    return " ".join(command.split())


def candidate_space() -> list[dict[str, int]]:
    """Use staged search instead of a full Cartesian product."""
    result = []
    for batch in DEFAULT_LADDER:
        result.append({**batch, **CACHE_LADDER[0]})
    best_batch = DEFAULT_LADDER[-1]
    for cache in CACHE_LADDER[1:]:
        result.append({**best_batch, **cache})
    return result


def parse_timing(text: str) -> dict[str, float]:
    """Parse llama.cpp timing and cache evidence from logs."""
    prompt = re.findall(r"prompt eval time\s*=\s*([0-9.]+) ms /\s*(\d+) tokens.*?([0-9.]+) tokens per second", text)
    generation = re.findall(r"(?<!prompt )eval time\s*=\s*([0-9.]+) ms /\s*(\d+) tokens.*?([0-9.]+) tokens per second", text)
    slot = [int(value) for value in re.findall(r"selected slot.*?n_tokens\s*=\s*(\d+)", text)]
    return {
        "prompt_tps": float(prompt[-1][2]) if prompt else 0.0,
        "prompt_tokens": int(prompt[-1][1]) if prompt else 0,
        "generation_tps": float(generation[-1][2]) if generation else 0.0,
        "generation_tokens": int(generation[-1][1]) if generation else 0,
        "slot_tokens": slot[-1] if slot else 0,
    }


def failure_signal(text: str) -> Optional[str]:
    value = text.lower()
    signals = (
        ("invalid-artifact", ("tensor '", "not found")),
        ("device-memory", ("vk_error_out_of_device_memory",)),
        ("device-memory", ("out of memory",)),
        ("allocation", ("failed to allocate",)),
        ("device-loss", ("device lost",)),
        ("health", ("health check failed",)),
        ("runtime-exit", ("upstream command exited prematurely",)),
    )
    for name, terms in signals:
        if all(term in value for term in terms):
            return name
    return None


def score(measurements: dict[str, float], baseline: dict[str, float]) -> float:
    """Score throughput and prefix reuse. Higher is better."""
    prompt = measurements.get("prompt_tps", 0.0)
    generation = measurements.get("generation_tps", 0.0)
    reuse = measurements.get("reuse_ratio", 0.0)
    reserve = measurements.get("memory_reserve_gib", 0.0)
    if prompt <= 0 or generation <= 0:
        return -math.inf
    prompt_ratio = prompt / max(1.0, baseline.get("prompt_tps", prompt))
    generation_ratio = generation / max(1.0, baseline.get("generation_tps", generation))
    reserve_ratio = min(1.0, reserve / max(1.0, baseline.get("required_reserve_gib", 4.0)))
    return round(40 * prompt_ratio + 20 * generation_ratio + 30 * reuse + 10 * reserve_ratio, 4)


def state_path(model_id: str, fingerprint: str) -> Path:
    return STATE_ROOT / model_id.replace("/", "__") / f"{fingerprint}.json"


def update_registry_runtime(model_id: str, parameters: dict[str, Any]) -> dict[str, Any]:
    registry = load_yaml(REGISTRY, {"models": []})
    for model in registry.get("models", []):
        if model.get("id") != model_id:
            continue
        definition = model.get("runtime_definition")
        if not definition:
            raise ValueError(f"{model_id}: runtime_definition is required")
        before = copy.deepcopy(definition)
        definition["cmd"] = apply_parameters(definition.get("cmd", ""), parameters)
        model["runtime_definition"] = definition
        save_yaml(REGISTRY, registry)
        return before
    raise KeyError(model_id)


def restore_registry_runtime(model_id: str, definition: dict[str, Any]) -> None:
    registry = load_yaml(REGISTRY, {"models": []})
    for model in registry.get("models", []):
        if model.get("id") == model_id:
            model["runtime_definition"] = definition
            save_yaml(REGISTRY, registry)
            return
    raise KeyError(model_id)


def run_command(command: list[str], capture=False, timeout=None):
    return subprocess.run(
        command, cwd=ROOT, text=True, timeout=timeout,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )


def validate_model(model_id: str) -> None:
    for command in (["./scripts/generate-config"], ["./scripts/validate"], ["./scripts/stop"], ["./scripts/start"]):
        result = run_command(command)
        if result.returncode:
            raise RuntimeError("Command failed: " + " ".join(command))
    result = run_command(["./scripts/ai-stack", "test", model_id])
    if result.returncode:
        raise RuntimeError(f"Functional validation failed: {model_id}")


def apply_best(model_id: str, result: dict[str, Any], validate=True) -> None:
    """Apply a successful tuning result and restore on failure."""
    if result.get("status") != "pass":
        raise ValueError("Only a passing tuning result can be applied")
    before = update_registry_runtime(model_id, result["parameters"])
    try:
        if validate:
            validate_model(model_id)
    except Exception:
        restore_registry_runtime(model_id, before)
        run_command(["./scripts/generate-config"])
        raise


def search(
    model_id: str,
    fingerprint: str,
    runner: Callable[[str, dict[str, Any]], dict[str, Any]],
    candidates: Optional[Iterable[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Run candidates and save the best passing result."""
    model = model_entry(model_id)
    if not model.get("enabled"):
        raise ValueError(f"{model_id}: tuning requires an active model")
    attempts = []
    baseline = {}
    for index, parameters in enumerate(candidates or candidate_space()):
        measurement = runner(model_id, parameters)
        measurement = {**measurement}
        failure = failure_signal(measurement.get("logs", ""))
        status = "fail" if failure or not measurement.get("functional_passed", False) else "pass"
        if index == 0 and status == "pass":
            baseline = measurement
        measurement["score"] = score(measurement, baseline or measurement) if status == "pass" else -math.inf
        attempts.append({"parameters": parameters, "measurements": measurement, "status": status, "failure": failure})
    passing = [attempt for attempt in attempts if attempt["status"] == "pass"]
    best = max(passing, key=lambda value: value["measurements"]["score"]) if passing else None
    report = {
        "schema": 1,
        "model": model_id,
        "hardware_fingerprint": fingerprint,
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "status": "pass" if best else "fail",
        "parameters": best["parameters"] if best else None,
        "measurements": best["measurements"] if best else None,
        "attempts": attempts,
    }
    path = state_path(model_id, fingerprint)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2))
    print("TUNING_REPORT", path)
    return report


def local_runner(model_id: str, parameters: dict[str, Any]) -> dict[str, Any]:
    """Apply one temporary candidate and run long-prefix and functional tests."""
    before = update_registry_runtime(model_id, parameters)
    try:
        for command in (["./scripts/generate-config"], ["./scripts/stop"], ["./scripts/start"]):
            result = run_command(command)
            if result.returncode:
                return {"functional_passed": False, "logs": f"command failed: {' '.join(command)}"}
        functional = run_command(["./scripts/ai-stack", "test", model_id], capture=True, timeout=3600)
        values = load_env()
        base = f"http://{values.get('AI_BIND', '127.0.0.1')}:{values.get('AI_PORT', '9292')}"
        if base.startswith("http://0.0.0.0"):
            base = base.replace("0.0.0.0", "127.0.0.1", 1)
        output = ROOT / "benchmark-results" / "tuning-current.json"
        benchmark = run_command([
            sys.executable, "tests/tune_runtime.py", model_id,
            "--base", base, "--key", values["AI_API_KEY"],
            "--output", str(output),
        ], capture=True, timeout=7200)
        logs = run_command(["./scripts/ai-stack", "logs"], capture=True, timeout=30).stdout or ""
        measured = json.loads(output.read_text()) if benchmark.returncode == 0 and output.exists() else {}
        timing = parse_timing(logs)
        memory_total = measured.get("metrics_after", {}).get("llamaswap_gpu_memory_total_bytes", 0)
        memory_used = measured.get("metrics_after", {}).get("llamaswap_gpu_memory_used_bytes", 0)
        reserve = max(0.0, (memory_total - memory_used) / 1024 ** 3) if memory_total else 4.0
        return {
            **timing,
            **{key: measured.get(key, timing.get(key, 0)) for key in ("prompt_tps", "generation_tps", "reuse_ratio")},
            "functional_passed": functional.returncode == 0 and benchmark.returncode == 0,
            "logs": (functional.stdout or "") + "\n" + (benchmark.stdout or "") + "\n" + logs,
            "memory_reserve_gib": reserve,
            "required_reserve_gib": 4.0,
            "benchmark": measured,
        }
    finally:
        restore_registry_runtime(model_id, before)
        run_command(["./scripts/generate-config"])
        run_command(["./scripts/stop"])
        run_command(["./scripts/start"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Tune one active llama.cpp model")
    sub = parser.add_subparsers(dest="command", required=True)
    tune = sub.add_parser("run")
    tune.add_argument("model_id")
    tune.add_argument("--fingerprint", default="local")
    tune.add_argument("--apply", action="store_true")
    show = sub.add_parser("show")
    show.add_argument("report", type=Path)
    apply_cmd = sub.add_parser("apply")
    apply_cmd.add_argument("report", type=Path)
    args = parser.parse_args()

    if args.command == "run":
        report = search(args.model_id, args.fingerprint, local_runner)
        if args.apply and report["status"] == "pass":
            apply_best(args.model_id, report)
            print("TUNED", args.model_id)
        return 0 if report["status"] == "pass" else 1
    if args.command == "show":
        print(json.dumps(json.loads(args.report.read_text()), indent=2))
        return 0
    if args.command == "apply":
        report = json.loads(args.report.read_text())
        apply_best(report["model"], report)
        print("TUNED", report["model"])
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
